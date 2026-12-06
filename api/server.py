"""Servidor local FastAPI (REST + WebSockets) do Setup Hub.

Responsável pela comunicação em tempo real entre o Backend (Providers + Motor de Cenas)
e a Interface Gráfica (WebView2/navegador), incluindo debounce para sliders contínuos.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from core.hub import SetupHubManager
from providers.smart_lamp import scan_lan_devices
from windows.autostart import is_autostart_enabled, set_autostart

ROOT_DIR = Path(__file__).resolve().parent.parent
UI_DIR = ROOT_DIR / "ui"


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
    local_key: str
    ip_address: str = ""
    version: float = 3.3
    bulb_type: str = "B"
    mac: str = ""


class ConfigUpdateRequest(BaseModel):
    updates: dict[str, Any] = Field(default_factory=dict)


class AutostartRequest(BaseModel):
    enabled: bool
    start_in_tray: bool = True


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
        saved = manager.scene_engine.upsert_scene(body.model_dump())
        broadcaster.broadcast_from_thread(
            {"event": "scenes_updated", "data": {"scenes": manager.scene_engine.list_scenes()}}
        )
        return saved

    @app.delete("/api/scenes/{scene_id}")
    def delete_scene(scene_id: str) -> dict[str, Any]:
        deleted = manager.scene_engine.delete_scene(scene_id)
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Cena não encontrada: {scene_id}")
        broadcaster.broadcast_from_thread(
            {"event": "scenes_updated", "data": {"scenes": manager.scene_engine.list_scenes()}}
        )
        return {"deleted": True, "scene_id": scene_id}

    @app.post("/api/master/off")
    def master_off() -> dict[str, Any]:
        return manager.turn_off_all()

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

    @app.post("/api/lamps")
    def upsert_lamp(body: SmartLampUpsertRequest) -> dict[str, Any]:
        saved = manager.config_manager.upsert_smart_lamp(
            name=body.name,
            device_id=body.device_id,
            local_key=body.local_key,
            ip_address=body.ip_address,
            version=body.version,
            bulb_type=body.bulb_type,
            mac=body.mac,
        )
        status = manager.reload_smart_lamps()
        return {"lamp": saved.to_dict(include_secret=False), "status": status}

    @app.post("/api/lamps/reload")
    def reload_lamps() -> dict[str, Any]:
        return manager.reload_smart_lamps()

    @app.post("/api/lamps/scan")
    def scan_lamps(max_retry: int = 6) -> dict[str, Any]:
        try:
            devices = scan_lan_devices(max_retry=max(2, min(15, max_retry)))
            return {"devices": devices, "count": len(devices)}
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
