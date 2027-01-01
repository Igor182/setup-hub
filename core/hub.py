"""Orquestrador central (`SetupHubManager`) que integra Providers, Cenas, Config e Debounce."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import threading
from typing import Any, Callable

from core.config_manager import ConfigManager
from core.debouncer import StateDebouncer
from core.game_monitor import DualSenseGameMonitor
from core.platform_profile import WINDOWS_ONLY_PROVIDERS, build_platform_info
from core.updater import get_current_version_info
from providers.base import BaseProvider
from providers.dualsense_provider import DualSenseProvider
from providers.mvave_chocolate import MVaveChocolateProvider
from providers.rgb_universal import RGBUniversalConfig, RGBUniversalProvider
from providers.smart_lamp import SmartLampProvider, sync_tuya_cloud_keys_and_ips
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
        self.game_monitor = DualSenseGameMonitor(
            self.config_manager,
            self.providers.get("dualsense"),
            on_change=self._on_game_monitor_change,
        )
        ds_provider = self.providers.get("dualsense")
        if isinstance(ds_provider, DualSenseProvider):
            ds_provider.set_hotplug_callback(self._on_dualsense_hotplug)
        midi_provider = self.providers.get("mvave_chocolate")
        if isinstance(midi_provider, MVaveChocolateProvider):
            midi_provider.set_update_callback(lambda st: self._emit_event("provider_updated", st))

    def _on_dualsense_hotplug(self, connected_ids: list[str], _disconnected_ids: list[str]) -> None:
        if connected_ids:
            try:
                self.game_monitor.apply_active_game_to_controllers(connected_ids)
            except Exception:
                pass
        if "dualsense" in self.providers:
            try:
                st = self.get_provider_status("dualsense", refresh_hardware=False)
                self._emit_event("provider_updated", st)
            except Exception:
                pass

    def start_background_watchers(self) -> None:
        """Inicia o monitor de jogos (Windows) e a auto-detecção (hot-plug 1.5s) do DualSense."""
        if self.get_platform_info().get("active") == "windows":
            self.game_monitor.start()
        ds_provider = self.providers.get("dualsense")
        if isinstance(ds_provider, DualSenseProvider):
            ds_provider.start_hotplug_watcher(
                poll_interval_s=1.5,
                stabilize_delay_s=0.4,
                on_change=self._on_dualsense_hotplug,
            )

    def _on_game_monitor_change(self, game_state: dict[str, Any]) -> None:
        self._emit_event("game_profiles_updated", game_state)
        if "dualsense" in self.providers:
            try:
                st = self.get_provider_status("dualsense", refresh_hardware=False)
                self._emit_event("provider_updated", st)
            except Exception:
                pass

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
                nicknames=dict(ds_cfg_raw.get("nicknames") or {}),
            ),
            "mvave_chocolate": MVaveChocolateProvider(),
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
            active_profile = self.get_platform_info().get("active", "windows")
            results: dict[str, bool] = {}
            target_providers = {
                pid: p
                for pid, p in self.providers.items()
                if not (active_profile == "linux" and pid in WINDOWS_ONLY_PROVIDERS)
            }
            for pid in self.providers:
                if pid not in target_providers:
                    results[pid] = False
            with ThreadPoolExecutor(max_workers=max(1, len(target_providers)), thread_name_prefix="hub-connect") as pool:
                future_map = {pool.submit(self._safe_connect, p): pid for pid, p in target_providers.items()}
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

    def get_platform_info(
        self,
        *,
        providers_status: dict[str, dict[str, Any]] | None = None,
        system_name: str | None = None,
    ) -> dict[str, Any]:
        mode = self.config_manager.get_platform_profile_mode()
        if providers_status is None:
            providers_status = {}
            for pid, provider in self.providers.items():
                try:
                    if isinstance(provider, SmartLampProvider):
                        providers_status[pid] = provider.get_status(refresh_hardware=False).to_dict()
                    else:
                        providers_status[pid] = provider.get_status().to_dict()
                except Exception:
                    providers_status[pid] = {"provider_id": pid, "connected": False, "state": {}}
        return build_platform_info(
            mode,
            providers_status=providers_status,
            system_name=system_name,
        )

    def set_platform_profile_mode(self, mode: str) -> dict[str, Any]:
        self.config_manager.set_platform_profile_mode(mode)
        snapshot = self.get_snapshot(refresh_hardware=False)
        self._emit_event("state_snapshot", snapshot)
        return snapshot["platform"]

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

        platform_info = self.get_platform_info(providers_status=providers_status)

        return {
            "providers": providers_status,
            "scenes": self.scene_engine.list_scenes(),
            "active_scene_id": self.scene_engine.active_scene_id,
            "game_profiles": self.game_monitor.get_state_dict(),
            "config": self.config_manager.get_public_devices_config(),
            "platform": platform_info,
            "version": get_current_version_info(),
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

        # Chave de debounce separada por lâmpada ou controle DualSense individual
        target_suffix = (
            payload.get("device_id")
            or payload.get("lamp")
            or payload.get("controller_id")
            or ""
        )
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

    def sync_tuya_cloud_lamps(self, *, max_retry: int = 6) -> dict[str, Any]:
        """Sincroniza novas chaves locais na Tuya Cloud + IPs na LAN e recarrega o provider."""
        summary = sync_tuya_cloud_keys_and_ips(
            app_dir=self.config_manager.root_devices_file.parent,
            max_retry=max_retry,
        )
        status = self.reload_smart_lamps()
        return {**summary, "status": status}

    def get_dualsense_status(
        self,
        *,
        controller_id: str | None = None,
        refresh_hardware: bool = False,
    ) -> dict[str, Any]:
        provider = self.providers.get("dualsense")
        if provider is None:
            raise KeyError("Provider DualSense não registrado.")
        if isinstance(provider, DualSenseProvider):
            return provider.get_status(controller_id=controller_id, refresh_hardware=refresh_hardware).to_dict()
        return provider.get_status().to_dict()

    def rename_dualsense_controller(self, controller_id: str, name: str) -> dict[str, Any]:
        provider = self.providers.get("dualsense")
        if provider is None or not isinstance(provider, DualSenseProvider):
            raise KeyError("Provider DualSense não registrado.")
        updated = provider.rename_controller(controller_id, name)
        cfg = self.config_manager.load_devices_config()
        ds_cfg = dict(cfg.get("dualsense") or {})
        nicknames = dict(ds_cfg.get("nicknames") or {})
        nicknames[updated["controller_id"]] = updated["name"]
        self.config_manager.save_devices_config({"dualsense": {"nicknames": nicknames}})
        status = self.get_provider_status("dualsense", refresh_hardware=False)
        self._emit_event("provider_updated", status)
        return {"controller": updated, "status": status}

    def disconnect_dualsense_bluetooth(self, *, controller_id: str | None = None) -> dict[str, Any]:
        provider = self.providers.get("dualsense")
        if provider is None:
            return {"disconnected": False, "devices": [], "error": "Provider DualSense não registrado."}
        if hasattr(provider, "power_off_bluetooth"):
            try:
                result = provider.power_off_bluetooth(controller_id=controller_id)
            except TypeError:
                result = provider.power_off_bluetooth()
        else:
            provider.disconnect()
            result = {"disconnected": True, "devices": [], "error": None}
        status = self.get_provider_status("dualsense", refresh_hardware=False)
        self._emit_event("provider_updated", status)
        return {**result, "status": status}

    def upsert_scene(self, scene: dict[str, Any]) -> dict[str, Any]:
        saved = self.scene_engine.upsert_scene(scene)
        self._emit_event("scenes_updated", {"scenes": self.scene_engine.list_scenes()})
        return saved

    def delete_scene(self, scene_id: str) -> bool:
        deleted = self.scene_engine.delete_scene(scene_id)
        if deleted:
            self._emit_event("scenes_updated", {"scenes": self.scene_engine.list_scenes()})
        return deleted

    def get_game_profiles(self) -> dict[str, Any]:
        return self.game_monitor.get_state_dict()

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
        saved = self.config_manager.upsert_game_profile(
            exe=exe,
            preset=preset,
            name=name,
            lightbar=lightbar,
            controller_id=controller_id,
            enabled=enabled,
        )
        self.game_monitor.trigger_check_now()
        state = self.game_monitor.get_state_dict()
        self._emit_event("game_profiles_updated", state)
        return {"profile": saved, **state}

    def delete_game_profile(self, exe: str) -> tuple[bool, dict[str, Any]]:
        deleted = self.config_manager.delete_game_profile(exe)
        if deleted:
            self.game_monitor.trigger_check_now()
        state = self.game_monitor.get_state_dict()
        if deleted:
            self._emit_event("game_profiles_updated", state)
        return deleted, state

    def get_midi_provider(self) -> MVaveChocolateProvider:
        provider = self.providers.get("mvave_chocolate")
        if provider is None or not isinstance(provider, MVaveChocolateProvider):
            raise KeyError("Provider M-Vave Chocolate não registrado.")
        return provider

    def set_dualsense_auto_mode(self, enabled: bool) -> dict[str, Any]:
        self.config_manager.set_dualsense_auto_mode(enabled)
        self.game_monitor.evaluate_once()
        state = self.game_monitor.get_state_dict()
        self._emit_event("game_profiles_updated", state)
        return state

    def shutdown(self) -> None:
        self.game_monitor.stop()
        ds_provider = self.providers.get("dualsense")
        if isinstance(ds_provider, DualSenseProvider):
            ds_provider.stop_hotplug_watcher()
        self.debouncer.shutdown()
        for provider in self.providers.values():
            try:
                provider.disconnect()
            except Exception:
                pass
