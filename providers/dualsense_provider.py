"""Provider nativo para Sony DualSense / DualSense Edge (Bluetooth e USB).

Absorve a lógica não invasiva de comunicação Win32 HID (FILE_SHARE_READ | FILE_SHARE_WRITE)
e geração de pacotes Report ID 0x31 + CRC-32 do projeto DualSenseBT-Triggers,
estendida com suporte a USB (Report ID 0x02), controle da Lightbar e leitura de bateria.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from enum import IntEnum
import struct
import sys
import threading
import zlib
from typing import Any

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

# Valid Flag 0: bit2 = R2 trigger (0x04), bit3 = L2 trigger (0x08).
# Bits 0x01 / 0x02 (rumble) ficam zerados para não conflitar com Steam/jogos.
VALID_FLAG0_TRIGGERS_ONLY = 0x0C

# Valid Flag 1: bit2 = lightbar RGB (0x04)
VALID_FLAG1_LIGHTBAR = 0x04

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
    ) -> bytes:
        """Monta pacote isolado apenas com as flags dos recursos solicitados."""
        include_triggers = l2 is not None or r2 is not None
        valid_flag0 = VALID_FLAG0_TRIGGERS_ONLY if include_triggers else 0x00
        valid_flag1 = VALID_FLAG1_LIGHTBAR if lightbar_rgb is not None else 0x00

        if transport == "usb":
            buf = bytearray(USB_OUTPUT_REPORT_LENGTH)
            buf[0] = USB_REPORT_ID
            buf[1] = valid_flag0
            buf[2] = valid_flag1
            if include_triggers:
                self._write_trigger_block(buf, 11, r2 or TriggerEffect())
                self._write_trigger_block(buf, 22, l2 or TriggerEffect())
            if lightbar_rgb is not None:
                buf[45] = _clamp_byte(lightbar_rgb[0])
                buf[46] = _clamp_byte(lightbar_rgb[1])
                buf[47] = _clamp_byte(lightbar_rgb[2])
            return bytes(buf)

        buf = bytearray(BT_OUTPUT_REPORT_LENGTH)
        buf[0] = BT_REPORT_ID
        buf[1] = self._next_seq_byte()
        buf[2] = BT_OUTPUT_TAG
        buf[3] = valid_flag0
        buf[4] = valid_flag1
        if include_triggers:
            self._write_trigger_block(buf, 13, r2 or TriggerEffect())
            self._write_trigger_block(buf, 24, l2 or TriggerEffect())
        if lightbar_rgb is not None:
            buf[47] = _clamp_byte(lightbar_rgb[0])
            buf[48] = _clamp_byte(lightbar_rgb[1])
            buf[49] = _clamp_byte(lightbar_rgb[2])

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
    lightbar_initialized: bool = False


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
            self.last_diagnostics = "HID nativo disponível apenas no Windows."
            return 0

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
                diag_lines.append(
                    f"DualSense encontrado ({transport.upper()}): PID=0x{attrs.ProductID:04X}, "
                    f"In={caps.InputReportByteLength}, Out={caps.OutputReportByteLength}, Feat={caps.FeatureReportByteLength}"
                )
                return {
                    "path": path,
                    "product_id": attrs.ProductID,
                    "model_name": "DualSense Edge" if attrs.ProductID == DUALSENSE_EDGE_PRODUCT_ID else "DualSense",
                    "transport": transport,
                    "input_len": caps.InputReportByteLength,
                    "output_len": caps.OutputReportByteLength,
                    "feature_len": caps.FeatureReportByteLength,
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
        )

    def send_report(self, device: _OpenDualSense, report: bytes) -> bool:
        if sys.platform != "win32":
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
        """Lê um pacote HID de entrada de forma não bloqueante (OVERLAPPED) para extrair bateria."""
        if sys.platform != "win32" or device.input_len < 55:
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

    def _remove_broken(self, key: str) -> None:
        old = self._devices.pop(key, None)
        if old is not None:
            _kernel32.CloseHandle(old.handle)

    def close_all(self) -> None:
        with self._lock:
            for dev in self._devices.values():
                _kernel32.CloseHandle(dev.handle)
            self._devices.clear()


class DualSenseProvider(BaseProvider):
    """Provider do controle Sony DualSense (Gatilhos Adaptáveis, Lightbar e Bateria)."""

    provider_id = "dualsense"
    display_name = "Sony DualSense"

    def __init__(self, *, reset_on_disconnect: bool = True) -> None:
        self._hid = _Win32DualSenseHid()
        self._builder = DualSensePacketBuilder()
        self._reset_on_disconnect = reset_on_disconnect
        self._lock = threading.RLock()

        self._active_preset: str = "off"
        self._l2: TriggerEffect = TriggerEffect("off")
        self._r2: TriggerEffect = TriggerEffect("off")
        self._lightbar_hex: str | None = None

        self._keep_alive_stop = threading.Event()
        self._keep_alive_thread: threading.Thread | None = None
        self._keep_alive_ms: int = 0

    @staticmethod
    def list_presets() -> dict[str, dict[str, Any]]:
        return TRIGGER_PRESETS

    def connect(self) -> bool:
        with self._lock:
            count = self._hid.refresh()
            return count > 0

    def get_status(self) -> ProviderStatus:
        with self._lock:
            devices = self._hid.devices
            if not devices:
                self._hid.refresh()
                devices = self._hid.devices

            if not devices:
                return ProviderStatus(
                    provider_id=self.provider_id,
                    name=self.display_name,
                    connected=False,
                    connection_type="disconnected",
                    state={
                        "controllers": [],
                        "preset": self._active_preset,
                        "l2": self._l2.to_dict(),
                        "r2": self._r2.to_dict(),
                        "lightbar": self._lightbar_hex,
                        "keep_alive_ms": self._keep_alive_ms,
                        "presets": {k: v["label"] for k, v in TRIGGER_PRESETS.items()},
                    },
                    error=self._hid.last_diagnostics,
                )

            primary = devices[0]
            battery = self._hid.read_battery(primary)
            controllers_info = [
                {
                    "model": d.model_name,
                    "product_id": f"0x{d.product_id:04X}",
                    "transport": d.transport,
                }
                for d in devices
            ]

            return ProviderStatus(
                provider_id=self.provider_id,
                name=primary.model_name,
                connected=True,
                connection_type=primary.transport,
                state={
                    "controllers": controllers_info,
                    "battery": battery,
                    "preset": self._active_preset,
                    "l2": self._l2.to_dict(),
                    "r2": self._r2.to_dict(),
                    "lightbar": self._lightbar_hex,
                    "keep_alive_ms": self._keep_alive_ms,
                    "last_write": self._hid.last_write_status,
                    "presets": {k: v["label"] for k, v in TRIGGER_PRESETS.items()},
                },
                error=None,
            )

    def set_state(self, payload: dict[str, Any]) -> bool:
        """Aplica preset, gatilhos L2/R2 personalizados, Lightbar e/ou keep_alive_ms.

        Exemplos de payload:
            {"preset": "shooter"}
            {"l2": {"mode": "continuous", "params": [20, 200, 0]}, "r2": {"mode": "weapon", "params": [30, 120, 255]}}
            {"lightbar": "#3291ff"}
            {"keep_alive_ms": 50}
            {"reset": True}
        """
        with self._lock:
            if not self._hid.devices:
                self._hid.refresh()
            devices = self._hid.devices
            if not devices:
                return False

            if payload.get("reset"):
                self._stop_keep_alive()
                self._active_preset = "off"
                self._l2 = TriggerEffect("off")
                self._r2 = TriggerEffect("off")
                return self._send_to_all(l2=self._l2, r2=self._r2, lightbar_rgb=None)

            send_triggers = False
            if "preset" in payload and payload["preset"] is not None:
                preset_key = str(payload["preset"]).strip().lower()
                if preset_key not in TRIGGER_PRESETS:
                    raise ValueError(f"Preset DualSense desconhecido: {preset_key!r}")
                preset = TRIGGER_PRESETS[preset_key]
                self._active_preset = preset_key
                self._l2 = TriggerEffect.from_dict(preset["l2"])
                self._r2 = TriggerEffect.from_dict(preset["r2"])
                send_triggers = True

            if "l2" in payload or "r2" in payload:
                if "l2" in payload:
                    self._l2 = TriggerEffect.from_dict(payload["l2"])
                if "r2" in payload:
                    self._r2 = TriggerEffect.from_dict(payload["r2"])
                self._active_preset = "custom"
                send_triggers = True

            lightbar_rgb: tuple[int, int, int] | None = None
            if "lightbar" in payload and payload["lightbar"] is not None:
                lightbar_rgb = parse_hex_color(payload["lightbar"])
                self._lightbar_hex = "#{:02x}{:02x}{:02x}".format(*lightbar_rgb)

            ok = True
            if send_triggers or lightbar_rgb is not None:
                ok = self._send_to_all(
                    l2=self._l2 if send_triggers else None,
                    r2=self._r2 if send_triggers else None,
                    lightbar_rgb=lightbar_rgb,
                )

            if "keep_alive_ms" in payload:
                interval = int(payload["keep_alive_ms"] or 0)
                if interval > 0:
                    self._start_keep_alive(interval)
                else:
                    self._stop_keep_alive()

            return ok

    def _send_to_all(
        self,
        *,
        l2: TriggerEffect | None,
        r2: TriggerEffect | None,
        lightbar_rgb: tuple[int, int, int] | None,
    ) -> bool:
        any_ok = False
        for dev in list(self._hid.devices):
            if lightbar_rgb is not None and not dev.lightbar_initialized:
                setup_pkt = self._builder.build_lightbar_setup_packet(dev.transport)
                self._hid.send_report(dev, setup_pkt)
                dev.lightbar_initialized = True

            packet = self._builder.build_output_packet(
                transport=dev.transport,
                l2=l2,
                r2=r2,
                lightbar_rgb=lightbar_rgb,
            )
            if self._hid.send_report(dev, packet):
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
                    self._send_to_all(l2=self._l2, r2=self._r2, lightbar_rgb=None)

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

    def disconnect(self) -> None:
        with self._lock:
            self._stop_keep_alive()
            if self._reset_on_disconnect and self._hid.devices:
                try:
                    self._send_to_all(
                        l2=TriggerEffect("off"),
                        r2=TriggerEffect("off"),
                        lightbar_rgb=None,
                    )
                except Exception:
                    pass
            self._hid.close_all()
