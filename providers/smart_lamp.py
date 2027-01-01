"""Provider de Lâmpadas Smart via rede local (LAN) usando TinyTuya.

Recursos:
- Leitura dinâmica de múltiplas lâmpadas a partir do `devices.json` na raiz (gerado pelo
  `tinytuya wizard`), `config/devices.json` e fallback `.env`.
- Descoberta automática de IP na rede local (UDP scan Tuya por Device ID e MAC) caso o IP
  esteja ausente ou tenha mudado via DHCP.
- Controle individual (por `device_id`, nome ou índice) ou simultâneo de todas as lâmpadas.
- Power (Ligar / Desligar), Modo Branco (brilho 10–1000, temperatura 0–1000), Modo Cor (HEX/RGB/HSV),
  Cenas Nativas Tuya (`slide`, `ocean`, `sunset`, `neon` via DP 25 `scene_data_v2`) e fallback
  de Slide via software em thread dedicada por lâmpada.
"""

from __future__ import annotations

import colorsys
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import sys
import threading
import time
from typing import Any

from dotenv import load_dotenv

try:
    import tinytuya
except ImportError:  # pragma: no cover
    tinytuya = None

from .base import BaseProvider, ProviderStatus

DEFAULT_ROOT = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent.parent
)
DEFAULT_ROOT_DEVICES_FILE = DEFAULT_ROOT / "devices.json"
DEFAULT_CONFIG_DEVICES_FILE = DEFAULT_ROOT / "config" / "devices.json"
DEFAULT_ENV_FILE = DEFAULT_ROOT / ".env"

LAMP_CATEGORIES = {"dj", "dd", "dc", "fwd", "xdd", "fsd", "gyd", "tyndj", "ykq"}


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def parse_color_rgb(color: str | tuple[int, int, int] | list[int]) -> tuple[int, int, int]:
    """Converte '#RRGGBB' ou [R, G, B] em (r, g, b) de 0..255."""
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


def build_tuya_slide_scene_v2(
    *,
    scene_id: int = 6,
    speed: int = 70,
    brightness: int = 1000,
    saturation: int = 1000,
    hues: tuple[int, ...] = (0, 60, 120, 180, 240, 300),
) -> str:
    """Gera payload `scene_data_v2` (DP 25) para transição suave ('Slide') nativa no firmware Tuya."""
    scene_hex = f"{int(_clamp(scene_id, 0, 255)):02x}"
    step_val = int(_clamp(speed, 10, 100))
    sat_val = int(_clamp(saturation, 0, 1000))
    val_val = int(_clamp(brightness, 10, 1000))

    frames: list[str] = []
    for hue in hues:
        hue_val = int(hue) % 360
        frames.append(
            f"{step_val:02x}{step_val:02x}02"
            f"{hue_val:04x}{sat_val:04x}{val_val:04x}"
            f"00000000"
        )
    return scene_hex + "".join(frames)


NATIVE_SCENES: dict[str, dict[str, Any]] = {
    "slide": {
        "label": "Slide (Arco-íris Suave)",
        "scene_id": 6,
        "hues": (0, 60, 120, 180, 240, 300),
    },
    "ocean": {
        "label": "Oceano (Azul / Ciano)",
        "scene_id": 5,
        "hues": (180, 200, 220, 245),
    },
    "sunset": {
        "label": "Pôr do Sol (Quente)",
        "scene_id": 4,
        "hues": (0, 18, 35, 330),
    },
    "neon": {
        "label": "Neon / Cyberpunk",
        "scene_id": 7,
        "hues": (285, 320, 190, 220),
    },
}


@dataclass
class SmartLampConfig:
    name: str = "Lâmpada Smart"
    device_id: str = ""
    local_key: str = ""
    ip_address: str = ""
    version: float = 3.3
    bulb_type: str = "B"
    mac: str = ""
    category: str = "dj"
    source: str = "manual"

    @property
    def is_configured(self) -> bool:
        """IP é opcional porque pode ser resolvido dinamicamente via UDP scan na LAN."""
        return bool(self.device_id and self.local_key)

    def to_dict(self, *, include_secret: bool = False) -> dict[str, Any]:
        data: dict[str, Any] = {
            "name": self.name,
            "device_id": self.device_id,
            "ip_address": self.ip_address,
            "version": str(self.version),
            "bulb_type": self.bulb_type,
            "mac": self.mac,
            "category": self.category,
            "source": self.source,
            "has_local_key": bool(self.local_key),
        }
        if include_secret:
            data["local_key"] = self.local_key
        return data


def _detect_bulb_type_from_mapping(mapping: Any, explicit: str | None = None) -> str:
    if explicit and str(explicit).upper() in ("A", "B", "C"):
        return str(explicit).upper()
    if isinstance(mapping, dict):
        if "20" in mapping or "21" in mapping:
            return "B"
        if "1" in mapping and "20" not in mapping:
            return "A"
    return "B"


def _parse_wizard_entry(entry: dict[str, Any], source: str) -> SmartLampConfig | None:
    if not isinstance(entry, dict):
        return None
    dev_id = str(entry.get("id") or entry.get("device_id") or "").strip()
    local_key = str(entry.get("key") or entry.get("local_key") or "").strip()
    if not dev_id or not local_key or dev_id == "SEU_DEVICE_ID" or local_key == "SUA_LOCAL_KEY":
        return None

    category = str(entry.get("category") or "").strip().lower()
    mapping = entry.get("mapping")
    has_light_dp = isinstance(mapping, dict) and (
        "20" in mapping
        or any(
            isinstance(v, dict) and str(v.get("code", "")).startswith("switch_led")
            for v in mapping.values()
        )
    )
    # Se o devices.json tiver tomadas/sensores junto de lâmpadas, filtra apenas iluminação
    if category and category not in LAMP_CATEGORIES and not has_light_dp:
        return None

    raw_ip = str(entry.get("ip") or entry.get("ip_address") or "").strip()
    if raw_ip.lower() in ("auto", "none", "null"):
        raw_ip = ""

    raw_ver = entry.get("version") or "3.3"
    try:
        version = float(raw_ver)
    except (TypeError, ValueError):
        version = 3.3

    return SmartLampConfig(
        name=str(entry.get("name") or f"Lâmpada {dev_id[-4:]}").strip(),
        device_id=dev_id,
        local_key=local_key,
        ip_address=raw_ip,
        version=version,
        bulb_type=_detect_bulb_type_from_mapping(mapping, entry.get("bulb_type")),
        mac=str(entry.get("mac") or "").strip().lower(),
        category=category or "dj",
        source=source,
    )


