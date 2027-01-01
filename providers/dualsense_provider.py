"""Provider nativo para Sony DualSense / DualSense Edge (Bluetooth e USB).

Absorve a lógica não invasiva de comunicação Win32 HID (FILE_SHARE_READ | FILE_SHARE_WRITE)
e geração de pacotes Report ID 0x31 + CRC-32 do projeto DualSenseBT-Triggers,
estendida com suporte a USB (Report ID 0x02), controle da Lightbar e leitura de bateria.
"""

from __future__ import annotations

import ctypes
from dataclasses import dataclass, field
from enum import IntEnum
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import threading
import zlib
from typing import Any, Callable

if sys.platform == "win32":
    from ctypes import wintypes
else:
    try:
        import fcntl as _fcntl
    except ImportError:  # pragma: no cover
        _fcntl = None

try:
    import hid as _hidapi
except ImportError:  # pragma: no cover
    _hidapi = None

from .base import BaseProvider, ProviderStatus

SONY_VENDOR_ID = 0x054C
DUALSENSE_PRODUCT_ID = 0x0CE6
DUALSENSE_EDGE_PRODUCT_ID = 0x0DF2
SUPPORTED_PRODUCT_IDS = {DUALSENSE_PRODUCT_ID, DUALSENSE_EDGE_PRODUCT_ID}

BT_OUTPUT_REPORT_LENGTH = 78
BT_REPORT_ID = 0x31
BT_OUTPUT_TAG = 0x10
BT_CRC_OFFSET = 74
BT_CRC_SEED = 0xA2

USB_OUTPUT_REPORT_LENGTH = 48
USB_REPORT_ID = 0x02

CALIBRATION_FEATURE_REPORT_ID = 0x05

DEFAULT_APP_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent.parent
)
DEFAULT_DUALSENSE_STATE_FILE = DEFAULT_APP_DIR / "dualsense_state.json"

# Valid Flag 0: bit2 = R2 trigger (0x04), bit3 = L2 trigger (0x08).
# Bits 0x01 / 0x02 (rumble) ficam zerados para não conflitar com Steam/jogos.
VALID_FLAG0_TRIGGERS_ONLY = 0x0C

# Valid Flag 1:
#   bit0 (0x01) = mute_button_led (LED do microfone)
#   bit2 (0x04) = lightbar RGB
#   bit4 (0x10) = player_leds (LED inferior branco / indicador de jogador)
VALID_FLAG1_MIC_LED = 0x01
VALID_FLAG1_LIGHTBAR = 0x04
VALID_FLAG1_PLAYER_LEDS = 0x10

MIC_LED_OFF = 0x00
MIC_LED_ON = 0x01
MIC_LED_PULSE = 0x02

PLAYER_LED_OFF = 0x00
PLAYER_LED_P1 = 0x04
PLAYER_LED_P2 = 0x02
PLAYER_LED_P3 = 0x15
PLAYER_LED_P4 = 0x1B
DEFAULT_SLOT_PLAYER_LEDS: tuple[int, ...] = (
    PLAYER_LED_P1,
    PLAYER_LED_P2,
    PLAYER_LED_P3,
    PLAYER_LED_P4,
)

MIC_LED_NAMES: dict[int, str] = {
    MIC_LED_OFF: "off",
    MIC_LED_ON: "on",
    MIC_LED_PULSE: "pulse",
}

MIC_LED_NAME_MAP: dict[str, int] = {
    "off": MIC_LED_OFF,
    "desligado": MIC_LED_OFF,
    "none": MIC_LED_OFF,
    "0": MIC_LED_OFF,
    "on": MIC_LED_ON,
    "solid": MIC_LED_ON,
    "ligado": MIC_LED_ON,
    "1": MIC_LED_ON,
    "pulse": MIC_LED_PULSE,
    "pulsing": MIC_LED_PULSE,
    "pulsando": MIC_LED_PULSE,
    "2": MIC_LED_PULSE,
}

# Valid Flag 2: bit1 = lightbar setup control (0x02)
VALID_FLAG2_LIGHTBAR_SETUP = 0x02
LIGHTBAR_SETUP_RELEASE_FADE = 0x02


class TriggerMode(IntEnum):
    OFF = 0x00
    CONTINUOUS = 0x01
    WEAPON = 0x02
    VIBRATION = 0x06


MODE_NAME_MAP: dict[str, TriggerMode] = {
    "off": TriggerMode.OFF,
    "normal": TriggerMode.OFF,
    "none": TriggerMode.OFF,
    "continuous": TriggerMode.CONTINUOUS,
    "rigid": TriggerMode.CONTINUOUS,
    "resistance": TriggerMode.CONTINUOUS,
    "weapon": TriggerMode.WEAPON,
    "feedback": TriggerMode.WEAPON,
    "vibration": TriggerMode.VIBRATION,
}


@dataclass(frozen=True)
class TriggerEffect:
    """Configuração de efeito para um gatilho (L2 ou R2)."""

    mode: str = "off"
    params: tuple[int, int, int] = (0, 0, 0)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "TriggerEffect":
        if not data:
            return cls()
        mode = str(data.get("mode", "off")).strip().lower()
        raw_params = data.get("params") or [0, 0, 0]
        padded = [int(raw_params[i]) if i < len(raw_params) else 0 for i in range(3)]
        return cls(mode=mode, params=(padded[0], padded[1], padded[2]))

    def parsed_mode(self) -> TriggerMode:
        return MODE_NAME_MAP.get(self.mode.strip().lower(), TriggerMode.OFF)

    def to_dict(self) -> dict[str, Any]:
        return {"mode": self.mode, "params": list(self.params)}


TRIGGER_PRESETS: dict[str, dict[str, Any]] = {
    "off": {
        "label": "Desligado / Normal",
        "l2": {"mode": "off", "params": [0, 0, 0]},
        "r2": {"mode": "off", "params": [0, 0, 0]},
    },
    "rigid": {
        "label": "Rígido / Resistência",
        "l2": {"mode": "continuous", "params": [20, 200, 0]},
        "r2": {"mode": "continuous", "params": [20, 200, 0]},
    },
    "shooter": {
        "label": "Gatilho de Arma / Tiro (L2 Mira + R2 Arma)",
        "l2": {"mode": "continuous", "params": [30, 140, 0]},
        "r2": {"mode": "weapon", "params": [40, 120, 200]},
    },
    "heavy_shooter": {
        "label": "Tiro Pesado / Shotgun",
        "l2": {"mode": "continuous", "params": [20, 190, 0]},
        "r2": {"mode": "weapon", "params": [30, 110, 255]},
    },
    "machine_gun": {
        "label": "Metralhadora / Vibração",
        "l2": {"mode": "continuous", "params": [30, 140, 0]},
        "r2": {"mode": "vibration", "params": [25, 210, 30]},
    },
    "racing": {
        "label": "Corrida (L2 Freio + R2 Acelerador)",
        "l2": {"mode": "continuous", "params": [15, 190, 0]},
        "r2": {"mode": "continuous", "params": [10, 90, 0]},
    },
    "bow": {
        "label": "Arco / Resistência Dupla",
        "l2": {"mode": "continuous", "params": [25, 170, 0]},
        "r2": {"mode": "continuous", "params": [20, 210, 0]},
    },
}


def _clamp_byte(value: int, minimum: int = 0, maximum: int = 255) -> int:
    return max(minimum, min(maximum, int(value)))


def parse_hex_color(color: str | tuple[int, int, int] | list[int]) -> tuple[int, int, int]:
    """Converte '#RRGGBB' ou tupla/lista [R, G, B] em (r, g, b) validado."""
    if isinstance(color, (tuple, list)) and len(color) >= 3:
        return (_clamp_byte(color[0]), _clamp_byte(color[1]), _clamp_byte(color[2]))
    cleaned = str(color).strip().lstrip("#")
    if len(cleaned) != 6:
        raise ValueError(f"Cor HEX inválida: {color!r}")
    return (
        int(cleaned[0:2], 16),
        int(cleaned[2:4], 16),
        int(cleaned[4:6], 16),
    )


def parse_mic_led_mode(value: int | str | bool) -> int:
    """Converte modo do LED do microfone em 0x00 (off), 0x01 (on) ou 0x02 (pulse)."""
    if isinstance(value, bool):
        return MIC_LED_ON if value else MIC_LED_OFF
    if isinstance(value, int):
        if value not in (MIC_LED_OFF, MIC_LED_ON, MIC_LED_PULSE):
            raise ValueError(f"Modo inválido para mic_led: {value!r} (esperado 0, 1 ou 2)")
        return value
    key = str(value).strip().lower()
    if key in MIC_LED_NAME_MAP:
        return MIC_LED_NAME_MAP[key]
    raise ValueError(f"Modo inválido para mic_led: {value!r} (use 'off', 'on' ou 'pulse')")


def parse_player_leds_mask(value: int | str | bool, *, default_on_mask: int = PLAYER_LED_P1) -> int:
    """Converte LED inferior do jogador em máscara de bits (0x00 apagado, 0x04 J1, 0x02 J2)."""
    if isinstance(value, bool):
        return (default_on_mask or PLAYER_LED_P1) if value else PLAYER_LED_OFF
    if isinstance(value, int):
        return int(value) & 0x1F
    key = str(value).strip().lower()
    if key in {"off", "desligado", "false", "0", "none"}:
        return PLAYER_LED_OFF
    if key in {"on", "ligado", "true"}:
        return default_on_mask or PLAYER_LED_P1
    if key in {"p1", "player1", "jogador1", "4", "0x04"}:
        return PLAYER_LED_P1
    if key in {"p2", "player2", "jogador2", "2", "0x02"}:
        return PLAYER_LED_P2
    if key in {"p3", "player3", "jogador3"}:
        return PLAYER_LED_P3
    if key in {"p4", "player4", "jogador4"}:
        return PLAYER_LED_P4
    try:
        return int(key, 0) & 0x1F
    except ValueError as exc:
        raise ValueError(f"Valor inválido para player_led: {value!r}") from exc


def normalize_mac_hex(raw: str | None) -> str | None:
    """Normaliza um endereço MAC de 12 caracteres hex (sem separadores) em minúsculas."""
    if not raw:
        return None
    cleaned = re.sub(r"[^0-9a-fA-F]", "", str(raw))
    if len(cleaned) == 12 and cleaned != "000000000000":
        return cleaned.lower()
    return None


def format_mac_colon(mac_hex: str | None) -> str | None:
    norm = normalize_mac_hex(mac_hex)
    if not norm:
        return None
    return ":".join(norm[i : i + 2].upper() for i in range(0, 12, 2))


def extract_dualsense_mac(serial_number: str | None, device_path: str | None) -> str | None:
    """Extrai o endereço MAC Bluetooth (AA:BB:CC:DD:EE:FF) do serial HID ou do device_path."""
    sn_norm = normalize_mac_hex(serial_number)
    if sn_norm:
        return format_mac_colon(sn_norm)
    if device_path:
        low = device_path.lower()
        for pattern in (
            r"dev_([0-9a-f]{12})",
            r"&([0-9a-f]{12})&",
            r"_([0-9a-f]{12})#",
        ):
            m = re.search(pattern, low)
            if m:
                cand = m.group(1)
                if cand not in {"000000000000", "0002054c0ce6", "0002054c0df2"}:
                    return format_mac_colon(cand)
    return None


def compute_stable_controller_id(
    *,
    serial_number: str | None = None,
    bt_mac: str | None = None,
    device_path: str = "",
) -> str:
    """Gera um controller_id estável baseado no MAC/serial ou hash do device_path."""
    mac_norm = normalize_mac_hex(bt_mac) or normalize_mac_hex(serial_number)
    if mac_norm:
        return f"ds_{mac_norm}"
    if serial_number:
        clean_sn = re.sub(r"[^0-9a-zA-Z]", "", serial_number).lower()
        if clean_sn:
            return f"ds_{clean_sn[:16]}"
    digest = hashlib.sha1((device_path or "unknown").lower().encode("utf-8")).hexdigest()[:10]
    return f"ds_{digest}"


