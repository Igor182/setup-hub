"""Gerenciador central de configurações (`config/devices.json`, `devices.json` e `config/scenes.json`)."""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import threading
from typing import Any

from providers.smart_lamp import (
    DEFAULT_CONFIG_DEVICES_FILE,
    DEFAULT_ENV_FILE,
    DEFAULT_ROOT_DEVICES_FILE,
    SmartLampConfig,
    load_lamp_configs,
    save_lamp_config,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SCENES_FILE = ROOT_DIR / "config" / "scenes.json"

DEFAULT_DEVICES_CONFIG: dict[str, Any] = {
    "smart_lamps": [],
    "rgb_universal": {
        "openrgb_host": "127.0.0.1",
        "openrgb_port": 6742,
        "hid_fallbacks": [],
    },
    "dualsense": {
        "enabled": True,
        "reset_on_exit": True,
        "default_profile": {
            "l2": {"mode": "off", "params": [0, 0, 0]},
            "r2": {"mode": "off", "params": [0, 0, 0]},
        },
    },
    "tdagger_bora": {
        "enabled": True,
        "vid": "0x258A",
        "pid": "0x0049",
    },
    "app": {
        "autostart": False,
        "minimize_to_tray": True,
    },
}

DEFAULT_SCENES_CONFIG: dict[str, Any] = {
    "scenes": [
        {
            "id": "work_focus",
            "name": "Trabalho / Foco",
            "description": "Lâmpadas em Branco Frio (80%), periféricos em branco neutro discreto e DualSense em standby.",
            "icon": "briefcase",
            "accent": "#e5e7eb",
            "actions": {
                "smart_lamp": {"power": True, "mode": "white", "brightness": 800, "colour_temp": 900},
                "tdagger_bora": {"power": True, "mode": "static", "color": "#f4f6fa", "brightness": 80},
                "rgb_universal": {"power": True, "mode": "static", "color": "#f4f6fa", "brightness": 75},
                "dualsense": {"preset": "off", "lightbar": "#ffffff"},
            },
        },
        {
            "id": "comfort_night",
            "name": "Conforto / Noturno",
            "description": "Lâmpadas em Amarelo Quente (40%) e periféricos em âmbar suave para descanso visual.",
            "icon": "moon",
            "accent": "#f59e0b",
            "actions": {
                "smart_lamp": {"power": True, "mode": "white", "brightness": 400, "colour_temp": 100},
                "tdagger_bora": {"power": True, "mode": "static", "color": "#ff8c2b", "brightness": 40},
                "rgb_universal": {"power": True, "mode": "static", "color": "#ff8c2b", "brightness": 35},
                "dualsense": {"preset": "off", "lightbar": "#ff7a1a"},
            },
        },
        {
            "id": "slide_rgb",
            "name": "Modo Slide / RGB",
            "description": "Lâmpadas no modo dinâmico Slide (transição contínua de cores) e periféricos em Wave/Spectrum.",
            "icon": "sparkles",
            "accent": "#a855f7",
            "actions": {
                "smart_lamp": {"power": True, "mode": "scene", "scene": "slide", "speed": 75, "brightness": 950},
                "tdagger_bora": {"power": True, "mode": "wave", "color": "#2874cc", "brightness": 100, "speed": 50, "rainbow": True},
                "rgb_universal": {"power": True, "mode": "wave", "speed": 70, "brightness": 100},
                "dualsense": {"preset": "off", "lightbar": "#3291ff"},
            },
        },
        {
            "id": "gaming_dualsense",
            "name": "Modo Jogo (DualSense)",
            "description": "Iluminação ambiente reduzida, periféricos reativos e ativação dos gatilhos adaptáveis.",
            "icon": "gamepad",
            "accent": "#3291ff",
            "actions": {
                "smart_lamp": {"power": True, "mode": "colour", "color": "#1a3bff", "brightness": 250},
                "tdagger_bora": {"power": True, "mode": "static", "color": "#2874cc", "brightness": 90},
                "rgb_universal": {"power": True, "mode": "reactive", "color": "#3291ff", "brightness": 80, "speed": 65},
                "dualsense": {"preset": "shooter", "lightbar": "#3291ff"},
            },
        },
        {
            "id": "all_off",
            "name": "Apagar Tudo",
            "description": "Desliga todas as lâmpadas smart, apaga LEDs dos periféricos e libera gatilhos do DualSense.",
            "icon": "power",
            "accent": "#ef4444",
            "is_master_off": True,
            "actions": {
                "smart_lamp": {"power": False},
                "tdagger_bora": {"power": False},
                "rgb_universal": {"power": False},
                "dualsense": {"reset": True, "lightbar": "#000000"},
            },
        },
    ]
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge(merged[k], v)
        else:
            merged[k] = deepcopy(v)
    return merged


class ConfigManager:
    """Gerencia leitura e escrita segura de `config/devices.json` e `config/scenes.json`."""

    def __init__(
        self,
        *,
        devices_file: Path = DEFAULT_CONFIG_DEVICES_FILE,
        root_devices_file: Path = DEFAULT_ROOT_DEVICES_FILE,
        scenes_file: Path = DEFAULT_SCENES_FILE,
        env_file: Path = DEFAULT_ENV_FILE,
    ) -> None:
        self.devices_file = devices_file
        self.root_devices_file = root_devices_file
        self.scenes_file = scenes_file
        self.env_file = env_file
        self._lock = threading.RLock()

    def load_devices_config(self) -> dict[str, Any]:
        with self._lock:
            raw: dict[str, Any] = {}
            if self.devices_file.exists():
                try:
                    loaded = json.loads(self.devices_file.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        raw = loaded
                except Exception:
                    raw = {}
            return _deep_merge(DEFAULT_DEVICES_CONFIG, raw)

    def save_devices_config(self, partial_update: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            current = self.load_devices_config()
            updated = _deep_merge(current, partial_update)
            self.devices_file.parent.mkdir(parents=True, exist_ok=True)
            self.devices_file.write_text(
                json.dumps(updated, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            return updated

    def get_public_devices_config(self) -> dict[str, Any]:
        """Retorna configuração sanitizada para a UI (nunca expõe `local_key`)."""
        with self._lock:
            cfg = self.load_devices_config()
            lamps = load_lamp_configs(
                root_devices_file=self.root_devices_file,
                config_devices_file=self.devices_file,
                env_file=self.env_file,
            )
            cfg["smart_lamps"] = [lamp.to_dict(include_secret=False) for lamp in lamps]
            cfg.pop("smart_lamp", None)
            return cfg

    def upsert_smart_lamp(
        self,
        *,
        name: str,
        device_id: str,
        local_key: str,
        ip_address: str = "",
        version: float = 3.3,
        bulb_type: str = "B",
        mac: str = "",
    ) -> SmartLampConfig:
        with self._lock:
            lamp_cfg = SmartLampConfig(
                name=name.strip() or f"Lâmpada {device_id[-4:]}",
                device_id=device_id.strip(),
                local_key=local_key.strip(),
                ip_address=ip_address.strip(),
                version=float(version),
                bulb_type=bulb_type.upper(),
                mac=mac.strip().lower(),
                source="config/devices.json",
            )
            save_lamp_config(lamp_cfg, devices_file=self.devices_file)
            return lamp_cfg

    def load_scenes(self) -> list[dict[str, Any]]:
        with self._lock:
            if not self.scenes_file.exists():
                self.scenes_file.parent.mkdir(parents=True, exist_ok=True)
                self.scenes_file.write_text(
                    json.dumps(DEFAULT_SCENES_CONFIG, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
                return deepcopy(DEFAULT_SCENES_CONFIG["scenes"])

            try:
                raw = json.loads(self.scenes_file.read_text(encoding="utf-8"))
                scenes = raw.get("scenes") if isinstance(raw, dict) else raw
                if isinstance(scenes, list):
                    return scenes
            except Exception:
                pass
            return deepcopy(DEFAULT_SCENES_CONFIG["scenes"])

    def save_scenes(self, scenes: list[dict[str, Any]]) -> list[dict[str, Any]]:
        with self._lock:
            self.scenes_file.parent.mkdir(parents=True, exist_ok=True)
            self.scenes_file.write_text(
                json.dumps({"scenes": scenes}, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            return scenes

    def upsert_scene(self, scene: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            scene_id = str(scene.get("id", "")).strip()
            if not scene_id:
                raise ValueError("Cena precisa de um 'id' não vazio.")
            scenes = self.load_scenes()
            for idx, existing in enumerate(scenes):
                if existing.get("id") == scene_id:
                    scenes[idx] = scene
                    self.save_scenes(scenes)
                    return scene
            scenes.append(scene)
            self.save_scenes(scenes)
            return scene

    def delete_scene(self, scene_id: str) -> bool:
        with self._lock:
            scenes = self.load_scenes()
            filtered = [s for s in scenes if s.get("id") != scene_id]
            if len(filtered) == len(scenes):
                return False
            self.save_scenes(filtered)
            return True
