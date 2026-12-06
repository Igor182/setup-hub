"""Monitor leve de processos para Mapeamento Automático por Jogo no Sony DualSense.

Verifica processos abertos a cada 2,5s em thread dedicada e envia comandos HID
exclusivamente na transição de abertura ou fechamento do jogo (restaurando `off` ao sair).
"""

from __future__ import annotations

import threading
from typing import Any, Callable

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None

from core.config_manager import ConfigManager
from providers.base import BaseProvider

IGNORED_SYSTEM_PROCESSES: set[str] = {
    "system",
    "system idle process",
    "registry",
    "memory compression",
    "smss.exe",
    "csrss.exe",
    "wininit.exe",
    "winlogon.exe",
    "services.exe",
    "lsass.exe",
    "svchost.exe",
    "fontdrvhost.exe",
    "dwm.exe",
    "sihost.exe",
    "taskhostw.exe",
    "ctfmon.exe",
    "conhost.exe",
    "runtimebroker.exe",
    "searchhost.exe",
    "searchindexer.exe",
    "shellexperiencehost.exe",
    "startmenuexperiencehost.exe",
    "textinputhost.exe",
    "applicationframehost.exe",
    "wmiprvse.exe",
    "dllhost.exe",
    "spoolsv.exe",
    "audiodg.exe",
    "msmpeng.exe",
    "securityhealthservice.exe",
    "securityhealthsystray.exe",
    "smartscreen.exe",
    "backgroundtaskhost.exe",
    "explorer.exe",
    "setuphub.exe",
}


def list_running_processes(*, include_system: bool = False) -> list[str]:
    """Retorna lista ordenada e deduplicada de executáveis `.exe` em execução no Windows."""
    if psutil is None:
        return []

    seen: dict[str, str] = {}
    for proc in psutil.process_iter(attrs=["name"]):
        try:
            name = (proc.info.get("name") or "").strip()
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
        if not name:
            continue
        low = name.lower()
        if not low.endswith(".exe"):
            continue
        if not include_system and low in IGNORED_SYSTEM_PROCESSES:
            continue
        if low not in seen:
            seen[low] = name

    return sorted(seen.values(), key=lambda s: s.lower())


