"""Gerenciador central de configurações (`scenes_config.json`, `game_profiles.json` e `devices.json`)."""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import threading
from typing import Any

from core.paths import get_app_dir, get_resource_dir
from core.platform_profile import VALID_PROFILE_MODES, normalize_profile_mode
from providers.smart_lamp import (
    SmartLampConfig,
    delete_lamp_from_files,
    load_lamp_configs,
    save_lamp_config,
    save_lamp_to_root_devices,
)

APP_DIR = get_app_dir()
RESOURCE_DIR = get_resource_dir()

DEFAULT_ROOT_DEVICES_FILE = APP_DIR / "devices.json"
DEFAULT_CONFIG_DEVICES_FILE = APP_DIR / "config" / "devices.json"
DEFAULT_ENV_FILE = APP_DIR / ".env"
DEFAULT_SCENES_FILE = APP_DIR / "scenes_config.json"
DEFAULT_LEGACY_SCENES_FILE = RESOURCE_DIR / "config" / "scenes.json"
DEFAULT_GAME_PROFILES_FILE = APP_DIR / "game_profiles.json"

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
        "platform_profile": "auto",
    },
}

DEFAULT_SCENES_CONFIG: dict[str, Any] = {
    "scenes": [
        {
            "id": "work_focus",
            "name": "Trabalho / Foco",
            "description": "Lâmpadas em Branco Frio (80%), teclado/periféricos em branco neutro discreto e DualSense em standby.",
            "icon": "briefcase",
            "accent": "#e5e7eb",
            "actions": {
                "smart_lamp": {"power": True, "mode": "white", "brightness": 800, "colour_temp": 900},
                "tdagger_bora": {"power": True, "mode": "normalmente_ligado", "color": "#ffffff", "colorful": False, "brightness": 80},
                "rgb_universal": {"power": True, "mode": "Full Lighted", "color": "#f4f6fa", "brightness": 75},
                "dualsense": {"preset": "off", "lightbar": "#ffffff", "mic_led": "off", "player_led": True},
            },
        },
        {
            "id": "comfort_night",
            "name": "Conforto / Noturno",
            "description": "Lâmpadas em Amarelo Quente (40%), teclado/periféricos em âmbar suave e LEDs do DualSense apagados.",
            "icon": "moon",
            "accent": "#f59e0b",
            "actions": {
                "smart_lamp": {"power": True, "mode": "white", "brightness": 400, "colour_temp": 100},
                "tdagger_bora": {"power": True, "mode": "normalmente_ligado", "color": "#ff8000", "colorful": False, "brightness": 40},
                "rgb_universal": {"power": True, "mode": "Full Lighted", "color": "#ff8c2b", "brightness": 35},
                "dualsense": {"preset": "off", "lightbar": "#000000", "mic_led": "off", "player_led": False},
            },
        },
        {
            "id": "slide_rgb",
            "name": "Modo Slide / RGB",
            "description": "Lâmpadas no modo dinâmico Slide (transição contínua de cores) e teclado/periféricos em Wave/Spectrum.",
            "icon": "sparkles",
            "accent": "#a855f7",
            "actions": {
                "smart_lamp": {"power": True, "mode": "scene", "scene": "slide", "speed": 75, "brightness": 950},
                "tdagger_bora": {"power": True, "mode": "grafico_ondulado", "color": "#0000ff", "colorful": True, "brightness": 100, "speed": 75},
                "rgb_universal": {"power": True, "mode": "Wave", "color": "#3291ff", "speed": 70, "brightness": 100},
                "dualsense": {"preset": "off", "lightbar": "#3291ff", "mic_led": "off", "player_led": True},
            },
        },
        {
            "id": "gaming_dualsense",
            "name": "Modo Jogo (DualSense)",
            "description": "Iluminação ambiente reduzida, teclado/periféricos em cor temática e gatilhos adaptáveis no DualSense.",
            "icon": "gamepad",
            "accent": "#3291ff",
            "actions": {
                "smart_lamp": {"power": True, "mode": "colour", "color": "#1a3bff", "brightness": 250},
                "tdagger_bora": {"power": True, "mode": "normalmente_ligado", "color": "#0000ff", "colorful": False, "brightness": 90},
                "rgb_universal": {"power": True, "mode": "Reactive", "color": "#3291ff", "brightness": 80, "speed": 65},
                "dualsense": {"preset": "shooter", "lightbar": "#3291ff", "mic_led": "off", "player_led": True},
            },
        },
        {
            "id": "all_off",
            "name": "Apagar Tudo",
            "description": "Desliga todas as lâmpadas smart, apaga LEDs do teclado e periféricos e libera os gatilhos do DualSense.",
            "icon": "power",
            "accent": "#ef4444",
            "is_master_off": True,
            "actions": {
                "smart_lamp": {"power": False},
                "tdagger_bora": {"power": False},
                "rgb_universal": {"power": False},
                "dualsense": {"reset": True, "lightbar": "#000000", "mic_led": "off", "player_led": False},
            },
        },
    ]
}