def load_lamp_configs(
    *,
    root_devices_file: Path = DEFAULT_ROOT_DEVICES_FILE,
    config_devices_file: Path = DEFAULT_CONFIG_DEVICES_FILE,
    env_file: Path = DEFAULT_ENV_FILE,
) -> list[SmartLampConfig]:
    """Carrega dinamicamente todas as lâmpadas configuradas (suporta múltiplas lâmpadas).

    Fontes combinadas (deduplicadas por `device_id`):
    1. `devices.json` na raiz (formato nativo de array do `tinytuya wizard`).
    2. `config/devices.json` (`smart_lamps` array ou `smart_lamp` objeto).
    3. `.env` (`TUYA_DEVICE_ID` / `TUYA_LOCAL_KEY` / `TUYA_IP_ADDRESS` / `TUYA_VERSION`).
    """
    by_id: dict[str, SmartLampConfig] = {}

    # 1) devices.json na raiz (tinytuya wizard)
    if root_devices_file.exists():
        try:
            raw = json.loads(root_devices_file.read_text(encoding="utf-8"))
            entries = raw if isinstance(raw, list) else raw.get("devices", []) if isinstance(raw, dict) else []
            for item in entries:
                parsed = _parse_wizard_entry(item, source=root_devices_file.name)
                if parsed is not None:
                    by_id[parsed.device_id] = parsed
        except Exception:
            pass

    # 2) config/devices.json (lista `smart_lamps` ou objeto único `smart_lamp`)
    if config_devices_file is not None and config_devices_file.exists():
        try:
            raw_cfg = json.loads(config_devices_file.read_text(encoding="utf-8"))
            if isinstance(raw_cfg, list):
                for item in raw_cfg:
                    parsed = _parse_wizard_entry(item, source="config/devices.json")
                    if parsed is not None and parsed.device_id not in by_id:
                        by_id[parsed.device_id] = parsed
            elif isinstance(raw_cfg, dict):
                raw_list = raw_cfg.get("smart_lamps")
                if isinstance(raw_list, list):
                    for item in raw_list:
                        parsed = _parse_wizard_entry(item, source="config/devices.json")
                        if parsed is not None:
                            by_id.setdefault(parsed.device_id, parsed)
                single = raw_cfg.get("smart_lamp")
                if isinstance(single, dict):
                    parsed = _parse_wizard_entry(single, source="config/devices.json")
                    if parsed is not None:
                        by_id.setdefault(parsed.device_id, parsed)
        except Exception:
            pass

    # 3) Fallback .env
    if not by_id:
        if env_file.exists():
            load_dotenv(env_file, override=False)
        env_id = os.getenv("TUYA_DEVICE_ID", "").strip()
        env_key = os.getenv("TUYA_LOCAL_KEY", "").strip()
        if env_id and env_key:
            by_id[env_id] = SmartLampConfig(
                name=os.getenv("TUYA_DEVICE_NAME", "Lâmpada Smart").strip() or "Lâmpada Smart",
                device_id=env_id,
                local_key=env_key,
                ip_address=os.getenv("TUYA_IP_ADDRESS", "").strip(),
                version=float(os.getenv("TUYA_VERSION", "3.3") or 3.3),
                source=".env",
            )

    return list(by_id.values())


def load_lamp_config(
    devices_file: Path = DEFAULT_CONFIG_DEVICES_FILE,
    env_file: Path = DEFAULT_ENV_FILE,
    root_devices_file: Path = DEFAULT_ROOT_DEVICES_FILE,
) -> SmartLampConfig:
    """Compatibilidade: retorna a primeira lâmpada configurada (ou vazia se nenhuma)."""
    configs = load_lamp_configs(
        root_devices_file=root_devices_file,
        config_devices_file=devices_file,
        env_file=env_file,
    )
    return configs[0] if configs else SmartLampConfig()


def save_lamp_config(
    config: SmartLampConfig,
    devices_file: Path = DEFAULT_CONFIG_DEVICES_FILE,
) -> Path:
    """Adiciona ou atualiza uma lâmpada em `config/devices.json` (`smart_lamps`), preservando demais seções."""
    devices_file.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, Any] = {}
    if devices_file.exists():
        try:
            data = json.loads(devices_file.read_text(encoding="utf-8"))
        except Exception:
            data = {}

    lamps = data.get("smart_lamps")
    if not isinstance(lamps, list):
        lamps = []

    updated = False
    entry = config.to_dict(include_secret=True)
    for idx, existing in enumerate(lamps):
        if isinstance(existing, dict) and existing.get("device_id") == config.device_id:
            lamps[idx] = entry
            updated = True
            break
    if not updated:
        lamps.append(entry)

    data["smart_lamps"] = lamps
    devices_file.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return devices_file