def compute_bluetooth_crc32(payload_without_crc: bytes | bytearray) -> int:
    """Calcula CRC-32 IEEE 802.3 (polinômio 0xEDB88320) com semente 0xA2."""
    return zlib.crc32(bytes([BT_CRC_SEED]) + bytes(payload_without_crc)) & 0xFFFFFFFF


class DualSensePacketBuilder:
    """Constrói relatórios HID de saída para DualSense (BT 0x31 / 78B e USB 0x02 / 48B)."""

    def __init__(self) -> None:
        self._seq = 0

    def _next_seq_byte(self) -> int:
        value = (self._seq & 0x0F) << 4
        self._seq = (self._seq + 1) & 0x0F
        return value

    @staticmethod
    def _write_trigger_block(buffer: bytearray, offset: int, effect: TriggerEffect) -> None:
        mode = effect.parsed_mode()
        buffer[offset] = int(mode)
        if mode == TriggerMode.OFF:
            return
        if mode == TriggerMode.CONTINUOUS:
            buffer[offset + 1] = _clamp_byte(effect.params[0])
            buffer[offset + 2] = _clamp_byte(effect.params[1])
        elif mode == TriggerMode.WEAPON:
            buffer[offset + 1] = _clamp_byte(effect.params[0])
            buffer[offset + 2] = _clamp_byte(effect.params[1])
            buffer[offset + 3] = _clamp_byte(effect.params[2])
        elif mode == TriggerMode.VIBRATION:
            buffer[offset + 1] = _clamp_byte(effect.params[0], minimum=1, maximum=255)
            buffer[offset + 2] = _clamp_byte(effect.params[1])
            buffer[offset + 3] = _clamp_byte(effect.params[2])

    def build_lightbar_setup_packet(self, transport: str = "bluetooth") -> bytes:
        """Envia o setup único da Lightbar (0x02) que libera a animação de boot."""
        if transport == "usb":
            buf = bytearray(USB_OUTPUT_REPORT_LENGTH)
            buf[0] = USB_REPORT_ID
            buf[39] = VALID_FLAG2_LIGHTBAR_SETUP
            buf[42] = LIGHTBAR_SETUP_RELEASE_FADE
            return bytes(buf)

        buf = bytearray(BT_OUTPUT_REPORT_LENGTH)
        buf[0] = BT_REPORT_ID
        buf[1] = self._next_seq_byte()
        buf[2] = BT_OUTPUT_TAG
        buf[41] = VALID_FLAG2_LIGHTBAR_SETUP
        buf[44] = LIGHTBAR_SETUP_RELEASE_FADE
        crc = compute_bluetooth_crc32(buf[:BT_CRC_OFFSET])
        struct.pack_into("<I", buf, BT_CRC_OFFSET, crc)
        return bytes(buf)

    def build_output_packet(
        self,
        *,
        transport: str = "bluetooth",
        l2: TriggerEffect | None = None,
        r2: TriggerEffect | None = None,
        lightbar_rgb: tuple[int, int, int] | None = None,
        mic_led_mode: int | None = None,
        player_leds_mask: int | None = None,
    ) -> bytes:
        """Monta pacote HID DualSense (USB 0x02 / BT 0x31+CRC32) com flags exatas dos recursos."""
        include_triggers = l2 is not None or r2 is not None
        valid_flag0 = VALID_FLAG0_TRIGGERS_ONLY if include_triggers else 0x00
        valid_flag1 = 0x00
        if mic_led_mode is not None:
            valid_flag1 |= VALID_FLAG1_MIC_LED
        if lightbar_rgb is not None:
            valid_flag1 |= VALID_FLAG1_LIGHTBAR
        if player_leds_mask is not None:
            valid_flag1 |= VALID_FLAG1_PLAYER_LEDS

        if transport == "usb":
            buf = bytearray(USB_OUTPUT_REPORT_LENGTH)
            buf[0] = USB_REPORT_ID
            base = 1
        else:
            buf = bytearray(BT_OUTPUT_REPORT_LENGTH)
            buf[0] = BT_REPORT_ID
            buf[1] = self._next_seq_byte()
            buf[2] = BT_OUTPUT_TAG
            base = 3

        buf[base + 0] = valid_flag0
        buf[base + 1] = valid_flag1

        if mic_led_mode is not None:
            buf[base + 8] = _clamp_byte(mic_led_mode, 0, 2)

        if include_triggers:
            self._write_trigger_block(buf, base + 10, r2 or TriggerEffect())
            self._write_trigger_block(buf, base + 21, l2 or TriggerEffect())

        if player_leds_mask is not None:
            buf[base + 43] = int(player_leds_mask) & 0x1F

        if lightbar_rgb is not None:
            buf[base + 44] = _clamp_byte(lightbar_rgb[0])
            buf[base + 45] = _clamp_byte(lightbar_rgb[1])
            buf[base + 46] = _clamp_byte(lightbar_rgb[2])

        if transport != "usb":
            crc = compute_bluetooth_crc32(buf[:BT_CRC_OFFSET])
            struct.pack_into("<I", buf, BT_CRC_OFFSET, crc)
        return bytes(buf)

    def build_reset_packet(self, transport: str = "bluetooth") -> bytes:
        return self.build_output_packet(
            transport=transport,
            l2=TriggerEffect("off"),
            r2=TriggerEffect("off"),
        )


# ---------------------------------------------------------------------------
# Camada Win32 HID não exclusiva (ctypes) — espelha DualSenseHidManager.cs
# ---------------------------------------------------------------------------

if sys.platform == "win32":
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    DIGCF_PRESENT = 0x00000002
    DIGCF_DEVICEINTERFACE = 0x00000010
    GENERIC_READ = 0x80000000
    GENERIC_WRITE = 0x40000000
    FILE_SHARE_READ = 0x00000001
    FILE_SHARE_WRITE = 0x00000002
    OPEN_EXISTING = 3
    FILE_FLAG_OVERLAPPED = 0x40000000
    HIDP_STATUS_SUCCESS = 0x00110000
    WAIT_OBJECT_0 = 0x00000000
    ERROR_IO_PENDING = 997
    DISCONNECT_ERRORS = {6, 31, 433, 1167}

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("InterfaceClassGuid", GUID),
            ("Flags", wintypes.DWORD),
            ("Reserved", ctypes.c_void_p),
        ]

    class HIDD_ATTRIBUTES(ctypes.Structure):
        _fields_ = [
            ("Size", wintypes.ULONG),
            ("VendorID", wintypes.USHORT),
            ("ProductID", wintypes.USHORT),
            ("VersionNumber", wintypes.USHORT),
        ]

    class HIDP_CAPS(ctypes.Structure):
        _fields_ = [
            ("Usage", wintypes.USHORT),
            ("UsagePage", wintypes.USHORT),
            ("InputReportByteLength", wintypes.USHORT),
            ("OutputReportByteLength", wintypes.USHORT),
            ("FeatureReportByteLength", wintypes.USHORT),
            ("Reserved", wintypes.USHORT * 17),
            ("NumberLinkCollectionNodes", wintypes.USHORT),
            ("NumberInputButtonCaps", wintypes.USHORT),
            ("NumberInputValueCaps", wintypes.USHORT),
            ("NumberInputDataIndices", wintypes.USHORT),
            ("NumberOutputButtonCaps", wintypes.USHORT),
            ("NumberOutputValueCaps", wintypes.USHORT),
            ("NumberOutputDataIndices", wintypes.USHORT),
            ("NumberFeatureButtonCaps", wintypes.USHORT),
            ("NumberFeatureValueCaps", wintypes.USHORT),
            ("NumberFeatureDataIndices", wintypes.USHORT),
        ]

    class OVERLAPPED(ctypes.Structure):
        _fields_ = [
            ("Internal", ctypes.c_void_p),
            ("InternalHigh", ctypes.c_void_p),
            ("Offset", wintypes.DWORD),
            ("OffsetHigh", wintypes.DWORD),
            ("hEvent", wintypes.HANDLE),
        ]

    _setupapi = ctypes.WinDLL("setupapi.dll", use_last_error=True)
    _hid = ctypes.WinDLL("hid.dll", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32.dll", use_last_error=True)

    _hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(GUID)]
    _hid.HidD_GetHidGuid.restype = None

    _hid.HidD_GetAttributes.argtypes = [wintypes.HANDLE, ctypes.POINTER(HIDD_ATTRIBUTES)]
    _hid.HidD_GetAttributes.restype = wintypes.BOOL

    _hid.HidD_GetPreparsedData.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
    _hid.HidD_GetPreparsedData.restype = wintypes.BOOL

    _hid.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
    _hid.HidD_FreePreparsedData.restype = wintypes.BOOL

    _hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDP_CAPS)]
    _hid.HidP_GetCaps.restype = wintypes.LONG

    _hid.HidD_GetFeature.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.ULONG]
    _hid.HidD_GetFeature.restype = wintypes.BOOL

    _hid.HidD_SetOutputReport.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.ULONG]
    _hid.HidD_SetOutputReport.restype = wintypes.BOOL

    _hid.HidD_GetSerialNumberString.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.ULONG]
    _hid.HidD_GetSerialNumberString.restype = wintypes.BOOL

    _setupapi.SetupDiGetClassDevsW.argtypes = [
        ctypes.POINTER(GUID),
        wintypes.LPCWSTR,
        wintypes.HWND,
        wintypes.DWORD,
    ]
    _setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p

    _setupapi.SetupDiEnumDeviceInterfaces.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(GUID),
        wintypes.DWORD,
        ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
    ]
    _setupapi.SetupDiEnumDeviceInterfaces.restype = wintypes.BOOL

    _setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]
    _setupapi.SetupDiGetDeviceInterfaceDetailW.restype = wintypes.BOOL

    _setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
    _setupapi.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL

    _kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    _kernel32.CreateFileW.restype = wintypes.HANDLE

    _kernel32.WriteFile.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]
    _kernel32.WriteFile.restype = wintypes.BOOL

    _kernel32.ReadFile.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(OVERLAPPED),
    ]
    _kernel32.ReadFile.restype = wintypes.BOOL

    _kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    _kernel32.CreateEventW.restype = wintypes.HANDLE

    _kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _kernel32.WaitForSingleObject.restype = wintypes.DWORD

    _kernel32.GetOverlappedResult.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(OVERLAPPED),
        ctypes.POINTER(wintypes.DWORD),
        wintypes.BOOL,
    ]
    _kernel32.GetOverlappedResult.restype = wintypes.BOOL

    _kernel32.CancelIo.argtypes = [wintypes.HANDLE]
    _kernel32.CancelIo.restype = wintypes.BOOL

    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL

    _kernel32.DeviceIoControl.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]
    _kernel32.DeviceIoControl.restype = wintypes.BOOL

    # Windows Bluetooth API (`BluetoothAPIs.dll` + `IOCTL_BTH_DISCONNECT_DEVICE`)
    IOCTL_BTH_DISCONNECT_DEVICE = 0x0041000C
    BLUETOOTH_MAX_NAME_SIZE = 248

    class SYSTEMTIME(ctypes.Structure):
        _fields_ = [
            ("wYear", wintypes.WORD),
            ("wMonth", wintypes.WORD),
            ("wDayOfWeek", wintypes.WORD),
            ("wDay", wintypes.WORD),
            ("wHour", wintypes.WORD),
            ("wMinute", wintypes.WORD),
            ("wSecond", wintypes.WORD),
            ("wMilliseconds", wintypes.WORD),
        ]

    class BLUETOOTH_FIND_RADIO_PARAMS(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD)]

    class BLUETOOTH_DEVICE_SEARCH_PARAMS(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("fReturnAuthenticated", wintypes.BOOL),
            ("fReturnRemembered", wintypes.BOOL),
            ("fReturnUnknown", wintypes.BOOL),
            ("fReturnConnected", wintypes.BOOL),
            ("fIssueInquiry", wintypes.BOOL),
            ("cTimeoutMultiplier", ctypes.c_ubyte),
            ("hRadio", wintypes.HANDLE),
        ]

    class BLUETOOTH_DEVICE_INFO(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("Address", ctypes.c_uint64),
            ("ulClassofDevice", wintypes.ULONG),
            ("fConnected", wintypes.BOOL),
            ("fRemembered", wintypes.BOOL),
            ("fAuthenticated", wintypes.BOOL),
            ("stLastSeen", SYSTEMTIME),
            ("stLastUsed", SYSTEMTIME),
            ("szName", ctypes.c_wchar * BLUETOOTH_MAX_NAME_SIZE),
        ]

    try:
        _bth_apis = ctypes.WinDLL("BluetoothAPIs.dll", use_last_error=True)
        _bth_apis.BluetoothFindFirstRadio.argtypes = [
            ctypes.POINTER(BLUETOOTH_FIND_RADIO_PARAMS),
            ctypes.POINTER(wintypes.HANDLE),
        ]
        _bth_apis.BluetoothFindFirstRadio.restype = wintypes.HANDLE

        _bth_apis.BluetoothFindNextRadio.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.HANDLE)]
        _bth_apis.BluetoothFindNextRadio.restype = wintypes.BOOL

        _bth_apis.BluetoothFindRadioClose.argtypes = [wintypes.HANDLE]
        _bth_apis.BluetoothFindRadioClose.restype = wintypes.BOOL

        _bth_apis.BluetoothFindFirstDevice.argtypes = [
            ctypes.POINTER(BLUETOOTH_DEVICE_SEARCH_PARAMS),
            ctypes.POINTER(BLUETOOTH_DEVICE_INFO),
        ]
        _bth_apis.BluetoothFindFirstDevice.restype = wintypes.HANDLE

        _bth_apis.BluetoothFindNextDevice.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(BLUETOOTH_DEVICE_INFO),
        ]
        _bth_apis.BluetoothFindNextDevice.restype = wintypes.BOOL

        _bth_apis.BluetoothFindDeviceClose.argtypes = [wintypes.HANDLE]
        _bth_apis.BluetoothFindDeviceClose.restype = wintypes.BOOL
    except OSError:
        _bth_apis = None


