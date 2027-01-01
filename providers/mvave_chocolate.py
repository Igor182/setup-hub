"""Provider nativo para o pedal MIDI M-Vave Chocolate (Bluetooth BLE-MIDI + USB).

Substitui o MIDIberry nativamente no Windows:
- Escaneia e conecta via `bleak` ao serviço padrão BLE-MIDI (`03B80E5A-EDE8-4B33-A751-6CE34EC4C700`).
- Decodifica pacotes BLE-MIDI (Program Change, Control Change, Note On/Off, Running Status) e
  encaminha em tempo real para a porta MIDI virtual (`loopMIDI Port`) via `mido` + `python-rtmidi`.
- Gerencia silenciosamente o processo `loopMIDI.exe` quando o Modo Sem Fio é ativado.
- Detecta conexão direta via cabo USB MIDI e oferece atalho discreto para o `CubeSuite`.
- Mantém monitor ao vivo e backup/captura de mapeamento (A, B, C, D e bancos extras) em `midi_config.json`.
"""

from __future__ import annotations

import asyncio
from collections import deque
from copy import deepcopy
from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Any, Callable

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None

try:
    import bleak
    from bleak import BleakClient, BleakScanner
except ImportError:  # pragma: no cover
    bleak = None
    BleakClient = None
    BleakScanner = None

try:
    import mido
except ImportError:  # pragma: no cover
    mido = None

try:
    from winrt.runtime import ApartmentType, init_apartment
    from winrt.windows.devices.enumeration import DeviceInformation as WinRtDeviceInformation
    from winrt.windows.devices.midi import MidiInPort as WinRtMidiInPort
    WINRT_MIDI_AVAILABLE = True
except ImportError:  # pragma: no cover
    ApartmentType = None
    init_apartment = None
    WinRtDeviceInformation = None
    WinRtMidiInPort = None
    WINRT_MIDI_AVAILABLE = False

from .base import BaseProvider, ProviderStatus

BLE_MIDI_SERVICE_UUID = "03b80e5a-ede8-4b33-a751-6ce34ec4c700"
BLE_MIDI_CHAR_UUID = "7772e5db-3868-4112-a1a9-f2669d106bf3"

DEFAULT_APP_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent.parent
)
DEFAULT_MIDI_CONFIG_FILE = DEFAULT_APP_DIR / "midi_config.json"

PEDAL_NAME_HINTS: tuple[str, ...] = (
    "footctrl",
    "chocolate",
    "m-vave",
    "mvave",
    "sinco",
    "cubebaby",
)

USB_MIDI_EXCLUDED_HINTS: tuple[str, ...] = (
    "loopmidi",
    "microsoft gs",
    "microsoft midi",
    "midi mapper",
)

DEFAULT_MIDI_MAPPINGS: list[dict[str, Any]] = [
    {"id": "btn_a", "button": "A", "label": "Botão A", "amplitube_role": "Ex.: Clean / Preset 1", "midi": None},
    {"id": "btn_b", "button": "B", "label": "Botão B", "amplitube_role": "Ex.: Crunch / Drive", "midi": None},
    {"id": "btn_c", "button": "C", "label": "Botão C", "amplitube_role": "Ex.: Lead / Solo", "midi": None},
    {"id": "btn_d", "button": "D", "label": "Botão D", "amplitube_role": "Ex.: Delay / Reverb", "midi": None},
    {"id": "btn_ab", "button": "A+B", "label": "Banco - (A+B)", "amplitube_role": "Ex.: Banco Anterior", "midi": None},
    {"id": "btn_cd", "button": "C+D", "label": "Banco + (C+D)", "amplitube_role": "Ex.: Próximo Banco", "midi": None},
]

DEFAULT_MIDI_CONFIG: dict[str, Any] = {
    "virtual_port": "loopMIDI Port",
    "auto_reconnect": True,
    "auto_start_loopmidi": True,
    "device_name_filter": "FootCtrl",
    "preferred_ble_address": "",
    "loopmidi_path": "",
    "cubesuite_path": "",
    "mappings": DEFAULT_MIDI_MAPPINGS,
}


@dataclass(frozen=True)
class MidiEvent:
    raw_bytes: tuple[int, ...]
    msg_type: str  # "PC", "CC", "Note On", "Note Off", "Pitch Bend", "Aftertouch", etc.
    channel: int  # 1..16 (0 para mensagens de sistema)
    number: int
    value: int | None
    source: str  # "BLE" | "USB"
    timestamp: float

    @property
    def summary(self) -> str:
        if self.msg_type == "PC":
            return f"CH {self.channel} · PC #{self.number}"
        if self.msg_type == "CC":
            return f"CH {self.channel} · CC #{self.number} = {self.value}"
        if self.msg_type in ("Note On", "Note Off"):
            return f"CH {self.channel} · {self.msg_type} #{self.number} (vel {self.value})"
        if self.value is not None:
            return f"CH {self.channel} · {self.msg_type} #{self.number} = {self.value}"
        return f"CH {self.channel} · {self.msg_type} #{self.number}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "raw_bytes": list(self.raw_bytes),
            "type": self.msg_type,
            "channel": self.channel,
            "number": self.number,
            "value": self.value,
            "source": self.source,
            "timestamp": round(self.timestamp, 3),
            "summary": self.summary,
        }


