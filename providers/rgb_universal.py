"""Provider Universal de Periféricos RGB (OpenRGB SDK + Contingência HID).

Recursos:
- Consulta dinamicamente `device.modes` via `openrgb-python` ao conectar em `127.0.0.1:6742`,
  expondo o nome real de cada modo, índice (`id`), flags (`has_speed`, `has_brightness`,
  `has_direction`, `has_color`, `has_random_color`, `color_mode`) e limites exatos
  (`speed_min`..`speed_max`, `brightness_min`..`brightness_max`).
- Atualiza `mode.colors` e `device.colors` antes/junto de `device.set_mode(...)`, garantindo
  aplicação imediata de cor em modos como *Breathing*, *Full Lighted*, *Reactive*, *Flash*, etc.
- Fallback totalmente seguro caso o servidor OpenRGB não esteja aberto, além de suporte
  a contingência HID via `hidapi`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import socket
import threading
from typing import Any

from dotenv import load_dotenv

try:
    from openrgb import OpenRGBClient
    from openrgb.utils import ModeColors, ModeFlags, RGBColor
except ImportError:  # pragma: no cover
    OpenRGBClient = None
    ModeColors = None
    ModeFlags = None
    RGBColor = None

try:
    import hid
except ImportError:  # pragma: no cover
    hid = None

from .base import BaseProvider, ProviderStatus

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DEVICES_FILE = DEFAULT_ROOT / "config" / "devices.json"
DEFAULT_ENV_FILE = DEFAULT_ROOT / ".env"

# Bitmasks oficiais do OpenRGB (espelham openrgb.utils.ModeFlags)
FLAG_HAS_SPEED = 1
FLAG_HAS_DIRECTION_LR = 2
FLAG_HAS_DIRECTION_UD = 4
FLAG_HAS_DIRECTION_HV = 8
FLAG_HAS_BRIGHTNESS = 16
FLAG_HAS_PER_LED_COLOR = 32
FLAG_HAS_MODE_SPECIFIC_COLOR = 64
FLAG_HAS_RANDOM_COLOR = 128

# Sinônimos comuns entre diferentes fabricantes no OpenRGB (inclui Redragon M808 Storm)
EFFECT_ALIASES: dict[str, tuple[str, ...]] = {
    "static": ("full lighted", "static", "direct", "custom", "solid"),
    "breathing": ("breathing", "breathe", "pulse", "fade"),
    "wave": ("wave", "rainbow wave", "color wave", "rainbow"),
    "rainbow": ("rainbow", "rainbow wave", "spectrum cycle", "spectrum"),
    "spectrum": ("spectrum cycle", "spectrum", "rainbow", "color cycle"),
    "reactive": ("reactive", "go without trace", "interactive", "ripple", "keypress"),
    "flash": ("flash", "strobe", "blink"),
    "off": ("off", "none"),
}


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def parse_rgb(color: str | tuple[int, int, int] | list[int]) -> tuple[int, int, int]:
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


def _rgb_obj_to_hex(color_obj: Any) -> str:
    r = int(getattr(color_obj, "red", 0))
    g = int(getattr(color_obj, "green", 0))
    b = int(getattr(color_obj, "blue", 0))
    return f"#{r:02x}{g:02x}{b:02x}"


def _flags_int(flags: Any) -> int:
    if flags is None:
        return 0
    if hasattr(flags, "value"):
        return int(flags.value)
    return int(flags)


def _color_mode_name(cm: Any) -> str:
    if cm is None:
        return "NONE"
    if hasattr(cm, "name"):
        return str(cm.name)
    return str(cm)


def serialize_openrgb_mode(mode: Any, fallback_id: int) -> dict[str, Any]:
    """Serializa um objeto `ModeData` do `openrgb-python` com flags, limites e cores atuais."""
    flags = _flags_int(getattr(mode, "flags", 0))
    has_speed = bool(flags & FLAG_HAS_SPEED)
    has_brightness = bool(flags & FLAG_HAS_BRIGHTNESS)
    has_direction = bool(flags & (FLAG_HAS_DIRECTION_LR | FLAG_HAS_DIRECTION_UD | FLAG_HAS_DIRECTION_HV))
    has_per_led = bool(flags & FLAG_HAS_PER_LED_COLOR)
    has_mode_specific = bool(flags & FLAG_HAS_MODE_SPECIFIC_COLOR)
    has_random = bool(flags & FLAG_HAS_RANDOM_COLOR)

    raw_colors = getattr(mode, "colors", None) or []
    mode_id = getattr(mode, "id", None)
    return {
        "id": int(mode_id) if mode_id is not None else fallback_id,
        "name": str(getattr(mode, "name", f"Mode {fallback_id}")),
        "has_speed": has_speed,
        "has_brightness": has_brightness,
        "has_direction": has_direction,
        "has_per_led_color": has_per_led,
        "has_mode_specific_color": has_mode_specific,
        "has_random_color": has_random,
        "has_color": has_per_led or has_mode_specific,
        "color_mode": _color_mode_name(getattr(mode, "color_mode", None)),
        "speed_min": getattr(mode, "speed_min", None),
        "speed_max": getattr(mode, "speed_max", None),
        "speed": getattr(mode, "speed", None),
        "brightness_min": getattr(mode, "brightness_min", None),
        "brightness_max": getattr(mode, "brightness_max", None),
        "brightness": getattr(mode, "brightness", None),
        "colors_min": getattr(mode, "colors_min", None),
        "colors_max": getattr(mode, "colors_max", None),
        "colors": [_rgb_obj_to_hex(c) for c in raw_colors],
    }


def clamp_to_mode_bounds(raw_value: int, bound_min: int | None, bound_max: int | None) -> int:
    """Clampa um valor inteiro respeitando faixas normais (0..4) e invertidas (5..0)."""
    if bound_min is None or bound_max is None:
        return int(raw_value)
    lo = min(int(bound_min), int(bound_max))
    hi = max(int(bound_min), int(bound_max))
    return int(_clamp(raw_value, lo, hi))


def pct_to_mode_bounds(pct: int, bound_min: int | None, bound_max: int | None) -> int | None:
    """Mapeia 0..100% para `[bound_min..bound_max]` preservando a direção (normal ou invertida)."""
    if bound_min is None or bound_max is None:
        return None
    b_min = int(bound_min)
    b_max = int(bound_max)
    if b_min == b_max:
        return b_min
    ratio = _clamp(pct, 0, 100) / 100.0
    return int(round(b_min + (b_max - b_min) * ratio))


def match_openrgb_mode(
    available_modes: list[Any],
    requested_effect: str | int | None,
    *,
    mode_id: int | None = None,
) -> Any | None:
    """Encontra o modo OpenRGB por `mode_id`, nome exato ou alias compatível."""
    if mode_id is not None:
        for idx, mode in enumerate(available_modes):
            mid = getattr(mode, "id", idx)
            if mid == mode_id or idx == mode_id:
                return mode

    if requested_effect is None:
        return None
    if isinstance(requested_effect, int):
        return match_openrgb_mode(available_modes, None, mode_id=requested_effect)

    target = str(requested_effect).strip().lower()
    if not target:
        return None

    # 1) Match exato pelo nome real do modo no dispositivo (ex.: "Full Lighted", "Go Without Trace")
    for mode in available_modes:
        if str(getattr(mode, "name", "")).strip().lower() == target:
            return mode

    # 2) Match exato por aliases conhecidos
    candidates = EFFECT_ALIASES.get(target, (target,))
    for alias in candidates:
        for mode in available_modes:
            if str(getattr(mode, "name", "")).strip().lower() == alias:
                return mode

    # 3) Match por substring
    for alias in candidates:
        for mode in available_modes:
            if alias in str(getattr(mode, "name", "")).strip().lower():
                return mode

    return None


def build_hid_packet_from_template(
    template: list[int | str],
    *,
    r: int,
    g: int,
    b: int,
    brightness: int,
    report_length: int = 64,
) -> bytes:
    """Preenche um template JSON de pacote HID com placeholders `{r}`, `{g}`, `{b}`, `{brightness}`."""
    replacements = {
        "{r}": int(_clamp(r, 0, 255)),
        "{g}": int(_clamp(g, 0, 255)),
        "{b}": int(_clamp(b, 0, 255)),
        "{brightness}": int(_clamp(round(brightness * 2.55), 0, 255)),
    }
    raw: list[int] = []
    for item in template:
        if isinstance(item, str):
            token = item.strip().lower()
            if token in replacements:
                raw.append(replacements[token])
            elif token.startswith("0x"):
                raw.append(int(token, 16) & 0xFF)
            else:
                raw.append(int(token) & 0xFF)
        else:
            raw.append(int(item) & 0xFF)

    if report_length > len(raw):
        raw.extend([0] * (report_length - len(raw)))
    return bytes(raw[:report_length] if report_length > 0 else raw)


@dataclass
class RGBUniversalConfig:
    openrgb_host: str = "127.0.0.1"
    openrgb_port: int = 6742
    connect_timeout: float = 1.0
    hid_fallbacks: list[dict[str, Any]] = field(default_factory=list)


def load_rgb_config(
    devices_file: Path = DEFAULT_DEVICES_FILE,
    env_file: Path = DEFAULT_ENV_FILE,
) -> RGBUniversalConfig:
    if env_file.exists():
        load_dotenv(env_file, override=False)

    cfg = RGBUniversalConfig(
        openrgb_host=os.getenv("OPENRGB_HOST", "127.0.0.1").strip() or "127.0.0.1",
        openrgb_port=int(os.getenv("OPENRGB_PORT", "6742") or 6742),
    )

    if devices_file.exists():
        try:
            raw = json.loads(devices_file.read_text(encoding="utf-8"))
            rgb_cfg = raw.get("rgb_universal") or {}
            if rgb_cfg.get("openrgb_host"):
                cfg.openrgb_host = str(rgb_cfg["openrgb_host"]).strip()
            if rgb_cfg.get("openrgb_port"):
                cfg.openrgb_port = int(rgb_cfg["openrgb_port"])
            if isinstance(rgb_cfg.get("hid_fallbacks"), list):
                cfg.hid_fallbacks = list(rgb_cfg["hid_fallbacks"])
        except Exception:
            pass

    return cfg


def _is_tcp_port_open(host: str, port: int, timeout: float = 0.8) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


class RGBUniversalProvider(BaseProvider):
    """Provider universal para periféricos RGB via OpenRGB SDK + fallback HID."""

    provider_id = "rgb_universal"
    display_name = "Periféricos RGB"

    def __init__(
        self,
        config: RGBUniversalConfig | None = None,
        *,
        devices_file: Path = DEFAULT_DEVICES_FILE,
        env_file: Path = DEFAULT_ENV_FILE,
    ) -> None:
        self._config = config or load_rgb_config(devices_file=devices_file, env_file=env_file)
        self._lock = threading.RLock()
        self._client: Any = None
        self._openrgb_connected: bool = False
        self._hid_devices: list[dict[str, Any]] = []
        self._last_error: str | None = None

        self._state: dict[str, Any] = {
            "power": True,
            "mode": "static",
            "mode_id": None,
            "color_hex": "#3291ff",
            "brightness": 100,  # 0..100 (usado como fallback/cenas)
            "speed": 50,        # 0..100 (usado como fallback/cenas)
            "random_color": False,
        }

    def connect(self) -> bool:
        with self._lock:
            openrgb_ok = self._connect_openrgb()
            hid_ok = self._scan_hid_fallbacks()
            if openrgb_ok or hid_ok:
                if openrgb_ok:
                    self._last_error = None
                return True
            return False

    def _connect_openrgb(self) -> bool:
        self._close_openrgb()
        if OpenRGBClient is None:
            self._last_error = "Biblioteca 'openrgb-python' não instalada."
            return False

        host = self._config.openrgb_host
        port = self._config.openrgb_port
        if not _is_tcp_port_open(host, port, timeout=self._config.connect_timeout):
            self._last_error = (
                f"Servidor OpenRGB não detectado em {host}:{port}. "
                "Abra o OpenRGB com o SDK Server ativo (ex.: openrgb --server --startminimized)."
            )
            return False

        try:
            self._client = OpenRGBClient(address=host, port=port, name="Setup Hub")
            self._openrgb_connected = True
            self._last_error = None
            return True
        except Exception as exc:
            self._client = None
            self._openrgb_connected = False
            self._last_error = f"Falha ao conectar no OpenRGB SDK ({host}:{port}): {exc}"
            return False

    def _close_openrgb(self) -> None:
        if self._client is not None:
            try:
                self._client.disconnect()
            except Exception:
                pass
        self._client = None
        self._openrgb_connected = False

    def _scan_hid_fallbacks(self) -> bool:
        self._hid_devices = []
        if hid is None or not self._config.hid_fallbacks:
            return False

        try:
            enumerated = hid.enumerate()
        except Exception:
            return False

        for spec in self._config.hid_fallbacks:
            vid = int(str(spec.get("vid", "0")), 0)
            pid = int(str(spec.get("pid", "0")), 0)
            usage_page = spec.get("usage_page")
            usage = spec.get("usage")

            for info in enumerated:
                if info.get("vendor_id") != vid or info.get("product_id") != pid:
                    continue
                if usage_page is not None and info.get("usage_page") != int(str(usage_page), 0):
                    continue
                if usage is not None and info.get("usage") != int(str(usage), 0):
                    continue
                self._hid_devices.append({"spec": spec, "info": info})
                break

        return len(self._hid_devices) > 0

    @staticmethod
    def list_hid_devices(limit: int = 30) -> list[dict[str, Any]]:
        if hid is None:
            return []
        seen: set[tuple[int, int, int, int]] = set()
        results: list[dict[str, Any]] = []
        for info in hid.enumerate():
            key = (
                int(info.get("vendor_id", 0)),
                int(info.get("product_id", 0)),
                int(info.get("usage_page", 0)),
                int(info.get("usage", 0)),
            )
            if key in seen:
                continue
            seen.add(key)
            results.append(
                {
                    "vid": f"0x{key[0]:04X}",
                    "pid": f"0x{key[1]:04X}",
                    "usage_page": f"0x{key[2]:04X}",
                    "usage": f"0x{key[3]:04X}",
                    "manufacturer": info.get("manufacturer_string") or "",
                    "product": info.get("product_string") or "",
                }
            )
            if len(results) >= limit:
                break
        return results

    def _describe_openrgb_devices(self) -> list[dict[str, Any]]:
        if not self._openrgb_connected or self._client is None:
            return []
        devices_out: list[dict[str, Any]] = []
        try:
            self._client.update()
            for idx, dev in enumerate(self._client.devices):
                modes_raw = list(getattr(dev, "modes", []))
                modes_meta = [serialize_openrgb_mode(m, i) for i, m in enumerate(modes_raw)]
                active_idx = int(getattr(dev, "active_mode", 0))
                active_meta = modes_meta[active_idx] if 0 <= active_idx < len(modes_meta) else None

                # Determina cor atual exibida no dispositivo (mode.colors ou device.colors)
                current_hex = self._state["color_hex"]
                if active_meta and active_meta.get("colors"):
                    current_hex = active_meta["colors"][0]
                elif getattr(dev, "colors", None):
                    current_hex = _rgb_obj_to_hex(dev.colors[0])

                devices_out.append(
                    {
                        "index": idx,
                        "name": dev.name,
                        "type": str(getattr(dev.type, "name", dev.type)),
                        "leds": len(getattr(dev, "leds", [])),
                        "active_mode_id": active_meta["id"] if active_meta else active_idx,
                        "active_mode": active_meta["name"] if active_meta else "",
                        "active_mode_meta": active_meta,
                        "color_hex": current_hex,
                        "modes": [m["name"] for m in modes_meta],
                        "modes_meta": modes_meta,
                        "source": "openrgb",
                    }
                )
        except Exception as exc:
            self._close_openrgb()
            self._last_error = f"Conexão com OpenRGB perdida: {exc}"
            return []
        return devices_out

    def get_status(self) -> ProviderStatus:
        with self._lock:
            openrgb_devices = self._describe_openrgb_devices()
            hid_summaries = [
                {
                    "name": d["spec"].get("name") or d["info"].get("product_string") or "HID RGB",
                    "type": d["spec"].get("type", "HID"),
                    "vid": f"0x{d['info'].get('vendor_id', 0):04X}",
                    "pid": f"0x{d['info'].get('product_id', 0):04X}",
                    "source": "hid_fallback",
                }
                for d in self._hid_devices
            ]
            all_devices = openrgb_devices + hid_summaries
            connected = self._openrgb_connected or len(hid_summaries) > 0

            if self._openrgb_connected and hid_summaries:
                conn_type = "openrgb+hid"
            elif self._openrgb_connected:
                conn_type = "openrgb"
            elif hid_summaries:
                conn_type = "hid_fallback"
            else:
                conn_type = "disconnected"

            primary = openrgb_devices[0] if openrgb_devices else None
            primary_mode = primary["active_mode"] if primary else self._state["mode"]
            primary_mode_id = primary["active_mode_id"] if primary else self._state["mode_id"]

            return ProviderStatus(
                provider_id=self.provider_id,
                name=self.display_name,
                connected=connected,
                connection_type=conn_type,
                state={
                    **self._state,
                    "mode": primary_mode,
                    "mode_id": primary_mode_id,
                    "power": False if str(primary_mode).strip().lower() == "off" else self._state["power"],
                    "openrgb_endpoint": f"{self._config.openrgb_host}:{self._config.openrgb_port}",
                    "devices": all_devices,
                    "device_count": len(all_devices),
                    "available_effects": list(EFFECT_ALIASES.keys()),
                },
                error=self._last_error,
            )

    def set_state(self, payload: dict[str, Any]) -> bool:
        """Aplica modo real (por `mode_id` ou `mode`), cor RGB, brilho e velocidade exatos no OpenRGB.

        Exemplos:
            {"power": False}
            {"device_index": 0, "mode_id": 0, "color": "#ff0000", "brightness_raw": 4, "speed_raw": 2}
            {"mode": "Full Lighted", "color": "#3291ff"}
            {"mode": "Breathing", "color": "#00ff88", "speed_raw": 3, "brightness_raw": 4}
            {"power": True, "mode": "wave", "speed": 70, "brightness": 100}  # compatível com Cenas
        """
        with self._lock:
            if not self._openrgb_connected and not self._hid_devices:
                if not self.connect():
                    return False

            power = bool(payload.get("power", self._state["power"]))
            requested_mode = payload.get("mode")
            requested_mode_id = payload.get("mode_id")
            if isinstance(requested_mode, str) and requested_mode.strip().lower() == "off":
                power = False

            rgb = parse_rgb(payload.get("color", self._state["color_hex"]))
            color_hex = "#{:02x}{:02x}{:02x}".format(*rgb)

            brightness_pct = int(_clamp(payload.get("brightness", self._state["brightness"]), 0, 100))
            speed_pct = int(_clamp(payload.get("speed", self._state["speed"]), 0, 100))
            brightness_raw = payload.get("brightness_raw")
            speed_raw = payload.get("speed_raw")
            random_color = payload.get("random_color")
            color_changed = "color" in payload

            device_index = payload.get("device_index")
            any_ok = False

            if self._openrgb_connected and self._client is not None:
                any_ok = (
                    self._apply_openrgb(
                        power=power,
                        requested_mode=requested_mode,
                        requested_mode_id=int(requested_mode_id) if requested_mode_id is not None else None,
                        rgb=rgb,
                        brightness_pct=brightness_pct,
                        speed_pct=speed_pct,
                        brightness_raw=int(brightness_raw) if brightness_raw is not None else None,
                        speed_raw=int(speed_raw) if speed_raw is not None else None,
                        has_brightness_param=("brightness" in payload or brightness_raw is not None),
                        has_speed_param=("speed" in payload or speed_raw is not None),
                        color_changed=color_changed,
                        random_color=bool(random_color) if random_color is not None else None,
                        device_index=int(device_index) if device_index is not None else None,
                    )
                    or any_ok
                )

            if self._hid_devices:
                any_ok = (
                    self._apply_hid_fallbacks(power=power, rgb=rgb, brightness=brightness_pct)
                    or any_ok
                )

            if any_ok or (self._openrgb_connected and len(getattr(self._client, "devices", [])) == 0):
                self._state.update(
                    {
                        "power": power,
                        "mode": "Off" if not power else (str(requested_mode) if requested_mode is not None else self._state["mode"]),
                        "mode_id": int(requested_mode_id) if requested_mode_id is not None else self._state["mode_id"],
                        "color_hex": color_hex,
                        "brightness": brightness_pct,
                        "speed": speed_pct,
                        "random_color": bool(random_color) if random_color is not None else self._state["random_color"],
                    }
                )
            return any_ok

    def _apply_openrgb(
        self,
        *,
        power: bool,
        requested_mode: str | int | None,
        requested_mode_id: int | None,
        rgb: tuple[int, int, int],
        brightness_pct: int,
        speed_pct: int,
        brightness_raw: int | None,
        speed_raw: int | None,
        has_brightness_param: bool,
        has_speed_param: bool,
        color_changed: bool,
        random_color: bool | None,
        device_index: int | None,
    ) -> bool:
        assert self._client is not None and RGBColor is not None
        try:
            devices = list(self._client.devices)
            if not devices:
                self._last_error = "OpenRGB conectado, mas nenhum dispositivo RGB foi detectado."
                return False

            targets = devices
            if device_index is not None:
                if device_index < 0 or device_index >= len(devices):
                    raise ValueError(f"Índice de dispositivo RGB inválido: {device_index}")
                targets = [devices[device_index]]

            applied_any = False
            for dev in targets:
                modes = list(getattr(dev, "modes", []))
                if not power:
                    off_mode = match_openrgb_mode(modes, "off")
                    if off_mode is not None:
                        dev.set_mode(off_mode)
                    else:
                        dev.set_color(RGBColor(0, 0, 0))
                    applied_any = True
                    continue

                # Resolve modo alvo: explícito (mode_id / mode) ou o modo atualmente ativo no dispositivo
                if requested_mode_id is not None or requested_mode is not None:
                    matched_mode = match_openrgb_mode(modes, requested_mode, mode_id=requested_mode_id)
                else:
                    active_idx = int(getattr(dev, "active_mode", 0))
                    matched_mode = modes[active_idx] if 0 <= active_idx < len(modes) else None

                if matched_mode is None:
                    # Se o modo pedido não existir, mantém o ativo e aplica cor se possível
                    active_idx = int(getattr(dev, "active_mode", 0))
                    matched_mode = modes[active_idx] if 0 <= active_idx < len(modes) else None

                if matched_mode is not None:
                    flags = _flags_int(getattr(matched_mode, "flags", 0))
                    has_speed = bool(flags & FLAG_HAS_SPEED)
                    has_brightness = bool(flags & FLAG_HAS_BRIGHTNESS)
                    has_per_led = bool(flags & FLAG_HAS_PER_LED_COLOR)
                    has_mode_specific = bool(flags & FLAG_HAS_MODE_SPECIFIC_COLOR)
                    has_random = bool(flags & FLAG_HAS_RANDOM_COLOR)

                    # 1) Velocidade na faixa exata do driver OpenRGB
                    if has_speed and has_speed_param:
                        s_min = getattr(matched_mode, "speed_min", None)
                        s_max = getattr(matched_mode, "speed_max", None)
                        if speed_raw is not None:
                            matched_mode.speed = clamp_to_mode_bounds(speed_raw, s_min, s_max)
                        else:
                            mapped_s = pct_to_mode_bounds(speed_pct, s_min, s_max)
                            if mapped_s is not None:
                                matched_mode.speed = mapped_s

                    # 2) Brilho na faixa exata do driver OpenRGB
                    if has_brightness and has_brightness_param:
                        b_min = getattr(matched_mode, "brightness_min", None)
                        b_max = getattr(matched_mode, "brightness_max", None)
                        if brightness_raw is not None:
                            matched_mode.brightness = clamp_to_mode_bounds(brightness_raw, b_min, b_max)
                        else:
                            mapped_b = pct_to_mode_bounds(brightness_pct, b_min, b_max)
                            if mapped_b is not None:
                                matched_mode.brightness = mapped_b

                    # 3) Cor: atualiza tanto mode.colors quanto device.colors ANTES de set_mode(...)
                    #    Se o dispositivo não tiver brilho nativo no modo, escala RGB por brightness_pct
                    eff_rgb = rgb if has_brightness else scale_rgb(rgb, brightness_pct)
                    rgb_obj = RGBColor(eff_rgb[0], eff_rgb[1], eff_rgb[2])

                    if random_color is True and has_random and ModeColors is not None:
                        matched_mode.color_mode = ModeColors.RANDOM
                    elif has_mode_specific or has_per_led:
                        if color_changed or random_color is False:
                            if has_mode_specific and ModeColors is not None:
                                matched_mode.color_mode = ModeColors.MODE_SPECIFIC
                            elif has_per_led and ModeColors is not None:
                                matched_mode.color_mode = ModeColors.PER_LED

                        # Preenche mode.colors quando o modo usa cor específica (Breathing, Full Lighted, Reactive, etc.)
                        if has_mode_specific:
                            cur_colors = list(getattr(matched_mode, "colors", None) or [])
                            min_colors = int(getattr(matched_mode, "colors_min", 0) or 0)
                            target_len = max(1, len(cur_colors), min_colors)
                            matched_mode.colors = [RGBColor(eff_rgb[0], eff_rgb[1], eff_rgb[2]) for _ in range(target_len)]

                        # Atualiza também device.colors em memória antes de aplicar
                        if getattr(dev, "colors", None):
                            dev.colors = [RGBColor(eff_rgb[0], eff_rgb[1], eff_rgb[2]) for _ in range(len(dev.colors))]

                    # 4) Envia atualização completa do modo (mode.colors + speed + brightness + color_mode)
                    try:
                        dev.set_mode(matched_mode)
                    except TypeError:
                        dev.set_mode(matched_mode)

                    # 5) Garante atualização imediata dos LEDs via set_color quando o modo suporta cor
                    if (has_per_led or has_mode_specific) and (
                        ModeColors is None or getattr(matched_mode, "color_mode", None) != ModeColors.RANDOM
                    ):
                        try:
                            dev.set_color(rgb_obj)
                        except Exception:
                            pass
                else:
                    sr, sg, sb = scale_rgb(rgb, brightness_pct)
                    dev.set_color(RGBColor(sr, sg, sb))

                applied_any = True

            self._last_error = None
            return applied_any
        except Exception as exc:
            self._close_openrgb()
            self._last_error = f"Erro ao aplicar comando no OpenRGB: {exc}"
            return False

    def _apply_hid_fallbacks(
        self,
        *,
        power: bool,
        rgb: tuple[int, int, int],
        brightness: int,
    ) -> bool:
        if hid is None:
            return False

        sr, sg, sb = (0, 0, 0) if not power else scale_rgb(rgb, brightness)
        any_ok = False

        for entry in self._hid_devices:
            spec = entry["spec"]
            info = entry["info"]
            template = spec.get("off_template") if not power and spec.get("off_template") else spec.get("color_template")
            if not template:
                continue

            report_len = int(spec.get("report_length", 64))
            packet = build_hid_packet_from_template(
                template,
                r=sr,
                g=sg,
                b=sb,
                brightness=0 if not power else brightness,
                report_length=report_len,
            )
            dev = hid.device()
            try:
                dev.open_path(info["path"])
                if spec.get("use_feature_report"):
                    dev.send_feature_report(packet)
                else:
                    dev.write(packet)
                any_ok = True
            except Exception:
                pass
            finally:
                try:
                    dev.close()
                except Exception:
                    pass
        return any_ok

    def disconnect(self) -> None:
        with self._lock:
            self._close_openrgb()
            self._hid_devices.clear()