def _format_bth_mac(addr_u64: int) -> str:
    octets = [(addr_u64 >> (8 * i)) & 0xFF for i in range(5, -1, -1)]
    return ":".join(f"{b:02X}" for b in octets)


def _disconnect_dualsense_bluetooth_linux(
    target_macs: list[str] | None = None,
    strict_target: bool = False,
) -> dict[str, Any]:
    """Desconecta DualSense via `bluetoothctl disconnect` no Linux."""
    target_mac_set = {m for m in (normalize_mac_hex(x) for x in (target_macs or [])) if m}
    macs_to_disconnect: list[tuple[str, str]] = []

    try:
        proc = subprocess.run(
            ["bluetoothctl", "devices", "Connected"],
            capture_output=True,
            text=True,
            timeout=3.0,
            check=False,
        )
        for line in (proc.stdout or "").splitlines():
            m = re.match(r"Device\s+([0-9A-Fa-f:]{17})\s+(.*)", line.strip())
            if not m:
                continue
            mac_colon = m.group(1).upper()
            mac_hex = normalize_mac_hex(mac_colon) or ""
            name = m.group(2).strip()
            name_low = name.lower()
            if strict_target:
                if mac_hex in target_mac_set:
                    macs_to_disconnect.append((mac_colon, name))
            elif (
                (mac_hex in target_mac_set)
                or ("dualsense" in name_low)
                or ("wireless controller" in name_low)
            ):
                macs_to_disconnect.append((mac_colon, name))
    except FileNotFoundError:
        return {"disconnected": False, "devices": [], "error": "'bluetoothctl' não encontrado no sistema."}
    except Exception as exc:
        return {"disconnected": False, "devices": [], "error": str(exc)}

    if not macs_to_disconnect and target_mac_set:
        for hex_mac in target_mac_set:
            colon = ":".join(hex_mac[i : i + 2] for i in range(0, 12, 2)).upper()
            macs_to_disconnect.append((colon, "DualSense"))

    disconnected_list: list[dict[str, str]] = []
    errors: list[str] = []
    for mac_colon, name in macs_to_disconnect:
        try:
            r = subprocess.run(
                ["bluetoothctl", "disconnect", mac_colon],
                capture_output=True,
                text=True,
                timeout=4.0,
                check=False,
            )
            if r.returncode == 0:
                disconnected_list.append({"name": name, "address": mac_colon})
            else:
                errors.append((r.stderr or r.stdout or f"Falha ao desconectar {mac_colon}").strip())
        except Exception as exc:
            errors.append(str(exc))

    if disconnected_list:
        return {"disconnected": True, "devices": disconnected_list, "error": None}
    if errors:
        return {"disconnected": False, "devices": [], "error": "; ".join(errors)}
    return {
        "disconnected": False,
        "devices": [],
        "error": "Nenhum DualSense conectado via Bluetooth foi encontrado para desligar.",
    }


def disconnect_dualsense_bluetooth_windows(
    known_hid_paths: list[str] | None = None,
    *,
    target_macs: list[str] | None = None,
    strict_target: bool = False,
) -> dict[str, Any]:
    """Desconecta (e desliga) controles Sony DualSense pareados via Bluetooth.

    No Windows usa `IOCTL_BTH_DISCONNECT_DEVICE`; no Linux usa `bluetoothctl disconnect`.
    """
    if sys.platform != "win32":
        return _disconnect_dualsense_bluetooth_linux(
            target_macs=target_macs,
            strict_target=strict_target,
        )
    if _bth_apis is None:
        return {"disconnected": False, "devices": [], "error": "Biblioteca BluetoothAPIs.dll indisponível neste Windows."}

    paths_lower = [p.lower() for p in (known_hid_paths or []) if p]
    target_mac_set = {m for m in (normalize_mac_hex(x) for x in (target_macs or [])) if m}
    disconnected_list: list[dict[str, str]] = []
    errors: list[str] = []

    radio_params = BLUETOOTH_FIND_RADIO_PARAMS(dwSize=ctypes.sizeof(BLUETOOTH_FIND_RADIO_PARAMS))
    h_radio = wintypes.HANDLE()
    h_radio_find = _bth_apis.BluetoothFindFirstRadio(ctypes.byref(radio_params), ctypes.byref(h_radio))
    if not h_radio_find:
        return {
            "disconnected": False,
            "devices": [],
            "error": "Nenhum adaptador/rádio Bluetooth ativo encontrado no Windows.",
        }

    try:
        while True:
            try:
                search_params = BLUETOOTH_DEVICE_SEARCH_PARAMS(
                    dwSize=ctypes.sizeof(BLUETOOTH_DEVICE_SEARCH_PARAMS),
                    fReturnAuthenticated=True,
                    fReturnRemembered=True,
                    fReturnUnknown=False,
                    fReturnConnected=True,
                    fIssueInquiry=False,
                    cTimeoutMultiplier=0,
                    hRadio=h_radio,
                )
                dev_info = BLUETOOTH_DEVICE_INFO(dwSize=ctypes.sizeof(BLUETOOTH_DEVICE_INFO))
                h_dev_find = _bth_apis.BluetoothFindFirstDevice(
                    ctypes.byref(search_params),
                    ctypes.byref(dev_info),
                )
                if h_dev_find:
                    try:
                        while True:
                            if dev_info.fConnected:
                                name = str(dev_info.szName or "").strip()
                                name_low = name.lower()
                                mac_hex = f"{dev_info.Address:012x}"
                                if strict_target:
                                    is_target = (mac_hex in target_mac_set) or any(mac_hex in p for p in paths_lower)
                                else:
                                    is_target = (
                                        (mac_hex in target_mac_set)
                                        or ("dualsense" in name_low)
                                        or ("wireless controller" in name_low)
                                        or any(mac_hex in p for p in paths_lower)
                                    )
                                if is_target:
                                    bth_addr = ctypes.c_uint64(dev_info.Address)
                                    bytes_ret = wintypes.DWORD(0)
                                    ok = _kernel32.DeviceIoControl(
                                        h_radio,
                                        IOCTL_BTH_DISCONNECT_DEVICE,
                                        ctypes.byref(bth_addr),
                                        ctypes.sizeof(bth_addr),
                                        None,
                                        0,
                                        ctypes.byref(bytes_ret),
                                        None,
                                    )
                                    if ok:
                                        disconnected_list.append(
                                            {"name": name or "DualSense", "mac": _format_bth_mac(dev_info.Address)}
                                        )
                                    else:
                                        err_code = ctypes.get_last_error()
                                        errors.append(f"{name} ({_format_bth_mac(dev_info.Address)}): Win32Error={err_code}")

                            if not _bth_apis.BluetoothFindNextDevice(h_dev_find, ctypes.byref(dev_info)):
                                break
                    finally:
                        _bth_apis.BluetoothFindDeviceClose(h_dev_find)
            finally:
                _kernel32.CloseHandle(h_radio)

            h_radio = wintypes.HANDLE()
            if not _bth_apis.BluetoothFindNextRadio(h_radio_find, ctypes.byref(h_radio)):
                break
    finally:
        _bth_apis.BluetoothFindRadioClose(h_radio_find)

    if disconnected_list:
        return {"disconnected": True, "devices": disconnected_list, "error": None}
    if errors:
        return {"disconnected": False, "devices": [], "error": "; ".join(errors)}
    if strict_target:
        return {
            "disconnected": False,
            "devices": [],
            "error": "Endereço MAC Bluetooth do controle selecionado não foi encontrado entre dispositivos conectados.",
        }
    return {
        "disconnected": False,
        "devices": [],
        "error": "Nenhum DualSense conectado via Bluetooth foi encontrado para desligar.",
    }


@dataclass
class _OpenDualSense:
    device_path: str
    product_id: int
    model_name: str
    transport: str  # "bluetooth" | "usb"
    input_len: int
    output_len: int
    feature_len: int
    handle: int
    serial_number: str = ""
    bt_mac: str | None = None
    controller_id: str = ""
    lightbar_initialized: bool = False
    hid_dev: Any = None
    hidraw_fd: int | None = None
    permission_denied: bool = False