def _midi_data_length(status: int) -> int:
    hi = status & 0xF0
    if hi in (0xC0, 0xD0):
        return 1
    if hi in (0x80, 0x90, 0xA0, 0xB0, 0xE0):
        return 2
    if status in (0xF1, 0xF3):
        return 1
    if status == 0xF2:
        return 2
    return 0


def decode_raw_midi_bytes(raw: list[int] | tuple[int, ...] | bytes, *, source: str = "BLE") -> MidiEvent | None:
    """Converte uma mensagem MIDI padrão (2 ou 3 bytes) em `MidiEvent` legível."""
    if not raw:
        return None
    b = tuple(int(x) & 0xFF for x in raw)
    status = b[0]
    hi = status & 0xF0
    channel = (status & 0x0F) + 1 if 0x80 <= status <= 0xEF else 0
    now = time.time()

    if hi == 0xC0 and len(b) >= 2:
        return MidiEvent(b[:2], "PC", channel, b[1] & 0x7F, None, source, now)
    if hi == 0xB0 and len(b) >= 3:
        return MidiEvent(b[:3], "CC", channel, b[1] & 0x7F, b[2] & 0x7F, source, now)
    if hi == 0x90 and len(b) >= 3:
        vel = b[2] & 0x7F
        mtype = "Note Off" if vel == 0 else "Note On"
        return MidiEvent(b[:3], mtype, channel, b[1] & 0x7F, vel, source, now)
    if hi == 0x80 and len(b) >= 3:
        return MidiEvent(b[:3], "Note Off", channel, b[1] & 0x7F, b[2] & 0x7F, source, now)
    if hi == 0xA0 and len(b) >= 3:
        return MidiEvent(b[:3], "Poly AT", channel, b[1] & 0x7F, b[2] & 0x7F, source, now)
    if hi == 0xD0 and len(b) >= 2:
        return MidiEvent(b[:2], "Aftertouch", channel, b[1] & 0x7F, None, source, now)
    if hi == 0xE0 and len(b) >= 3:
        bend = ((b[2] & 0x7F) << 7) | (b[1] & 0x7F)
        return MidiEvent(b[:3], "Pitch Bend", channel, 0, bend, source, now)
    return None


def parse_ble_midi_packet(packet: bytes | bytearray, *, source: str = "BLE") -> list[MidiEvent]:
    """Decodifica um pacote GATT BLE-MIDI 1.0 em uma lista de `MidiEvent`.

    Suporta:
    - Mensagens únicas e múltiplas no mesmo pacote GATT
    - Program Change (0xC0, 2B), Control Change (0xB0, 3B), Note On/Off (0x90/0x80, 3B)
    - Running status (timestamps seguidos diretamente de bytes de dados)
    - Ignora SysEx (0xF0..0xF7) e Real-Time (0xF8..0xFF) com segurança
    """
    data = bytes(packet)
    if len(data) < 3:
        return []

    # Byte 0 é o Header BLE-MIDI (bit 7 deve estar ligado)
    if not (data[0] & 0x80):
        return []

    events: list[MidiEvent] = []
    running_status = 0
    in_sysex = False
    i = 1
    n = len(data)

    while i < n:
        byte = data[i]

        if in_sysex:
            if byte == 0xF7:
                in_sysex = False
                i += 1
            elif byte & 0x80:
                # Timestamp antes de 0xF7 (fim de SysEx)
                if i + 1 < n and data[i + 1] == 0xF7:
                    in_sysex = False
                    i += 2
                else:
                    i += 1
            else:
                i += 1
            continue

        # Byte com bit 7 ligado é um timestamp BLE-MIDI antes do status ou de running status
        if byte & 0x80:
            i += 1
            if i >= n:
                break
            nxt = data[i]
            if nxt & 0x80:
                # Novo status byte MIDI
                status = nxt
                i += 1
                if status == 0xF0:
                    in_sysex = True
                    continue
                if status >= 0xF8:
                    # System Real-Time (0 bytes) — não altera running_status
                    continue
                running_status = status if status < 0xF0 else 0
            else:
                # Running status: `nxt` já é o primeiro data byte
                status = running_status
                if not status:
                    i += 1
                    continue
        else:
            # Data byte contínuo usando running_status sem novo timestamp
            status = running_status
            if not status:
                i += 1
                continue

        need = _midi_data_length(status)
        if need == 0:
            continue
        if i + need > n:
            break

        msg_bytes = [status] + [data[i + k] for k in range(need)]
        # Garante que os data bytes tenham bit 7 == 0
        if any(db & 0x80 for db in msg_bytes[1:]):
            continue
        i += need

        ev = decode_raw_midi_bytes(msg_bytes, source=source)
        if ev is not None:
            events.append(ev)

    return events


def is_process_running(exe_name: str) -> bool:
    """Verifica via `psutil` se um processo (ex.: `loopMIDI.exe`) está em execução."""
    if psutil is None:
        return False
    target = exe_name.strip().lower()
    for proc in psutil.process_iter(attrs=["name"]):
        try:
            name = (proc.info.get("name") or "").strip().lower()
            if name == target:
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return False


