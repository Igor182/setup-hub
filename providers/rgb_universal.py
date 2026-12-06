"""Provider Universal de Periféricos RGB (OpenRGB SDK + Contingência HID).

Abordagem Principal:
- Conecta-se ao SDK local do OpenRGB (127.0.0.1:6742 por padrão) via `openrgb-python`,
  reconhecendo automaticamente teclados, mouses, mousepads e demais componentes.
- Fallback totalmente seguro caso o servidor OpenRGB não esteja em execução.

Abordagem de Contingência (HID):
- Suporta dispositivos genéricos mapeados em `config/devices.json` (`rgb_universal.hid_fallbacks`)
  utilizando `hidapi` (`hid`) para envio de pacotes de cor/desligamento.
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
    from openrgb.utils import RGBColor
except ImportError:  # pragma: no cover
    OpenRGBClient = None
    RGBColor = None

try:
    import hid
except ImportError:  # pragma: no cover
    hid = None

from .base import BaseProvider, ProviderStatus

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DEVICES_FILE = DEFAULT_ROOT / "config" / "devices.json"
DEFAULT_ENV_FILE = DEFAULT_ROOT / ".env"

# Sinônimos comuns de modos entre diferentes fabricantes no OpenRGB
EFFECT_ALIASES: dict[str, tuple[str, ...]] = {
    "static": ("static", "direct", "custom", "solid"),
    "breathing": ("breathing", "breathe", "pulse", "fade"),
    "wave": ("rainbow wave", "wave", "rainbow", "color wave"),
    "rainbow": ("rainbow", "rainbow wave", "spectrum cycle", "spectrum"),
    "spectrum": ("spectrum cycle", "spectrum", "color cycle", "rainbow"),
    "reactive": ("reactive", "interactive", "ripple", "keypress"),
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


def match_openrgb_mode(available_modes: list[Any], requested_effect: str) -> Any | None:
    """Encontra o modo OpenRGB mais compatível para o efeito solicitado."""
    target = requested_effect.strip().lower()
    candidates = EFFECT_ALIASES.get(target, (target,))

    # 1) Match exato (case-insensitive)
    for alias in candidates:
        for mode in available_modes:
            if str(getattr(mode, "name", "")).strip().lower() == alias:
                return mode

    # 2) Match por substring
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
    """Pré-checagem rápida de porta TCP para evitar travamentos longos do SDK."""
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
            "color_hex": "#3291ff",
            "brightness": 100,  # 0..100
            "speed": 50,  # 0..100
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
        """Utilitário para listar dispositivos HID conectados (útil para mapear contingência JSON)."""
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
                active_mode = ""
                try:
                    active_mode = dev.modes[dev.active_mode].name
                except Exception:
                    pass
                devices_out.append(
                    {
                        "index": idx,
                        "name": dev.name,
                        "type": str(getattr(dev.type, "name", dev.type)),
                        "leds": len(getattr(dev, "leds", [])),
                        "active_mode": active_mode,
                        "modes": [m.name for m in getattr(dev, "modes", [])],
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

            return ProviderStatus(
                provider_id=self.provider_id,
                name=self.display_name,
                connected=connected,
                connection_type=conn_type,
                state={
                    **self._state,
                    "openrgb_endpoint": f"{self._config.openrgb_host}:{self._config.openrgb_port}",
                    "devices": all_devices,
                    "device_count": len(all_devices),
                    "available_effects": list(EFFECT_ALIASES.keys()),
                },
                error=self._last_error,
            )

    def set_state(self, payload: dict[str, Any]) -> bool:
        """Aplica estado RGB em todos os periféricos (ou em um `device_index` específico).

        Exemplos de payload:
            {"power": False}
            {"power": True, "mode": "static", "color": "#3291ff", "brightness": 80}
            {"power": True, "mode": "wave", "speed": 70, "brightness": 100}
            {"power": True, "mode": "breathing", "color": "#ff8800", "speed": 40, "device_index": 0}
        """
        with self._lock:
            if not self._openrgb_connected and not self._hid_devices:
                if not self.connect():
                    return False

            power = payload.get("power", self._state["power"])
            mode_name = str(payload.get("mode", self._state["mode"])).strip().lower()
            brightness = int(_clamp(payload.get("brightness", self._state["brightness"]), 0, 100))
            speed = int(_clamp(payload.get("speed", self._state["speed"]), 0, 100))

            rgb = parse_rgb(payload.get("color", self._state["color_hex"]))
            color_hex = "#{:02x}{:02x}{:02x}".format(*rgb)

            device_index = payload.get("device_index")
            any_ok = False

            if self._openrgb_connected and self._client is not None:
                any_ok = self._apply_openrgb(
                    power=bool(power),
                    mode_name=mode_name,
                    rgb=rgb,
                    brightness=brightness,
                    speed=speed,
                    device_index=device_index,
                ) or any_ok

            if self._hid_devices:
                any_ok = self._apply_hid_fallbacks(
                    power=bool(power),
                    rgb=rgb,
                    brightness=brightness,
                ) or any_ok

            if any_ok or (self._openrgb_connected and len(getattr(self._client, "devices", [])) == 0):
                self._state.update(
                    {
                        "power": bool(power),
                        "mode": "off" if not power else mode_name,
                        "color_hex": color_hex,
                        "brightness": brightness,
                        "speed": speed,
                    }
                )
            return any_ok

    def _apply_openrgb(
        self,
        *,
        power: bool,
        mode_name: str,
        rgb: tuple[int, int, int],
        brightness: int,
        speed: int,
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
                idx = int(device_index)
                if idx < 0 or idx >= len(devices):
                    raise ValueError(f"Índice de dispositivo RGB inválido: {idx}")
                targets = [devices[idx]]

            applied_any = False
            for dev in targets:
                if not power or mode_name == "off":
                    off_mode = match_openrgb_mode(dev.modes, "off")
                    if off_mode is not None:
                        dev.set_mode(off_mode)
                    else:
                        dev.set_color(RGBColor(0, 0, 0))
                    applied_any = True
                    continue

                matched_mode = match_openrgb_mode(dev.modes, mode_name)
                if matched_mode is not None:
                    try:
                        # Ajusta velocidade se o modo suportar speed_min / speed_max
                        s_min = getattr(matched_mode, "speed_min", None)
                        s_max = getattr(matched_mode, "speed_max", None)
                        if s_min is not None and s_max is not None and s_max > s_min:
                            matched_mode.speed = int(round(s_min + (s_max - s_min) * (speed / 100.0)))

                        # Ajusta brilho nativo do modo quando disponível
                        b_min = getattr(matched_mode, "brightness_min", None)
                        b_max = getattr(matched_mode, "brightness_max", None)
                        if b_min is not None and b_max is not None and b_max > b_min:
                            matched_mode.brightness = int(round(b_min + (b_max - b_min) * (brightness / 100.0)))
                    except Exception:
                        pass
                    dev.set_mode(matched_mode)

                # Para modos com cor configurável (static/breathing/reactive), aplica cor escalada
                if mode_name in ("static", "breathing", "reactive"):
                    sr, sg, sb = scale_rgb(rgb, brightness)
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
