"""Orquestrador central (`SetupHubManager`) que integra Providers, Cenas, Config e Debounce."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import threading
from typing import Any, Callable

from core.config_manager import ConfigManager
from core.debouncer import StateDebouncer
from providers.base import BaseProvider
from providers.dualsense_provider import DualSenseProvider
from providers.rgb_universal import RGBUniversalConfig, RGBUniversalProvider
from providers.smart_lamp import SmartLampProvider
from providers.tdagger_bora import TDaggerBoraProvider
from scenes.engine import SceneEngine

PROVIDER_DEBOUNCE_MS: dict[str, int] = {
    "smart_lamp": 120,
    "rgb_universal": 60,
    "dualsense": 75,
    "tdagger_bora": 80,
}


class SetupHubManager:
    """Fachada thread-safe do backend do Setup Hub."""

    def __init__(
        self,
        *,
        config_manager: ConfigManager | None = None,
        providers: dict[str, BaseProvider] | None = None,
        auto_discover_lamp_ip: bool = True,
    ) -> None:
        self.config_manager = config_manager or ConfigManager()
        self.debouncer = StateDebouncer(default_delay_ms=90, max_wait_ms=260)
        self._lock = threading.RLock()
        self._listeners: list[Callable[[dict[str, Any]], None]] = []

        if providers is not None:
            self.providers = dict(providers)
        else:
            self.providers = self._build_default_providers(auto_discover_lamp_ip=auto_discover_lamp_ip)

        self.scene_engine = SceneEngine(self.config_manager, self.providers)

    def _build_default_providers(self, *, auto_discover_lamp_ip: bool) -> dict[str, BaseProvider]:
        cfg = self.config_manager.load_devices_config()
        rgb_cfg_raw = cfg.get("rgb_universal") or {}
        ds_cfg_raw = cfg.get("dualsense") or {}
        bora_cfg_raw = cfg.get("tdagger_bora") or {}

        providers: dict[str, BaseProvider] = {
            "smart_lamp": SmartLampProvider(
                root_devices_file=self.config_manager.root_devices_file,
                devices_file=self.config_manager.devices_file,
                env_file=self.config_manager.env_file,
                auto_discover_ip=auto_discover_lamp_ip,
            ),
            "rgb_universal": RGBUniversalProvider(
                config=RGBUniversalConfig(
                    openrgb_host=str(rgb_cfg_raw.get("openrgb_host", "127.0.0.1")),
                    openrgb_port=int(rgb_cfg_raw.get("openrgb_port", 6742)),
                    hid_fallbacks=list(rgb_cfg_raw.get("hid_fallbacks") or []),
                ),
            ),
            "dualsense": DualSenseProvider(
                reset_on_disconnect=bool(ds_cfg_raw.get("reset_on_exit", True)),
            ),
        }

        # T-Dagger Bora RGB (SinoWealth 258A:0049 / MI_01 / Reports 0x05 + 0x06) ativo por padrão (não bloqueante)
        if bool(bora_cfg_raw.get("enabled", True)):
            vid = int(str(bora_cfg_raw.get("vid", "0x258A")), 0)
            pid = int(str(bora_cfg_raw.get("pid", "0x0049")), 0)
            providers["tdagger_bora"] = TDaggerBoraProvider(vid=vid, pid=pid)

        return providers

    def subscribe(self, listener: Callable[[dict[str, Any]], None]) -> Callable[[], None]:
        with self._lock:
            self._listeners.append(listener)

        def _unsubscribe() -> None:
            with self._lock:
                if listener in self._listeners:
                    self._listeners.remove(listener)

        return _unsubscribe

    def _emit_event(self, event_type: str, data: dict[str, Any]) -> None:
        message = {"event": event_type, "data": data}
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(message)
            except Exception:
                pass

    def connect_all(self, *, background: bool = False) -> dict[str, bool]:
        """Conecta todos os providers em paralelo sem travar o sistema se algum estiver offline."""
        def _run() -> dict[str, bool]:
            results: dict[str, bool] = {}
            with ThreadPoolExecutor(max_workers=max(1, len(self.providers)), thread_name_prefix="hub-connect") as pool:
                future_map = {pool.submit(self._safe_connect, p): pid for pid, p in self.providers.items()}
                for fut, pid in future_map.items():
                    results[pid] = fut.result()
            self._emit_event("state_snapshot", self.get_snapshot(refresh_hardware=False))
            return results

        if background:
            thread = threading.Thread(target=_run, name="hub-initial-connect", daemon=True)
            thread.start()
            return {}
        return _run()

    @staticmethod
    def _safe_connect(provider: BaseProvider) -> bool:
        try:
            return bool(provider.connect())
        except Exception:
            return False

    def reconnect_provider(self, provider_id: str) -> dict[str, Any]:
        provider = self.providers.get(provider_id)
        if provider is None:
            raise KeyError(f"Provider não encontrado: {provider_id!r}")
        if isinstance(provider, SmartLampProvider):
            provider.reload_devices()
        ok = self._safe_connect(provider)
        status = provider.get_status().to_dict()
        self._emit_event("provider_updated", status)
        return {"connected": ok, "status": status}

    def get_provider_status(self, provider_id: str, *, refresh_hardware: bool = False) -> dict[str, Any]:
        provider = self.providers.get(provider_id)
        if provider is None:
            raise KeyError(f"Provider não encontrado: {provider_id!r}")
        if isinstance(provider, SmartLampProvider):
            return provider.get_status(refresh_hardware=refresh_hardware).to_dict()
        return provider.get_status().to_dict()

    def get_snapshot(self, *, refresh_hardware: bool = False) -> dict[str, Any]:
        providers_status: dict[str, Any] = {}
        for pid, provider in self.providers.items():
            try:
                if isinstance(provider, SmartLampProvider):
                    providers_status[pid] = provider.get_status(refresh_hardware=refresh_hardware).to_dict()
                else:
                    providers_status[pid] = provider.get_status().to_dict()
            except Exception as exc:
                providers_status[pid] = {
                    "provider_id": pid,
                    "name": getattr(provider, "display_name", pid),
                    "connected": False,
                    "connection_type": "error",
                    "state": {},
                    "error": str(exc),
                }

        return {
            "providers": providers_status,
            "scenes": self.scene_engine.list_scenes(),
            "active_scene_id": self.scene_engine.active_scene_id,
            "config": self.config_manager.get_public_devices_config(),
        }

    def update_provider_state(
        self,
        provider_id: str,
        payload: dict[str, Any],
        *,
        debounce: bool = False,
        delay_ms: int | None = None,
    ) -> dict[str, Any]:
        """Aplica estado em um provider (com debounce opcional para sliders contínuos)."""
        provider = self.providers.get(provider_id)
        if provider is None:
            raise KeyError(f"Provider não encontrado: {provider_id!r}")

        # Chave de debounce separada por lâmpada individual para não sobrescrever comandos de lâmpadas distintas
        target_suffix = payload.get("device_id") or payload.get("lamp") or ""
        debounce_key = f"{provider_id}:{target_suffix}" if target_suffix else provider_id
        effective_delay = delay_ms if delay_ms is not None else PROVIDER_DEBOUNCE_MS.get(provider_id, 90)

        if debounce:
            def _deferred(merged_payload: dict[str, Any]) -> None:
                try:
                    provider.set_state(merged_payload)
                finally:
                    st = self.get_provider_status(provider_id, refresh_hardware=False)
                    self._emit_event("provider_updated", st)

            self.debouncer.submit(debounce_key, payload, _deferred, delay_ms=effective_delay, immediate=False)
            return {"queued": True, "provider_id": provider_id, "debounce_ms": effective_delay}

        # Execução imediata cancela qualquer pendente obsoleto daquela chave
        applied_box: dict[str, Any] = {"ok": False}

        def _immediate(merged_payload: dict[str, Any]) -> None:
            applied_box["ok"] = bool(provider.set_state(merged_payload))

        self.debouncer.submit(debounce_key, payload, _immediate, immediate=True)
        status = self.get_provider_status(provider_id, refresh_hardware=False)
        self._emit_event("provider_updated", status)
        return {"queued": False, "applied": applied_box["ok"], "status": status}

    def apply_scene(self, scene_id: str) -> dict[str, Any]:
        # Garante que sliders em andamento não sobrescrevam a cena depois
        self.debouncer.flush_all()
        result = self.scene_engine.apply_scene(scene_id)
        self._emit_event(
            "scene_applied",
            {
                **result,
                "snapshot": self.get_snapshot(refresh_hardware=False),
            },
        )
        return result

    def turn_off_all(self) -> dict[str, Any]:
        self.debouncer.flush_all()
        result = self.scene_engine.turn_off_all()
        self._emit_event(
            "scene_applied",
            {
                **result,
                "snapshot": self.get_snapshot(refresh_hardware=False),
            },
        )
        return result

    def reload_smart_lamps(self) -> dict[str, Any]:
        provider = self.providers.get("smart_lamp")
        if isinstance(provider, SmartLampProvider):
            provider.reload_devices()
            self._safe_connect(provider)
            status = provider.get_status(refresh_hardware=False).to_dict()
            self._emit_event("provider_updated", status)
            return status
        return {}

    def shutdown(self) -> None:
        self.debouncer.shutdown()
        for provider in self.providers.values():
            try:
                provider.disconnect()
            except Exception:
                pass