def save_lamp_to_root_devices(
    config: SmartLampConfig,
    root_devices_file: Path = DEFAULT_ROOT_DEVICES_FILE,
    *,
    original_device_id: str | None = None,
) -> Path:
    """Persiste uma lâmpada diretamente no `devices.json` da raiz (formato tinytuya wizard).

    Preserva campos extras (ex.: `mapping`, `product_name`) ao editar uma lâmpada existente.
    """
    root_devices_file.parent.mkdir(parents=True, exist_ok=True)
    raw: Any = []
    if root_devices_file.exists():
        try:
            loaded = json.loads(root_devices_file.read_text(encoding="utf-8"))
            if isinstance(loaded, (list, dict)):
                raw = loaded
        except Exception:
            raw = []

    match_ids = {cid for cid in (original_device_id, config.device_id) if cid}

    if isinstance(raw, dict):
        if isinstance(raw.get("devices"), list):
            entries = raw["devices"]
        elif isinstance(raw.get("smart_lamps"), list):
            entries = raw["smart_lamps"]
        else:
            raw = []
            entries = raw
    else:
        entries = raw

    updated_idx: int | None = None
    for idx, item in enumerate(entries):
        if not isinstance(item, dict):
            continue
        eid = str(item.get("id") or item.get("device_id") or "").strip()
        if eid in match_ids:
            updated_idx = idx
            break

    base_entry: dict[str, Any] = dict(entries[updated_idx]) if updated_idx is not None else {}
    # Atualiza no esquema padrão compatível com tinytuya wizard + Setup Hub
    base_entry["name"] = config.name
    base_entry["id"] = config.device_id
    base_entry["key"] = config.local_key
    base_entry["ip"] = config.ip_address
    base_entry["version"] = str(config.version)
    base_entry["bulb_type"] = config.bulb_type
    if config.mac:
        base_entry["mac"] = config.mac
    base_entry.setdefault("category", config.category or "dj")
    # Remove chaves duplicadas de formato alternativo para manter o JSON limpo
    base_entry.pop("device_id", None)
    base_entry.pop("local_key", None)
    base_entry.pop("ip_address", None)

    if updated_idx is not None:
        entries[updated_idx] = base_entry
    else:
        entries.append(base_entry)

    root_devices_file.write_text(
        json.dumps(raw, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return root_devices_file


def delete_lamp_from_files(
    device_id: str,
    *,
    root_devices_file: Path | None = DEFAULT_ROOT_DEVICES_FILE,
    config_devices_file: Path | None = DEFAULT_CONFIG_DEVICES_FILE,
) -> bool:
    """Remove uma lâmpada de `devices.json` (raiz) e/ou `config/devices.json`."""
    target = device_id.strip()
    if not target:
        return False
    removed_any = False

    if root_devices_file is not None and root_devices_file.exists():
        try:
            raw = json.loads(root_devices_file.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                filtered = [
                    item
                    for item in raw
                    if not (
                        isinstance(item, dict)
                        and str(item.get("id") or item.get("device_id") or "").strip() == target
                    )
                ]
                if len(filtered) != len(raw):
                    root_devices_file.write_text(
                        json.dumps(filtered, indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8",
                    )
                    removed_any = True
            elif isinstance(raw, dict):
                changed = False
                for key in ("devices", "smart_lamps"):
                    arr = raw.get(key)
                    if isinstance(arr, list):
                        filtered = [
                            item
                            for item in arr
                            if not (
                                isinstance(item, dict)
                                and str(item.get("id") or item.get("device_id") or "").strip() == target
                            )
                        ]
                        if len(filtered) != len(arr):
                            raw[key] = filtered
                            changed = True
                if changed:
                    root_devices_file.write_text(
                        json.dumps(raw, indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8",
                    )
                    removed_any = True
        except Exception:
            pass

    if config_devices_file is not None and config_devices_file.exists():
        try:
            raw_cfg = json.loads(config_devices_file.read_text(encoding="utf-8"))
            if isinstance(raw_cfg, dict):
                changed = False
                lamps = raw_cfg.get("smart_lamps")
                if isinstance(lamps, list):
                    filtered = [
                        item
                        for item in lamps
                        if not (
                            isinstance(item, dict)
                            and str(item.get("device_id") or item.get("id") or "").strip() == target
                        )
                    ]
                    if len(filtered) != len(lamps):
                        raw_cfg["smart_lamps"] = filtered
                        changed = True
                single = raw_cfg.get("smart_lamp")
                if isinstance(single, dict):
                    sid = str(single.get("device_id") or single.get("id") or "").strip()
                    if sid == target:
                        raw_cfg.pop("smart_lamp", None)
                        changed = True
                if changed:
                    config_devices_file.write_text(
                        json.dumps(raw_cfg, indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8",
                    )
                    removed_any = True
        except Exception:
            pass

    return removed_any


def test_lamp_connection(
    *,
    device_id: str,
    local_key: str,
    ip_address: str,
    version: float = 3.3,
    bulb_type: str = "B",
    timeout: float = 3.0,
) -> dict[str, Any]:
    """Testa conexão TCP na porta 6668 e leitura de status Tuya LAN de uma lâmpada."""
    clean_id = device_id.strip()
    clean_key = local_key.strip()
    clean_ip = ip_address.strip()

    if not clean_ip:
        return {"ok": False, "latency_ms": 0, "ip_address": "", "dps": {}, "error": "IP da lâmpada não informado."}
    if not clean_id:
        return {"ok": False, "latency_ms": 0, "ip_address": clean_ip, "dps": {}, "error": "Device ID não informado."}
    if not clean_key:
        return {"ok": False, "latency_ms": 0, "ip_address": clean_ip, "dps": {}, "error": "Local Key não informada."}
    if tinytuya is None:
        return {"ok": False, "latency_ms": 0, "ip_address": clean_ip, "dps": {}, "error": "Biblioteca 'tinytuya' não instalada."}

    start = time.monotonic()
    bulb = None
    try:
        bulb = tinytuya.BulbDevice(
            dev_id=clean_id,
            address=clean_ip,
            local_key=clean_key,
            version=float(version),
        )
        bulb.set_socketTimeout(max(1.0, float(timeout)))
        bulb.set_socketRetryLimit(1)
        bulb.set_socketPersistent(False)
        if str(bulb_type).upper() in ("A", "B", "C"):
            bulb.set_bulb_type(str(bulb_type).upper())

        resp = bulb.status()
        latency_ms = max(1, int(round((time.monotonic() - start) * 1000)))
        if isinstance(resp, dict) and "Error" in resp:
            return {
                "ok": False,
                "latency_ms": latency_ms,
                "ip_address": clean_ip,
                "version": str(version),
                "dps": {},
                "error": f"Falha Tuya LAN ({resp.get('Err', '')}): {resp.get('Error')}",
            }

        dps = resp.get("dps", {}) if isinstance(resp, dict) else {}
        return {
            "ok": True,
            "latency_ms": latency_ms,
            "ip_address": clean_ip,
            "version": str(version),
            "dps": dps if isinstance(dps, dict) else {},
            "error": None,
        }
    except Exception as exc:
        latency_ms = max(1, int(round((time.monotonic() - start) * 1000)))
        return {
            "ok": False,
            "latency_ms": latency_ms,
            "ip_address": clean_ip,
            "version": str(version),
            "dps": {},
            "error": f"Erro ao conectar em {clean_ip}:6668 — {exc}",
        }
    finally:
        if bulb is not None:
            try:
                bulb.close()
            except Exception:
                pass


def scan_lan_devices(max_retry: int = 8) -> list[dict[str, Any]]:
    """Varre a rede local (UDP broadcast Tuya) buscando dispositivos e IPs ativos."""
    if tinytuya is None:
        raise RuntimeError("Biblioteca 'tinytuya' não instalada.")

    discovered = tinytuya.deviceScan(verbose=False, maxretry=max_retry) or {}
    results: list[dict[str, Any]] = []
    for ip, info in discovered.items():
        results.append(
            {
                "ip_address": str(info.get("ip") or ip).strip(),
                "device_id": str(info.get("gwId") or info.get("id") or "").strip(),
                "version": str(info.get("version") or "3.3"),
                "product_key": str(info.get("productKey") or ""),
                "mac": str(info.get("mac") or "").strip().lower(),
            }
        )
    return results


def _find_tinytuya_credentials_file(app_dir: Path | None = None) -> Path | None:
    base = Path(app_dir) if app_dir is not None else DEFAULT_ROOT
    for cand in (base / "tinytuya.json", base.parent / "tinytuya.json"):
        if cand.exists() and cand.is_file():
            return cand
    return None


def sync_tuya_cloud_keys_and_ips(
    *,
    app_dir: Path | None = None,
    tinytuya_file: Path | str | None = None,
    devices_files: list[Path] | None = None,
    max_retry: int = 6,
) -> dict[str, Any]:
    """Busca novas `local_key` na Tuya Cloud (`tinytuya.json`) + IPs na LAN e atualiza `devices.json`.

    Útil sempre que uma lâmpada resetar/reparear no app Tuya e rotacionar a chave local.
    Nunca retorna `local_key` ou `apiSecret` na resposta.
    """
    if tinytuya is None:
        raise RuntimeError("Biblioteca 'tinytuya' não instalada.")

    base = Path(app_dir) if app_dir is not None else DEFAULT_ROOT
    cred_path = Path(tinytuya_file) if tinytuya_file is not None else _find_tinytuya_credentials_file(base)
    if cred_path is None or not cred_path.exists():
        raise FileNotFoundError(
            "Arquivo 'tinytuya.json' não encontrado (necessário para consultar a Tuya Cloud). "
            "Copie o tinytuya.json da raiz do projeto ou rode `python -m tinytuya wizard`."
        )

    tt = json.loads(cred_path.read_text(encoding="utf-8"))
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

    # Scan UDP na LAN para atualizar IPs e versões de protocolo
    lan_by_id: dict[str, dict[str, Any]] = {}
    try:
        for d in scan_lan_devices(max_retry=max(2, min(12, max_retry))):
            if d.get("device_id"):
                lan_by_id[d["device_id"]] = d
    except Exception:
        pass

    if devices_files is not None:
        targets = [Path(p) for p in devices_files]
    else:
        targets = [base / "devices.json"]
        for extra in (base.parent / "devices.json", base / "mobile" / "devices.json", base.parent / "mobile" / "devices.json"):
            if extra.exists() and extra.resolve() not in {t.resolve() for t in targets}:
                targets.append(extra)

    keys_updated = 0
    ips_updated = 0
    files_updated: list[str] = []
    lamp_summaries: dict[str, dict[str, Any]] = {}

    for target_idx, target_path in enumerate(targets):
        existing_list: list[dict[str, Any]] = []
        if target_path.exists():
            try:
                parsed = json.loads(target_path.read_text(encoding="utf-8"))
                if isinstance(parsed, list):
                    existing_list = [x for x in parsed if isinstance(x, dict)]
            except Exception:
                existing_list = []

        by_id: dict[str, dict[str, Any]] = {}
        for entry in existing_list:
            did = str(entry.get("id") or entry.get("device_id") or "").strip()
            if did:
                by_id[did] = entry

        file_changed = False
        for did, cinfo in cloud_lamps.items():
            lan_info = lan_by_id.get(did) or {}
            new_ip = str(lan_info.get("ip_address") or "").strip()
            new_ver = str(lan_info.get("version") or "").strip()
            key_changed = False
            ip_changed = False

            if did in by_id:
                entry = by_id[did]
                if entry.get("key") != cinfo["key"]:
                    entry["key"] = cinfo["key"]
                    key_changed = True
                    file_changed = True
                if new_ip and entry.get("ip") != new_ip:
                    entry["ip"] = new_ip
                    ip_changed = True
                    file_changed = True
                if new_ver and str(entry.get("version") or "") != new_ver:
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

            if target_idx == 0:
                if key_changed:
                    keys_updated += 1
                if ip_changed:
                    ips_updated += 1
                lamp_summaries[did] = {
                    "name": cinfo["name"],
                    "device_id": did,
                    "ip_address": final_ip or None,
                    "version": final_ver,
                    "key_updated": key_changed,
                    "ip_updated": ip_changed,
                }

        if file_changed or not target_path.exists():
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_text(
                json.dumps(existing_list, indent=4, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            files_updated.append(str(target_path))

    return {
        "synced_count": len(cloud_lamps),
        "keys_updated": keys_updated,
        "ips_updated": ips_updated,
        "files_updated": files_updated,
        "lamps": list(lamp_summaries.values()),
    }


@dataclass
class _LampUnit:
    config: SmartLampConfig
    resolved_ip: str = ""
    device: Any = None
    connected: bool = False
    last_error: str | None = None
    state: dict[str, Any] = field(
        default_factory=lambda: {
            "power": False,
            "mode": "white",
            "brightness": 800,
            "colour_temp": 500,
            "color_hex": "#ffffff",
            "saturation": 1000,
            "scene": "slide",
            "slide_speed": 70,
            "software_slide_active": False,
        }
    )
    slide_stop: threading.Event = field(default_factory=threading.Event)
    slide_thread: threading.Thread | None = None

    def __post_init__(self) -> None:
        self.resolved_ip = self.config.ip_address

    def to_status_dict(self) -> dict[str, Any]:
        return {
            "device_id": self.config.device_id,
            "name": self.config.name,
            "connected": self.connected,
            "ip_address": self.resolved_ip or None,
            "configured_ip": self.config.ip_address or None,
            "version": self.config.version,
            "bulb_type": self.config.bulb_type,
            "source": self.config.source,
            "error": self.last_error,
            **self.state,
        }


class SmartLampProvider(BaseProvider):
    """Provider multi-lâmpada para controle local (LAN) Tuya com descoberta automática de IP."""

    provider_id = "smart_lamp"
    display_name = "Lâmpadas Smart"

    def __init__(
        self,
        configs: list[SmartLampConfig] | SmartLampConfig | None = None,
        *,
        config: SmartLampConfig | None = None,
        root_devices_file: Path = DEFAULT_ROOT_DEVICES_FILE,
        devices_file: Path = DEFAULT_CONFIG_DEVICES_FILE,
        env_file: Path = DEFAULT_ENV_FILE,
        socket_timeout: float = 2.5,
        auto_discover_ip: bool = True,
        scan_retries: int = 6,
        scan_cooldown_s: float = 15.0,
    ) -> None:
        self._root_devices_file = root_devices_file
        self._devices_file = devices_file
        self._env_file = env_file
        self._socket_timeout = socket_timeout
        self._auto_discover_ip = auto_discover_ip
        self._scan_retries = scan_retries
        self._scan_cooldown_s = scan_cooldown_s

        self._lock = threading.RLock()
        self._units: dict[str, _LampUnit] = {}
        self._lan_ip_cache: dict[str, dict[str, Any]] = {}
        self._last_scan_ts: float = 0.0
        self._last_error: str | None = None

        initial_configs: list[SmartLampConfig]
        if configs is not None:
            initial_configs = [configs] if isinstance(configs, SmartLampConfig) else list(configs)
        elif config is not None:
            initial_configs = [config]
        else:
            initial_configs = load_lamp_configs(
                root_devices_file=root_devices_file,
                config_devices_file=devices_file,
                env_file=env_file,
            )

        self._sync_units_from_configs(initial_configs)

    def _sync_units_from_configs(self, configs: list[SmartLampConfig]) -> None:
        valid_ids: set[str] = set()
        for cfg in configs:
            if not cfg.is_configured:
                continue
            valid_ids.add(cfg.device_id)
            if cfg.device_id in self._units:
                unit = self._units[cfg.device_id]
                old_cfg = unit.config
                ip_changed = cfg.ip_address != old_cfg.ip_address
                creds_changed = (
                    cfg.local_key != old_cfg.local_key
                    or abs(cfg.version - old_cfg.version) > 0.01
                    or cfg.bulb_type != old_cfg.bulb_type
                )
                unit.config = cfg
                if ip_changed or creds_changed or (cfg.ip_address and not unit.connected and unit.resolved_ip != cfg.ip_address):
                    self._close_unit(unit)
                    unit.resolved_ip = cfg.ip_address
                    unit.last_error = None
                elif not unit.resolved_ip and cfg.ip_address:
                    unit.resolved_ip = cfg.ip_address
            else:
                self._units[cfg.device_id] = _LampUnit(config=cfg)

        for obsolete_id in [uid for uid in self._units if uid not in valid_ids]:
            self._close_unit(self._units.pop(obsolete_id))

        if len(self._units) == 1:
            self.display_name = next(iter(self._units.values())).config.name
        else:
            self.display_name = "Lâmpadas Smart"

    @property
    def configs(self) -> list[SmartLampConfig]:
        with self._lock:
            return [u.config for u in self._units.values()]

    @property
    def config(self) -> SmartLampConfig:
        cfgs = self.configs
        return cfgs[0] if cfgs else SmartLampConfig()

    def reload_devices(self) -> list[SmartLampConfig]:
        """Recarrega dinamicamente `devices.json` / `config/devices.json` (ex.: após adicionar nova lâmpada)."""
        with self._lock:
            loaded = load_lamp_configs(
                root_devices_file=self._root_devices_file,
                config_devices_file=self._devices_file,
                env_file=self._env_file,
            )
            self._sync_units_from_configs(loaded)
            return loaded

    def _refresh_lan_discovery(self, *, force: bool = False) -> dict[str, dict[str, Any]]:
        """Executa scan UDP único na LAN com cache/cooldown para resolver IPs alterados por DHCP."""
        if not self._auto_discover_ip or tinytuya is None:
            return self._lan_ip_cache

        now = time.monotonic()
        if not force and self._lan_ip_cache and (now - self._last_scan_ts) < self._scan_cooldown_s:
            return self._lan_ip_cache

        try:
            found = scan_lan_devices(max_retry=self._scan_retries)
            cache: dict[str, dict[str, Any]] = {}
            for item in found:
                if item["device_id"]:
                    cache[item["device_id"]] = item
                if item["mac"]:
                    cache[f"mac:{item['mac']}"] = item
            self._lan_ip_cache = cache
            self._last_scan_ts = now
        except Exception:
            self._last_scan_ts = now
        return self._lan_ip_cache

    def _resolve_discovered_info(self, unit: _LampUnit) -> dict[str, Any] | None:
        if unit.config.device_id in self._lan_ip_cache:
            return self._lan_ip_cache[unit.config.device_id]
        if unit.config.mac and f"mac:{unit.config.mac}" in self._lan_ip_cache:
            return self._lan_ip_cache[f"mac:{unit.config.mac}"]
        return None

    def _try_connect_unit_at_ip(self, unit: _LampUnit, ip_address: str, version: float) -> bool:
        assert tinytuya is not None
        bulb = tinytuya.BulbDevice(
            dev_id=unit.config.device_id,
            address=ip_address,
            local_key=unit.config.local_key,
            version=version,
        )
        bulb.set_socketTimeout(self._socket_timeout)
        bulb.set_socketRetryLimit(1)
        bulb.set_socketPersistent(False)
        if unit.config.bulb_type in ("A", "B", "C"):
            bulb.set_bulb_type(unit.config.bulb_type)

        resp = bulb.status()
        if isinstance(resp, dict) and "Error" in resp:
            unit.last_error = f"Falha LAN Tuya em {ip_address} ({resp.get('Err', '')}): {resp.get('Error')}"
            try:
                bulb.close()
            except Exception:
                pass
            return False

        unit.device = bulb
        unit.resolved_ip = ip_address
        unit.config.version = version
        unit.connected = True
        unit.last_error = None
        self._sync_state_from_dps(unit, resp)
        return True

    def _connect_unit(self, unit: _LampUnit, *, allow_lan_scan: bool = True) -> bool:
        if tinytuya is None:
            unit.connected = False
            unit.last_error = "Biblioteca 'tinytuya' não instalada."
            return False

        # 1) Tenta primeiro o IP configurado em devices.json e eventual IP em cache (deduplicados)
        candidates: list[str] = []
        for ip in (unit.config.ip_address, unit.resolved_ip):
            if ip and ip not in candidates:
                candidates.append(ip)
        for candidate_ip in candidates:
            try:
                if self._try_connect_unit_at_ip(unit, candidate_ip, unit.config.version):
                    return True
            except Exception as exc:
                unit.last_error = f"Erro ao conectar em {candidate_ip}: {exc}"

        # 2) Descoberta automática de IP na LAN caso IP esteja vazio ou tenha mudado via DHCP
        if allow_lan_scan and self._auto_discover_ip:
            self._refresh_lan_discovery(force=True)
            found = self._resolve_discovered_info(unit)
            if found and found.get("ip_address"):
                new_ip = str(found["ip_address"])
                try:
                    ver = float(found.get("version") or unit.config.version)
                except (TypeError, ValueError):
                    ver = unit.config.version
                if new_ip not in candidates:
                    try:
                        if self._try_connect_unit_at_ip(unit, new_ip, ver):
                            return True
                    except Exception as exc:
                        unit.last_error = f"IP descoberto ({new_ip}), mas conexão falhou: {exc}"

        unit.connected = False
        if not unit.last_error:
            unit.last_error = (
                f"Não foi possível localizar '{unit.config.name}' ({unit.config.device_id}) na rede local."
            )
        return False

    def connect(self) -> bool:
        with self._lock:
            if tinytuya is None:
                self._last_error = "Biblioteca 'tinytuya' não instalada."
                return False

            if not self._units:
                self.reload_devices()

            if not self._units:
                self._last_error = (
                    "Nenhuma lâmpada configurada. Execute `tinytuya wizard` (devices.json) "
                    "ou `tests/test_smart_lamp.py --wizard`."
                )
                return False

            # Primeira passagem rápida pelos IPs já conhecidos; se alguma precisar de IP, faz 1 scan compartilhado
            needs_scan: list[_LampUnit] = []
            any_connected = False
            for unit in self._units.values():
                if unit.resolved_ip or unit.config.ip_address:
                    if self._connect_unit(unit, allow_lan_scan=False):
                        any_connected = True
                    else:
                        needs_scan.append(unit)
                else:
                    needs_scan.append(unit)

            if needs_scan and self._auto_discover_ip:
                self._refresh_lan_discovery(force=True)
                for unit in needs_scan:
                    found = self._resolve_discovered_info(unit)
                    if found and found.get("ip_address"):
                        try:
                            ver = float(found.get("version") or unit.config.version)
                        except (TypeError, ValueError):
                            ver = unit.config.version
                        try:
                            if self._try_connect_unit_at_ip(unit, str(found["ip_address"]), ver):
                                any_connected = True
                        except Exception as exc:
                            unit.last_error = f"Falha ao conectar no IP descoberto {found['ip_address']}: {exc}"

            if any_connected:
                self._last_error = None
            else:
                errors = [f"{u.config.name}: {u.last_error}" for u in self._units.values() if u.last_error]
                self._last_error = " | ".join(errors) or "Nenhuma lâmpada conectada na rede local."
            return any_connected

    @staticmethod
    def _sync_state_from_dps(unit: _LampUnit, status_resp: Any) -> None:
        if not isinstance(status_resp, dict):
            return
        dps = status_resp.get("dps")
        if not isinstance(dps, dict):
            return

        if "20" in dps:
            unit.state["power"] = bool(dps["20"])
        elif "1" in dps:
            unit.state["power"] = bool(dps["1"])

        if "21" in dps:
            unit.state["mode"] = str(dps["21"])
        elif "2" in dps:
            unit.state["mode"] = str(dps["2"])

        if "22" in dps:
            unit.state["brightness"] = int(dps["22"])
        if "23" in dps:
            unit.state["colour_temp"] = int(dps["23"])

    def get_status(self, *, refresh_hardware: bool = True) -> ProviderStatus:
        with self._lock:
            if refresh_hardware:
                for unit in self._units.values():
                    if unit.connected and unit.device is not None and not unit.state["software_slide_active"]:
                        try:
                            resp = unit.device.status()
                            if isinstance(resp, dict) and "Error" in resp:
                                unit.connected = False
                                unit.last_error = str(resp.get("Error"))
                            else:
                                self._sync_state_from_dps(unit, resp)
                                unit.last_error = None
                        except Exception as exc:
                            unit.connected = False
                            unit.last_error = str(exc)

            lamp_list = [u.to_status_dict() for u in self._units.values()]
            connected_count = sum(1 for u in self._units.values() if u.connected)
            primary = next(iter(self._units.values()), None)
            summary_state = dict(primary.state) if primary else {
                "power": False,
                "mode": "white",
                "brightness": 800,
                "colour_temp": 500,
                "color_hex": "#ffffff",
                "saturation": 1000,
                "scene": "slide",
                "slide_speed": 70,
                "software_slide_active": False,
            }

            return ProviderStatus(
                provider_id=self.provider_id,
                name=self.display_name,
                connected=connected_count > 0,
                connection_type="lan" if connected_count > 0 else "disconnected",
                state={
                    **summary_state,
                    "configured": len(self._units) > 0,
                    "lamp_count": len(lamp_list),
                    "connected_count": connected_count,
                    "ip_address": primary.resolved_ip if primary else None,
                    "version": primary.config.version if primary else 3.3,
                    "lamps": lamp_list,
                    "available_scenes": {k: v["label"] for k, v in NATIVE_SCENES.items()},
                },
                error=None if connected_count > 0 else self._last_error,
            )

    def _resolve_target_units(self, payload: dict[str, Any]) -> list[_LampUnit]:
        units = list(self._units.values())
        if not units:
            return []

        if "device_ids" in payload and isinstance(payload["device_ids"], list):
            wanted = {str(x).strip() for x in payload["device_ids"]}
            return [u for u in units if u.config.device_id in wanted]

        selector = payload.get("device_id") or payload.get("lamp") or payload.get("target")
        if selector is None or str(selector).strip().lower() in ("", "all", "*"):
            return units

        sel_str = str(selector).strip()
        if sel_str in self._units:
            return [self._units[sel_str]]
        if sel_str.isdigit():
            idx = int(sel_str)
            if 0 <= idx < len(units):
                return [units[idx]]

        sel_lower = sel_str.lower()
        matched = [u for u in units if sel_lower in u.config.name.lower()]
        return matched

    def set_state(self, payload: dict[str, Any]) -> bool:
        """Aplica comandos em todas as lâmpadas ou em uma lâmpada específica (`device_id` / `lamp`).

        Também aceita `{"lamps": {"<device_id>": { ... }}}` para controlar múltiplas lâmpadas
        com estados diferentes em uma única chamada (ex.: Cenas), pulando lâmpadas marcadas
        com `enabled: false` ou `action: "ignore"`.
        """
        if payload.get("enabled") is False or payload.get("ignore") is True or str(payload.get("action") or "").strip().lower() in ("ignore", "skip", "none"):
            return True

        with self._lock:
            if not self._units:
                self.reload_devices()
            if not self._units:
                self._last_error = "Nenhuma lâmpada configurada em devices.json."
                return False

            # Suporte a overrides individuais por lâmpada em uma mesma cena
            if isinstance(payload.get("lamps"), dict):
                any_ok = False
                any_attempted = False
                for dev_id, sub_payload in payload["lamps"].items():
                    if not isinstance(sub_payload, dict):
                        continue
                    if (
                        sub_payload.get("enabled") is False
                        or sub_payload.get("ignore") is True
                        or str(sub_payload.get("action") or "").strip().lower() in ("ignore", "skip", "none")
                    ):
                        continue
                    any_attempted = True
                    merged = {**sub_payload, "device_id": dev_id}
                    if self.set_state(merged):
                        any_ok = True
                return True if not any_attempted else any_ok

            targets = self._resolve_target_units(payload)
            if not targets:
                self._last_error = f"Lâmpada alvo não encontrada: {payload.get('device_id') or payload.get('lamp')}"
                return False

            any_ok = False
            for unit in targets:
                if self._apply_unit_state(unit, payload):
                    any_ok = True

            if any_ok:
                self._last_error = None
            else:
                errs = [f"{u.config.name}: {u.last_error}" for u in targets if u.last_error]
                self._last_error = " | ".join(errs) or "Falha ao enviar comando para as lâmpadas."
            return any_ok

    def _apply_unit_state(self, unit: _LampUnit, payload: dict[str, Any]) -> bool:
        if not unit.connected or unit.device is None:
            if not self._connect_unit(unit, allow_lan_scan=True):
                return False

        assert unit.device is not None
        try:
            if payload.get("power") is False:
                self._stop_software_slide(unit)
                unit.device.turn_off(nowait=True)
                unit.state["power"] = False
                unit.last_error = None
                return True

            mode = str(payload.get("mode", "")).strip().lower()
            if mode != "slide_software":
                self._stop_software_slide(unit)

            if payload.get("power") is True:
                unit.device.turn_on(nowait=True)
                unit.state["power"] = True

            if mode == "white" or (not mode and ("colour_temp" in payload or "temperature" in payload)):
                brightness = int(_clamp(payload.get("brightness", unit.state["brightness"]), 10, 1000))
                raw_temp = payload.get("colour_temp", payload.get("temperature", unit.state["colour_temp"]))
                colour_temp = int(_clamp(raw_temp, 0, 1000))
                unit.device.set_white(brightness=brightness, colourtemp=colour_temp, nowait=True)
                unit.state.update(
                    {
                        "power": True,
                        "mode": "white",
                        "brightness": brightness,
                        "colour_temp": colour_temp,
                    }
                )
                unit.last_error = None
                return True

            if mode in ("colour", "color", "rgb") or (not mode and "color" in payload):
                r, g, b = parse_color_rgb(payload.get("color", unit.state["color_hex"]))
                h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
                if "saturation" in payload:
                    s = _clamp(float(payload["saturation"]) / 1000.0, 0.0, 1.0)
                if "brightness" in payload:
                    v = _clamp(float(payload["brightness"]) / 1000.0, 0.01, 1.0)

                unit.device.set_hsv(h, s, v, nowait=True)
                unit.state.update(
                    {
                        "power": True,
                        "mode": "colour",
                        "color_hex": "#{:02x}{:02x}{:02x}".format(r, g, b),
                        "saturation": int(round(s * 1000)),
                        "brightness": int(round(v * 1000)),
                    }
                )
                unit.last_error = None
                return True

            if mode in ("scene", "slide"):
                scene_key = str(payload.get("scene", "slide")).strip().lower()
                scene_def = NATIVE_SCENES.get(scene_key, NATIVE_SCENES["slide"])
                speed = int(_clamp(payload.get("speed", unit.state["slide_speed"]), 10, 100))
                brightness = int(_clamp(payload.get("brightness", unit.state["brightness"]), 10, 1000))
                saturation = int(_clamp(payload.get("saturation", unit.state["saturation"]), 0, 1000))

                scene_hex = build_tuya_slide_scene_v2(
                    scene_id=scene_def["scene_id"],
                    speed=speed,
                    brightness=brightness,
                    saturation=saturation,
                    hues=scene_def["hues"],
                )
                if unit.config.bulb_type == "B":
                    unit.device.set_multiple_values({"20": True, "21": "scene", "25": scene_hex}, nowait=True)
                else:
                    unit.device.set_scene(scene_def["scene_id"], nowait=True)

                unit.state.update(
                    {
                        "power": True,
                        "mode": "scene",
                        "scene": scene_key,
                        "slide_speed": speed,
                        "brightness": brightness,
                        "saturation": saturation,
                    }
                )
                unit.last_error = None
                return True

            if mode == "slide_software":
                speed = int(_clamp(payload.get("speed", unit.state["slide_speed"]), 10, 100))
                brightness = int(_clamp(payload.get("brightness", unit.state["brightness"]), 10, 1000))
                saturation = int(_clamp(payload.get("saturation", unit.state["saturation"]), 0, 1000))
                self._start_software_slide(unit, speed=speed, brightness=brightness, saturation=saturation)
                unit.last_error = None
                return True

            if "brightness" in payload and not mode:
                brightness = int(_clamp(payload["brightness"], 10, 1000))
                unit.device.set_brightness(brightness, nowait=True)
                unit.state["brightness"] = brightness

            unit.last_error = None
            return True
        except Exception as exc:
            unit.connected = False
            unit.last_error = f"Falha ao enviar comando para '{unit.config.name}': {exc}"
            return False

    def _start_software_slide(self, unit: _LampUnit, *, speed: int, brightness: int, saturation: int) -> None:
        self._stop_software_slide(unit)
        unit.slide_stop.clear()
        unit.state.update(
            {
                "power": True,
                "mode": "slide_software",
                "slide_speed": speed,
                "brightness": brightness,
                "saturation": saturation,
                "software_slide_active": True,
            }
        )

        def _loop() -> None:
            hue = 0.0
            interval_s = max(0.25, 1.35 - (speed / 100.0) * 1.05)
            step_hue = 0.025
            sat_f = _clamp(saturation / 1000.0, 0.0, 1.0)
            val_f = _clamp(brightness / 1000.0, 0.05, 1.0)

            while not unit.slide_stop.is_set():
                with self._lock:
                    if not unit.connected or unit.device is None:
                        break
                    try:
                        unit.device.set_hsv(hue, sat_f, val_f, nowait=True)
                    except Exception as exc:
                        unit.last_error = f"Slide software interrompido: {exc}"
                        break
                hue = (hue + step_hue) % 1.0
                if unit.slide_stop.wait(interval_s):
                    break

            with self._lock:
                unit.state["software_slide_active"] = False

        unit.slide_thread = threading.Thread(
            target=_loop,
            name=f"smart-lamp-slide-{unit.config.device_id[-4:]}",
            daemon=True,
        )
        unit.slide_thread.start()

    @staticmethod
    def _stop_software_slide(unit: _LampUnit) -> None:
        unit.slide_stop.set()
        if unit.slide_thread and unit.slide_thread.is_alive():
            unit.slide_thread.join(timeout=1.0)
        unit.slide_thread = None
        unit.state["software_slide_active"] = False

    def _close_unit(self, unit: _LampUnit) -> None:
        self._stop_software_slide(unit)
        if unit.device is not None:
            try:
                unit.device.close()
            except Exception:
                pass
        unit.device = None
        unit.connected = False

    def disconnect(self) -> None:
        with self._lock:
            for unit in self._units.values():
                self._close_unit(unit)