@dataclass
class DualSenseControllerState:
    """Estado independente mantido por cada controle DualSense conectado."""

    controller_id: str
    slot: int
    name: str
    model_name: str
    product_id: int
    transport: str
    device_path: str
    serial_number: str = ""
    bt_mac: str | None = None
    battery: dict[str, Any] | None = None
    preset: str = "off"
    l2_effect: TriggerEffect = field(default_factory=lambda: TriggerEffect("off"))
    r2_effect: TriggerEffect = field(default_factory=lambda: TriggerEffect("off"))
    lightbar_rgb: tuple[int, int, int] | None = None
    lightbar_hex: str | None = None
    mic_led_mode: int = MIC_LED_OFF
    player_leds_mask: int = PLAYER_LED_P1
    default_player_leds_mask: int = PLAYER_LED_P1
    connected: bool = True
    last_write: str = ""

    def to_dict(self) -> dict[str, Any]:
        battery_percent = self.battery.get("percent") if isinstance(self.battery, dict) else None
        return {
            "controller_id": self.controller_id,
            "slot": self.slot,
            "name": self.name,
            "model": self.model_name,
            "product_id": f"0x{self.product_id:04X}",
            "transport": self.transport,
            "connection_type": self.transport.upper(),
            "serial_number": self.serial_number,
            "bt_mac": self.bt_mac,
            "connected": self.connected,
            "battery": self.battery,
            "battery_percent": battery_percent,
            "preset": self.preset,
            "l2": self.l2_effect.to_dict(),
            "r2": self.r2_effect.to_dict(),
            "lightbar": self.lightbar_hex,
            "lightbar_rgb": list(self.lightbar_rgb) if self.lightbar_rgb is not None else None,
            "mic_led": MIC_LED_NAMES.get(self.mic_led_mode, "off"),
            "mic_led_mode": self.mic_led_mode,
            "player_led": self.player_leds_mask != PLAYER_LED_OFF,
            "player_leds_mask": self.player_leds_mask,
            "default_player_leds_mask": self.default_player_leds_mask,
            "last_write": self.last_write,
        }


