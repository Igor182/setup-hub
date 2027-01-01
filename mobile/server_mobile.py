#!/usr/bin/env python3
"""Setup Hub Mobile — Servidor portátil de Lâmpadas Smart (Tuya LAN) para Android/Termux.

Usa exclusivamente a biblioteca padrão do Python + `tinytuya`, sem dependências pesadas.
Abre e fecha o socket TCP a cada comando (`set_socketPersistent(False)`, timeout 3s) para
não conflitar com o Setup Hub do PC e funcionar perfeitamente mesmo com o PC desligado.

Execução:
    python server_mobile.py
    python server_mobile.py --host 127.0.0.1 --port 8766
"""

from __future__ import annotations

import argparse
import colorsys
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import mimetypes
from pathlib import Path
import socketserver
import sys
import threading
from typing import Any
from urllib.parse import unquote, urlparse

try:
    import tinytuya
except ImportError:
    tinytuya = None

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DEVICES_FILE = BASE_DIR / "devices.json"
DEFAULT_SCENES_FILE = BASE_DIR / "scenes_config.json"
DEFAULT_TINYTUYA_FILE = BASE_DIR / "tinytuya.json"
DEFAULT_HTML_FILE = BASE_DIR / "index.html"
DEFAULT_MANIFEST_FILE = BASE_DIR / "manifest.json"
DEFAULT_SW_FILE = BASE_DIR / "sw.js"
ASSETS_DIR = BASE_DIR / "assets"

LAMP_CATEGORIES = {"dj", "dd", "dc", "fwd", "xdd", "fsd", "gyd", "tyndj", "ykq"}
SOCKET_TIMEOUT_S = 3.0

NATIVE_SCENES: dict[str, dict[str, Any]] = {
    "slide": {"label": "Slide (Arco-íris Suave)", "scene_id": 6, "hues": (0, 60, 120, 180, 240, 300)},
    "ocean": {"label": "Oceano", "scene_id": 5, "hues": (180, 200, 220, 245)},
    "sunset": {"label": "Pôr do Sol", "scene_id": 4, "hues": (0, 18, 35, 330)},
    "neon": {"label": "Neon", "scene_id": 7, "hues": (285, 320, 190, 220)},
}


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def parse_color_rgb(color: str | tuple[int, int, int] | list[int]) -> tuple[int, int, int]:
    if isinstance(color, (tuple, list)) and len(color) >= 3:
        return (
            int(_clamp(float(color[0]), 0, 255)),
            int(_clamp(float(color[1]), 0, 255)),
            int(_clamp(float(color[2]), 0, 255)),
        )
    cleaned = str(color or "#3291ff").strip().lstrip("#")
    if len(cleaned) != 6:
        raise ValueError(f"Cor HEX inválida: {color!r}")
    return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))


def build_tuya_slide_scene_v2(
    *,
    scene_id: int = 6,
    speed: int = 75,
    brightness: int = 1000,
    saturation: int = 1000,
    hues: tuple[int, ...] = (0, 60, 120, 180, 240, 300),
) -> str:
    """Monta payload DP 25 (`scene_data_v2`) para transição suave nativa nas lâmpadas Tuya."""
    scene_hex = f"{int(_clamp(scene_id, 0, 255)):02x}"
    step_val = int(_clamp(speed, 10, 100))
    sat_val = int(_clamp(saturation, 0, 1000))
    val_val = int(_clamp(brightness, 10, 1000))
    frames = [
        f"{step_val:02x}{step_val:02x}02{int(h) % 360:04x}{sat_val:04x}{val_val:04x}00000000"
        for h in hues
    ]
    return scene_hex + "".join(frames)


def is_action_ignored(payload: dict[str, Any] | None) -> bool:
    if not isinstance(payload, dict):
        return True
    if payload.get("enabled") is False or payload.get("ignore") is True:
        return True
    action = str(payload.get("action") or "").strip().lower()
    return action in ("ignore", "skip", "none")