class DualSenseGameMonitor:
    """Monitor de processos 2,5s que aplica/reseta gatilhos DualSense apenas na transição."""

    def __init__(
        self,
        config_manager: ConfigManager,
        dualsense_provider: BaseProvider | None,
        *,
        on_change: Callable[[dict[str, Any]], None] | None = None,
        poll_interval_s: float = 2.5,
        process_lister: Callable[[], list[str]] | None = None,
    ) -> None:
        self._config = config_manager
        self._provider = dualsense_provider
        self._on_change = on_change
        self._poll_interval_s = max(0.2, float(poll_interval_s))
        self._process_lister = process_lister or (lambda: list_running_processes(include_system=True))

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._active_game_exe: str | None = None
        self._active_game_info: dict[str, Any] | None = None

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                name="dualsense-game-monitor",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        with self._lock:
            t = self._thread
            self._thread = None
        if t is not None and t.is_alive():
            t.join(timeout=1.0)

    def trigger_check_now(self) -> None:
        """Acorda imediatamente a thread para reavaliar após alteração de regra ou toggle."""
        self._wake_event.set()

    def get_state_dict(self) -> dict[str, Any]:
        cfg = self._config.load_game_profiles()
        profiles_raw: dict[str, Any] = cfg.get("profiles") or {}
        profiles_list = [
            {
                "exe": exe,
                "name": str(meta.get("name") or exe),
                "preset": str(meta.get("preset") or "off"),
                "lightbar": meta.get("lightbar"),
                "controller_id": str(meta.get("controller_id") or "all"),
                "enabled": bool(meta.get("enabled", True)),
            }
            for exe, meta in sorted(profiles_raw.items(), key=lambda kv: kv[0].lower())
            if isinstance(meta, dict)
        ]
        with self._lock:
            active_game = dict(self._active_game_info) if self._active_game_info else None

        return {
            "auto_mode": bool(cfg.get("auto_mode", False)),
            "active_game": active_game,
            "profiles": profiles_list,
        }

    def evaluate_once(self) -> bool:
        """Executa uma avaliação pontual e aplica comandos HID apenas se houver transição."""
        cfg = self._config.load_game_profiles()
        auto_mode = bool(cfg.get("auto_mode", False))
        profiles: dict[str, Any] = cfg.get("profiles") or {}

        if not auto_mode:
            with self._lock:
                had_active = self._active_game_exe is not None
                prev_ctrl = self._active_game_info.get("controller_id", "all") if self._active_game_info else "all"
                self._active_game_exe = None
                self._active_game_info = None
            if had_active:
                self._apply_reset(controller_id=prev_ctrl)
                self._notify()
                return True
            return False

        # Mapeia regras habilitadas em lowercase para lookup O(1)
        enabled_rules: dict[str, tuple[str, dict[str, Any]]] = {}
        for exe_key, meta in profiles.items():
            if isinstance(meta, dict) and bool(meta.get("enabled", True)):
                enabled_rules[exe_key.strip().lower()] = (exe_key.strip(), meta)

        running_low = {name.lower() for name in self._process_lister()}

        matched_exe: str | None = None
        matched_meta: dict[str, Any] | None = None
        for low_exe, (orig_exe, meta) in enabled_rules.items():
            if low_exe in running_low:
                matched_exe = orig_exe
                matched_meta = meta
                break

        with self._lock:
            prev_exe = self._active_game_exe
            prev_ctrl = self._active_game_info.get("controller_id", "all") if self._active_game_info else "all"
            prev_sig = (
                self._active_game_info.get("preset") if self._active_game_info else None,
                self._active_game_info.get("lightbar") if self._active_game_info else None,
                self._active_game_info.get("controller_id", "all") if self._active_game_info else None,
            )

        new_sig = (
            matched_meta.get("preset") if matched_meta else None,
            matched_meta.get("lightbar") if matched_meta else None,
            str(matched_meta.get("controller_id") or "all") if matched_meta else None,
        )

        # Sem transição: não envia nada ao barramento HID
        if (matched_exe or "").lower() == (prev_exe or "").lower() and new_sig == prev_sig:
            return False

        # Transição: jogo abriu ou perfil foi alterado
        if matched_exe is not None and matched_meta is not None:
            target_ctrl = str(matched_meta.get("controller_id") or "all").strip() or "all"
            payload: dict[str, Any] = {
                "preset": str(matched_meta.get("preset") or "off"),
                "controller_id": target_ctrl,
                "persist": False,
            }
            if matched_meta.get("lightbar"):
                payload["lightbar"] = str(matched_meta["lightbar"])
            self._apply_payload(payload)
            with self._lock:
                self._active_game_exe = matched_exe
                self._active_game_info = {
                    "exe": matched_exe,
                    "name": str(matched_meta.get("name") or matched_exe),
                    "preset": payload["preset"],
                    "lightbar": matched_meta.get("lightbar"),
                    "controller_id": target_ctrl,
                }
            self._notify()
            return True

        # Transição: jogo fechou -> restaura perfil `off`
        with self._lock:
            self._active_game_exe = None
            self._active_game_info = None
        self._apply_reset(controller_id=prev_ctrl)
        self._notify()
        return True

    def apply_active_game_to_controllers(self, controller_ids: list[str]) -> bool:
        """Se um jogo mapeado já estiver aberto, aplica seus gatilhos aos controles recém-conectados."""
        if not controller_ids or self._provider is None:
            return False
        with self._lock:
            active = dict(self._active_game_info) if self._active_game_info else None
        if not active:
            return False

        rule_target = str(active.get("controller_id") or "all").strip() or "all"
        matched_ids = (
            list(controller_ids)
            if rule_target.lower() == "all"
            else [cid for cid in controller_ids if cid.lower() == rule_target.lower()]
        )
        if not matched_ids:
            return False

        for cid in matched_ids:
            payload: dict[str, Any] = {
                "preset": str(active.get("preset") or "off"),
                "controller_id": cid,
                "persist": False,
            }
            if active.get("lightbar"):
                payload["lightbar"] = str(active["lightbar"])
            self._apply_payload(payload)
        return True

    def _apply_payload(self, payload: dict[str, Any]) -> None:
        if self._provider is None:
            return
        try:
            self._provider.set_state(payload)
        except Exception:
            pass

    def _apply_reset(self, *, controller_id: str = "all") -> None:
        if self._provider is None:
            return
        try:
            payload: dict[str, Any] = {"reset": True, "persist": False}
            if controller_id and controller_id != "all":
                payload["controller_id"] = controller_id
            self._provider.set_state(payload)
        except Exception:
            pass

    def _notify(self) -> None:
        if self._on_change is not None:
            try:
                self._on_change(self.get_state_dict())
            except Exception:
                pass

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.evaluate_once()
            except Exception:
                pass
            self._wake_event.wait(timeout=self._poll_interval_s)
            self._wake_event.clear()