class _Win32DualSenseHid:
    """Descoberta e E/S HID compartilhada para DualSense (BT e USB) no Windows."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._devices: dict[str, _OpenDualSense] = {}
        self.last_diagnostics: str = "Nenhuma varredura executada."
        self.last_write_status: str = "Nenhum pacote enviado."

    @property
    def devices(self) -> list[_OpenDualSense]:
        with self._lock:
            return list(self._devices.values())

    def refresh(self) -> int:
        if sys.platform != "win32":
            return self._refresh_linux_hidapi()

        with self._lock:
            diag_lines: list[str] = []
            discovered = self._enumerate_dualsense(diag_lines)

            # Fecha handles obsoletos
            for stale_path in [p for p in self._devices if p not in discovered]:
                old = self._devices.pop(stale_path)
                _kernel32.CloseHandle(old.handle)

            # Abre novos dispositivos descobertos
            for path, meta in discovered.items():
                if path in self._devices:
                    continue
                opened = self._open_device(meta, diag_lines)
                if opened is not None:
                    self._devices[path] = opened

            if not discovered and not diag_lines:
                diag_lines.append("Nenhum controle Sony DualSense (VID 0x054C) encontrado na árvore HID.")

            self.last_diagnostics = "\n".join(diag_lines)
            return len(self._devices)

    def _refresh_linux_hidapi(self) -> int:
        """Descoberta nativa de DualSense no Linux via `/sys/class/hidraw` + `/dev/hidraw*` (Bluetooth e USB)."""
        with self._lock:
            diag_lines: list[str] = []
            discovered: dict[str, dict[str, Any]] = {}

            hidraw_root = Path("/sys/class/hidraw")
            if hidraw_root.exists():
                for entry in sorted(hidraw_root.iterdir()):
                    uevent_file = entry / "device" / "uevent"
                    if not uevent_file.exists():
                        continue
                    try:
                        uevent_text = uevent_file.read_text(encoding="utf-8", errors="ignore")
                    except Exception:
                        continue

                    fields: dict[str, str] = {}
                    for line in uevent_text.splitlines():
                        if "=" in line:
                            k, v = line.split("=", 1)
                            fields[k.strip()] = v.strip()

                    hid_id = fields.get("HID_ID", "")
                    parts = hid_id.split(":")
                    if len(parts) != 3:
                        continue
                    try:
                        bus_type = int(parts[0], 16)
                        vid = int(parts[1], 16)
                        pid = int(parts[2], 16)
                    except ValueError:
                        continue

                    if vid != SONY_VENDOR_ID or pid not in SUPPORTED_PRODUCT_IDS:
                        continue

                    dev_path = f"/dev/{entry.name}"
                    key = dev_path.lower()
                    # Bus 0x0005 = Bluetooth, 0x0003 = USB
                    is_bt = bus_type == 0x0005
                    transport = "bluetooth" if is_bt else "usb"
                    uniq = fields.get("HID_UNIQ", "").strip()
                    bt_mac = normalize_mac_hex(uniq) if uniq else None
                    model_name = "DualSense Edge" if pid == DUALSENSE_EDGE_PRODUCT_ID else "DualSense"
                    ctrl_id = compute_stable_controller_id(
                        serial_number=uniq,
                        bt_mac=bt_mac,
                        device_path=dev_path,
                    )
                    discovered[key] = {
                        "path": dev_path,
                        "product_id": pid,
                        "model_name": model_name,
                        "transport": transport,
                        "input_len": BT_OUTPUT_REPORT_LENGTH if is_bt else 64,
                        "output_len": BT_OUTPUT_REPORT_LENGTH if is_bt else USB_OUTPUT_REPORT_LENGTH,
                        "feature_len": 41,
                        "serial_number": uniq,
                        "bt_mac": bt_mac,
                        "controller_id": ctrl_id,
                    }

            # Fecha descritores obsoletos
            for stale_key in [k for k in self._devices if k not in discovered]:
                old = self._devices.pop(stale_key)
                self._close_linux_device(old)

            # Abre novos dispositivos (ou tenta reabrir caso antes estivesse sem permissão)
            for key, meta in discovered.items():
                existing = self._devices.get(key)
                if existing is not None and not existing.permission_denied:
                    continue

                fd: int | None = None
                perm_denied = False
                try:
                    fd = os.open(meta["path"], os.O_RDWR | os.O_NONBLOCK)
                    if meta["transport"] == "bluetooth" and _fcntl is not None:
                        # HIDIOCGFEATURE(41) = _IOC(_IOC_WRITE|_IOC_READ, 'H', 0x07, 41) = 0xC0294807
                        try:
                            feat = bytearray(41)
                            feat[0] = CALIBRATION_FEATURE_REPORT_ID
                            hidiocgfeature_41 = (3 << 30) | (41 << 16) | (ord("H") << 8) | 0x07
                            _fcntl.ioctl(fd, hidiocgfeature_41, feat, True)
                        except Exception:
                            pass
                    diag_lines.append(
                        f"Linux hidraw: aberto {meta['model_name']} ({meta['transport'].upper()}) em {meta['path']}"
                    )
                except PermissionError:
                    perm_denied = True
                    diag_lines.append(
                        f"Linux hidraw: {meta['model_name']} detectado em {meta['path']}, mas sem permissão de escrita. "
                        f"Execute ./scripts/setup_dualsense_udev.sh para habilitar gatilhos e LEDs."
                    )
                except Exception as exc:
                    diag_lines.append(f"Linux hidraw: falha ao abrir {meta['path']}: {exc}")
                    continue

                if existing is not None:
                    self._close_linux_device(existing)

                self._devices[key] = _OpenDualSense(
                    device_path=meta["path"],
                    product_id=meta["product_id"],
                    model_name=meta["model_name"],
                    transport=meta["transport"],
                    input_len=meta["input_len"],
                    output_len=meta["output_len"],
                    feature_len=meta["feature_len"],
                    handle=0,
                    serial_number=meta["serial_number"],
                    bt_mac=meta["bt_mac"],
                    controller_id=meta["controller_id"],
                    hidraw_fd=fd,
                    permission_denied=perm_denied,
                )

            if not discovered and not diag_lines:
                diag_lines.append("Nenhum controle Sony DualSense (054C:0CE6/0DF2) encontrado em /dev/hidraw*.")
            self.last_diagnostics = "\n".join(diag_lines)
            return len(self._devices)

    @staticmethod
    def _close_linux_device(dev: _OpenDualSense) -> None:
        if getattr(dev, "hidraw_fd", None) is not None:
            try:
                os.close(dev.hidraw_fd)
            except Exception:
                pass
            dev.hidraw_fd = None
        if getattr(dev, "hid_dev", None) is not None:
            try:
                dev.hid_dev.close()
            except Exception:
                pass
            dev.hid_dev = None

    def _enumerate_dualsense(self, diag_lines: list[str]) -> dict[str, dict[str, Any]]:
        found: dict[str, dict[str, Any]] = {}
        hid_guid = GUID()
        _hid.HidD_GetHidGuid(ctypes.byref(hid_guid))

        dev_info = _setupapi.SetupDiGetClassDevsW(
            ctypes.byref(hid_guid),
            None,
            None,
            DIGCF_PRESENT | DIGCF_DEVICEINTERFACE,
        )
        if not dev_info or dev_info == INVALID_HANDLE_VALUE:
            diag_lines.append(f"SetupDiGetClassDevsW falhou: Win32Error={ctypes.get_last_error()}")
            return found

        try:
            iface_data = SP_DEVICE_INTERFACE_DATA()
            iface_data.cbSize = ctypes.sizeof(SP_DEVICE_INTERFACE_DATA)
            idx = 0
            while _setupapi.SetupDiEnumDeviceInterfaces(
                dev_info, None, ctypes.byref(hid_guid), idx, ctypes.byref(iface_data)
            ):
                idx += 1
                path = self._get_device_path(dev_info, iface_data)
                if not path:
                    continue
                probed = self._probe_device(path, diag_lines)
                if probed is not None:
                    found[path.lower()] = probed
        finally:
            _setupapi.SetupDiDestroyDeviceInfoList(dev_info)

        return found

    @staticmethod
    def _get_device_path(dev_info: int, iface_data: SP_DEVICE_INTERFACE_DATA) -> str | None:
        required = wintypes.DWORD(0)
        _setupapi.SetupDiGetDeviceInterfaceDetailW(
            dev_info, ctypes.byref(iface_data), None, 0, ctypes.byref(required), None
        )
        if required.value <= 4:
            return None

        detail_buf = ctypes.create_string_buffer(required.value)
        struct_size = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
        struct.pack_into("<I", detail_buf, 0, struct_size)

        ok = _setupapi.SetupDiGetDeviceInterfaceDetailW(
            dev_info,
            ctypes.byref(iface_data),
            detail_buf,
            required.value,
            None,
            None,
        )
        if not ok:
            return None

        return ctypes.wstring_at(ctypes.addressof(detail_buf) + 4)

    @staticmethod
    def _probe_device(path: str, diag_lines: list[str]) -> dict[str, Any] | None:
        handle = _kernel32.CreateFileW(
            path,
            0,  # acesso 0 para leitura não intrusiva de metadados
            FILE_SHARE_READ | FILE_SHARE_WRITE,
            None,
            OPEN_EXISTING,
            0,
            None,
        )
        if not handle or handle == INVALID_HANDLE_VALUE:
            return None

        try:
            attrs = HIDD_ATTRIBUTES()
            attrs.Size = ctypes.sizeof(HIDD_ATTRIBUTES)
            if not _hid.HidD_GetAttributes(handle, ctypes.byref(attrs)):
                return None
            if attrs.VendorID != SONY_VENDOR_ID:
                return None
            if attrs.ProductID not in SUPPORTED_PRODUCT_IDS:
                diag_lines.append(f"Sony ignorado: PID=0x{attrs.ProductID:04X}")
                return None

            preparsed = ctypes.c_void_p()
            if not _hid.HidD_GetPreparsedData(handle, ctypes.byref(preparsed)) or not preparsed.value:
                return None

            try:
                caps = HIDP_CAPS()
                status = _hid.HidP_GetCaps(preparsed, ctypes.byref(caps))
                if status != HIDP_STATUS_SUCCESS:
                    return None

                # Ignora interfaces que não sejam o gamepad (UsagePage 0x01 / Usage 0x05)
                if caps.UsagePage != 0x01 or caps.Usage != 0x05:
                    return None

                transport = "bluetooth" if caps.OutputReportByteLength >= BT_OUTPUT_REPORT_LENGTH else "usb"

                serial_buf = ctypes.create_unicode_buffer(128)
                serial_number = ""
                if _hid.HidD_GetSerialNumberString(handle, serial_buf, ctypes.sizeof(serial_buf)):
                    serial_number = str(serial_buf.value or "").strip()

                bt_mac = extract_dualsense_mac(serial_number, path)
                controller_id = compute_stable_controller_id(
                    serial_number=serial_number,
                    bt_mac=bt_mac,
                    device_path=path,
                )

                diag_lines.append(
                    f"DualSense encontrado ({transport.upper()}, id={controller_id}, mac={bt_mac or 'N/A'}): "
                    f"PID=0x{attrs.ProductID:04X}, In={caps.InputReportByteLength}, "
                    f"Out={caps.OutputReportByteLength}, Feat={caps.FeatureReportByteLength}"
                )
                return {
                    "path": path,
                    "product_id": attrs.ProductID,
                    "model_name": "DualSense Edge" if attrs.ProductID == DUALSENSE_EDGE_PRODUCT_ID else "DualSense",
                    "transport": transport,
                    "input_len": caps.InputReportByteLength,
                    "output_len": caps.OutputReportByteLength,
                    "feature_len": caps.FeatureReportByteLength,
                    "serial_number": serial_number,
                    "bt_mac": bt_mac,
                    "controller_id": controller_id,
                }
            finally:
                _hid.HidD_FreePreparsedData(preparsed)
        finally:
            _kernel32.CloseHandle(handle)

    @staticmethod
    def _open_device(meta: dict[str, Any], diag_lines: list[str]) -> _OpenDualSense | None:
        handle = _kernel32.CreateFileW(
            meta["path"],
            GENERIC_READ | GENERIC_WRITE,
            FILE_SHARE_READ | FILE_SHARE_WRITE,
            None,
            OPEN_EXISTING,
            0,
            None,
        )
        if not handle or handle == INVALID_HANDLE_VALUE:
            err = ctypes.get_last_error()
            diag_lines.append(f"  -> Falha ao abrir handle compartilhado (Win32Error={err}).")
            return None

        # Para Bluetooth, solicita Feature Report 0x05 para ativar modo estendido (0x31)
        if meta["transport"] == "bluetooth":
            feat_len = max(int(meta["feature_len"]), 41)
            feat_buf = (ctypes.c_ubyte * feat_len)()
            feat_buf[0] = CALIBRATION_FEATURE_REPORT_ID
            _hid.HidD_GetFeature(handle, feat_buf, feat_len)

        diag_lines.append(f"  -> Aberto em modo compartilhado ({meta['transport'].upper()}, Out={meta['output_len']}).")
        return _OpenDualSense(
            device_path=meta["path"],
            product_id=meta["product_id"],
            model_name=meta["model_name"],
            transport=meta["transport"],
            input_len=meta["input_len"],
            output_len=meta["output_len"],
            feature_len=meta["feature_len"],
            handle=handle,
            serial_number=meta.get("serial_number", ""),
            bt_mac=meta.get("bt_mac"),
            controller_id=meta.get("controller_id")
            or compute_stable_controller_id(
                serial_number=meta.get("serial_number"),
                bt_mac=meta.get("bt_mac"),
                device_path=meta["path"],
            ),
        )

    def send_report(self, device: _OpenDualSense, report: bytes) -> bool:
        if sys.platform != "win32":
            with self._lock:
                if device.permission_denied or device.hidraw_fd is None:
                    self.last_write_status = (
                        f"Sem permissão em {device.device_path} — execute ./scripts/setup_dualsense_udev.sh"
                    )
                    return False
                try:
                    written = os.write(device.hidraw_fd, report)
                    if written and written > 0:
                        self.last_write_status = f"hidraw.write({written}B): OK"
                        return True
                    self.last_write_status = f"hidraw.write retornou {written}"
                    return False
                except OSError as exc:
                    self._remove_broken(device.device_path.lower())
                    self.last_write_status = f"Falha hidraw.write: {exc}"
                    return False

        with self._lock:
            write_bytes = report
            if device.output_len > len(report):
                write_bytes = report + bytes(device.output_len - len(report))

            buf = (ctypes.c_ubyte * len(write_bytes)).from_buffer_copy(write_bytes)
            written = wintypes.DWORD(0)

            ok = _kernel32.WriteFile(device.handle, buf, len(write_bytes), ctypes.byref(written), None)
            if ok and written.value == len(write_bytes):
                self.last_write_status = f"WriteFile({len(write_bytes)}B): OK"
                return True

            write_err = ctypes.get_last_error()
            if write_err in DISCONNECT_ERRORS:
                self._remove_broken(device.device_path.lower())
                self.last_write_status = f"Desconectado durante WriteFile (err={write_err})"
                return False

            # Fallback via Control Pipe (HidD_SetOutputReport)
            if _hid.HidD_SetOutputReport(device.handle, buf, len(write_bytes)):
                self.last_write_status = f"HidD_SetOutputReport({len(write_bytes)}B): OK"
                return True

            if len(write_bytes) != len(report):
                raw_buf = (ctypes.c_ubyte * len(report)).from_buffer_copy(report)
                if _hid.HidD_SetOutputReport(device.handle, raw_buf, len(report)):
                    self.last_write_status = f"HidD_SetOutputReport({len(report)}B): OK"
                    return True

            set_err = ctypes.get_last_error()
            self.last_write_status = f"Falha envio HID: WriteFile={write_err}, SetOutput={set_err}"
            return False

    def read_battery(self, device: _OpenDualSense, timeout_ms: int = 120) -> dict[str, Any] | None:
        """Lê bateria via sysfs (`ps-controller-battery-*`) ou pacote HID de entrada não bloqueante."""
        if sys.platform != "win32":
            sysfs_batt = self._read_linux_sysfs_battery(device)
            if sysfs_batt is not None:
                return sysfs_batt
            if device.hidraw_fd is None:
                return None
            try:
                latest: bytes | None = None
                for _ in range(4):
                    try:
                        chunk = os.read(device.hidraw_fd, 78)
                        if not chunk:
                            break
                        latest = chunk
                    except BlockingIOError:
                        break
                if latest:
                    return self.parse_battery_from_input_report(latest)
            except Exception:
                return None
            return None
        if device.input_len < 55:
            return None

        read_handle = _kernel32.CreateFileW(
            device.device_path,
            GENERIC_READ,
            FILE_SHARE_READ | FILE_SHARE_WRITE,
            None,
            OPEN_EXISTING,
            FILE_FLAG_OVERLAPPED,
            None,
        )
        if not read_handle or read_handle == INVALID_HANDLE_VALUE:
            return None

        event = _kernel32.CreateEventW(None, True, False, None)
        try:
            buf = (ctypes.c_ubyte * device.input_len)()
            bytes_read = wintypes.DWORD(0)
            ov = OVERLAPPED()
            ov.hEvent = event

            ok = _kernel32.ReadFile(read_handle, buf, device.input_len, ctypes.byref(bytes_read), ctypes.byref(ov))
            if not ok:
                err = ctypes.get_last_error()
                if err != ERROR_IO_PENDING:
                    return None
                wait_res = _kernel32.WaitForSingleObject(event, timeout_ms)
                if wait_res != WAIT_OBJECT_0:
                    _kernel32.CancelIo(read_handle)
                    return None
                if not _kernel32.GetOverlappedResult(read_handle, ctypes.byref(ov), ctypes.byref(bytes_read), False):
                    return None

            raw = bytes(buf[: bytes_read.value])
            return self.parse_battery_from_input_report(raw)
        finally:
            if event:
                _kernel32.CloseHandle(event)
            _kernel32.CloseHandle(read_handle)

    @staticmethod
    def parse_battery_from_input_report(raw: bytes) -> dict[str, Any] | None:
        """Interpreta byte de bateria (53 no USB 0x01; 54 no BT 0x31)."""
        if not raw:
            return None
        report_id = raw[0]
        if report_id == 0x01 and len(raw) > 53:
            battery_byte = raw[53]
        elif report_id == 0x31 and len(raw) > 54:
            battery_byte = raw[54]
        else:
            return None

        level_nibble = battery_byte & 0x0F
        state_nibble = (battery_byte >> 4) & 0x0F
        percent = min(100, (level_nibble * 10) + 5) if state_nibble != 2 else 100
        state_map = {
            0: "discharging",
            1: "charging",
            2: "full",
        }
        return {
            "percent": percent,
            "charging": state_nibble == 1,
            "state": state_map.get(state_nibble, "unknown"),
        }

    @staticmethod
    def _read_linux_sysfs_battery(device: _OpenDualSense) -> dict[str, Any] | None:
        ps_root = Path("/sys/class/power_supply")
        if not ps_root.exists():
            return None
        target_mac = (device.bt_mac or normalize_mac_hex(device.serial_number) or "").lower()
        candidates: list[Path] = []
        for entry in ps_root.iterdir():
            if not entry.name.startswith("ps-controller-battery-"):
                continue
            entry_mac = normalize_mac_hex(entry.name.replace("ps-controller-battery-", "")) or ""
            if target_mac and entry_mac == target_mac:
                candidates.insert(0, entry)
            elif not target_mac:
                candidates.append(entry)
        for path in candidates:
            try:
                cap = int((path / "capacity").read_text(encoding="utf-8").strip())
                st_raw = (path / "status").read_text(encoding="utf-8").strip().lower()
                charging = st_raw == "charging"
                state_str = "full" if st_raw == "full" else ("charging" if charging else "discharging")
                return {
                    "percent": max(0, min(100, cap)),
                    "charging": charging,
                    "state": state_str,
                }
            except Exception:
                continue
        return None

    def _remove_broken(self, key: str) -> None:
        old = self._devices.pop(key, None)
        if old is not None:
            if sys.platform == "win32" and getattr(old, "handle", 0):
                _kernel32.CloseHandle(old.handle)
            else:
                self._close_linux_device(old)

    def close_device(self, device_path: str) -> bool:
        with self._lock:
            key = device_path.lower()
            old = self._devices.pop(key, None)
            if old is None:
                return False
            if sys.platform == "win32" and getattr(old, "handle", 0):
                _kernel32.CloseHandle(old.handle)
            else:
                self._close_linux_device(old)
            return True

    def close_all(self) -> None:
        with self._lock:
            for dev in self._devices.values():
                if sys.platform == "win32" and getattr(dev, "handle", 0):
                    _kernel32.CloseHandle(dev.handle)
                else:
                    self._close_linux_device(dev)
            self._devices.clear()


class DualSenseProvider(BaseProvider):
    """Provider multi-controle Sony DualSense (Gatilhos Adaptáveis, Lightbar, LEDs auxiliares e Bateria)."""

    provider_id = "dualsense"
    display_name = "Sony DualSense"

    def __init__(
        self,
        *,
        reset_on_disconnect: bool = True,
        nicknames: dict[str, str] | None = None,
        state_file: Path | str | None = None,
        on_hotplug_change: Callable[[list[str], list[str]], None] | None = None,
    ) -> None:
        self._hid = _Win32DualSenseHid()
        self._builder = DualSensePacketBuilder()
        self._reset_on_disconnect = reset_on_disconnect
        self._lock = threading.RLock()
        self.state_file: Path = Path(state_file) if state_file is not None else DEFAULT_DUALSENSE_STATE_FILE

        # Estado independente por controle (`controllers[controller_id]`)
        self.controllers: dict[str, DualSenseControllerState] = {}
        self._dev_by_id: dict[str, _OpenDualSense] = {}
        self._custom_names: dict[str, str] = {
            str(k): str(v).strip() for k, v in (nicknames or {}).items() if str(v).strip()
        }

        # Estado persistido em `dualsense_state.json` (por controller_id, slot #1/#2 e default)
        self._persisted_state: dict[str, Any] = self._load_persisted_state()

        # Fallback global quando nenhum controle estiver conectado
        self._fallback_preset: str = "off"
        self._fallback_l2: TriggerEffect = TriggerEffect("off")
        self._fallback_r2: TriggerEffect = TriggerEffect("off")
        self._fallback_lightbar_rgb: tuple[int, int, int] | None = None
        self._fallback_lightbar_hex: str | None = None
        self._fallback_mic_led_mode: int = MIC_LED_OFF
        self._fallback_player_leds_mask: int = PLAYER_LED_P1
        self._hydrate_fallback_from_persisted()

        self._keep_alive_stop = threading.Event()
        self._keep_alive_thread: threading.Thread | None = None
        self._keep_alive_ms: int = 0

        # Auto-detecção (Hot-Plug) e controle de restauração por sessão
        self._restored_session_ids: set[str] = set()
        self._on_hotplug_change: Callable[[list[str], list[str]], None] | None = on_hotplug_change
        self._hotplug_stop = threading.Event()
        self._hotplug_thread: threading.Thread | None = None
        self._hotplug_interval_s: float = 1.5
        self._hotplug_stabilize_s: float = 0.4

    def set_hotplug_callback(
        self,
        callback: Callable[[list[str], list[str]], None] | None,
    ) -> None:
        with self._lock:
            self._on_hotplug_change = callback

    def _load_persisted_state(self) -> dict[str, Any]:
        empty: dict[str, Any] = {"default": {}, "controllers": {}, "slots": {}}
        if not self.state_file.exists():
            return empty
        try:
            raw = json.loads(self.state_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return {
                    "default": dict(raw.get("default") or {}) if isinstance(raw.get("default"), dict) else {},
                    "controllers": dict(raw.get("controllers") or {}) if isinstance(raw.get("controllers"), dict) else {},
                    "slots": dict(raw.get("slots") or {}) if isinstance(raw.get("slots"), dict) else {},
                }
        except Exception:
            pass
        return empty

    def _save_persisted_state_locked(self) -> None:
        try:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            self.state_file.write_text(
                json.dumps(self._persisted_state, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        except Exception:
            pass

    def _hydrate_fallback_from_persisted(self) -> None:
        default_rec = self._persisted_state.get("default")
        if not isinstance(default_rec, dict) or not default_rec:
            return
        if default_rec.get("lightbar"):
            try:
                rgb = parse_hex_color(default_rec["lightbar"])
                self._fallback_lightbar_rgb = rgb
                self._fallback_lightbar_hex = "#{:02x}{:02x}{:02x}".format(*rgb)
            except ValueError:
                pass
        if default_rec.get("mic_led_mode") is not None:
            try:
                self._fallback_mic_led_mode = parse_mic_led_mode(default_rec["mic_led_mode"])
            except ValueError:
                pass
        if default_rec.get("player_leds_mask") is not None:
            try:
                self._fallback_player_leds_mask = parse_player_leds_mask(default_rec["player_leds_mask"])
            except ValueError:
                pass
        if default_rec.get("preset"):
            self._fallback_preset = str(default_rec["preset"])
        if isinstance(default_rec.get("l2"), dict):
            self._fallback_l2 = TriggerEffect.from_dict(default_rec["l2"])
        if isinstance(default_rec.get("r2"), dict):
            self._fallback_r2 = TriggerEffect.from_dict(default_rec["r2"])

    @staticmethod
    def _build_persisted_record(
        *,
        lightbar_rgb: tuple[int, int, int] | None,
        lightbar_hex: str | None,
        mic_led_mode: int,
        player_leds_mask: int,
        preset: str,
        l2: TriggerEffect,
        r2: TriggerEffect,
        name: str | None = None,
        slot_key: str | None = None,
    ) -> dict[str, Any]:
        rec: dict[str, Any] = {
            "lightbar": lightbar_hex,
            "lightbar_rgb": list(lightbar_rgb) if lightbar_rgb is not None else None,
            "mic_led_mode": int(mic_led_mode),
            "player_leds_mask": int(player_leds_mask),
            "preset": str(preset or "off"),
            "l2": l2.to_dict(),
            "r2": r2.to_dict(),
        }
        if name:
            rec["name"] = name
        if slot_key:
            rec["slot_key"] = slot_key
        return rec

    def _persist_controller_locked(
        self,
        ctrl: DualSenseControllerState,
        *,
        also_default: bool = False,
    ) -> None:
        slot_key = f"#{ctrl.slot}"
        rec = self._build_persisted_record(
            lightbar_rgb=ctrl.lightbar_rgb,
            lightbar_hex=ctrl.lightbar_hex,
            mic_led_mode=ctrl.mic_led_mode,
            player_leds_mask=ctrl.player_leds_mask,
            preset=ctrl.preset,
            l2=ctrl.l2_effect,
            r2=ctrl.r2_effect,
            name=ctrl.name,
            slot_key=slot_key,
        )
        self._persisted_state.setdefault("controllers", {})[ctrl.controller_id] = dict(rec)
        self._persisted_state.setdefault("slots", {})[slot_key] = dict(rec)
        if also_default:
            default_rec = dict(rec)
            default_rec.pop("name", None)
            default_rec.pop("slot_key", None)
            self._persisted_state["default"] = default_rec
        self._save_persisted_state_locked()

    def _persist_fallback_locked(self, *, controller_id: str | None = None) -> None:
        rec = self._build_persisted_record(
            lightbar_rgb=self._fallback_lightbar_rgb,
            lightbar_hex=self._fallback_lightbar_hex,
            mic_led_mode=self._fallback_mic_led_mode,
            player_leds_mask=self._fallback_player_leds_mask,
            preset=self._fallback_preset,
            l2=self._fallback_l2,
            r2=self._fallback_r2,
        )
        if controller_id and str(controller_id).strip().lower() != "all":
            self._persisted_state.setdefault("controllers", {})[str(controller_id).strip()] = dict(rec)
        else:
            self._persisted_state["default"] = dict(rec)
        self._save_persisted_state_locked()

    def _resolve_saved_record_locked(self, ctrl: DualSenseControllerState) -> dict[str, Any] | None:
        controllers_map = self._persisted_state.get("controllers") or {}
        slots_map = self._persisted_state.get("slots") or {}
        default_rec = self._persisted_state.get("default") or {}

        for cand in (
            controllers_map.get(ctrl.controller_id),
            slots_map.get(f"#{ctrl.slot}"),
            default_rec,
        ):
            if isinstance(cand, dict) and cand:
                return cand
        return None

    @staticmethod
    def _apply_saved_record_locked(ctrl: DualSenseControllerState, record: dict[str, Any]) -> bool:
        applied_any = False
        lb_val = record.get("lightbar") or record.get("lightbar_rgb")
        if lb_val is not None:
            try:
                rgb = parse_hex_color(lb_val)
                ctrl.lightbar_rgb = rgb
                ctrl.lightbar_hex = "#{:02x}{:02x}{:02x}".format(*rgb)
                applied_any = True
            except ValueError:
                pass

        if record.get("mic_led_mode") is not None:
            try:
                ctrl.mic_led_mode = parse_mic_led_mode(record["mic_led_mode"])
                applied_any = True
            except ValueError:
                pass

        if record.get("player_leds_mask") is not None:
            try:
                ctrl.player_leds_mask = parse_player_leds_mask(
                    record["player_leds_mask"],
                    default_on_mask=ctrl.default_player_leds_mask,
                )
                applied_any = True
            except ValueError:
                pass

        preset_key = str(record.get("preset") or "").strip().lower()
        if preset_key and preset_key in TRIGGER_PRESETS:
            preset_def = TRIGGER_PRESETS[preset_key]
            ctrl.preset = preset_key
            ctrl.l2_effect = TriggerEffect.from_dict(preset_def["l2"])
            ctrl.r2_effect = TriggerEffect.from_dict(preset_def["r2"])
            applied_any = True
        elif isinstance(record.get("l2"), dict) or isinstance(record.get("r2"), dict):
            if isinstance(record.get("l2"), dict):
                ctrl.l2_effect = TriggerEffect.from_dict(record["l2"])
            if isinstance(record.get("r2"), dict):
                ctrl.r2_effect = TriggerEffect.from_dict(record["r2"])
            ctrl.preset = preset_key or "custom"
            applied_any = True

        return applied_any

    def start_hotplug_watcher(
        self,
        *,
        poll_interval_s: float = 1.5,
        stabilize_delay_s: float = 0.4,
        on_change: Callable[[list[str], list[str]], None] | None = None,
    ) -> None:
        """Inicia thread leve de auto-detecção (hot-plug) a cada 1.5s com restauração automática."""
        with self._lock:
            if on_change is not None:
                self._on_hotplug_change = on_change
            self._hotplug_interval_s = max(0.3, float(poll_interval_s))
            self._hotplug_stabilize_s = max(0.0, float(stabilize_delay_s))
            if self._hotplug_thread is not None and self._hotplug_thread.is_alive():
                return
            self._hotplug_stop.clear()
            self._hotplug_thread = threading.Thread(
                target=self._hotplug_loop,
                name="dualsense-hotplug-watcher",
                daemon=True,
            )
            self._hotplug_thread.start()

    def stop_hotplug_watcher(self) -> None:
        self._hotplug_stop.set()
        with self._lock:
            t = self._hotplug_thread
            self._hotplug_thread = None
        if t is not None and t.is_alive():
            t.join(timeout=1.5)

    def _hotplug_loop(self) -> None:
        while not self._hotplug_stop.is_set():
            try:
                self.poll_hotplug_once(stabilize_delay_s=self._hotplug_stabilize_s)
            except Exception:
                pass
            if self._hotplug_stop.wait(timeout=self._hotplug_interval_s):
                break

    def poll_hotplug_once(
        self,
        *,
        stabilize_delay_s: float | None = None,
    ) -> tuple[list[str], list[str]]:
        """Executa 1 ciclo de detecção hot-plug, restaura estado salvo e notifica mudanças.

        Retorna `(restored_or_connected_ids, disconnected_ids)`.
        """
        delay = self._hotplug_stabilize_s if stabilize_delay_s is None else max(0.0, float(stabilize_delay_s))

        with self._lock:
            prev_connected = set(self._dev_by_id.keys())
            self._hid.refresh()
            self._sync_controllers_locked()
            curr_connected = set(self._dev_by_id.keys())

            disconnected = sorted(prev_connected - curr_connected)
            for cid in disconnected:
                self._restored_session_ids.discard(cid)

            newly_connected = sorted(curr_connected - prev_connected)
            needs_restore = sorted(curr_connected - self._restored_session_ids)

        if needs_restore:
            # Aguarda ~400ms para o Windows estabilizar a interface HID Bluetooth/USB
            if delay > 0:
                if self._hotplug_stop.wait(timeout=delay):
                    return ([], disconnected)

            with self._lock:
                for cid in needs_restore:
                    ctrl = self.controllers.get(cid)
                    dev = self._dev_by_id.get(cid)
                    if ctrl is None or dev is None or not ctrl.connected:
                        continue
                    saved = self._resolve_saved_record_locked(ctrl)
                    if saved and self._apply_saved_record_locked(ctrl, saved):
                        self._send_controller_state_locked(ctrl, dev)
                    self._restored_session_ids.add(cid)

        changed_connected = sorted(set(newly_connected) | set(needs_restore))
        if changed_connected or disconnected:
            cb = self._on_hotplug_change
            if cb is not None:
                try:
                    cb(changed_connected, disconnected)
                except Exception:
                    pass

        return (changed_connected, disconnected)

    @staticmethod
    def list_presets() -> dict[str, dict[str, Any]]:
        return TRIGGER_PRESETS

    def _primary_controller(self) -> DualSenseControllerState | None:
        active = self._ordered_connected_states_locked()
        return active[0] if active else None

    # Propriedades de compatibilidade com código/testes legados (refletem o controle primário)
    @property
    def l2_effect(self) -> TriggerEffect:
        c = self._primary_controller()
        return c.l2_effect if c else self._fallback_l2

    @property
    def r2_effect(self) -> TriggerEffect:
        c = self._primary_controller()
        return c.r2_effect if c else self._fallback_r2

    @property
    def lightbar_rgb(self) -> tuple[int, int, int] | None:
        c = self._primary_controller()
        return c.lightbar_rgb if c else self._fallback_lightbar_rgb

    @property
    def mic_led_mode(self) -> int:
        c = self._primary_controller()
        return c.mic_led_mode if c else self._fallback_mic_led_mode

    @property
    def player_leds_mask(self) -> int:
        c = self._primary_controller()
        return c.player_leds_mask if c else self._fallback_player_leds_mask

    def _ordered_connected_states_locked(self) -> list[DualSenseControllerState]:
        return sorted(
            (c for c in self.controllers.values() if c.connected and c.controller_id in self._dev_by_id),
            key=lambda c: (c.slot, c.controller_id),
        )

    def _sync_controllers_locked(self) -> list[DualSenseControllerState]:
        """Sincroniza `self._hid.devices` com o dicionário independente `self.controllers`."""
        devices = list(self._hid.devices)
        seen_ids: set[str] = set()
        self._dev_by_id.clear()

        used_slots = {
            c.slot
            for c in self.controllers.values()
            if c.connected
        }

        for idx, dev in enumerate(devices):
            serial = str(getattr(dev, "serial_number", "") or "")
            bt_mac = getattr(dev, "bt_mac", None) or extract_dualsense_mac(serial, dev.device_path)
            cid = str(getattr(dev, "controller_id", "") or "").strip()
            if not cid:
                cid = compute_stable_controller_id(
                    serial_number=serial,
                    bt_mac=bt_mac,
                    device_path=dev.device_path,
                )
            # Evita colisão caso dois mocks tenham o mesmo path/id
            if cid in seen_ids:
                cid = f"{cid}_{idx}"
            seen_ids.add(cid)
            self._dev_by_id[cid] = dev

            existing = self.controllers.get(cid)
            if existing is not None:
                existing.connected = True
                existing.transport = dev.transport
                existing.device_path = dev.device_path
                existing.product_id = dev.product_id
                existing.model_name = dev.model_name
                if serial:
                    existing.serial_number = serial
                if bt_mac:
                    existing.bt_mac = bt_mac
                if cid in self._custom_names:
                    existing.name = self._custom_names[cid]
                used_slots.add(existing.slot)
            else:
                slot = 1
                while slot in used_slots:
                    slot += 1
                used_slots.add(slot)
                default_led = (
                    DEFAULT_SLOT_PLAYER_LEDS[slot - 1]
                    if slot <= len(DEFAULT_SLOT_PLAYER_LEDS)
                    else PLAYER_LED_P1
                )
                default_name = self._custom_names.get(cid) or f"{dev.model_name} #{slot}"
                self.controllers[cid] = DualSenseControllerState(
                    controller_id=cid,
                    slot=slot,
                    name=default_name,
                    model_name=dev.model_name,
                    product_id=dev.product_id,
                    transport=dev.transport,
                    device_path=dev.device_path,
                    serial_number=serial,
                    bt_mac=bt_mac,
                    player_leds_mask=default_led,
                    default_player_leds_mask=default_led,
                    connected=True,
                )

        # Marca controles que desconectaram (preservando estado caso reconectem)
        for cid, ctrl in self.controllers.items():
            if cid not in seen_ids:
                ctrl.connected = False

        return self._ordered_connected_states_locked()

    def _resolve_targets_locked(
        self, controller_id: str | None
    ) -> list[tuple[DualSenseControllerState, _OpenDualSense]]:
        ordered = self._ordered_connected_states_locked()
        if not ordered:
            return []

        raw = "" if controller_id is None else str(controller_id).strip()
        if not raw or raw.lower() == "all":
            return [(c, self._dev_by_id[c.controller_id]) for c in ordered if c.controller_id in self._dev_by_id]

        low = raw.lower()
        # 1) Match exato por controller_id
        for c in ordered:
            if c.controller_id.lower() == low:
                return [(c, self._dev_by_id[c.controller_id])]

        # 2) Alias posicional ("ds_0", "ds_1", "0", "1")
        m_pos = re.fullmatch(r"(?:ds_)?(\d+)", low)
        if m_pos:
            idx = int(m_pos.group(1))
            if 0 <= idx < len(ordered):
                c = ordered[idx]
                return [(c, self._dev_by_id[c.controller_id])]

        # 3) Match por nome/apelido
        for c in ordered:
            if c.name.lower() == low:
                return [(c, self._dev_by_id[c.controller_id])]

        raise KeyError(f"Controle DualSense não encontrado: {controller_id!r}")

    def rename_controller(self, controller_id: str, name: str) -> dict[str, Any]:
        clean = str(name or "").strip()
        if not clean:
            raise ValueError("Nome do controle não pode ser vazio.")
        with self._lock:
            self._sync_controllers_locked()
            targets = self._resolve_targets_locked(controller_id)
            if not targets:
                raise KeyError(f"Controle DualSense não encontrado: {controller_id!r}")
            ctrl, _ = targets[0]
            ctrl.name = clean
            self._custom_names[ctrl.controller_id] = clean
            return ctrl.to_dict()

    def set_nicknames(self, nicknames: dict[str, str]) -> None:
        with self._lock:
            for cid, name in (nicknames or {}).items():
                clean = str(name or "").strip()
                if clean:
                    self._custom_names[str(cid)] = clean
                    if str(cid) in self.controllers:
                        self.controllers[str(cid)].name = clean

    def _summary_state_from_controller(self, ctrl: DualSenseControllerState | None) -> dict[str, Any]:
        if ctrl is None:
            return {
                "preset": self._fallback_preset,
                "l2": self._fallback_l2.to_dict(),
                "r2": self._fallback_r2.to_dict(),
                "lightbar": self._fallback_lightbar_hex,
                "lightbar_rgb": list(self._fallback_lightbar_rgb) if self._fallback_lightbar_rgb is not None else None,
                "mic_led": MIC_LED_NAMES.get(self._fallback_mic_led_mode, "off"),
                "mic_led_mode": self._fallback_mic_led_mode,
                "player_led": self._fallback_player_leds_mask != PLAYER_LED_OFF,
                "player_leds_mask": self._fallback_player_leds_mask,
                "keep_alive_ms": self._keep_alive_ms,
                "presets": {k: v["label"] for k, v in TRIGGER_PRESETS.items()},
            }
        return {
            "controller_id": ctrl.controller_id,
            "preset": ctrl.preset,
            "l2": ctrl.l2_effect.to_dict(),
            "r2": ctrl.r2_effect.to_dict(),
            "lightbar": ctrl.lightbar_hex,
            "lightbar_rgb": list(ctrl.lightbar_rgb) if ctrl.lightbar_rgb is not None else None,
            "mic_led": MIC_LED_NAMES.get(ctrl.mic_led_mode, "off"),
            "mic_led_mode": ctrl.mic_led_mode,
            "player_led": ctrl.player_leds_mask != PLAYER_LED_OFF,
            "player_leds_mask": ctrl.player_leds_mask,
            "battery": ctrl.battery,
            "battery_percent": ctrl.battery.get("percent") if isinstance(ctrl.battery, dict) else None,
            "keep_alive_ms": self._keep_alive_ms,
            "last_write": ctrl.last_write or self._hid.last_write_status,
            "presets": {k: v["label"] for k, v in TRIGGER_PRESETS.items()},
        }

    def connect(self) -> bool:
        with self._lock:
            count = self._hid.refresh()
            self._sync_controllers_locked()
            return count > 0

    def get_status(self, *, controller_id: str | None = None, refresh_hardware: bool = False) -> ProviderStatus:
        with self._lock:
            if refresh_hardware or not self._hid.devices:
                self._hid.refresh()
            ordered = self._sync_controllers_locked()

            if not ordered:
                return ProviderStatus(
                    provider_id=self.provider_id,
                    name=self.display_name,
                    connected=False,
                    connection_type="disconnected",
                    state={
                        "controllers": [],
                        "controllers_map": {},
                        "count": 0,
                        **self._summary_state_from_controller(None),
                    },
                    error=self._hid.last_diagnostics,
                )

            # Atualiza bateria individualmente para cada controle conectado
            for ctrl in ordered:
                dev = self._dev_by_id.get(ctrl.controller_id)
                if dev is not None:
                    bat = self._hid.read_battery(dev)
                    if bat is not None:
                        ctrl.battery = bat

            focused: DualSenseControllerState = ordered[0]
            if controller_id and str(controller_id).strip().lower() != "all":
                targets = self._resolve_targets_locked(controller_id)
                if targets:
                    focused = targets[0][0]

            controllers_list = [c.to_dict() for c in ordered]
            controllers_map = {c.controller_id: c.to_dict() for c in ordered}

            transports = {c.transport for c in ordered}
            conn_type = ordered[0].transport if len(transports) == 1 else "mixed"
            display = (
                f"{ordered[0].name} (+{len(ordered) - 1})"
                if len(ordered) > 1
                else ordered[0].name
            )

            perm_blocked = any(
                getattr(self._dev_by_id.get(c.controller_id), "permission_denied", False)
                for c in ordered
            )
            perm_warning = (
                "Controle detectado, mas sem permissão de escrita em /dev/hidraw* — "
                "execute ./scripts/setup_dualsense_udev.sh no terminal para habilitar gatilhos adaptáveis e LEDs."
                if perm_blocked
                else None
            )

            return ProviderStatus(
                provider_id=self.provider_id,
                name=display,
                connected=True,
                connection_type=conn_type,
                state={
                    "controllers": controllers_list,
                    "controllers_map": controllers_map,
                    "count": len(controllers_list),
                    "selected_controller": focused.to_dict() if controller_id else None,
                    "permission_denied": perm_blocked,
                    **self._summary_state_from_controller(focused),
                },
                error=perm_warning,
            )

    def set_triggers(
        self,
        *,
        preset: str | None = None,
        l2: dict[str, Any] | None = None,
        r2: dict[str, Any] | None = None,
        reset: bool = False,
        controller_id: str | None = None,
    ) -> bool:
        """Atualiza gatilhos adaptáveis (L2/R2) em um controle específico ou em todos."""
        payload: dict[str, Any] = {}
        if controller_id is not None:
            payload["controller_id"] = controller_id
        if reset:
            payload["reset"] = True
        if preset is not None:
            payload["preset"] = preset
        if l2 is not None:
            payload["l2"] = l2
        if r2 is not None:
            payload["r2"] = r2
        if not payload or set(payload.keys()) == {"controller_id"}:
            return True
        return self.set_state(payload)

    def set_leds(
        self,
        *,
        lightbar: str | tuple[int, int, int] | list[int] | None = None,
        mic_led: int | str | bool | None = None,
        player_led: int | str | bool | None = None,
        controller_id: str | None = None,
    ) -> bool:
        """Atualiza Lightbar, LED do Microfone e/ou LED Inferior preservando gatilhos e demais controles."""
        payload: dict[str, Any] = {}
        if controller_id is not None:
            payload["controller_id"] = controller_id
        if lightbar is not None:
            payload["lightbar"] = lightbar
        if mic_led is not None:
            payload["mic_led"] = mic_led
        if player_led is not None:
            payload["player_led"] = player_led
        if not payload or set(payload.keys()) == {"controller_id"}:
            return True
        return self.set_state(payload)

    def set_lightbar(
        self,
        lightbar: str | tuple[int, int, int] | list[int],
        *,
        controller_id: str | None = None,
    ) -> bool:
        return self.set_leds(lightbar=lightbar, controller_id=controller_id)

    def set_state(self, payload: dict[str, Any]) -> bool:
        """Aplica estado em um controle específico (`controller_id`) ou em todos (`None` / `"all"`).

        Mantém estado independente por controle (`controllers[controller_id]`) e preserva todos os
        campos do controle alvo ao montar o pacote HID (USB `0x02` / BT `0x31` + CRC-32).
        """
        with self._lock:
            if not self._hid.devices:
                self._hid.refresh()
            self._sync_controllers_locked()

            controller_id = payload.get("controller_id")
            targets = self._resolve_targets_locked(controller_id)

            # Pré-valida valores do payload antes de aplicar
            parsed_preset: tuple[str, TriggerEffect, TriggerEffect] | None = None
            if "preset" in payload and payload["preset"] is not None:
                preset_key = str(payload["preset"]).strip().lower()
                if preset_key not in TRIGGER_PRESETS:
                    raise ValueError(f"Preset DualSense desconhecido: {preset_key!r}")
                preset_def = TRIGGER_PRESETS[preset_key]
                parsed_preset = (
                    preset_key,
                    TriggerEffect.from_dict(preset_def["l2"]),
                    TriggerEffect.from_dict(preset_def["r2"]),
                )

            parsed_l2 = TriggerEffect.from_dict(payload["l2"]) if "l2" in payload else None
            parsed_r2 = TriggerEffect.from_dict(payload["r2"]) if "r2" in payload else None

            parsed_lightbar: tuple[int, int, int] | None = None
            parsed_lightbar_hex: str | None = None
            if "lightbar" in payload and payload["lightbar"] is not None:
                parsed_lightbar = parse_hex_color(payload["lightbar"])
                parsed_lightbar_hex = "#{:02x}{:02x}{:02x}".format(*parsed_lightbar)

            mic_raw = payload.get("mic_led", payload.get("mic_led_mode"))
            parsed_mic = parse_mic_led_mode(mic_raw) if mic_raw is not None else None

            player_raw = payload.get("player_led", payload.get("player_leds_mask"))
            has_player_led = player_raw is not None
            if has_player_led:
                # Valida formato mesmo sem controle conectado
                _ = parse_player_leds_mask(player_raw)

            do_reset = bool(payload.get("reset"))
            persist = bool(payload.get("persist", True))
            should_send = any(
                [
                    do_reset,
                    parsed_preset is not None,
                    parsed_l2 is not None,
                    parsed_r2 is not None,
                    parsed_lightbar is not None,
                    parsed_mic is not None,
                    has_player_led,
                ]
            )

            # Se nenhum controle estiver conectado, atualiza o fallback global (e persiste preferência)
            if not targets:
                if do_reset:
                    self._stop_keep_alive()
                    self._fallback_preset = "off"
                    self._fallback_l2 = TriggerEffect("off")
                    self._fallback_r2 = TriggerEffect("off")
                if parsed_preset is not None:
                    self._fallback_preset, self._fallback_l2, self._fallback_r2 = parsed_preset
                if parsed_l2 is not None:
                    self._fallback_l2 = parsed_l2
                    self._fallback_preset = "custom"
                if parsed_r2 is not None:
                    self._fallback_r2 = parsed_r2
                    self._fallback_preset = "custom"
                if parsed_lightbar is not None:
                    self._fallback_lightbar_rgb = parsed_lightbar
                    self._fallback_lightbar_hex = parsed_lightbar_hex
                if parsed_mic is not None:
                    self._fallback_mic_led_mode = parsed_mic
                if has_player_led:
                    self._fallback_player_leds_mask = parse_player_leds_mask(player_raw)
                if should_send and persist:
                    self._persist_fallback_locked(controller_id=controller_id)
                return False

            is_global_target = not controller_id or str(controller_id).strip().lower() == "all"
            if do_reset and is_global_target:
                self._stop_keep_alive()

            any_ok = not should_send
            for ctrl, dev in targets:
                if do_reset:
                    ctrl.preset = "off"
                    ctrl.l2_effect = TriggerEffect("off")
                    ctrl.r2_effect = TriggerEffect("off")
                if parsed_preset is not None:
                    ctrl.preset, ctrl.l2_effect, ctrl.r2_effect = parsed_preset
                if parsed_l2 is not None:
                    ctrl.l2_effect = parsed_l2
                    ctrl.preset = "custom"
                if parsed_r2 is not None:
                    ctrl.r2_effect = parsed_r2
                    ctrl.preset = "custom"
                if parsed_lightbar is not None:
                    ctrl.lightbar_rgb = parsed_lightbar
                    ctrl.lightbar_hex = parsed_lightbar_hex
                if parsed_mic is not None:
                    ctrl.mic_led_mode = parsed_mic
                if has_player_led:
                    ctrl.player_leds_mask = parse_player_leds_mask(
                        player_raw,
                        default_on_mask=ctrl.default_player_leds_mask,
                    )

                if should_send:
                    if self._send_controller_state_locked(ctrl, dev):
                        any_ok = True
                    self._restored_session_ids.add(ctrl.controller_id)
                    if persist:
                        self._persist_controller_locked(ctrl, also_default=is_global_target)

            if "keep_alive_ms" in payload:
                interval = int(payload["keep_alive_ms"] or 0)
                if interval > 0:
                    self._start_keep_alive(interval)
                else:
                    self._stop_keep_alive()

            return any_ok

    def _send_controller_state_locked(
        self,
        ctrl: DualSenseControllerState,
        dev: _OpenDualSense,
    ) -> bool:
        if (ctrl.lightbar_rgb is not None or ctrl.player_leds_mask is not None) and not dev.lightbar_initialized:
            setup_pkt = self._builder.build_lightbar_setup_packet(dev.transport)
            self._hid.send_report(dev, setup_pkt)
            dev.lightbar_initialized = True

        packet = self._builder.build_output_packet(
            transport=dev.transport,
            l2=ctrl.l2_effect,
            r2=ctrl.r2_effect,
            lightbar_rgb=ctrl.lightbar_rgb,
            mic_led_mode=ctrl.mic_led_mode,
            player_leds_mask=ctrl.player_leds_mask,
        )
        ok = self._hid.send_report(dev, packet)
        ctrl.last_write = self._hid.last_write_status
        return ok

    def _send_all_current_states_locked(self) -> bool:
        any_ok = False
        for ctrl in self._ordered_connected_states_locked():
            dev = self._dev_by_id.get(ctrl.controller_id)
            if dev is not None and self._send_controller_state_locked(ctrl, dev):
                any_ok = True
        return any_ok

    def _start_keep_alive(self, interval_ms: int) -> None:
        self._stop_keep_alive()
        self._keep_alive_ms = max(20, min(10000, interval_ms))
        self._keep_alive_stop.clear()

        def _loop() -> None:
            interval_s = self._keep_alive_ms / 1000.0
            while not self._keep_alive_stop.wait(interval_s):
                with self._lock:
                    if not self._hid.devices:
                        break
                    self._sync_controllers_locked()
                    self._send_all_current_states_locked()

        self._keep_alive_thread = threading.Thread(
            target=_loop,
            name="dualsense-keep-alive",
            daemon=True,
        )
        self._keep_alive_thread.start()

    def _stop_keep_alive(self) -> None:
        self._keep_alive_ms = 0
        self._keep_alive_stop.set()
        if self._keep_alive_thread and self._keep_alive_thread.is_alive():
            self._keep_alive_thread.join(timeout=0.5)
        self._keep_alive_thread = None

    def power_off_bluetooth(self, *, controller_id: str | None = None) -> dict[str, Any]:
        """Desconecta via Bluetooth um controle específico (`controller_id`) ou todos (`None`/`"all"`).

        Quando um `controller_id` específico é informado, desconecta exclusivamente o endereço MAC
        correspondente e mantém quaisquer outros controles conectados intactos.
        """
        with self._lock:
            if not self._hid.devices:
                self._hid.refresh()
            self._sync_controllers_locked()

            is_targeted = bool(controller_id and str(controller_id).strip().lower() != "all")
            if is_targeted:
                try:
                    targets = self._resolve_targets_locked(controller_id)
                except KeyError as exc:
                    return {
                        "disconnected": False,
                        "controller_id": controller_id,
                        "devices": [],
                        "error": str(exc),
                    }
                if not targets:
                    return {
                        "disconnected": False,
                        "controller_id": controller_id,
                        "devices": [],
                        "error": "Nenhum controle DualSense conectado no momento.",
                    }

                ctrl, dev = targets[0]
                if dev.transport != "bluetooth":
                    return {
                        "disconnected": False,
                        "controller_id": ctrl.controller_id,
                        "devices": [],
                        "error": f"{ctrl.name} está conectado via USB — o desligamento Bluetooth funciona apenas em controles sem fio.",
                    }

                # Libera gatilhos apenas do controle selecionado e fecha apenas o handle dele
                try:
                    reset_pkt = self._builder.build_output_packet(
                        transport=dev.transport,
                        l2=TriggerEffect("off"),
                        r2=TriggerEffect("off"),
                    )
                    self._hid.send_report(dev, reset_pkt)
                except Exception:
                    pass

                self._hid.close_device(dev.device_path)
                self._dev_by_id.pop(ctrl.controller_id, None)
                self._restored_session_ids.discard(ctrl.controller_id)
                ctrl.connected = False
                ctrl.preset = "off"
                ctrl.l2_effect = TriggerEffect("off")
                ctrl.r2_effect = TriggerEffect("off")

                res = disconnect_dualsense_bluetooth_windows(
                    known_hid_paths=[dev.device_path],
                    target_macs=[ctrl.bt_mac] if ctrl.bt_mac else [],
                    strict_target=True,
                )
                return {**res, "controller_id": ctrl.controller_id, "controller_name": ctrl.name}

            # Modo global ("all"): desliga todos os DualSense Bluetooth
            known_paths = [d.device_path for d in self._hid.devices]
            target_macs = [c.bt_mac for c in self._ordered_connected_states_locked() if c.bt_mac]
            self._stop_keep_alive()
            for ctrl in self._ordered_connected_states_locked():
                dev = self._dev_by_id.get(ctrl.controller_id)
                if dev is not None:
                    try:
                        reset_pkt = self._builder.build_output_packet(
                            transport=dev.transport,
                            l2=TriggerEffect("off"),
                            r2=TriggerEffect("off"),
                        )
                        self._hid.send_report(dev, reset_pkt)
                    except Exception:
                        pass
                ctrl.connected = False
                ctrl.preset = "off"
                ctrl.l2_effect = TriggerEffect("off")
                ctrl.r2_effect = TriggerEffect("off")

            self._hid.close_all()
            self._dev_by_id.clear()
            self._restored_session_ids.clear()
            return disconnect_dualsense_bluetooth_windows(
                known_hid_paths=known_paths,
                target_macs=target_macs,
                strict_target=False,
            )

    def disconnect(self) -> None:
        self.stop_hotplug_watcher()
        with self._lock:
            self._stop_keep_alive()
            if self._reset_on_disconnect and self._hid.devices:
                for dev in list(self._hid.devices):
                    try:
                        reset_pkt = self._builder.build_output_packet(
                            transport=dev.transport,
                            l2=TriggerEffect("off"),
                            r2=TriggerEffect("off"),
                        )
                        self._hid.send_report(dev, reset_pkt)
                    except Exception:
                        pass
            self._hid.close_all()
            self._dev_by_id.clear()
            self._restored_session_ids.clear()
            for ctrl in self.controllers.values():
                ctrl.connected = False