@dataclass
class MobileLamp:
    name: str
    device_id: str
    local_key: str
    ip_address: str = ""
    version: float = 3.3
    bulb_type: str = "B"
    mac: str = ""
    category: str = "dj"
    state: dict[str, Any] = field(
        default_factory=lambda: {
            "power": True,
            "mode": "white",
            "brightness": 800,
            "colour_temp": 500,
            "color_hex": "#3291ff",
            "scene": "slide",
        }
    )
    last_error: str | None = None

    def to_public_dict(self) -> dict[str, Any]:
        """Retorna metadados e estado da lâmpada SEM nunca expor `local_key`."""
        return {
            "name": self.name,
            "device_id": self.device_id,
            "ip_address": self.ip_address,
            "version": self.version,
            "bulb_type": self.bulb_type,
            "state": dict(self.state),
            "last_error": self.last_error,
        }


class MobileLampController:
    """Controla múltiplas lâmpadas Tuya LAN com conexões efêmeras (`socketPersistent=False`)."""

    def __init__(
        self,
        *,
        devices_file: Path = DEFAULT_DEVICES_FILE,
        scenes_file: Path = DEFAULT_SCENES_FILE,
        tinytuya_file: Path = DEFAULT_TINYTUYA_FILE,
    ) -> None:
        self.devices_file = Path(devices_file)
        self.scenes_file = Path(scenes_file)
        self.tinytuya_file = Path(tinytuya_file)
        self._lock = threading.RLock()
        self._lamps: dict[str, MobileLamp] = {}
        self._active_scene_id: str | None = None
        self.reload_lamps()

    def reload_lamps(self) -> list[dict[str, Any]]:
        with self._lock:
            old_states = {dev_id: dict(lamp.state) for dev_id, lamp in self._lamps.items()}
            loaded: dict[str, MobileLamp] = {}

            if self.devices_file.exists():
                raw = json.loads(self.devices_file.read_text(encoding="utf-8"))
                entries: list[dict[str, Any]] = []
                if isinstance(raw, list):
                    entries = [item for item in raw if isinstance(item, dict)]
                elif isinstance(raw, dict):
                    if isinstance(raw.get("smart_lamps"), list):
                        entries = [item for item in raw["smart_lamps"] if isinstance(item, dict)]
                    elif isinstance(raw.get("devices"), list):
                        entries = [item for item in raw["devices"] if isinstance(item, dict)]

                for idx, item in enumerate(entries, start=1):
                    dev_id = str(item.get("device_id") or item.get("id") or "").strip()
                    local_key = str(item.get("local_key") or item.get("key") or "").strip()
                    if not dev_id or not local_key:
                        continue
                    category = str(item.get("category") or "dj").strip().lower()
                    if category and category not in LAMP_CATEGORIES:
                        continue
                    try:
                        ver = float(item.get("version") or 3.3)
                    except (TypeError, ValueError):
                        ver = 3.3
                    lamp = MobileLamp(
                        name=str(item.get("name") or f"Lâmpada {idx}").strip(),
                        device_id=dev_id,
                        local_key=local_key,
                        ip_address=str(item.get("ip_address") or item.get("ip") or "").strip(),
                        version=ver,
                        bulb_type=str(item.get("bulb_type") or "B").strip().upper() or "B",
                        mac=str(item.get("mac") or "").strip().lower(),
                        category=category or "dj",
                    )
                    if dev_id in old_states:
                        lamp.state.update(old_states[dev_id])
                    loaded[dev_id] = lamp

            self._lamps = loaded
            return [l.to_public_dict() for l in self._lamps.values()]

    def load_scenes(self) -> list[dict[str, Any]]:
        if not self.scenes_file.exists():
            return []
        try:
            raw = json.loads(self.scenes_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("scenes"), list):
                return [s for s in raw["scenes"] if isinstance(s, dict)]
            if isinstance(raw, list):
                return [s for s in raw if isinstance(s, dict)]
        except Exception:
            pass
        return []

    def get_public_state(self) -> dict[str, Any]:
        with self._lock:
            lamps = [l.to_public_dict() for l in self._lamps.values()]
            active_scene_id = self._active_scene_id
        scenes_public = []
        for s in self.load_scenes():
            smart_act = (s.get("actions") or {}).get("smart_lamp")
            scenes_public.append(
                {
                    "id": s.get("id"),
                    "name": s.get("name", s.get("id")),
                    "description": s.get("description", ""),
                    "icon": s.get("icon", "sparkles"),
                    "accent": s.get("accent", "#3291ff"),
                    "is_master_off": bool(s.get("is_master_off", False)),
                    "has_lamp_action": isinstance(smart_act, dict) and not is_action_ignored(smart_act),
                }
            )
        return {
            "tinytuya_available": tinytuya is not None,
            "active_scene_id": active_scene_id,
            "lamps": lamps,
            "scenes": scenes_public,
        }

    def _create_ephemeral_bulb(self, lamp: MobileLamp):
        if tinytuya is None:
            raise RuntimeError("Biblioteca 'tinytuya' não instalada. Rode: pip install tinytuya")
        if not lamp.ip_address:
            raise RuntimeError(f"IP da lâmpada '{lamp.name}' não configurado. Use 'Atualizar IPs na LAN'.")
        dev = tinytuya.BulbDevice(
            dev_id=lamp.device_id,
            address=lamp.ip_address,
            local_key=lamp.local_key,
            version=lamp.version,
        )
        dev.set_version(lamp.version)
        dev.set_bulb_type(lamp.bulb_type)
        dev.set_socketPersistent(False)
        dev.set_socketTimeout(SOCKET_TIMEOUT_S)
        dev.set_socketRetryLimit(1)
        return dev

    def send_lamp_command(self, device_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            lamp = self._lamps.get(device_id)
            if lamp is None:
                raise KeyError(f"Lâmpada não encontrada: {device_id!r}")

        if is_action_ignored(payload):
            return {"device_id": device_id, "name": lamp.name, "applied": False, "ignored": True, "error": None}

        dev = None
        try:
            dev = self._create_ephemeral_bulb(lamp)
            if payload.get("power") is False:
                dev.turn_off(nowait=True)
                with self._lock:
                    lamp.state["power"] = False
                    lamp.last_error = None
                return {"device_id": device_id, "name": lamp.name, "applied": True, "state": dict(lamp.state), "error": None}

            mode = str(payload.get("mode") or "").strip().lower()
            if payload.get("power") is True and not mode and "brightness" not in payload and "color" not in payload and "colour_temp" not in payload:
                dev.turn_on(nowait=True)
                with self._lock:
                    lamp.state["power"] = True
                    lamp.last_error = None
                return {"device_id": device_id, "name": lamp.name, "applied": True, "state": dict(lamp.state), "error": None}

            if mode == "white" or (not mode and ("colour_temp" in payload or "temperature" in payload)):
                brightness = int(_clamp(float(payload.get("brightness", lamp.state["brightness"])), 10, 1000))
                colour_temp = int(_clamp(float(payload.get("colour_temp", payload.get("temperature", lamp.state["colour_temp"]))), 0, 1000))
                dev.turn_on(nowait=True)
                dev.set_white(brightness=brightness, colourtemp=colour_temp, nowait=True)
                with self._lock:
                    lamp.state.update({"power": True, "mode": "white", "brightness": brightness, "colour_temp": colour_temp})
                    lamp.last_error = None
                return {"device_id": device_id, "name": lamp.name, "applied": True, "state": dict(lamp.state), "error": None}

            if mode in ("colour", "color", "rgb") or (not mode and "color" in payload):
                r, g, b = parse_color_rgb(payload.get("color", lamp.state["color_hex"]))
                h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
                if "brightness" in payload:
                    v = _clamp(float(payload["brightness"]) / 1000.0, 0.01, 1.0)
                if "saturation" in payload:
                    s = _clamp(float(payload["saturation"]) / 1000.0, 0.0, 1.0)
                dev.turn_on(nowait=True)
                dev.set_hsv(h, s, v, nowait=True)
                with self._lock:
                    lamp.state.update(
                        {
                            "power": True,
                            "mode": "colour",
                            "color_hex": f"#{r:02x}{g:02x}{b:02x}",
                            "brightness": int(round(v * 1000)),
                        }
                    )
                    lamp.last_error = None
                return {"device_id": device_id, "name": lamp.name, "applied": True, "state": dict(lamp.state), "error": None}

            if mode in ("scene", "slide"):
                scene_key = str(payload.get("scene") or "slide").strip().lower()
                scene_def = NATIVE_SCENES.get(scene_key, NATIVE_SCENES["slide"])
                speed = int(_clamp(float(payload.get("speed", 75)), 10, 100))
                brightness = int(_clamp(float(payload.get("brightness", lamp.state["brightness"])), 10, 1000))
                saturation = int(_clamp(float(payload.get("saturation", 1000)), 0, 1000))
                scene_hex = build_tuya_slide_scene_v2(
                    scene_id=scene_def["scene_id"],
                    speed=speed,
                    brightness=brightness,
                    saturation=saturation,
                    hues=scene_def["hues"],
                )
                if lamp.bulb_type == "B":
                    dev.set_multiple_values({"20": True, "21": "scene", "25": scene_hex}, nowait=True)
                else:
                    dev.turn_on(nowait=True)
                    dev.set_scene(scene_def["scene_id"], nowait=True)
                with self._lock:
                    lamp.state.update({"power": True, "mode": "scene", "scene": scene_key, "brightness": brightness})
                    lamp.last_error = None
                return {"device_id": device_id, "name": lamp.name, "applied": True, "state": dict(lamp.state), "error": None}

            if "brightness" in payload:
                brightness = int(_clamp(float(payload["brightness"]), 10, 1000))
                cur_mode = lamp.state.get("mode", "white")
                if cur_mode == "colour":
                    r, g, b = parse_color_rgb(lamp.state.get("color_hex", "#3291ff"))
                    h, s, _ = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
                    dev.set_hsv(h, s, _clamp(brightness / 1000.0, 0.01, 1.0), nowait=True)
                else:
                    dev.set_brightness(brightness, nowait=True)
                with self._lock:
                    lamp.state["brightness"] = brightness
                    lamp.state["power"] = True
                    lamp.last_error = None
                return {"device_id": device_id, "name": lamp.name, "applied": True, "state": dict(lamp.state), "error": None}

            return {"device_id": device_id, "name": lamp.name, "applied": True, "state": dict(lamp.state), "error": None}
        except Exception as exc:
            err_msg = str(exc)
            with self._lock:
                lamp.last_error = err_msg
            return {"device_id": device_id, "name": lamp.name, "applied": False, "state": dict(lamp.state), "error": err_msg}
        finally:
            if dev is not None:
                try:
                    dev.close()
                except Exception:
                    pass

    def turn_off_all(self) -> dict[str, Any]:
        with self._lock:
            lamp_ids = list(self._lamps.keys())
            self._active_scene_id = "all_off"

        results: list[dict[str, Any]] = []
        if lamp_ids:
            with ThreadPoolExecutor(max_workers=min(6, len(lamp_ids))) as pool:
                futs = [pool.submit(self.send_lamp_command, dev_id, {"power": False}) for dev_id in lamp_ids]
                for fut in as_completed(futs):
                    results.append(fut.result())

        return {
            "ok": any(r.get("applied") for r in results) if results else False,
            "results": results,
            "state": self.get_public_state(),
        }

    def apply_scene(self, scene_id: str) -> dict[str, Any]:
        """Aplica EXCLUSIVAMENTE o bloco `smart_lamp` da cena (ignora teclado, OpenRGB e DualSense)."""
        scenes = self.load_scenes()
        scene = next((s for s in scenes if s.get("id") == scene_id), None)
        if scene is None:
            raise KeyError(f"Cena não encontrada: {scene_id!r}")

        smart_action = (scene.get("actions") or {}).get("smart_lamp")
        if not isinstance(smart_action, dict) or is_action_ignored(smart_action):
            with self._lock:
                self._active_scene_id = scene_id
            return {
                "scene_id": scene_id,
                "scene_name": scene.get("name", scene_id),
                "ignored": True,
                "results": [],
                "state": self.get_public_state(),
            }

        with self._lock:
            known_ids = list(self._lamps.keys())

        tasks: list[tuple[str, dict[str, Any]]] = []
        if isinstance(smart_action.get("lamps"), dict):
            for dev_id, sub in smart_action["lamps"].items():
                if dev_id in self._lamps and isinstance(sub, dict) and not is_action_ignored(sub):
                    tasks.append((dev_id, sub))
        else:
            for dev_id in known_ids:
                tasks.append((dev_id, smart_action))

        results: list[dict[str, Any]] = []
        if tasks:
            with ThreadPoolExecutor(max_workers=min(6, len(tasks))) as pool:
                futs = [pool.submit(self.send_lamp_command, dev_id, payload) for dev_id, payload in tasks]
                for fut in as_completed(futs):
                    results.append(fut.result())

        with self._lock:
            self._active_scene_id = scene_id

        return {
            "scene_id": scene_id,
            "scene_name": scene.get("name", scene_id),
            "ignored": len(tasks) == 0,
            "results": results,
            "state": self.get_public_state(),
        }

    def scan_lan_and_update_ips(self, max_retry: int = 4) -> dict[str, Any]:
        """Descobre IPs atualizados via UDP na rede local (útil se o roteador mudar o DHCP)."""
        if tinytuya is None:
            raise RuntimeError("Biblioteca 'tinytuya' não instalada.")
        raw_scan = tinytuya.deviceScan(verbose=False, maxretry=max(2, min(10, max_retry))) or {}
        id_to_ip: dict[str, str] = {}
        mac_to_ip: dict[str, str] = {}
        for ip, info in raw_scan.items():
            if not isinstance(info, dict):
                continue
            gw_id = str(info.get("gwId") or info.get("id") or "").strip()
            mac = str(info.get("mac") or "").strip().lower()
            if gw_id:
                id_to_ip[gw_id] = str(ip)
            if mac:
                mac_to_ip[mac] = str(ip)

        updated: list[dict[str, str]] = []
        with self._lock:
            for lamp in self._lamps.values():
                new_ip = id_to_ip.get(lamp.device_id) or (mac_to_ip.get(lamp.mac) if lamp.mac else None)
                if new_ip and new_ip != lamp.ip_address:
                    lamp.ip_address = new_ip
                    lamp.last_error = None
                    updated.append({"name": lamp.name, "device_id": lamp.device_id, "ip_address": new_ip})

            if updated and self.devices_file.exists():
                try:
                    raw_file = json.loads(self.devices_file.read_text(encoding="utf-8"))
                    ip_map = {u["device_id"]: u["ip_address"] for u in updated}
                    if isinstance(raw_file, list):
                        for entry in raw_file:
                            if isinstance(entry, dict):
                                eid = str(entry.get("id") or entry.get("device_id") or "")
                                if eid in ip_map:
                                    entry["ip"] = ip_map[eid]
                        self.devices_file.write_text(
                            json.dumps(raw_file, indent=2, ensure_ascii=False) + "\n",
                            encoding="utf-8",
                        )
                except Exception:
                    pass

        return {
            "found_on_lan": len(raw_scan),
            "updated": updated,
            "state": self.get_public_state(),
        }

    def sync_cloud_keys_and_ips(self, max_retry: int = 6) -> dict[str, Any]:
        """Consulta a Tuya Cloud (`tinytuya.json`) + scan LAN para atualizar `local_key` e IPs no celular.

        Útil quando uma lâmpada reseta/repareia no app Tuya e rotaciona a chave local.
        Nunca expõe `local_key`, `apiKey` ou `apiSecret` na resposta HTTP.
        """
        if tinytuya is None:
            raise RuntimeError("Biblioteca 'tinytuya' não instalada.")

        if not self.tinytuya_file.exists():
            raise FileNotFoundError(
                "Arquivo 'tinytuya.json' não encontrado na pasta mobile/. "
                "Copie o tinytuya.json do PC para a pasta mobile/ no celular para sincronizar chaves pela nuvem."
            )

        tt = json.loads(self.tinytuya_file.read_text(encoding="utf-8"))
        api_key = str(tt.get("apiKey") or "").strip()
        api_secret = str(tt.get("apiSecret") or "").strip()
        if not api_key or not api_secret:
            raise ValueError("Credenciais 'apiKey'/'apiSecret' ausentes em tinytuya.json.")

        cloud = tinytuya.Cloud(
            apiRegion=str(tt.get("apiRegion") or "us"),
            apiKey=api_key,
            apiSecret=api_secret,
            apiDeviceID=str(tt.get("apiDeviceID") or ""),
        )
        cloud_raw = cloud.getdevices()
        if isinstance(cloud_raw, dict) and cloud_raw.get("Error"):
            raise RuntimeError(f"Erro na Tuya Cloud: {cloud_raw.get('Error')}")
        if not isinstance(cloud_raw, list):
            raise RuntimeError("Resposta inesperada da Tuya Cloud ao listar dispositivos.")

        cloud_lamps: dict[str, dict[str, Any]] = {}
        for item in cloud_raw:
            if not isinstance(item, dict):
                continue
            did = str(item.get("id") or item.get("device_id") or "").strip()
            key = str(item.get("key") or item.get("local_key") or "").strip()
            cat = str(item.get("category") or "dj").strip().lower()
            if not did or not key:
                continue
            if cat and cat not in LAMP_CATEGORIES:
                continue
            cloud_lamps[did] = {
                "id": did,
                "name": str(item.get("name") or did).strip(),
                "key": key,
                "category": cat or "dj",
                "mac": str(item.get("mac") or "").strip().lower(),
                "product_id": str(item.get("product_id") or ""),
            }

        lan_by_id: dict[str, dict[str, str]] = {}
        lan_by_mac: dict[str, dict[str, str]] = {}
        try:
            raw_scan = tinytuya.deviceScan(verbose=False, maxretry=max(2, min(12, max_retry))) or {}
            for ip, info in raw_scan.items():
                if not isinstance(info, dict):
                    continue
                gw_id = str(info.get("gwId") or info.get("id") or "").strip()
                mac = str(info.get("mac") or "").strip().lower()
                ver = str(info.get("version") or info.get("ver") or "").strip()
                entry_info = {"ip": str(ip), "version": ver}
                if gw_id:
                    lan_by_id[gw_id] = entry_info
                if mac:
                    lan_by_mac[mac] = entry_info
        except Exception:
            pass

        keys_updated = 0
        ips_updated = 0
        lamp_summaries: list[dict[str, Any]] = []

        with self._lock:
            existing_list: list[dict[str, Any]] = []
            if self.devices_file.exists():
                try:
                    parsed = json.loads(self.devices_file.read_text(encoding="utf-8"))
                    if isinstance(parsed, list):
                        existing_list = [x for x in parsed if isinstance(x, dict)]
                except Exception:
                    existing_list = []

            by_id: dict[str, dict[str, Any]] = {}
            for entry in existing_list:
                eid = str(entry.get("id") or entry.get("device_id") or "").strip()
                if eid:
                    by_id[eid] = entry

            file_changed = False
            for did, cinfo in cloud_lamps.items():
                lan_info = lan_by_id.get(did) or (lan_by_mac.get(cinfo["mac"]) if cinfo["mac"] else None) or {}
                new_ip = str(lan_info.get("ip") or "").strip()
                new_ver = str(lan_info.get("version") or "").strip()
                key_changed = False
                ip_changed = False

                if did in by_id:
                    entry = by_id[did]
                    current_key = str(entry.get("key") or entry.get("local_key") or "").strip()
                    if current_key != cinfo["key"]:
                        entry["key"] = cinfo["key"]
                        if "local_key" in entry:
                            entry["local_key"] = cinfo["key"]
                        key_changed = True
                        file_changed = True
                    if new_ip and str(entry.get("ip") or "").strip() != new_ip:
                        entry["ip"] = new_ip
                        ip_changed = True
                        file_changed = True
                    if new_ver and str(entry.get("version") or "").strip() != new_ver:
                        entry["version"] = new_ver
                        file_changed = True
                    if cinfo["name"] and not entry.get("name"):
                        entry["name"] = cinfo["name"]
                        file_changed = True
                    final_ip = str(entry.get("ip") or new_ip)
                    final_ver = str(entry.get("version") or new_ver or "3.3")
                else:
                    new_entry = {
                        "name": cinfo["name"],
                        "id": did,
                        "key": cinfo["key"],
                        "mac": cinfo["mac"],
                        "category": cinfo["category"],
                        "product_id": cinfo["product_id"],
                        "ip": new_ip,
                        "version": new_ver or "3.3",
                    }
                    existing_list.append(new_entry)
                    by_id[did] = new_entry
                    key_changed = True
                    ip_changed = bool(new_ip)
                    file_changed = True
                    final_ip = new_ip
                    final_ver = new_ver or "3.3"

                if key_changed:
                    keys_updated += 1
                if ip_changed:
                    ips_updated += 1
                lamp_summaries.append(
                    {
                        "name": cinfo["name"],
                        "device_id": did,
                        "ip_address": final_ip or None,
                        "version": final_ver,
                        "key_updated": key_changed,
                        "ip_updated": ip_changed,
                    }
                )

            if file_changed or not self.devices_file.exists():
                self.devices_file.parent.mkdir(parents=True, exist_ok=True)
                self.devices_file.write_text(
                    json.dumps(existing_list, indent=4, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )

            self.reload_lamps()

        return {
            "synced_count": len(cloud_lamps),
            "keys_updated": keys_updated,
            "ips_updated": ips_updated,
            "lamps": lamp_summaries,
            "state": self.get_public_state(),
        }


class ThreadingMobileHTTPServer(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_handler(controller: MobileLampController) -> type[BaseHTTPRequestHandler]:
    class MobileRequestHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            sys.stdout.write(f"[mobile] {self.address_string()} - {fmt % args}\n")
            sys.stdout.flush()

        def _send_json(self, status: int, data: dict[str, Any]) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, path: Path, content_type: str | None = None, *, cache: str = "no-cache") -> None:
            if not path.exists() or not path.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Arquivo não encontrado."})
                return
            raw = path.read_bytes()
            ctype = content_type or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(raw)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(min(length, 65536))
            if not raw:
                return {}
            parsed = json.loads(raw.decode("utf-8"))
            return parsed if isinstance(parsed, dict) else {}

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path in ("/", "/index.html"):
                self._send_file(DEFAULT_HTML_FILE, "text/html; charset=utf-8")
                return
            if path == "/manifest.json":
                self._send_file(DEFAULT_MANIFEST_FILE, "application/manifest+json; charset=utf-8")
                return
            if path == "/sw.js":
                self._send_file(DEFAULT_SW_FILE, "application/javascript; charset=utf-8")
                return
            if path.startswith("/assets/"):
                rel = unquote(path[len("/assets/") :]).lstrip("/")
                target = (ASSETS_DIR / rel).resolve()
                if ASSETS_DIR.resolve() in target.parents or target == ASSETS_DIR.resolve():
                    self._send_file(target, cache="public, max-age=86400")
                    return
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Acesso negado."})
                return
            if path == "/api/health":
                self._send_json(HTTPStatus.OK, {"status": "ok", "tinytuya": tinytuya is not None})
                return
            if path == "/api/state":
                self._send_json(HTTPStatus.OK, controller.get_public_state())
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Rota não encontrada: {path}"})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            try:
                if path == "/api/all/off":
                    res = controller.turn_off_all()
                    self._send_json(HTTPStatus.OK, res)
                    return

                if path == "/api/lamps/scan":
                    res = controller.scan_lan_and_update_ips()
                    self._send_json(HTTPStatus.OK, res)
                    return

                if path == "/api/lamps/sync-cloud":
                    res = controller.sync_cloud_keys_and_ips()
                    self._send_json(HTTPStatus.OK, res)
                    return

                if path.startswith("/api/scenes/") and path.endswith("/apply"):
                    scene_id = unquote(path[len("/api/scenes/") : -len("/apply")]).strip("/")
                    res = controller.apply_scene(scene_id)
                    self._send_json(HTTPStatus.OK, res)
                    return

                if path.startswith("/api/lamps/") and path.endswith("/command"):
                    device_id = unquote(path[len("/api/lamps/") : -len("/command")]).strip("/")
                    body = self._read_json_body()
                    res = controller.send_lamp_command(device_id, body)
                    self._send_json(HTTPStatus.OK, {**res, "full_state": controller.get_public_state()})
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Rota não encontrada: {path}"})
            except (KeyError, FileNotFoundError) as exc:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except Exception as exc:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    return MobileRequestHandler


def main() -> int:
    parser = argparse.ArgumentParser(description="Setup Hub Mobile — Servidor Tuya LAN para Android/Termux")
    parser.add_argument("--host", default="127.0.0.1", help="Endereço de bind (padrão: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8766, help="Porta HTTP (padrão: 8766)")
    args = parser.parse_args()

    controller = MobileLampController()
    handler_cls = make_handler(controller)
    server = ThreadingMobileHTTPServer((args.host, args.port), handler_cls)

    lamps = controller.get_public_state()["lamps"]
    print(f"=== Setup Hub Mobile (Luzes Tuya LAN) ===")
    print(f"URL: http://{args.host}:{args.port}")
    print(f"Lâmpadas carregadas: {len(lamps)} ({', '.join(l['name'] for l in lamps) or 'nenhuma'})")
    print("Pressione Ctrl+C para encerrar.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nEncerrando Setup Hub Mobile...")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