def find_executable(custom_path: str, candidates: list[Path]) -> Path | None:
    if custom_path:
        p = Path(custom_path.strip().strip('"'))
        if p.exists() and p.is_file():
            return p
    for cand in candidates:
        try:
            if cand.exists() and cand.is_file():
                return cand
        except OSError:
            continue
    return None


def find_loopmidi_executable(custom_path: str = "") -> Path | None:
    pf86 = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    pf = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    local_app = Path(os.environ.get("LOCALAPPDATA", ""))
    candidates = [
        pf86 / "Tobias Erichsen" / "loopMIDI" / "loopMIDI.exe",
        pf / "Tobias Erichsen" / "loopMIDI" / "loopMIDI.exe",
        local_app / "Programs" / "loopMIDI" / "loopMIDI.exe",
    ]
    return find_executable(custom_path, candidates)


def find_cubesuite_executable(custom_path: str = "") -> Path | None:
    pf86 = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    pf = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    local_app = Path(os.environ.get("LOCALAPPDATA", ""))
    home = Path.home()
    candidates = [
        pf86 / "CubeSuite" / "CubeSuite.exe",
        pf / "CubeSuite" / "CubeSuite.exe",
        pf86 / "M-VAVE" / "CubeSuite" / "CubeSuite.exe",
        pf / "M-VAVE" / "CubeSuite" / "CubeSuite.exe",
        local_app / "CubeSuite" / "CubeSuite.exe",
        local_app / "Programs" / "CubeSuite" / "CubeSuite.exe",
        home / "Desktop" / "CubeSuite" / "CubeSuite.exe",
    ]
    return find_executable(custom_path, candidates)


def launch_exe_windows(exe_path: Path, *, minimized: bool = False) -> bool:
    """Inicia um executável no Windows (opcionalmente minimizado e sem janela de console)."""
    try:
        kwargs: dict[str, Any] = {"cwd": str(exe_path.parent)}
        if sys.platform == "win32":
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 7 if minimized else 1  # SW_SHOWMINNOACTIVE (7) | SW_SHOWNORMAL (1)
            kwargs["startupinfo"] = si
            kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen([str(exe_path)], **kwargs)
        return True
    except Exception:
        return False


