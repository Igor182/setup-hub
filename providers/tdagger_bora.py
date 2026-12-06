"""Driver HID nativo para o teclado T-Dagger Bora RGB (T-TGK315 / SinoWealth VID 0x258A, PID 0x0049).

Protocolo completo validado a partir da captura Wireshark (`captura_completa.json` — 190 pacotes):
Sequência oficial de 5 Feature Reports na interface `MI_01` (`Col05` = 6B, `Col06` = 1032B):
  1. `05 83 b6 00 00 00` (6 bytes, Report ID `0x05`) — Sincronização/início de transação
  2. `06 08 b8 00 40 ...` (1032 bytes, Report ID `0x06`) — Tabela de paleta RGB pura:
     - 19 slots de 21 bytes (7 cores RGB × 3 bytes) começando no **offset 29** (`29 + (mode_id - 1) * 21`)
     - Ex.: Modo 0x03 (*Normalmente ligado*) usa exatamente bytes `[71, 72, 73]` em ordem **RGB padrão**!
  3. `06 09 bc 00 40 ...` (1032 bytes, Report ID `0x06`) — Matriz de teclas parte 1
  4. `06 09 c0 00 40 ...` (1032 bytes, Report ID `0x06`) — Matriz de teclas parte 2
  5. `06 03 b6 00 00 ...` (1032 bytes, Report ID `0x06`) — Bloco mestre de configuração:
     - `byte[20]`: `0x01` para *Modo de jogo* (`0x13`), `0x00` para os demais modos (`0x01..0x12`)
     - `byte[21]`: ID do modo ativo (`0x01` .. `0x13`, todos os 19 modos oficiais)
     - `bytes[38..75]`: 2 bytes por modo (`38 + (mode_id - 1) * 2`):
       - `byte[0]`: flags (`0x08` = Colorido/Arco-íris, `0x00` = Cor fixa RGB da paleta; `0x83` padrão no Acumula)
       - `byte[1]`: `(brilho_0_4 << 4) | velocidade_0_4` (ex.: `0x44` = brilho máx., velocidade máx.)
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from enum import IntEnum
import sys
import threading
import time
from typing import Any

try:
    import hid
except ImportError:  # pragma: no cover
    hid = None

from .base import BaseProvider, ProviderStatus

TDAGGER_VID = 0x258A
TDAGGER_PID = 0x0049
TDAGGER_INTERFACE = 1

COMMIT_REPORT_ID = 0x05
COMMIT_REPORT_LENGTH = 6
COMMIT_PAYLOAD = bytes.fromhex("0583b6000000")

COLOR_REPORT_ID = 0x06
COLOR_REPORT_LENGTH = 1032  # 0x0408

PALETTE_HEADER = bytes.fromhex("0608b80040")
MATRIX1_HEADER = bytes.fromhex("0609bc0040")
MATRIX2_HEADER = bytes.fromhex("0609c00040")
CONFIG_HEADER = bytes.fromhex("0603b60000")

PALETTE_START_OFFSET = 29
PALETTE_STRIDE = 21  # 7 cores RGB x 3 bytes por modo
PALETTE_MODE_COUNT = 19

# Paleta padrão de 7 cores (RGB puro) de cada modo capturada no software oficial
DEFAULT_MODE_PALETTE = bytes.fromhex("ff00000000ff00ff00ffff00ff00ff00ffffffffff")

# As 9 cores predefinidas oficiais verificadas nos bytes [71, 72, 73] (RGB puro)
PRESET_COLORS: list[dict[str, str]] = [
    {"id": "vermelho", "label": "Vermelho", "hex": "#ff0000"},
    {"id": "verde_lima", "label": "Verde Lima", "hex": "#00ff00"},
    {"id": "azul", "label": "Azul", "hex": "#0000ff"},
    {"id": "magenta", "label": "Magenta", "hex": "#ff00ff"},
    {"id": "verde_escuro", "label": "Verde Escuro", "hex": "#008000"},
    {"id": "ciano", "label": "Ciano", "hex": "#00ffff"},
    {"id": "amarelo", "label": "Amarelo", "hex": "#ffff00"},
    {"id": "laranja", "label": "Laranja", "hex": "#ff8000"},
    {"id": "branco", "label": "Branco", "hex": "#ffffff"},
]

# Cabeçalho e rodapé exatos do bloco mestre `06 03 b6` (bytes 0..140 capturados)
_CONFIG_PREFIX_14_37 = bytes.fromhex(
    "5aa50303000000012001000000005555010000000000ffff"
)
_CONFIG_SUFFIX_78_140 = bytes.fromhex(
    "5aa5"
    "08440844084408440844084408440844"
    "04040404040404040404"
    "00000000000000000000000000000000000000000000000000000000000000"
    "5aa50303"
)

# Matriz de teclas padrão (`06 09 bc 00 40`) capturada no software oficial
_MATRIX1_DEFAULT_NONZERO: dict[int, bytes] = {
    52: bytes([0xFF]),
    72: bytes([0xFF, 0xFF, 0xFF]),
    107: bytes([0xFF]),
    127: bytes([0xFF, 0xFF, 0xFF]),
}


class BoraModeId(IntEnum):
    """Todos os 19 modos oficiais do T-Dagger Bora RGB (`byte[21]` em `06 03 b6`)."""

    CAMINHO_DA_LUZ = 0x01
    OSCILANTE = 0x02
    NORMALMENTE_LIGADO = 0x03
    GRAFICO_ONDULADO = 0x04
    SEM_RASTROS = 0x05
    COSTEIRO = 0x06
    AMBOS_OS_SENTIDOS = 0x07
    SURMOUNT = 0x08
    VELOZES_E_FURIOSOS = 0x09
    SEGUE_O_FLUXO = 0x0A
    NUVENS_VOAM = 0x0B
    CAMINHOS_TORTUOSOS = 0x0C
    FLORES_DESABROCHANDO = 0x0D
    JASMIM_NA_NEVE = 0x0E
    ACAO_RAPIDA = 0x0F
    FURACAO = 0x10
    ACUMULA = 0x11
    ERA_DIGITAL = 0x12
    MODO_DE_JOGO = 0x13


OFFICIAL_MODES: list[dict[str, Any]] = [
    {"id": "caminho_da_luz", "code": 0x01, "label": "O caminho da luz", "default_colorful": True},
    {"id": "oscilante", "code": 0x02, "label": "Oscilante", "default_colorful": True},
    {"id": "normalmente_ligado", "code": 0x03, "label": "Normalmente ligado", "default_colorful": False},
    {"id": "grafico_ondulado", "code": 0x04, "label": "Gráfico ondulado", "default_colorful": True},
    {"id": "sem_rastros", "code": 0x05, "label": "Sem rastros", "default_colorful": True},
    {"id": "costeiro", "code": 0x06, "label": "Costeiro", "default_colorful": True},
    {"id": "ambos_os_sentidos", "code": 0x07, "label": "Ambos os sentidos", "default_colorful": True},
    {"id": "surmount", "code": 0x08, "label": "Surmount", "default_colorful": True},
    {"id": "velozes_e_furiosos", "code": 0x09, "label": "Velozes e Furiosos", "default_colorful": True},
    {"id": "segue_o_fluxo", "code": 0x0A, "label": "Segue o fluxo", "default_colorful": True},
    {"id": "nuvens_voam", "code": 0x0B, "label": "Nuvens voam", "default_colorful": True},
    {"id": "caminhos_tortuosos", "code": 0x0C, "label": "Caminhos tortuosos", "default_colorful": True},
    {"id": "flores_desabrochando", "code": 0x0D, "label": "Flores desabrochando", "default_colorful": True},
    {"id": "jasmim_na_neve", "code": 0x0E, "label": "Jasmim na neve", "default_colorful": True},
    {"id": "acao_rapida", "code": 0x0F, "label": "Ação rápida", "default_colorful": True},
    {"id": "furacao", "code": 0x10, "label": "Furacão", "default_colorful": True},
    {"id": "acumula", "code": 0x11, "label": "Acumula", "default_colorful": True, "default_flags": 0x83},
    {"id": "era_digital", "code": 0x12, "label": "Era Digital", "default_colorful": True},
    {"id": "modo_de_jogo", "code": 0x13, "label": "Modo de jogo", "default_colorful": True, "game_flag": 0x01},
]

MODE_BY_ID: dict[str, dict[str, Any]] = {m["id"]: m for m in OFFICIAL_MODES}
MODE_BY_CODE: dict[int, dict[str, Any]] = {m["code"]: m for m in OFFICIAL_MODES}

# Aliases amigáveis para compatibilidade com Cenas e CLI
MODE_ALIASES: dict[str, str] = {
    "static": "normalmente_ligado",
    "solid": "normalmente_ligado",
    "breathing": "oscilante",
    "wave": "grafico_ondulado",
    "rainbow": "segue_o_fluxo",
    "spectrum": "ambos_os_sentidos",
    "reactive": "acao_rapida",
    "ripple": "flores_desabrochando",
    "gaming": "modo_de_jogo",
}

AVAILABLE_MODES = tuple([m["id"] for m in OFFICIAL_MODES] + ["off"])


def resolve_mode_spec(mode: str | int) -> dict[str, Any]:
    if isinstance(mode, int):
        if mode in MODE_BY_CODE:
            return MODE_BY_CODE[mode]
        raise ValueError(f"Código de modo inválido: 0x{mode:02X}")

    key = str(mode).strip().lower()
    if key.startswith("0x"):
        code = int(key, 16)
        if code in MODE_BY_CODE:
            return MODE_BY_CODE[code]
    if key.isdigit():
        code = int(key)
        if code in MODE_BY_CODE:
            return MODE_BY_CODE[code]
    canonical = MODE_ALIASES.get(key, key)
    if canonical in MODE_BY_ID:
        return MODE_BY_ID[canonical]
    # Permite buscar pelo nome oficial com acentos/espaços
    for spec in OFFICIAL_MODES:
        if spec["label"].lower() == key:
            return spec
    raise ValueError(f"Modo T-Dagger Bora desconhecido: {mode!r}")


# ---------------------------------------------------------------------------
# Consulta Win32 HidP_GetCaps via ctypes (hid.dll + kernel32.dll)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class HidCapsInfo:
    input_report_length: int = 0
    output_report_length: int = 0
    feature_report_length: int = 0
    usage_page: int = 0
    usage: int = 0
    probe_error: str | None = None


if sys.platform == "win32":
    _INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    _FILE_SHARE_READ = 0x00000001
    _FILE_SHARE_WRITE = 0x00000002
    _OPEN_EXISTING = 3
    _HIDP_STATUS_SUCCESS = 0x00110000

    class _HIDP_CAPS(ctypes.Structure):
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

    _kernel32 = ctypes.WinDLL("kernel32.dll", use_last_error=True)
    _hid_dll = ctypes.WinDLL("hid.dll", use_last_error=True)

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

    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL

    _hid_dll.HidD_GetPreparsedData.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
    _hid_dll.HidD_GetPreparsedData.restype = wintypes.BOOL

    _hid_dll.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
    _hid_dll.HidD_FreePreparsedData.restype = wintypes.BOOL

    _hid_dll.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(_HIDP_CAPS)]
    _hid_dll.HidP_GetCaps.restype = wintypes.LONG


def query_hid_caps(device_path: bytes | str) -> HidCapsInfo:
    if sys.platform != "win32":
        return HidCapsInfo(probe_error="HidP_GetCaps disponível apenas no Windows.")

    path_str = (
        device_path.decode("utf-8", errors="replace")
        if isinstance(device_path, (bytes, bytearray))
        else str(device_path)
    )
    handle = _kernel32.CreateFileW(
        path_str,
        0,
        _FILE_SHARE_READ | _FILE_SHARE_WRITE,
        None,
        _OPEN_EXISTING,
        0,
        None,
    )
    if not handle or handle == _INVALID_HANDLE_VALUE:
        return HidCapsInfo(probe_error=f"CreateFileW(0) falhou: Win32Error=0x{ctypes.get_last_error():X}")

    try:
        preparsed = ctypes.c_void_p()
        if not _hid_dll.HidD_GetPreparsedData(handle, ctypes.byref(preparsed)) or not preparsed.value:
            return HidCapsInfo(
                probe_error=f"HidD_GetPreparsedData falhou: Win32Error=0x{ctypes.get_last_error():X}"
            )
        try:
            caps = _HIDP_CAPS()
            status = _hid_dll.HidP_GetCaps(preparsed, ctypes.byref(caps))
            if status != _HIDP_STATUS_SUCCESS:
                return HidCapsInfo(probe_error=f"HidP_GetCaps retornou status=0x{status & 0xFFFFFFFF:08X}")
            return HidCapsInfo(
                input_report_length=int(caps.InputReportByteLength),
                output_report_length=int(caps.OutputReportByteLength),
                feature_report_length=int(caps.FeatureReportByteLength),
                usage_page=int(caps.UsagePage),
                usage=int(caps.Usage),
                probe_error=None,
            )
        finally:
            _hid_dll.HidD_FreePreparsedData(preparsed)
    finally:
        _kernel32.CloseHandle(handle)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def parse_hex_rgb(color: str | tuple[int, int, int] | list[int]) -> tuple[int, int, int]:
    """Converte '#RRGGBB' ou [R, G, B] em tupla (r, g, b) de 0..255."""
    if isinstance(color, (tuple, list)) and len(color) >= 3:
        return (
            int(_clamp(color[0], 0, 255)),
            int(_clamp(color[1], 0, 255)),
            int(_clamp(color[2], 0, 255)),
        )
    cleaned = str(color).strip().lstrip("#")
    if len(cleaned) != 6:
        raise ValueError(f"Cor HEX inválida: {color!r}")
    return (
        int(cleaned[0:2], 16),
        int(cleaned[2:4], 16),
        int(cleaned[4:6], 16),
    )


def scale_rgb(rgb: tuple[int, int, int], brightness_pct: int) -> tuple[int, int, int]:
    factor = _clamp(brightness_pct, 0, 100) / 100.0
    return (
        int(round(rgb[0] * factor)),
        int(round(rgb[1] * factor)),
        int(round(rgb[2] * factor)),
    )


def brightness_pct_to_hw(brightness_pct: int) -> int:
    pct = int(_clamp(brightness_pct, 0, 100))
    if pct == 0:
        return 0
    return max(1, min(4, int(round((pct / 100.0) * 4))))


def speed_pct_to_hw(speed_pct: int) -> int:
    pct = int(_clamp(speed_pct, 0, 100))
    return max(0, min(4, int(round((pct / 100.0) * 4))))


def build_commit_report() -> bytes:
    """Pacote 1 (6B): `05 83 b6 00 00 00`."""
    return COMMIT_PAYLOAD


def build_palette_report(
    *,
    mode_code: int,
    rgb: tuple[int, int, int],
) -> bytes:
    """Pacote 2 (1032B): `06 08 b8 00 40` com os 19 slots RGB a partir do offset 29.

    Grava `(R, G, B)` em ordem **RGB padrão** na primeira posição do slot do modo ativo
    (`offset = 29 + (mode_code - 1) * 21`; ex.: Modo 0x03 = bytes [71, 72, 73]).
    """
    buf = bytearray(COLOR_REPORT_LENGTH)
    buf[0 : len(PALETTE_HEADER)] = PALETTE_HEADER

    # Preenche todos os 19 slots com a paleta padrão oficial (7 cores RGB cada)
    for slot_idx in range(PALETTE_MODE_COUNT):
        off = PALETTE_START_OFFSET + slot_idx * PALETTE_STRIDE
        buf[off : off + PALETTE_STRIDE] = DEFAULT_MODE_PALETTE

    # Aplica a cor RGB escolhida no slot do modo ativo (e também no slot 0x03 por consistência)
    r, g, b = int(_clamp(rgb[0], 0, 255)), int(_clamp(rgb[1], 0, 255)), int(_clamp(rgb[2], 0, 255))
    rgb_bytes = bytes([r, g, b])
    if 1 <= mode_code <= PALETTE_MODE_COUNT:
        active_off = PALETTE_START_OFFSET + (mode_code - 1) * PALETTE_STRIDE
        buf[active_off : active_off + 3] = rgb_bytes

    return bytes(buf)


def build_matrix1_report() -> bytes:
    """Pacote 3 (1032B): `06 09 bc 00 40` (matriz parte 1 padrão capturada)."""
    buf = bytearray(COLOR_REPORT_LENGTH)
    buf[0 : len(MATRIX1_HEADER)] = MATRIX1_HEADER
    for off, data in _MATRIX1_DEFAULT_NONZERO.items():
        buf[off : off + len(data)] = data
    return bytes(buf)


def build_matrix2_report() -> bytes:
    """Pacote 4 (1032B): `06 09 c0 00 40` (matriz parte 2 padrão capturada)."""
    buf = bytearray(COLOR_REPORT_LENGTH)
    buf[0 : len(MATRIX2_HEADER)] = MATRIX2_HEADER
    return bytes(buf)


def build_mode_config_report(
    *,
    mode_code: int,
    colorful: bool = False,
    brightness_hw: int = 4,
    speed_hw: int = 4,
    power: bool = True,
) -> bytes:
    """Pacote 5 (1032B): `06 03 b6 00 00` — seleciona o modo (0x01..0x13), colorido, brilho e velocidade."""
    buf = bytearray(COLOR_REPORT_LENGTH)
    buf[0 : len(CONFIG_HEADER)] = CONFIG_HEADER
    buf[14 : 14 + len(_CONFIG_PREFIX_14_37)] = _CONFIG_PREFIX_14_37

    # Byte 20: 0x01 apenas no Modo de jogo (0x13); 0x00 nos demais modos
    buf[20] = 0x01 if mode_code == int(BoraModeId.MODO_DE_JOGO) else 0x00
    # Byte 21: ID do modo ativo (0x01..0x13)
    buf[21] = mode_code & 0xFF

    # Tabela de 20 pares de configuração (bytes 38..77)
    for slot_code in range(1, 21):
        off = 38 + (slot_code - 1) * 2
        spec = MODE_BY_CODE.get(slot_code)
        default_flag = spec.get("default_flags", 0x08 if spec.get("default_colorful", True) else 0x00) if spec else 0x08
        buf[off] = default_flag
        buf[off + 1] = 0x44

    # Ajusta especificamente o par do modo ativo
    if 1 <= mode_code <= 20:
        active_off = 38 + (mode_code - 1) * 2
        spec = MODE_BY_CODE.get(mode_code, {})
        if not power:
            buf[active_off] = 0x00
            buf[active_off + 1] = 0x04
        else:
            if colorful:
                buf[active_off] = spec.get("default_flags", 0x08)
            else:
                buf[active_off] = 0x00
            bh = int(_clamp(brightness_hw, 0, 4))
            sh = int(_clamp(speed_hw, 0, 4))
            buf[active_off + 1] = ((bh & 0x0F) << 4) | (sh & 0x0F)

    buf[78 : 78 + len(_CONFIG_SUFFIX_78_140)] = _CONFIG_SUFFIX_78_140
    return bytes(buf)


def _is_interface_match(info: dict[str, Any], target_interface: int) -> bool:
    iface = int(info.get("interface_number", -1))
    if iface == target_interface:
        return True
    path_raw = info.get("path", b"")
    path_str = (
        path_raw.decode("utf-8", errors="ignore").lower()
        if isinstance(path_raw, (bytes, bytearray))
        else str(path_raw).lower()
    )
    return f"mi_{target_interface:02d}" in path_str


@dataclass
class DiscoveredInterface:
    path: bytes
    interface_number: int
    usage_page: int
    usage: int
    product_string: str
    manufacturer_string: str
    score: int
    input_report_length: int = 0
    output_report_length: int = 0
    feature_report_length: int = 0
    caps_error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        decoded_path = self.path.decode("utf-8", errors="replace") if isinstance(self.path, bytes) else str(self.path)
        return {
            "path": decoded_path,
            "interface_number": self.interface_number,
            "usage_page": f"0x{self.usage_page:04X}",
            "usage": f"0x{self.usage:04X}",
            "input_report_length": self.input_report_length,
            "output_report_length": self.output_report_length,
            "feature_report_length": self.feature_report_length,
            "caps_error": self.caps_error,
            "product": self.product_string,
            "manufacturer": self.manufacturer_string,
            "score": self.score,
        }


class TDaggerBoraProvider(BaseProvider):
    """Provider HID nativo para o T-Dagger Bora RGB (258A:0049 / MI_01 / 19 modos oficiais + RGB)."""

    provider_id = "tdagger_bora"
    display_name = "T-Dagger Bora RGB"

    def __init__(
        self,
        *,
        vid: int = TDAGGER_VID,
        pid: int = TDAGGER_PID,
        preferred_interface: int = TDAGGER_INTERFACE,
        packet_delay_ms: float = 12.0,
    ) -> None:
        self._vid = vid
        self._pid = pid
        self._preferred_interface = preferred_interface
        self._packet_delay_s = max(0.0, packet_delay_ms / 1000.0)

        self._lock = threading.RLock()
        self._dev_commit: Any = None
        self._dev_color: Any = None
        self._iface_commit: DiscoveredInterface | None = None
        self._iface_color: DiscoveredInterface | None = None
        self._discovered_interfaces: list[DiscoveredInterface] = []
        self._last_error: str | None = None

        self._state: dict[str, Any] = {
            "power": True,
            "mode": "normalmente_ligado",
            "mode_code": int(BoraModeId.NORMALMENTE_LIGADO),
            "mode_label": "Normalmente ligado",
            "color_hex": "#ff0000",
            "colorful": False,
            "brightness": 100,  # 0..100
            "speed": 100,       # 0..100
        }

    @staticmethod
    def _score_interface(
        info: dict[str, Any],
        preferred_interface: int,
        caps: HidCapsInfo | None = None,
    ) -> int:
        score = 0
        usage_page = int(info.get("usage_page") or 0)
        is_mi01 = _is_interface_match(info, preferred_interface)
        is_vendor_page = usage_page >= 0xFF00

        if is_mi01:
            score += 200
        if is_vendor_page:
            score += 180
        if caps is not None:
            if caps.feature_report_length == COLOR_REPORT_LENGTH:
                score += 250
            elif caps.feature_report_length == COMMIT_REPORT_LENGTH:
                score += 180
            elif caps.feature_report_length > 0:
                score += 60
            else:
                score -= 100
        if usage_page in (0x0001, 0x000C) and (caps is None or caps.feature_report_length not in (6, 1032)):
            score -= 120
        return score

    def enumerate_interfaces(self, *, mi01_only: bool = False) -> list[DiscoveredInterface]:
        if hid is None:
            return []

        raw_list = hid.enumerate(self._vid, self._pid) or []
        interfaces: list[DiscoveredInterface] = []
        for info in raw_list:
            if mi01_only and not _is_interface_match(info, self._preferred_interface):
                continue
            caps = query_hid_caps(info["path"])
            interfaces.append(
                DiscoveredInterface(
                    path=info["path"],
                    interface_number=int(info.get("interface_number", -1)),
                    usage_page=int(info.get("usage_page") or 0),
                    usage=int(info.get("usage") or 0),
                    product_string=str(info.get("product_string") or ""),
                    manufacturer_string=str(info.get("manufacturer_string") or ""),
                    score=self._score_interface(info, self._preferred_interface, caps),
                    input_report_length=caps.input_report_length,
                    output_report_length=caps.output_report_length,
                    feature_report_length=caps.feature_report_length,
                    caps_error=caps.probe_error,
                )
            )
        interfaces.sort(key=lambda item: item.score, reverse=True)
        return interfaces

    def _mi01_vendor_candidates(self) -> list[DiscoveredInterface]:
        mi01 = [
            c
            for c in self._discovered_interfaces
            if c.interface_number == self._preferred_interface
            or f"mi_{self._preferred_interface:02d}" in c.path.decode("utf-8", errors="ignore").lower()
        ]
        vendor = [c for c in mi01 if c.usage_page >= 0xFF00]
        if vendor:
            return vendor + [c for c in mi01 if c not in vendor]
        return mi01 if mi01 else list(self._discovered_interfaces)

    def connect(self, *, interface_path: bytes | None = None, interface_index: int | None = None) -> bool:
        with self._lock:
            self._close_handles()
            if hid is None:
                self._last_error = "Biblioteca 'hidapi' não instalada."
                return False

            self._discovered_interfaces = self.enumerate_interfaces(mi01_only=False)
            if not self._discovered_interfaces:
                self._last_error = (
                    f"Teclado T-Dagger Bora SinoWealth (VID 0x{self._vid:04X}, PID 0x{self._pid:04X}) "
                    "não encontrado via HID."
                )
                return False

            if interface_path is not None:
                candidates = [c for c in self._discovered_interfaces if c.path == interface_path] or self._discovered_interfaces
            elif interface_index is not None and 0 <= interface_index < len(self._discovered_interfaces):
                candidates = [self._discovered_interfaces[interface_index]]
            else:
                candidates = self._mi01_vendor_candidates()

            last_open_err: str | None = None
            for cand in candidates:
                dev = hid.device()
                try:
                    dev.open_path(cand.path)
                    dev.set_nonblocking(True)
                    self._dev_color = dev
                    self._iface_color = cand
                    self._dev_commit = dev
                    self._iface_commit = cand
                    break
                except Exception as exc:
                    last_open_err = (
                        f"MI_{cand.interface_number:02d} ({cand.to_dict()['usage_page']}, "
                        f"FeatLen={cand.feature_report_length}): {type(exc).__name__}: {exc}"
                    )
                    try:
                        dev.close()
                    except Exception:
                        pass

            if self._dev_color is None:
                self._last_error = (
                    f"Dispositivo 0x{self._vid:04X}:0x{self._pid:04X} encontrado, mas não foi possível abrir "
                    f"MI_01. Feche o software oficial da T-Dagger. Detalhe: {last_open_err}"
                )
                return False

            # Abre também a coleção dedicada de 6 bytes (Col05) para Report ID 0x05 se separada da de 1032 bytes (Col06)
            if self._iface_color is not None and self._iface_color.feature_report_length != COMMIT_REPORT_LENGTH:
                for cand in candidates:
                    if cand.path != self._iface_color.path and cand.feature_report_length == COMMIT_REPORT_LENGTH:
                        dev_c = hid.device()
                        try:
                            dev_c.open_path(cand.path)
                            dev_c.set_nonblocking(True)
                            self._dev_commit = dev_c
                            self._iface_commit = cand
                            break
                        except Exception:
                            try:
                                dev_c.close()
                            except Exception:
                                pass

            self._last_error = None
            return True

    def get_status(self) -> ProviderStatus:
        with self._lock:
            connected = self._dev_color is not None
            return ProviderStatus(
                provider_id=self.provider_id,
                name=self.display_name,
                connected=connected,
                connection_type="usb_hid" if connected else "disconnected",
                state={
                    **self._state,
                    "vid": f"0x{self._vid:04X}",
                    "pid": f"0x{self._pid:04X}",
                    "interface_number": self._preferred_interface,
                    "transport_method": "feature_report(0x05[6B] + 4x 0x06[1032B])",
                    "interface_commit": self._iface_commit.to_dict() if self._iface_commit else None,
                    "interface_color": self._iface_color.to_dict() if self._iface_color else None,
                    "official_modes": [
                        {"id": m["id"], "code": m["code"], "label": m["label"], "default_colorful": m["default_colorful"]}
                        for m in OFFICIAL_MODES
                    ],
                    "preset_colors": PRESET_COLORS,
                    "available_modes": list(AVAILABLE_MODES),
                },
                error=self._last_error,
            )

    @staticmethod
    def _try_send_feature_on_dev(dev: Any, payload: bytes, descriptor_feat_len: int) -> tuple[bool, str | None]:
        attempts: list[bytes] = [bytes(payload)]
        if descriptor_feat_len > len(payload):
            attempts.append(bytes(payload) + bytes(descriptor_feat_len - len(payload)))

        errs: list[str] = []
        for buf in attempts:
            try:
                res = dev.send_feature_report(buf)
                if res is not None and res >= 0:
                    return True, None
                native = ""
                try:
                    native = str(dev.error() or "")
                except Exception:
                    pass
                errs.append(f"len={len(buf)} -> retorno={res} hidapi='{native}'")
            except Exception as exc:
                native = ""
                try:
                    native = str(dev.error() or "")
                except Exception:
                    pass
                errs.append(f"len={len(buf)} -> {type(exc).__name__}: {exc} hidapi='{native}'")
        return False, " ; ".join(errs)

    def _send_feature_with_mi01_probe(self, *, payload: bytes, role: str) -> tuple[bool, str | None]:
        active_dev = self._dev_commit if role == "commit" else self._dev_color
        active_iface = self._iface_commit if role == "commit" else self._iface_color

        errors: list[str] = []
        if active_dev is not None:
            feat_len = active_iface.feature_report_length if active_iface else 0
            ok, err = self._try_send_feature_on_dev(active_dev, payload, feat_len)
            if ok:
                return True, None
            errors.append(f"atual(FeatLen={feat_len}): {err}")

        tried_path = active_iface.path if active_iface else None
        for cand in self._mi01_vendor_candidates():
            if cand.path == tried_path or hid is None:
                continue
            alt_dev = hid.device()
            try:
                alt_dev.open_path(cand.path)
                alt_dev.set_nonblocking(True)
                ok, err = self._try_send_feature_on_dev(alt_dev, payload, cand.feature_report_length)
                if ok:
                    if role == "commit":
                        if self._dev_commit is not None and self._dev_commit is not self._dev_color:
                            try:
                                self._dev_commit.close()
                            except Exception:
                                pass
                        self._dev_commit = alt_dev
                        self._iface_commit = cand
                    else:
                        if self._dev_color is not None and self._dev_color is not self._dev_commit:
                            try:
                                self._dev_color.close()
                            except Exception:
                                pass
                        self._dev_color = alt_dev
                        self._iface_color = cand
                    return True, None
                errors.append(f"MI_01(FeatLen={cand.feature_report_length}): {err}")
                alt_dev.close()
            except Exception as exc:
                errors.append(f"MI_01: {type(exc).__name__}: {exc}")
                try:
                    alt_dev.close()
                except Exception:
                    pass

        return False, "\n  - ".join(errors)

    def send_official_sequence(
        self,
        *,
        mode_code: int,
        rgb: tuple[int, int, int],
        colorful: bool,
        brightness_hw: int = 4,
        speed_hw: int = 4,
        power: bool = True,
    ) -> bool:
        """Envia a sequência oficial exata de 5 Feature Reports capturada no software T-Dagger Bora."""
        with self._lock:
            if self._dev_color is None and not self.connect():
                return False

            pkt_commit = build_commit_report()
            pkt_palette = build_palette_report(mode_code=mode_code, rgb=rgb)
            pkt_mat1 = build_matrix1_report()
            pkt_mat2 = build_matrix2_report()
            pkt_cfg = build_mode_config_report(
                mode_code=mode_code,
                colorful=colorful,
                brightness_hw=brightness_hw,
                speed_hw=speed_hw,
                power=power,
            )

            ok0, err0 = self._send_feature_with_mi01_probe(payload=pkt_commit, role="commit")
            if not ok0:
                self._last_error = f"Falha ao enviar Report 0x05 (6B): {err0}"
                return False

            for idx, pkt in enumerate((pkt_palette, pkt_mat1, pkt_mat2, pkt_cfg), start=1):
                if self._packet_delay_s > 0:
                    time.sleep(self._packet_delay_s)
                ok_n, err_n = self._send_feature_with_mi01_probe(payload=pkt, role="color")
                if not ok_n:
                    self._last_error = f"Falha ao enviar Report 0x06 etapa {idx}/4: {err_n}"
                    return False

            self._last_error = None
            return True

    def set_color(self, r: int, g: int, b: int, *, brightness: int = 100) -> bool:
        """Atalho direto para modo 'Normalmente ligado' (0x03) com cor RGB fixa (sem Colorido)."""
        rgb_scaled = scale_rgb((r, g, b), brightness)
        return self.send_official_sequence(
            mode_code=int(BoraModeId.NORMALMENTE_LIGADO),
            rgb=rgb_scaled,
            colorful=False,
            brightness_hw=brightness_pct_to_hw(brightness),
            speed_hw=4,
            power=brightness > 0,
        )

    def set_state(self, payload: dict[str, Any]) -> bool:
        """Aplica qualquer um dos 19 modos oficiais, cor RGB fixa, modo Colorido, brilho ou desligamento."""
        with self._lock:
            if self._dev_color is None and not self.connect():
                return False

            power = bool(payload.get("power", self._state["power"]))
            raw_mode = payload.get("mode", self._state["mode"])
            if isinstance(raw_mode, str) and raw_mode.strip().lower() == "off":
                power = False
                mode_spec = MODE_BY_ID["normalmente_ligado"]
            else:
                mode_spec = resolve_mode_spec(raw_mode)

            rgb_raw = parse_hex_rgb(payload.get("color", self._state["color_hex"]))
            color_hex = "#{:02x}{:02x}{:02x}".format(*rgb_raw)
            brightness = int(_clamp(payload.get("brightness", self._state["brightness"]), 0, 100))
            speed = int(_clamp(payload.get("speed", self._state["speed"]), 0, 100))

            if "colorful" in payload:
                colorful = bool(payload["colorful"])
            elif "rainbow" in payload:
                colorful = bool(payload["rainbow"])
            elif "color" in payload and "mode" not in payload:
                # Ao escolher uma cor na paleta, desativa o modo Colorido para exibir a cor fixa escolhida
                colorful = False
            elif "mode" in payload:
                colorful = bool(mode_spec["default_colorful"])
            else:
                colorful = bool(self._state["colorful"])

            if not power:
                ok = self.send_official_sequence(
                    mode_code=int(BoraModeId.NORMALMENTE_LIGADO),
                    rgb=(0, 0, 0),
                    colorful=False,
                    brightness_hw=0,
                    speed_hw=4,
                    power=False,
                )
                if ok:
                    self._state.update({"power": False, "brightness": brightness})
                return ok

            mode_code = int(mode_spec["code"])
            # Para modos de cor fixa (sem Colorido), aplica escala suave de brilho nos canais RGB além do nível HW
            rgb_wire = rgb_raw if colorful else scale_rgb(rgb_raw, brightness)
            ok = self.send_official_sequence(
                mode_code=mode_code,
                rgb=rgb_wire,
                colorful=colorful,
                brightness_hw=4 if not colorful else brightness_pct_to_hw(brightness),
                speed_hw=speed_pct_to_hw(speed),
                power=True,
            )
            if ok:
                self._state.update(
                    {
                        "power": True,
                        "mode": mode_spec["id"],
                        "mode_code": mode_code,
                        "mode_label": mode_spec["label"],
                        "color_hex": color_hex,
                        "colorful": colorful,
                        "brightness": brightness,
                        "speed": speed,
                    }
                )
            return ok

    def _close_handles(self) -> None:
        closed_ids: set[int] = set()
        for handle in (self._dev_commit, self._dev_color):
            if handle is not None and id(handle) not in closed_ids:
                closed_ids.add(id(handle))
                try:
                    handle.close()
                except Exception:
                    pass
        self._dev_commit = None
        self._dev_color = None
        self._iface_commit = None
        self._iface_color = None

    def disconnect(self) -> None:
        with self._lock:
            self._close_handles()
