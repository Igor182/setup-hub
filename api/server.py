"""Servidor local FastAPI (REST + WebSockets) do Setup Hub.

Responsável pela comunicação em tempo real entre o Backend (Providers + Motor de Cenas)
e a Interface Gráfica (WebView2/navegador), incluindo debounce para sliders contínuos.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from core.game_monitor import list_running_processes
from core.hub import SetupHubManager
from core.paths import get_resource_dir
from core.updater import apply_update, check_for_updates, get_current_version_info
from providers.smart_lamp import _parse_wizard_entry, scan_lan_devices, test_lamp_connection
from windows.autostart import is_autostart_enabled, set_autostart

UI_DIR = get_resource_dir() / "ui"


class ProviderStateRequest(BaseModel):
    payload: dict[str, Any] = Field(default_factory=dict)
    debounce: bool = False
    delay_ms: int | None = None


class SceneUpsertRequest(BaseModel):
    id: str
    name: str
    description: str = ""
    icon: str = "sparkles"
    accent: str = "#3291ff"
    is_master_off: bool = False
    actions: dict[str, dict[str, Any]] = Field(default_factory=dict)


class SmartLampUpsertRequest(BaseModel):
    name: str
    device_id: str
    local_key: str = ""
    ip_address: str = ""
    version: float = 3.3
    bulb_type: str = "B"
    mac: str = ""
    original_device_id: str | None = None


class SmartLampTestRequest(BaseModel):
    device_id: str = ""
    local_key: str = ""
    ip_address: str = ""
    version: float = 3.3
    bulb_type: str = "B"
    timeout: float = 3.0


class JsonImportRequest(BaseModel):
    content: str = ""
    data: Any = None


class ConfigUpdateRequest(BaseModel):
    updates: dict[str, Any] = Field(default_factory=dict)


class AutostartRequest(BaseModel):
    enabled: bool
    start_in_tray: bool = True


class PlatformProfileRequest(BaseModel):
    mode: str = "auto"


class GameProfileUpsertRequest(BaseModel):
    exe: str
    preset: str
    name: str = ""
    lightbar: str | None = None
    controller_id: str = "all"
    enabled: bool = True


class AutoModeRequest(BaseModel):
    enabled: bool


class DualSenseLedsRequest(BaseModel):
    controller_id: str | None = None
    lightbar: str | None = None
    mic_led: int | str | bool | None = None
    player_led: int | str | bool | None = None


class DualSenseTriggersRequest(BaseModel):
    controller_id: str | None = None
    preset: str | None = None
    l2: dict[str, Any] | None = None
    r2: dict[str, Any] | None = None
    reset: bool = False


class DualSenseLightbarRequest(BaseModel):
    controller_id: str | None = None
    lightbar: str | None = None
    color: str | None = None


class DualSenseDisconnectRequest(BaseModel):
    controller_id: str | None = None


class DualSenseRenameRequest(BaseModel):
    name: str


class MidiConfigUpdateRequest(BaseModel):
    virtual_port: str | None = None
    auto_reconnect: bool | None = None
    auto_start_loopmidi: bool | None = None
    device_name_filter: str | None = None
    preferred_ble_address: str | None = None
    loopmidi_path: str | None = None
    cubesuite_path: str | None = None


class MidiUsbMonitorRequest(BaseModel):
    enabled: bool = True


class MidiMappingUpsertRequest(BaseModel):
    id: str | None = None
    button: str
    label: str = ""
    amplitube_role: str = ""
    midi: dict[str, Any] | None = None
    clear_midi: bool = False


class WebSocketBroadcaster:
    """Gerencia clientes WebSocket ativos e faz broadcast thread-safe a partir de threads de hardware."""

    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    async def broadcast_async(self, message: dict[str, Any]) -> None:
        stale: list[WebSocket] = []
        for ws in list(self._clients):
            try:
                await ws.send_json(message)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self._clients.discard(ws)

    def broadcast_from_thread(self, message: dict[str, Any]) -> None:
        if self._loop is None or self._loop.is_closed() or not self._clients:
            return
        try:
            asyncio.run_coroutine_threadsafe(self.broadcast_async(message), self._loop)
        except Exception:
            pass


def create_app(
    *,
    hub: SetupHubManager | None = None,
    auto_connect: bool = True,
) -> FastAPI:
    manager = hub or SetupHubManager()
    broadcaster = WebSocketBroadcaster()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        broadcaster.bind_loop(asyncio.get_running_loop())
        unsubscribe = manager.subscribe(broadcaster.broadcast_from_thread)
        if auto_connect:
            manager.connect_all(background=True)
            manager.start_background_watchers()
        try:
            yield
        finally:
            unsubscribe()
            manager.shutdown()

    app = FastAPI(
        title="Setup Hub Local API",
        version="0.3.0",
        lifespan=lifespan,
    )
    app.state.hub = manager
    app.state.broadcaster = broadcaster

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def disable_ui_asset_cache(request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        if path in ("/", "/index.html") or path.startswith(("/js/", "/css/")):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "providers": list(manager.providers.keys()),
        }

    @app.get("/api/state")
    def get_state(refresh: bool = False) -> dict[str, Any]:
        return manager.get_snapshot(refresh_hardware=refresh)

    @app.get("/api/providers/{provider_id}")
    def get_provider(provider_id: str, refresh: bool = False) -> dict[str, Any]:
        try:
            return manager.get_provider_status(provider_id, refresh_hardware=refresh)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/providers/{provider_id}/state")
    def set_provider_state(provider_id: str, body: ProviderStateRequest) -> dict[str, Any]:
        try:
            return manager.update_provider_state(
                provider_id,
                body.payload,
                debounce=body.debounce,
                delay_ms=body.delay_ms,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/providers/{provider_id}/reconnect")
    def reconnect_provider(provider_id: str) -> dict[str, Any]:
        try:
            return manager.reconnect_provider(provider_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/scenes")
    def list_scenes() -> dict[str, Any]:
        return {
            "scenes": manager.scene_engine.list_scenes(),
            "active_scene_id": manager.scene_engine.active_scene_id,
        }

    @app.post("/api/scenes/{scene_id}/apply")
    def apply_scene(scene_id: str) -> dict[str, Any]:
        try:
            return manager.apply_scene(scene_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/scenes")
    def upsert_scene(body: SceneUpsertRequest) -> dict[str, Any]:
        return manager.upsert_scene(body.model_dump())

    @app.put("/api/scenes/{scene_id}")
    def update_scene(scene_id: str, body: SceneUpsertRequest) -> dict[str, Any]:
        data = body.model_dump()
        data["id"] = scene_id
        return manager.upsert_scene(data)

    @app.delete("/api/scenes/{scene_id}")
    def delete_scene(scene_id: str) -> dict[str, Any]:
        deleted = manager.delete_scene(scene_id)
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Cena não encontrada: {scene_id}")
        return {"deleted": True, "scene_id": scene_id}

    @app.post("/api/master/off")
    def master_off() -> dict[str, Any]:
        return manager.turn_off_all()

    @app.get("/api/dualsense/status")
    def get_dualsense_status(controller_id: str | None = None, refresh: bool = False) -> dict[str, Any]:
        try:
            return manager.get_dualsense_status(controller_id=controller_id, refresh_hardware=refresh)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/dualsense/triggers")
    def set_dualsense_triggers(body: DualSenseTriggersRequest) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if body.controller_id is not None:
            payload["controller_id"] = body.controller_id
        if body.reset:
            payload["reset"] = True
        if body.preset is not None:
            payload["preset"] = body.preset
        if body.l2 is not None:
            payload["l2"] = body.l2
        if body.r2 is not None:
            payload["r2"] = body.r2
        if not payload or set(payload.keys()) == {"controller_id"}:
            return manager.get_dualsense_status(controller_id=body.controller_id, refresh_hardware=False)
        try:
            return manager.update_provider_state("dualsense", payload, debounce=False)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/dualsense/lightbar")
    def set_dualsense_lightbar(body: DualSenseLightbarRequest) -> dict[str, Any]:
        color_hex = body.lightbar or body.color
        if not color_hex:
            raise HTTPException(status_code=400, detail="Informe 'lightbar' (ex.: '#3291ff').")
        payload: dict[str, Any] = {"lightbar": color_hex}
        if body.controller_id is not None:
            payload["controller_id"] = body.controller_id
        try:
            return manager.update_provider_state("dualsense", payload, debounce=False)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/dualsense/disconnect")
    def disconnect_dualsense(
        controller_id: str | None = None,
        body: DualSenseDisconnectRequest | None = Body(default=None),
    ) -> dict[str, Any]:
        target_id = (body.controller_id if body is not None else None) or controller_id
        return manager.disconnect_dualsense_bluetooth(controller_id=target_id)

    @app.post("/api/dualsense/controllers/{controller_id}/rename")
    def rename_dualsense_controller(controller_id: str, body: DualSenseRenameRequest) -> dict[str, Any]:
        try:
            return manager.rename_dualsense_controller(controller_id, body.name)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/dualsense/leds")
    def set_dualsense_leds(body: DualSenseLedsRequest) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if body.controller_id is not None:
            payload["controller_id"] = body.controller_id
        if body.lightbar is not None:
            payload["lightbar"] = body.lightbar
        if body.mic_led is not None:
            payload["mic_led"] = body.mic_led
        if body.player_led is not None:
            payload["player_led"] = body.player_led
        if not payload or set(payload.keys()) == {"controller_id"}:
            return manager.get_dualsense_status(controller_id=body.controller_id, refresh_hardware=False)
        try:
            return manager.update_provider_state("dualsense", payload, debounce=False)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/dualsense/game-profiles")
    def get_dualsense_game_profiles() -> dict[str, Any]:
        return manager.get_game_profiles()

    @app.post("/api/dualsense/game-profiles")
    def upsert_dualsense_game_profile(body: GameProfileUpsertRequest) -> dict[str, Any]:
        try:
            return manager.upsert_game_profile(
                exe=body.exe,
                preset=body.preset,
                name=body.name,
                lightbar=body.lightbar,
                controller_id=body.controller_id,
                enabled=body.enabled,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/dualsense/game-profiles/{exe}")
    def delete_dualsense_game_profile(exe: str) -> dict[str, Any]:
        deleted, state = manager.delete_game_profile(exe)
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Perfil de jogo não encontrado: {exe}")
        return {"deleted": True, "exe": exe, **state}

    @app.post("/api/dualsense/auto-mode")
    def set_dualsense_auto_mode(body: AutoModeRequest) -> dict[str, Any]:
        return manager.set_dualsense_auto_mode(body.enabled)

    # ---------------- M-Vave Chocolate (BLE-MIDI / USB / loopMIDI / CubeSuite) ----------------

    @app.get("/api/midi/status")
    def get_midi_status() -> dict[str, Any]:
        try:
            return manager.get_provider_status("mvave_chocolate", refresh_hardware=False)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/midi/ble/connect")
    def start_midi_ble_bridge() -> dict[str, Any]:
        try:
            midi = manager.get_midi_provider()
            res = midi.start_ble_bridge()
            return {**res, "status": midi.get_status().to_dict()}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/midi/ble/disconnect")
    def stop_midi_ble_bridge() -> dict[str, Any]:
        try:
            midi = manager.get_midi_provider()
            res = midi.stop_ble_bridge()
            return {**res, "status": midi.get_status().to_dict()}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/midi/usb/monitor")
    def toggle_midi_usb_monitor(body: MidiUsbMonitorRequest) -> dict[str, Any]:
        try:
            midi = manager.get_midi_provider()
            if body.enabled:
                res = midi.start_usb_monitor()
            else:
                midi.stop_usb_monitor()
                res = {"active": False, "port": None, "error": None}
            return {**res, "status": midi.get_status().to_dict()}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/midi/loopmidi/start")
    def start_loopmidi() -> dict[str, Any]:
        try:
            midi = manager.get_midi_provider()
            res = midi.ensure_loopmidi_running(wait_s=2.5)
            return {**res, "status": midi.get_status().to_dict()}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/midi/cubesuite/launch")
    def launch_cubesuite() -> dict[str, Any]:
        try:
            midi = manager.get_midi_provider()
            return midi.launch_cubesuite()
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.put("/api/midi/config")
    def update_midi_config(body: MidiConfigUpdateRequest) -> dict[str, Any]:
        try:
            midi = manager.get_midi_provider()
            updates = {k: v for k, v in body.model_dump().items() if v is not None}
            cfg = midi.update_config(updates)
            return {"config": cfg, "status": midi.get_status().to_dict()}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/midi/capture/cancel")
    def cancel_midi_capture() -> dict[str, Any]:
        try:
            midi = manager.get_midi_provider()
            return {**midi.cancel_capture(), "status": midi.get_status().to_dict()}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/midi/capture/{mapping_id}")
    def arm_midi_capture(mapping_id: str) -> dict[str, Any]:
        try:
            midi = manager.get_midi_provider()
            return {**midi.arm_capture(mapping_id), "status": midi.get_status().to_dict()}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/midi/mappings")
    def upsert_midi_mapping(body: MidiMappingUpsertRequest) -> dict[str, Any]:
        try:
            midi = manager.get_midi_provider()
            saved = midi.upsert_mapping(
                mapping_id=body.id,
                button=body.button,
                label=body.label,
                amplitube_role=body.amplitube_role,
                midi=None if body.clear_midi else body.midi,
                preserve_midi_if_none=not body.clear_midi,
            )
            return {"mapping": saved, "status": midi.get_status().to_dict()}
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/midi/mappings/{mapping_id}")
    def delete_midi_mapping(mapping_id: str) -> dict[str, Any]:
        try:
            midi = manager.get_midi_provider()
            deleted = midi.delete_mapping(mapping_id)
            if not deleted:
                raise HTTPException(status_code=404, detail=f"Mapeamento não encontrado: {mapping_id}")
            return {"deleted": True, "mapping_id": mapping_id, "status": midi.get_status().to_dict()}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/midi/log/clear")
    def clear_midi_log() -> dict[str, Any]:
        try:
            midi = manager.get_midi_provider()
            midi.clear_log()
            return {"cleared": True, "status": midi.get_status().to_dict()}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/system/running-processes")
    def get_running_processes() -> dict[str, Any]:
        procs = list_running_processes(include_system=False)
        return {"processes": procs, "count": len(procs)}

    @app.get("/api/config")
    def get_config() -> dict[str, Any]:
        return manager.config_manager.get_public_devices_config()

    @app.put("/api/config")
    def update_config(body: ConfigUpdateRequest) -> dict[str, Any]:
        manager.config_manager.save_devices_config(body.updates)
        return manager.config_manager.get_public_devices_config()

    @app.get("/api/system/autostart")
    def get_autostart() -> dict[str, Any]:
        return {"enabled": is_autostart_enabled()}

    @app.post("/api/system/autostart")
    def update_autostart(body: AutostartRequest) -> dict[str, Any]:
        res = set_autostart(body.enabled, start_in_tray=body.start_in_tray)
        manager.config_manager.save_devices_config({"app": {"autostart": bool(res.get("enabled", False))}})
        return res

    @app.get("/api/system/platform")
    def get_platform_profile() -> dict[str, Any]:
        return manager.get_platform_info()

    @app.put("/api/system/platform")
    @app.post("/api/system/platform")
    def update_platform_profile(body: PlatformProfileRequest) -> dict[str, Any]:
        try:
            platform_info = manager.set_platform_profile_mode(body.mode)
            return {
                "platform": platform_info,
                "snapshot": manager.get_snapshot(refresh_hardware=False),
            }
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/update/status")
    def get_update_status() -> dict[str, Any]:
        return get_current_version_info()

    @app.get("/api/update/check")
    def check_update() -> dict[str, Any]:
        return check_for_updates()

    @app.post("/api/update/apply")
    def apply_update_endpoint() -> dict[str, Any]:
        return apply_update()

    @app.get("/api/lamps")
    def list_lamps() -> dict[str, Any]:
        configured = manager.config_manager.list_smart_lamps(include_secret=False)
        status = manager.get_provider_status("smart_lamp", refresh_hardware=False) if "smart_lamp" in manager.providers else {}
        live_by_id = {
            str(item.get("device_id") or ""): item
            for item in ((status.get("state") or {}).get("lamps") or [])
            if isinstance(item, dict)
        }
        enriched = []
        for lamp in configured:
            live = live_by_id.get(lamp["device_id"], {})
            enriched.append(
                {
                    **lamp,
                    "connected": bool(live.get("connected", False)),
                    "resolved_ip": live.get("ip_address") or lamp.get("ip_address") or "",
                    "error": live.get("error"),
                }
            )
        return {"lamps": enriched, "count": len(enriched), "status": status}

    @app.post("/api/lamps")
    def upsert_lamp(body: SmartLampUpsertRequest) -> dict[str, Any]:
        try:
            saved = manager.config_manager.upsert_smart_lamp(
                name=body.name,
                device_id=body.device_id,
                local_key=body.local_key,
                ip_address=body.ip_address,
                version=body.version,
                bulb_type=body.bulb_type,
                mac=body.mac,
                original_device_id=body.original_device_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        status = manager.reload_smart_lamps()
        return {"lamp": saved.to_dict(include_secret=False), "status": status}

    @app.put("/api/lamps/{device_id}")
    def update_lamp(device_id: str, body: SmartLampUpsertRequest) -> dict[str, Any]:
        try:
            saved = manager.config_manager.upsert_smart_lamp(
                name=body.name,
                device_id=body.device_id or device_id,
                local_key=body.local_key,
                ip_address=body.ip_address,
                version=body.version,
                bulb_type=body.bulb_type,
                mac=body.mac,
                original_device_id=device_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        status = manager.reload_smart_lamps()
        return {"lamp": saved.to_dict(include_secret=False), "status": status}

    @app.delete("/api/lamps/{device_id}")
    def delete_lamp(device_id: str) -> dict[str, Any]:
        deleted = manager.config_manager.delete_smart_lamp(device_id)
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Lâmpada não encontrada: {device_id}")
        status = manager.reload_smart_lamps()
        return {"deleted": True, "device_id": device_id, "status": status}

    @app.post("/api/lamps/test")
    def test_lamp(body: SmartLampTestRequest) -> dict[str, Any]:
        stored = manager.config_manager.get_smart_lamp(body.device_id) if body.device_id else None
        effective_key = body.local_key.strip() or (stored.local_key if stored is not None else "")
        effective_ip = body.ip_address.strip() or (stored.ip_address if stored is not None else "")
        effective_ver = body.version if body.version else (stored.version if stored is not None else 3.3)
        effective_type = body.bulb_type or (stored.bulb_type if stored is not None else "B")
        return test_lamp_connection(
            device_id=body.device_id or (stored.device_id if stored is not None else ""),
            local_key=effective_key,
            ip_address=effective_ip,
            version=effective_ver,
            bulb_type=effective_type,
            timeout=max(1.0, min(8.0, float(body.timeout))),
        )

    @app.post("/api/lamps/reload")
    def reload_lamps() -> dict[str, Any]:
        return manager.reload_smart_lamps()

    @app.post("/api/lamps/sync-cloud")
    def sync_lamps_cloud(max_retry: int = 6) -> dict[str, Any]:
        try:
            return manager.sync_tuya_cloud_lamps(max_retry=max(2, min(12, max_retry)))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.post("/api/lamps/import")
    def import_lamps_json(body: JsonImportRequest) -> dict[str, Any]:
        import json as _json

        raw = body.data
        if raw is None and body.content.strip():
            try:
                raw = _json.loads(body.content)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"JSON inválido: {exc}") from exc
        if raw is None:
            raise HTTPException(status_code=400, detail="Envie o conteúdo de devices.json em 'content' ou 'data'.")

        entries: list[dict[str, Any]] = []
        if isinstance(raw, list):
            entries = [item for item in raw if isinstance(item, dict)]
        elif isinstance(raw, dict):
            if isinstance(raw.get("smart_lamps"), list):
                entries.extend(item for item in raw["smart_lamps"] if isinstance(item, dict))
            if isinstance(raw.get("devices"), list):
                entries.extend(item for item in raw["devices"] if isinstance(item, dict))
            if isinstance(raw.get("smart_lamp"), dict):
                entries.append(raw["smart_lamp"])
            if not entries and (raw.get("id") or raw.get("device_id")):
                entries.append(raw)
        else:
            raise HTTPException(status_code=400, detail="Formato de devices.json não reconhecido.")

        imported: list[dict[str, Any]] = []
        for item in entries:
            parsed = _parse_wizard_entry(item, source="import")
            if parsed is None:
                continue
            saved = manager.config_manager.upsert_smart_lamp(
                name=parsed.name,
                device_id=parsed.device_id,
                local_key=parsed.local_key,
                ip_address=parsed.ip_address,
                version=parsed.version,
                bulb_type=parsed.bulb_type,
                mac=parsed.mac,
            )
            imported.append(saved.to_dict(include_secret=False))

        if not imported:
            raise HTTPException(
                status_code=400,
                detail="Nenhuma lâmpada válida encontrada no JSON (verifique id/device_id e key/local_key).",
            )

        status = manager.reload_smart_lamps()
        return {"imported": len(imported), "lamps": imported, "status": status}

    @app.post("/api/scenes/import")
    def import_scenes_json(body: JsonImportRequest) -> dict[str, Any]:
        import json as _json

        raw = body.data
        if raw is None and body.content.strip():
            try:
                raw = _json.loads(body.content)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"JSON inválido: {exc}") from exc
        if raw is None:
            raise HTTPException(status_code=400, detail="Envie o conteúdo de scenes_config.json em 'content' ou 'data'.")

        scene_list = raw.get("scenes") if isinstance(raw, dict) else raw
        if not isinstance(scene_list, list):
            raise HTTPException(status_code=400, detail="JSON deve conter uma lista de cenas ou o campo 'scenes'.")

        imported_count = 0
        for item in scene_list:
            if not isinstance(item, dict):
                continue
            if not str(item.get("id") or "").strip():
                continue
            manager.upsert_scene(item)
            imported_count += 1

        if imported_count == 0:
            raise HTTPException(status_code=400, detail="Nenhuma cena válida encontrada no JSON.")

        return {
            "imported": imported_count,
            "scenes": manager.scene_engine.list_scenes(),
        }

    @app.post("/api/lamps/scan")
    def scan_lamps(max_retry: int = 6, apply_ips: bool = False) -> dict[str, Any]:
        try:
            devices = scan_lan_devices(max_retry=max(2, min(15, max_retry)))
            known = manager.config_manager.list_smart_lamps(include_secret=False)
            known_by_id = {l["device_id"]: l for l in known}
            known_by_mac = {l["mac"].lower(): l for l in known if l.get("mac")}

            enriched = []
            for d in devices:
                did = str(d.get("device_id") or "").strip()
                mac = str(d.get("mac") or "").strip().lower()
                matched = known_by_id.get(did) or (known_by_mac.get(mac) if mac else None)
                ip_changed = bool(matched and d.get("ip_address") and d["ip_address"] != matched.get("ip_address"))
                enriched.append(
                    {
                        **d,
                        "matched_lamp_id": matched["device_id"] if matched else None,
                        "matched_lamp_name": matched["name"] if matched else None,
                        "current_ip": matched.get("ip_address", "") if matched else "",
                        "ip_changed": ip_changed,
                    }
                )

            applied: list[dict[str, Any]] = []
            status = None
            if apply_ips:
                applied = manager.config_manager.apply_scanned_lamp_ips(devices)
                if applied:
                    status = manager.reload_smart_lamps()

            return {
                "devices": enriched,
                "count": len(enriched),
                "applied": applied,
                "status": status,
            }
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        await broadcaster.connect(ws)
        try:
            await ws.send_json(
                {
                    "event": "state_snapshot",
                    "data": manager.get_snapshot(refresh_hardware=False),
                }
            )
            while True:
                msg = await ws.receive_json()
                if not isinstance(msg, dict):
                    continue
                action = str(msg.get("action") or "").strip().lower()

                if action == "ping":
                    await ws.send_json({"event": "pong", "data": {}})
                elif action == "refresh":
                    await ws.send_json(
                        {
                            "event": "state_snapshot",
                            "data": manager.get_snapshot(refresh_hardware=bool(msg.get("refresh_hardware", False))),
                        }
                    )
                elif action == "set_state":
                    provider_id = str(msg.get("provider_id") or "")
                    payload = msg.get("payload") or {}
                    debounce = bool(msg.get("debounce", True))
                    delay_ms = msg.get("delay_ms")
                    try:
                        res = manager.update_provider_state(
                            provider_id,
                            payload,
                            debounce=debounce,
                            delay_ms=int(delay_ms) if delay_ms is not None else None,
                        )
                        await ws.send_json({"event": "ack", "data": {"action": action, **res}})
                    except (KeyError, ValueError) as exc:
                        await ws.send_json({"event": "error", "data": {"message": str(exc)}})
                elif action == "apply_scene":
                    scene_id = str(msg.get("scene_id") or "")
                    try:
                        res = await asyncio.to_thread(manager.apply_scene, scene_id)
                        await ws.send_json({"event": "ack", "data": {"action": action, **res}})
                    except KeyError as exc:
                        await ws.send_json({"event": "error", "data": {"message": str(exc)}})
                elif action == "master_off":
                    res = await asyncio.to_thread(manager.turn_off_all)
                    await ws.send_json({"event": "ack", "data": {"action": action, **res}})
                else:
                    await ws.send_json({"event": "error", "data": {"message": f"Ação desconhecida: {action!r}"}})
        except WebSocketDisconnect:
            broadcaster.disconnect(ws)
        except Exception:
            broadcaster.disconnect(ws)

    # Monta arquivos estáticos da UI (Fase 4) quando index.html estiver presente
    if UI_DIR.exists() and (UI_DIR / "index.html").exists():
        app.mount("/", StaticFiles(directory=str(UI_DIR), html=True), name="ui")

    return app


app = create_app(auto_connect=True)