class MVaveChocolateProvider(BaseProvider):
    """Provider da pedaleira M-Vave Chocolate (Ponte BLE-MIDI nativa + USB + Monitor + Backup)."""

    provider_id = "mvave_chocolate"
    display_name = "M-Vave Chocolate"

    def __init__(
        self,
        *,
        config_file: Path | str | None = None,
        on_update: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.config_file = Path(config_file) if config_file is not None else DEFAULT_MIDI_CONFIG_FILE
        self._lock = threading.RLock()
        self._on_update = on_update

        self._config: dict[str, Any] = self._load_config()

        # Estado da ponte BLE-MIDI
        self._ble_status: str = "disconnected"  # disconnected | scanning | connecting | connected | error
        self._ble_device_name: str | None = None
        self._ble_device_address: str | None = None
        self._ble_error: str | None = None
        self._ble_stop_event = threading.Event()
        self._ble_thread: threading.Thread | None = None
        self._ble_loop: asyncio.AbstractEventLoop | None = None

        # Porta MIDI virtual de saída (`loopMIDI`)
        self._midi_out: Any = None
        self._midi_out_name: str | None = None
        self._forwarded_count: int = 0

        # Monitoramento USB (quando plugado via cabo)
        self._usb_in: Any = None
        self._usb_in_name: str | None = None
        self._usb_monitor_error: str | None = None

        # Monitor ao vivo + Captura de mapeamento
        self._last_event: dict[str, Any] | None = None
        self._event_log: deque[dict[str, Any]] = deque(maxlen=25)
        self._capturing_slot_id: str | None = None

    def set_update_callback(self, callback: Callable[[dict[str, Any]], None] | None) -> None:
        with self._lock:
            self._on_update = callback

    def _emit_update(self) -> None:
        cb = self._on_update
        if cb is not None:
            try:
                cb(self.get_status().to_dict())
            except Exception:
                pass

    # ---------------- Persistência `midi_config.json` ----------------

    def _load_config(self) -> dict[str, Any]:
        if not self.config_file.exists():
            cfg = deepcopy(DEFAULT_MIDI_CONFIG)
            self._write_config_file(cfg)
            return cfg
        try:
            raw = json.loads(self.config_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                merged = deepcopy(DEFAULT_MIDI_CONFIG)
                for k, v in raw.items():
                    if k == "mappings" and isinstance(v, list):
                        merged["mappings"] = v
                    elif k in merged:
                        merged[k] = v
                return merged
        except Exception:
            pass
        return deepcopy(DEFAULT_MIDI_CONFIG)

    def _write_config_file(self, cfg: dict[str, Any]) -> None:
        try:
            self.config_file.parent.mkdir(parents=True, exist_ok=True)
            self.config_file.write_text(
                json.dumps(cfg, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        except Exception:
            pass

    def get_config(self) -> dict[str, Any]:
        with self._lock:
            return deepcopy(self._config)

    def update_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            allowed = {
                "virtual_port",
                "auto_reconnect",
                "auto_start_loopmidi",
                "device_name_filter",
                "preferred_ble_address",
                "loopmidi_path",
                "cubesuite_path",
            }
            for k, v in updates.items():
                if k in allowed:
                    self._config[k] = v
            self._write_config_file(self._config)
            snapshot = deepcopy(self._config)
        self._emit_update()
        return snapshot

    # ---------------- Detecção de portas MIDI / USB / loopMIDI ----------------

    @staticmethod
    def list_output_ports() -> list[str]:
        if mido is None:
            return []
        try:
            return list(mido.get_output_names())
        except Exception:
            return []

    @staticmethod
    def list_input_ports() -> list[str]:
        if mido is None:
            return []
        try:
            return list(mido.get_input_names())
        except Exception:
            return []

    def detect_usb_pedal_ports(self) -> list[str]:
        """Detecta portas MIDI de entrada no Windows que correspondem ao pedal via USB."""
        inputs = self.list_input_ports()
        matched: list[str] = []
        filter_hint = str(self._config.get("device_name_filter") or "").strip().lower()
        for name in inputs:
            low = name.lower()
            if any(ex in low for ex in USB_MIDI_EXCLUDED_HINTS):
                continue
            if any(h in low for h in PEDAL_NAME_HINTS) or (filter_hint and filter_hint in low) or "usb" in low:
                matched.append(name)
        return matched

    def _find_virtual_output_port_name(self) -> str | None:
        outputs = self.list_output_ports()
        wanted = str(self._config.get("virtual_port") or "loopMIDI Port").strip().lower()
        for port in outputs:
            if port.lower() == wanted:
                return port
        for port in outputs:
            if wanted and wanted in port.lower():
                return port
        for port in outputs:
            if "loopmidi" in port.lower():
                return port
        return None

    def ensure_loopmidi_running(self, *, wait_s: float = 2.5) -> dict[str, Any]:
        """Garante que o `loopMIDI.exe` esteja ativo (iniciando minimizado se configurado)."""
        running = is_process_running("loopMIDI.exe")
        exe_path = find_loopmidi_executable(str(self._config.get("loopmidi_path") or ""))
        launched = False

        if not running and bool(self._config.get("auto_start_loopmidi", True)):
            if exe_path is not None:
                launched = launch_exe_windows(exe_path, minimized=True)
                if launched:
                    deadline = time.monotonic() + max(0.3, wait_s)
                    while time.monotonic() < deadline:
                        if self._find_virtual_output_port_name() is not None:
                            running = True
                            break
                        time.sleep(0.25)
                    running = running or is_process_running("loopMIDI.exe")

        port_name = self._find_virtual_output_port_name()
        return {
            "running": running,
            "launched": launched,
            "exe_path": str(exe_path) if exe_path else None,
            "virtual_port_found": port_name,
        }

    def launch_cubesuite(self) -> dict[str, Any]:
        """Abre o software oficial `CubeSuite` (atalho discreto para regravar o hardware)."""
        exe_path = find_cubesuite_executable(str(self._config.get("cubesuite_path") or ""))
        if exe_path is None:
            return {
                "launched": False,
                "path": None,
                "error": "CubeSuite.exe não encontrado automaticamente. Informe o caminho nas configurações do pedal.",
            }
        ok = launch_exe_windows(exe_path, minimized=False)
        return {
            "launched": ok,
            "path": str(exe_path),
            "error": None if ok else f"Falha ao executar {exe_path}",
        }

    def _open_virtual_output_locked(self) -> tuple[bool, str | None]:
        if mido is None:
            return False, "Biblioteca 'mido' / 'python-rtmidi' indisponível."
        port_name = self._find_virtual_output_port_name()
        if port_name is None:
            return False, (
                f"Porta MIDI virtual '{self._config.get('virtual_port', 'loopMIDI Port')}' não encontrada. "
                "Abra o loopMIDI e crie uma porta virtual."
            )
        if self._midi_out is not None and self._midi_out_name == port_name:
            return True, None
        self._close_virtual_output_locked()
        try:
            self._midi_out = mido.open_output(port_name)
            self._midi_out_name = port_name
            return True, None
        except Exception as exc:
            self._midi_out = None
            self._midi_out_name = None
            return False, f"Falha ao abrir porta '{port_name}': {exc}"

    def _close_virtual_output_locked(self) -> None:
        if self._midi_out is not None:
            try:
                self._midi_out.close()
            except Exception:
                pass
        self._midi_out = None
        self._midi_out_name = None

    # ---------------- Processamento de Eventos MIDI + Captura ----------------

    def handle_midi_event(self, event: MidiEvent, *, forward_to_virtual: bool = True) -> dict[str, Any]:
        """Registra evento no monitor ao vivo, encaminha para `loopMIDI` e conclui captura se armada."""
        ev_dict = event.to_dict()
        captured_slot: dict[str, Any] | None = None

        with self._lock:
            self._last_event = ev_dict
            self._event_log.appendleft(ev_dict)

            if forward_to_virtual and self._midi_out is not None and mido is not None:
                try:
                    msg = mido.Message.from_bytes(list(event.raw_bytes))
                    self._midi_out.send(msg)
                    self._forwarded_count += 1
                except Exception as exc:
                    self._ble_error = f"Erro ao encaminhar MIDI para {self._midi_out_name}: {exc}"

            if self._capturing_slot_id:
                slot_id = self._capturing_slot_id
                mappings: list[dict[str, Any]] = self._config.setdefault("mappings", [])
                for item in mappings:
                    if item.get("id") == slot_id:
                        item["midi"] = {
                            "type": event.msg_type,
                            "channel": event.channel,
                            "number": event.number,
                            "value": event.value,
                            "source": event.source,
                            "summary": event.summary,
                            "raw_bytes": list(event.raw_bytes),
                        }
                        captured_slot = deepcopy(item)
                        break
                self._capturing_slot_id = None
                self._write_config_file(self._config)

        self._emit_update()
        return {"event": ev_dict, "captured_slot": captured_slot}

    def arm_capture(self, mapping_id: str) -> dict[str, Any]:
        with self._lock:
            mappings = self._config.get("mappings") or []
            if not any(m.get("id") == mapping_id for m in mappings):
                raise KeyError(f"Slot de mapeamento não encontrado: {mapping_id!r}")
            self._capturing_slot_id = mapping_id
        self._emit_update()
        return {"capturing_slot_id": mapping_id}

    def cancel_capture(self) -> dict[str, Any]:
        with self._lock:
            self._capturing_slot_id = None
        self._emit_update()
        return {"capturing_slot_id": None}

    def upsert_mapping(
        self,
        *,
        mapping_id: str | None = None,
        button: str,
        label: str = "",
        amplitube_role: str = "",
        midi: dict[str, Any] | None = None,
        preserve_midi_if_none: bool = True,
    ) -> dict[str, Any]:
        clean_btn = str(button or "").strip()
        if not clean_btn:
            raise ValueError("Nome do botão/banco não pode ser vazio.")
        with self._lock:
            mappings: list[dict[str, Any]] = self._config.setdefault("mappings", [])
            mid = (mapping_id or "").strip()
            existing = next((m for m in mappings if mid and m.get("id") == mid), None)
            if existing is not None:
                existing["button"] = clean_btn
                existing["label"] = label.strip() or existing.get("label") or f"Botão {clean_btn}"
                existing["amplitube_role"] = amplitube_role.strip()
                if midi is not None or not preserve_midi_if_none:
                    existing["midi"] = midi
                saved = deepcopy(existing)
            else:
                new_id = mid or f"btn_{clean_btn.lower().replace(' ', '_').replace('+', '_')}_{int(time.time()) % 10000}"
                saved = {
                    "id": new_id,
                    "button": clean_btn,
                    "label": label.strip() or f"Botão {clean_btn}",
                    "amplitube_role": amplitube_role.strip(),
                    "midi": midi,
                }
                mappings.append(saved)
                saved = deepcopy(saved)
            self._write_config_file(self._config)
        self._emit_update()
        return saved

    def delete_mapping(self, mapping_id: str) -> bool:
        with self._lock:
            mappings: list[dict[str, Any]] = self._config.setdefault("mappings", [])
            before = len(mappings)
            self._config["mappings"] = [m for m in mappings if m.get("id") != mapping_id]
            deleted = len(self._config["mappings"]) < before
            if deleted:
                if self._capturing_slot_id == mapping_id:
                    self._capturing_slot_id = None
                self._write_config_file(self._config)
        if deleted:
            self._emit_update()
        return deleted

    def clear_log(self) -> None:
        with self._lock:
            self._event_log.clear()
            self._last_event = None
        self._emit_update()

    # ---------------- Monitoramento USB opcional ----------------

    def start_usb_monitor(self) -> dict[str, Any]:
        """Abre a porta MIDI USB do pedal para alimentar o Monitor Ao Vivo e Captura."""
        if mido is None:
            return {"active": False, "port": None, "error": "Biblioteca 'mido' indisponível."}
        usb_ports = self.detect_usb_pedal_ports()
        if not usb_ports:
            return {"active": False, "port": None, "error": "Nenhum pedal MIDI USB detectado no Windows."}
        port_name = usb_ports[0]
        with self._lock:
            if self._usb_in is not None and self._usb_in_name == port_name:
                return {"active": True, "port": port_name, "error": None}
            self.stop_usb_monitor()
            try:
                def _on_usb_msg(msg: Any) -> None:
                    raw = msg.bytes() if hasattr(msg, "bytes") else []
                    ev = decode_raw_midi_bytes(raw, source="USB")
                    if ev is not None:
                        self.handle_midi_event(ev, forward_to_virtual=False)

                self._usb_in = mido.open_input(port_name, callback=_on_usb_msg)
                self._usb_in_name = port_name
                self._usb_monitor_error = None
                res = {"active": True, "port": port_name, "error": None}
            except Exception as exc:
                self._usb_in = None
                self._usb_in_name = None
                self._usb_monitor_error = (
                    f"Porta USB '{port_name}' em uso por outro app (ex.: AmpliTube) ou indisponível: {exc}"
                )
                res = {"active": False, "port": port_name, "error": self._usb_monitor_error}
        self._emit_update()
        return res

    def stop_usb_monitor(self) -> None:
        with self._lock:
            if self._usb_in is not None:
                try:
                    self._usb_in.close()
                except Exception:
                    pass
            self._usb_in = None
            self._usb_in_name = None
            self._usb_monitor_error = None

    # ---------------- Ponte BLE-MIDI Nativa (`bleak` -> `loopMIDI`) ----------------

    def start_ble_bridge(self) -> dict[str, Any]:
        """Inicia o `loopMIDI` (se necessário) e conecta a ponte BLE-MIDI (WinRT MIDI ou bleak) em thread dedicada."""
        if not WINRT_MIDI_AVAILABLE and (bleak is None or BleakClient is None or BleakScanner is None):
            with self._lock:
                self._ble_status = "error"
                self._ble_error = "Bibliotecas 'winrt-Windows.Devices.Midi' / 'bleak' não instaladas."
            self._emit_update()
            return {"started": False, "error": self._ble_error}

        loopmidi_info = self.ensure_loopmidi_running(wait_s=2.5)
        with self._lock:
            out_ok, out_err = self._open_virtual_output_locked()
            if not out_ok:
                self._ble_status = "error"
                self._ble_error = out_err
                self._emit_update()
                return {"started": False, "loopmidi": loopmidi_info, "error": out_err}

            if self._ble_thread is not None and self._ble_thread.is_alive():
                return {"started": True, "loopmidi": loopmidi_info, "error": None}

            self._ble_stop_event.clear()
            self._ble_status = "scanning"
            self._ble_error = None
            self._ble_thread = threading.Thread(
                target=self._ble_thread_main,
                name="mvave-ble-midi-bridge",
                daemon=True,
            )
            self._ble_thread.start()

        self._emit_update()
        return {"started": True, "loopmidi": loopmidi_info, "error": None}

    def stop_ble_bridge(self) -> dict[str, Any]:
        """Desconecta a ponte BLE-MIDI e fecha a porta virtual de saída com segurança."""
        self._ble_stop_event.set()
        with self._lock:
            loop = self._ble_loop
            t = self._ble_thread
        if loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(lambda: None)
            except Exception:
                pass
        if t is not None and t.is_alive():
            t.join(timeout=3.0)
        with self._lock:
            self._ble_thread = None
            self._ble_loop = None
            self._ble_status = "disconnected"
            self._ble_device_name = None
            self._ble_device_address = None
            self._ble_error = None
            self._close_virtual_output_locked()
        self._emit_update()
        return {"stopped": True}

    def _ble_thread_main(self) -> None:
        # Obrigatório no Windows: WinRT MidiInPort exige apartamento COM MTA nesta thread
        if WINRT_MIDI_AVAILABLE and init_apartment is not None and ApartmentType is not None:
            try:
                init_apartment(ApartmentType.MULTI_THREADED)
            except OSError:
                pass

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        with self._lock:
            self._ble_loop = loop
        try:
            loop.run_until_complete(self._ble_bridge_loop())
        except Exception as exc:
            with self._lock:
                self._ble_status = "error"
                self._ble_error = f"Erro interno na ponte BLE-MIDI: {exc}"
            self._emit_update()
        finally:
            try:
                loop.close()
            except Exception:
                pass
            with self._lock:
                self._ble_loop = None

    async def _find_winrt_ble_midi_port(self):
        """Localiza portas BLE-MIDI pareadas/conectadas expostas pelo driver WinRT MIDI do Windows."""
        if not WINRT_MIDI_AVAILABLE or WinRtMidiInPort is None or WinRtDeviceInformation is None:
            return None
        name_filter = str(self._config.get("device_name_filter") or "").strip().lower()
        selector = WinRtMidiInPort.get_device_selector()
        infos = await WinRtDeviceInformation.find_all_async_aqs_filter(selector)
        fallback_ble = None
        for info in infos:
            name_low = str(getattr(info, "name", "") or "").lower()
            id_low = str(getattr(info, "id", "") or "").lower()
            is_ble_port = ("bluetooth midi" in name_low) or (".ble" in id_low)
            if not is_ble_port:
                continue
            if any(h in name_low for h in PEDAL_NAME_HINTS) or (name_filter and name_filter in name_low):
                return info
            if fallback_ble is None:
                fallback_ble = info
        return fallback_ble

    async def _run_winrt_midi_session(self, info: Any) -> bool:
        """Mantém sessão ativa na porta WinRT BLE-MIDI (ex.: 'FootCtrl (Bluetooth MIDI IN)') -> loopMIDI."""
        dev_name = str(getattr(info, "name", "") or "M-Vave Chocolate")
        dev_id = str(getattr(info, "id", "") or "")
        with self._lock:
            self._ble_status = "connecting"
            self._ble_device_name = dev_name
            self._ble_device_address = "WinRT BLE-MIDI"
        self._emit_update()

        port = await WinRtMidiInPort.from_id_async(dev_id)
        if port is None:
            return False

        def _on_winrt_message(_sender: Any, args: Any) -> None:
            try:
                msg = args.message
                raw = bytes(msg.raw_data)
                ev = decode_raw_midi_bytes(raw, source="BLE")
                if ev is not None:
                    self.handle_midi_event(ev, forward_to_virtual=True)
            except Exception:
                pass

        token = port.add_message_received(_on_winrt_message)
        with self._lock:
            self._ble_status = "connected"
            self._ble_error = None
        self._emit_update()

        try:
            selector = WinRtMidiInPort.get_device_selector()
            ticks = 0
            while not self._ble_stop_event.is_set():
                await asyncio.sleep(0.25)
                ticks += 1
                # A cada ~2s verifica se o dispositivo BLE ainda está ativo no Windows
                if ticks >= 8:
                    ticks = 0
                    try:
                        infos = await WinRtDeviceInformation.find_all_async_aqs_filter(selector)
                        still_present = any(str(getattr(i, "id", "")) == dev_id for i in infos)
                        if not still_present:
                            break
                    except Exception:
                        pass
        finally:
            try:
                port.remove_message_received(token)
            except Exception:
                pass
            try:
                port.close()
            except Exception:
                pass

        return True

    async def _scan_for_chocolate(self, timeout_s: float = 5.0):
        """Fallback: escaneia dispositivos BLE anunciando serviço BLE-MIDI (não pareados no Windows)."""
        if BleakScanner is None:
            return None
        preferred_addr = str(self._config.get("preferred_ble_address") or "").strip().lower()
        name_filter = str(self._config.get("device_name_filter") or "").strip().lower()

        discovered = await BleakScanner.discover(timeout=timeout_s, return_adv=True)
        best_match = None

        for _addr, (dev, adv) in discovered.items():
            addr_low = str(getattr(dev, "address", "") or "").lower()
            name_low = str(getattr(dev, "name", "") or getattr(adv, "local_name", "") or "").lower()
            uuids = [str(u).lower() for u in (getattr(adv, "service_uuids", None) or [])]

            if preferred_addr and addr_low == preferred_addr:
                return dev
            if BLE_MIDI_SERVICE_UUID in uuids:
                best_match = dev
                if any(h in name_low for h in PEDAL_NAME_HINTS) or (name_filter and name_filter in name_low):
                    return dev
            elif any(h in name_low for h in PEDAL_NAME_HINTS) or (name_filter and name_filter in name_low):
                if best_match is None:
                    best_match = dev

        return best_match

    async def _ble_bridge_loop(self) -> None:
        while not self._ble_stop_event.is_set():
            with self._lock:
                self._ble_status = "scanning"
                self._ble_error = None
            self._emit_update()

            # 1) Caminho principal no Windows: WinRT MIDI nativo (funciona imediatamente p/ FootCtrl pareado!)
            winrt_info = None
            if WINRT_MIDI_AVAILABLE:
                try:
                    winrt_info = await self._find_winrt_ble_midi_port()
                except Exception as exc:
                    with self._lock:
                        self._ble_error = f"Aviso WinRT MIDI: {exc}"

            if self._ble_stop_event.is_set():
                break

            if winrt_info is not None:
                try:
                    await self._run_winrt_midi_session(winrt_info)
                except Exception as exc:
                    with self._lock:
                        self._ble_status = "error"
                        self._ble_error = f"Falha na sessão WinRT BLE-MIDI: {exc}"
                    self._emit_update()

                if self._ble_stop_event.is_set():
                    break
                with self._lock:
                    if self._ble_status == "connected":
                        self._ble_status = "disconnected"
                self._emit_update()
                if not bool(self._config.get("auto_reconnect", True)):
                    break
                for _ in range(20):
                    if self._ble_stop_event.is_set():
                        return
                    await asyncio.sleep(0.1)
                continue

            # 2) Fallback: scan BLE via bleak para pedais anunciando livremente (não pareados no Windows)
            try:
                device = await self._scan_for_chocolate(timeout_s=4.0)
            except Exception as exc:
                with self._lock:
                    self._ble_status = "error"
                    self._ble_error = f"Falha ao escanear Bluetooth (verifique se o BT está ligado): {exc}"
                self._emit_update()
                if not bool(self._config.get("auto_reconnect", True)):
                    break
                for _ in range(30):
                    if self._ble_stop_event.is_set():
                        return
                    await asyncio.sleep(0.1)
                continue

            if self._ble_stop_event.is_set():
                break

            if device is None:
                if not bool(self._config.get("auto_reconnect", True)):
                    with self._lock:
                        self._ble_status = "disconnected"
                        self._ble_error = "M-Vave Chocolate não encontrado via Bluetooth. Ligue o pedal (ou pareie como FootCtrl no Windows) e tente novamente."
                    self._emit_update()
                    break
                for _ in range(15):
                    if self._ble_stop_event.is_set():
                        return
                    await asyncio.sleep(0.1)
                continue

            dev_name = str(getattr(device, "name", "") or "M-Vave Chocolate")
            dev_addr = str(getattr(device, "address", "") or "")
            with self._lock:
                self._ble_status = "connecting"
                self._ble_device_name = dev_name
                self._ble_device_address = dev_addr
            self._emit_update()

            disconnected_ev = asyncio.Event()

            def _on_ble_disconnected(_client: Any) -> None:
                disconnected_ev.set()

            def _on_midi_notify(_sender: Any, payload: bytearray) -> None:
                events = parse_ble_midi_packet(payload, source="BLE")
                for ev in events:
                    self.handle_midi_event(ev, forward_to_virtual=True)

            try:
                async with BleakClient(device, disconnected_callback=_on_ble_disconnected, timeout=10.0) as client:
                    await client.start_notify(BLE_MIDI_CHAR_UUID, _on_midi_notify)
                    with self._lock:
                        self._ble_status = "connected"
                        self._ble_error = None
                        if dev_addr and self._config.get("preferred_ble_address") != dev_addr:
                            self._config["preferred_ble_address"] = dev_addr
                            self._write_config_file(self._config)
                    self._emit_update()

                    while not self._ble_stop_event.is_set() and not disconnected_ev.is_set() and client.is_connected:
                        await asyncio.sleep(0.25)

                    try:
                        if client.is_connected:
                            await client.stop_notify(BLE_MIDI_CHAR_UUID)
                    except Exception:
                        pass
            except Exception as exc:
                with self._lock:
                    self._ble_status = "error"
                    self._ble_error = f"Falha na conexão BLE com {dev_name}: {exc}"
                self._emit_update()

            if self._ble_stop_event.is_set():
                break

            with self._lock:
                if self._ble_status == "connected":
                    self._ble_status = "disconnected"
            self._emit_update()

            if not bool(self._config.get("auto_reconnect", True)):
                break

            for _ in range(25):
                if self._ble_stop_event.is_set():
                    return
                await asyncio.sleep(0.1)

        with self._lock:
            if self._ble_stop_event.is_set():
                self._ble_status = "disconnected"

    # ---------------- Interface BaseProvider ----------------

    def connect(self) -> bool:
        """Detecção não bloqueante no boot (verifica USB e portas MIDI sem travar o startup)."""
        return len(self.detect_usb_pedal_ports()) > 0 or self._ble_status == "connected"

    def get_status(self) -> ProviderStatus:
        output_ports = self.list_output_ports()
        input_ports = self.list_input_ports()
        usb_ports = self.detect_usb_pedal_ports()
        loopmidi_running = is_process_running("loopMIDI.exe")
        loopmidi_exe = find_loopmidi_executable(str(self._config.get("loopmidi_path") or ""))
        cubesuite_exe = find_cubesuite_executable(str(self._config.get("cubesuite_path") or ""))
        virtual_port_found = self._find_virtual_output_port_name()

        with self._lock:
            ble_connected = self._ble_status == "connected"
            usb_connected = len(usb_ports) > 0
            connected = ble_connected or usb_connected
            if ble_connected and usb_connected:
                conn_type = "ble+usb"
            elif ble_connected:
                conn_type = "ble-midi"
            elif usb_connected:
                conn_type = "usb-midi"
            else:
                conn_type = "disconnected"

            state = {
                "ble_status": self._ble_status,
                "ble_connected": ble_connected,
                "ble_device_name": self._ble_device_name,
                "ble_device_address": self._ble_device_address,
                "ble_error": self._ble_error,
                "bleak_available": bleak is not None,
                "mido_available": mido is not None,
                "virtual_port_configured": self._config.get("virtual_port", "loopMIDI Port"),
                "virtual_port_active": self._midi_out_name or virtual_port_found,
                "virtual_port_open": self._midi_out is not None,
                "forwarded_count": self._forwarded_count,
                "loopmidi_running": loopmidi_running,
                "loopmidi_exe": str(loopmidi_exe) if loopmidi_exe else None,
                "cubesuite_exe": str(cubesuite_exe) if cubesuite_exe else None,
                "usb_connected": usb_connected,
                "usb_ports": usb_ports,
                "usb_monitor_active": self._usb_in is not None,
                "usb_monitor_port": self._usb_in_name,
                "usb_monitor_error": self._usb_monitor_error,
                "output_ports": output_ports,
                "input_ports": input_ports,
                "last_event": deepcopy(self._last_event),
                "event_log": list(self._event_log),
                "capturing_slot_id": self._capturing_slot_id,
                "config": deepcopy(self._config),
            }
            err = self._ble_error

        return ProviderStatus(
            provider_id=self.provider_id,
            name=self.display_name,
            connected=connected,
            connection_type=conn_type,
            state=state,
            error=err,
        )

    def set_state(self, payload: dict[str, Any]) -> bool:
        action = str(payload.get("action") or "").strip().lower()
        if action == "start_ble":
            return bool(self.start_ble_bridge().get("started"))
        if action == "stop_ble":
            self.stop_ble_bridge()
            return True
        if action == "start_usb_monitor":
            return bool(self.start_usb_monitor().get("active"))
        if action == "stop_usb_monitor":
            self.stop_usb_monitor()
            self._emit_update()
            return True
        if action == "clear_log":
            self.clear_log()
            return True
        if "config" in payload and isinstance(payload["config"], dict):
            self.update_config(payload["config"])
            return True
        return True

    def disconnect(self) -> None:
        self.stop_usb_monitor()
        self.stop_ble_bridge()