DEFAULT_GAME_PROFILES_CONFIG: dict[str, Any] = {
    "auto_mode": False,
    "profiles": {
        "RainbowSix.exe": {
            "name": "Rainbow Six Siege",
            "preset": "shooter",
            "lightbar": "#3291ff",
            "enabled": True,
        },
        "AlanWake2.exe": {
            "name": "Alan Wake 2",
            "preset": "heavy_shooter",
            "lightbar": "#ef4444",
            "enabled": True,
        },
        "PES2021.exe": {
            "name": "eFootball PES 2021",
            "preset": "racing",
            "lightbar": "#34d399",
            "enabled": True,
        },
    },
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
    """Gerencia leitura e escrita segura de `scenes_config.json`, `game_profiles.json` e `devices.json`."""

    def __init__(
        self,
        *,
        devices_file: Path = DEFAULT_CONFIG_DEVICES_FILE,
        root_devices_file: Path = DEFAULT_ROOT_DEVICES_FILE,
        scenes_file: Path = DEFAULT_SCENES_FILE,
        game_profiles_file: Path = DEFAULT_GAME_PROFILES_FILE,
        env_file: Path = DEFAULT_ENV_FILE,
    ) -> None:
        self.devices_file = devices_file
        self.root_devices_file = root_devices_file
        self.scenes_file = scenes_file
        self.game_profiles_file = game_profiles_file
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

    def get_platform_profile_mode(self) -> str:
        with self._lock:
            cfg = self.load_devices_config()
            return normalize_profile_mode((cfg.get("app") or {}).get("platform_profile", "auto"))

    def set_platform_profile_mode(self, mode: str) -> str:
        cleaned = str(mode or "").strip().lower()
        if cleaned not in VALID_PROFILE_MODES:
            raise ValueError(f"Perfil de plataforma inválido: {mode!r}. Use: {', '.join(VALID_PROFILE_MODES)}")
        with self._lock:
            self.save_devices_config({"app": {"platform_profile": cleaned}})
            return cleaned

    def list_smart_lamps(self, *, include_secret: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            lamps = load_lamp_configs(
                root_devices_file=self.root_devices_file,
                config_devices_file=self.devices_file,
                env_file=self.env_file,
            )
            return [lamp.to_dict(include_secret=include_secret) for lamp in lamps]

    def get_smart_lamp(self, device_id: str) -> SmartLampConfig | None:
        target = device_id.strip()
        if not target:
            return None
        with self._lock:
            lamps = load_lamp_configs(
                root_devices_file=self.root_devices_file,
                config_devices_file=self.devices_file,
                env_file=self.env_file,
            )
            return next((lamp for lamp in lamps if lamp.device_id == target), None)

    def upsert_smart_lamp(
        self,
        *,
        name: str,
        device_id: str,
        local_key: str = "",
        ip_address: str = "",
        version: float = 3.3,
        bulb_type: str = "B",
        mac: str = "",
        original_device_id: str | None = None,
    ) -> SmartLampConfig:
        with self._lock:
            clean_id = device_id.strip()
            if not clean_id:
                raise ValueError("Device ID da lâmpada é obrigatório.")

            existing = self.get_smart_lamp(original_device_id or clean_id) or self.get_smart_lamp(clean_id)
            clean_key = local_key.strip() or (existing.local_key if existing is not None else "")
            if not clean_key:
                raise ValueError("Local Key é obrigatória para cadastrar uma nova lâmpada.")

            clean_mac = mac.strip().lower() or (existing.mac if existing is not None else "")
            clean_type = (bulb_type or (existing.bulb_type if existing is not None else "B")).strip().upper()
            if clean_type not in ("A", "B", "C"):
                clean_type = "B"

            lamp_cfg = SmartLampConfig(
                name=name.strip() or (existing.name if existing is not None else f"Lâmpada {clean_id[-4:]}"),
                device_id=clean_id,
                local_key=clean_key,
                ip_address=ip_address.strip(),
                version=float(version),
                bulb_type=clean_type,
                mac=clean_mac,
                category=existing.category if existing is not None else "dj",
                source=self.root_devices_file.name,
            )
            # Persiste diretamente no devices.json (raiz) e limpa eventual duplicata antiga em config/devices.json
            save_lamp_to_root_devices(
                lamp_cfg,
                root_devices_file=self.root_devices_file,
                original_device_id=original_device_id,
            )
            if self.devices_file.exists():
                for old_id in {cid for cid in (original_device_id, clean_id) if cid}:
                    delete_lamp_from_files(
                        old_id,
                        root_devices_file=None,
                        config_devices_file=self.devices_file,
                    )
            return lamp_cfg

    def delete_smart_lamp(self, device_id: str) -> bool:
        with self._lock:
            return delete_lamp_from_files(
                device_id,
                root_devices_file=self.root_devices_file,
                config_devices_file=self.devices_file,
            )

    def apply_scanned_lamp_ips(self, discovered_devices: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Associa IPs descobertos via UDP pelo device_id/mac e salva atualizações no devices.json."""
        with self._lock:
            by_id = {
                str(d.get("device_id") or "").strip(): d
                for d in discovered_devices
                if str(d.get("device_id") or "").strip()
            }
            by_mac = {
                str(d.get("mac") or "").strip().lower(): d
                for d in discovered_devices
                if str(d.get("mac") or "").strip()
            }
            existing_lamps = load_lamp_configs(
                root_devices_file=self.root_devices_file,
                config_devices_file=self.devices_file,
                env_file=self.env_file,
            )
            updated: list[dict[str, Any]] = []
            for lamp in existing_lamps:
                match = by_id.get(lamp.device_id) or (by_mac.get(lamp.mac) if lamp.mac else None)
                if not match:
                    continue
                new_ip = str(match.get("ip_address") or "").strip()
                if not new_ip:
                    continue
                try:
                    new_ver = float(match.get("version") or lamp.version)
                except (TypeError, ValueError):
                    new_ver = lamp.version
                if new_ip != lamp.ip_address or abs(new_ver - lamp.version) > 0.01:
                    old_ip = lamp.ip_address
                    self.upsert_smart_lamp(
                        name=lamp.name,
                        device_id=lamp.device_id,
                        local_key=lamp.local_key,
                        ip_address=new_ip,
                        version=new_ver,
                        bulb_type=lamp.bulb_type,
                        mac=str(match.get("mac") or lamp.mac),
                    )
                    updated.append(
                        {
                            "device_id": lamp.device_id,
                            "name": lamp.name,
                            "old_ip": old_ip,
                            "ip_address": new_ip,
                            "version": str(new_ver),
                        }
                    )
            return updated

    # ---------------- Cenas (`scenes_config.json`) ----------------

    def load_scenes(self) -> list[dict[str, Any]]:
        with self._lock:
            if not self.scenes_file.exists():
                seed = deepcopy(DEFAULT_SCENES_CONFIG)
                if DEFAULT_LEGACY_SCENES_FILE.exists():
                    try:
                        legacy = json.loads(DEFAULT_LEGACY_SCENES_FILE.read_text(encoding="utf-8"))
                        if isinstance(legacy, dict) and isinstance(legacy.get("scenes"), list):
                            seed = {"scenes": legacy["scenes"]}
                    except Exception:
                        pass
                self.scenes_file.parent.mkdir(parents=True, exist_ok=True)
                self.scenes_file.write_text(
                    json.dumps(seed, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
                return deepcopy(seed["scenes"])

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

    # ---------------- Perfis de Jogos DualSense (`game_profiles.json`) ----------------

    def load_game_profiles(self) -> dict[str, Any]:
        with self._lock:
            if not self.game_profiles_file.exists():
                self.game_profiles_file.parent.mkdir(parents=True, exist_ok=True)
                self.game_profiles_file.write_text(
                    json.dumps(DEFAULT_GAME_PROFILES_CONFIG, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
                return deepcopy(DEFAULT_GAME_PROFILES_CONFIG)

            try:
                raw = json.loads(self.game_profiles_file.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    profiles = raw.get("profiles")
                    return {
                        "auto_mode": bool(raw.get("auto_mode", False)),
                        "profiles": profiles if isinstance(profiles, dict) else {},
                    }
            except Exception:
                pass
            return deepcopy(DEFAULT_GAME_PROFILES_CONFIG)

    def save_game_profiles(self, data: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            normalized = {
                "auto_mode": bool(data.get("auto_mode", False)),
                "profiles": dict(data.get("profiles") or {}),
            }
            self.game_profiles_file.parent.mkdir(parents=True, exist_ok=True)
            self.game_profiles_file.write_text(
                json.dumps(normalized, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            return normalized

    def upsert_game_profile(
        self,
        *,
        exe: str,
        preset: str,
        name: str = "",
        lightbar: str | None = None,
        controller_id: str | None = "all",
        enabled: bool = True,
    ) -> dict[str, Any]:
        with self._lock:
            clean_exe = Path(exe.strip()).name
            if not clean_exe:
                raise ValueError("Nome do executável (.exe) não pode ser vazio.")
            if not clean_exe.lower().endswith(".exe"):
                clean_exe = f"{clean_exe}.exe"

            cfg = self.load_game_profiles()
            profiles: dict[str, Any] = cfg["profiles"]
            # Remove chave anterior com capitalização diferente
            for existing_key in [k for k in profiles if k.lower() == clean_exe.lower() and k != clean_exe]:
                profiles.pop(existing_key, None)

            target_ctrl = str(controller_id or "all").strip() or "all"
            entry = {
                "name": name.strip() or Path(clean_exe).stem,
                "preset": preset.strip().lower(),
                "lightbar": lightbar.strip() if lightbar else None,
                "controller_id": target_ctrl,
                "enabled": bool(enabled),
            }
            profiles[clean_exe] = entry
            self.save_game_profiles(cfg)
            return {"exe": clean_exe, **entry}

    def delete_game_profile(self, exe: str) -> bool:
        with self._lock:
            target = exe.strip().lower()
            cfg = self.load_game_profiles()
            profiles: dict[str, Any] = cfg["profiles"]
            matched_keys = [k for k in profiles if k.lower() == target]
            if not matched_keys:
                return False
            for k in matched_keys:
                profiles.pop(k, None)
            self.save_game_profiles(cfg)
            return True

    def set_dualsense_auto_mode(self, enabled: bool) -> dict[str, Any]:
        with self._lock:
            cfg = self.load_game_profiles()
            cfg["auto_mode"] = bool(enabled)
            return self.save_game_profiles(cfg)
