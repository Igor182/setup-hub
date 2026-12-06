"""Motor de Cenas (Presets) do Setup Hub.

Aplica múltiplos estados simultaneamente em todos os providers conectados
(Lâmpadas Smart, Periféricos RGB, DualSense e módulos opcionais) sem bloquear
ou travar caso algum dispositivo esteja offline.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import threading
from typing import Any

from core.config_manager import ConfigManager
from providers.base import BaseProvider


def is_action_ignored(payload: dict[str, Any] | None) -> bool:
    """Retorna True se o bloco/lâmpada estiver marcado como 'Ignorar / Não alterar' na cena."""
    if not isinstance(payload, dict):
        return True
    if payload.get("enabled") is False or payload.get("ignore") is True:
        return True
    action_flag = str(payload.get("action") or "").strip().lower()
    return action_flag in ("ignore", "skip", "none")


def _strip_scene_meta(payload: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in payload.items() if k not in ("enabled", "action", "ignore")}


class SceneEngine:
    """Orquestra cenas salvas em `scenes_config.json` e o botão Master 'Apagar Tudo'."""

    def __init__(
        self,
        config_manager: ConfigManager,
        providers: dict[str, BaseProvider],
    ) -> None:
        self._config = config_manager
        self._providers = providers
        self._lock = threading.RLock()
        self._active_scene_id: str | None = None

    @property
    def active_scene_id(self) -> str | None:
        with self._lock:
            return self._active_scene_id

    def list_scenes(self) -> list[dict[str, Any]]:
        return self._config.load_scenes()

    def get_scene(self, scene_id: str) -> dict[str, Any] | None:
        for scene in self.list_scenes():
            if scene.get("id") == scene_id:
                return scene
        return None

    def upsert_scene(self, scene: dict[str, Any]) -> dict[str, Any]:
        return self._config.upsert_scene(scene)

    def delete_scene(self, scene_id: str) -> bool:
        deleted = self._config.delete_scene(scene_id)
        if deleted:
            with self._lock:
                if self._active_scene_id == scene_id:
                    self._active_scene_id = None
        return deleted

    def apply_scene(self, scene_id: str) -> dict[str, Any]:
        """Executa todas as ações ativas de uma cena em paralelo nos providers.

        Blocos marcados com `enabled: false` ou `action: "ignore"` são pulados sem enviar
        nenhum comando ao dispositivo. No `smart_lamp`, suporta tanto o formato legado
        quanto o mapa individual `lamps: {<device_id>: {...}}`.
        """
        scene = self.get_scene(scene_id)
        if scene is None:
            raise KeyError(f"Cena não encontrada: {scene_id!r}")

        actions: dict[str, Any] = scene.get("actions") or {}
        results: dict[str, dict[str, Any]] = {}

        def _run_action(provider_id: str, payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
            if is_action_ignored(payload):
                return (
                    provider_id,
                    {
                        "applied": False,
                        "skipped": True,
                        "ignored": True,
                        "reason": "ignorado na cena",
                    },
                )

            provider = self._providers.get(provider_id)
            if provider is None:
                return (
                    provider_id,
                    {"applied": False, "skipped": True, "ignored": False, "reason": "provider não habilitado"},
                )

            # Lâmpadas Smart com configuração individual por device_id (`lamps: {id: {...}}`)
            if provider_id == "smart_lamp" and isinstance(payload.get("lamps"), dict):
                active_lamps: dict[str, dict[str, Any]] = {}
                ignored_lamps: list[str] = []
                for dev_id, sub in payload["lamps"].items():
                    if not isinstance(sub, dict) or is_action_ignored(sub):
                        ignored_lamps.append(str(dev_id))
                    else:
                        active_lamps[str(dev_id)] = _strip_scene_meta(sub)

                if not active_lamps:
                    return (
                        provider_id,
                        {
                            "applied": False,
                            "skipped": True,
                            "ignored": True,
                            "reason": "todas as lâmpadas ignoradas na cena",
                            "ignored_lamps": ignored_lamps,
                        },
                    )

                try:
                    ok = provider.set_state({"lamps": active_lamps})
                    return (
                        provider_id,
                        {
                            "applied": bool(ok),
                            "skipped": False,
                            "ignored": False,
                            "applied_lamps": list(active_lamps.keys()),
                            "ignored_lamps": ignored_lamps,
                            "error": None if ok else provider.get_status().error,
                        },
                    )
                except Exception as exc:
                    return (
                        provider_id,
                        {
                            "applied": False,
                            "skipped": False,
                            "ignored": False,
                            "applied_lamps": list(active_lamps.keys()),
                            "ignored_lamps": ignored_lamps,
                            "error": str(exc),
                        },
                    )

            clean_payload = _strip_scene_meta(payload)
            try:
                ok = provider.set_state(clean_payload)
                return (
                    provider_id,
                    {
                        "applied": bool(ok),
                        "skipped": False,
                        "ignored": False,
                        "error": None if ok else provider.get_status().error,
                    },
                )
            except Exception as exc:
                return (
                    provider_id,
                    {"applied": False, "skipped": False, "ignored": False, "error": str(exc)},
                )

        if actions:
            max_workers = min(8, max(1, len(actions)))
            with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="scene-apply") as pool:
                futures = [
                    pool.submit(_run_action, pid, payload)
                    for pid, payload in actions.items()
                    if isinstance(payload, dict)
                ]
                for fut in as_completed(futures):
                    pid, res = fut.result()
                    results[pid] = res

        with self._lock:
            self._active_scene_id = scene_id

        return {
            "scene_id": scene_id,
            "scene_name": scene.get("name", scene_id),
            "results": results,
        }

    def turn_off_all(self) -> dict[str, Any]:
        """Botão Master ('Apagar Tudo'): usa a cena `all_off` se existir ou desliga todos os providers."""
        if self.get_scene("all_off") is not None:
            return self.apply_scene("all_off")

        fallback_actions: dict[str, dict[str, Any]] = {
            "smart_lamp": {"power": False},
            "rgb_universal": {"power": False},
            "dualsense": {"reset": True, "lightbar": "#000000"},
            "tdagger_bora": {"power": False},
        }
        results: dict[str, dict[str, Any]] = {}
        for pid, provider in self._providers.items():
            payload = fallback_actions.get(pid, {"power": False})
            try:
                ok = provider.set_state(payload)
                results[pid] = {"applied": bool(ok), "skipped": False, "error": None if ok else provider.get_status().error}
            except Exception as exc:
                results[pid] = {"applied": False, "skipped": False, "error": str(exc)}

        with self._lock:
            self._active_scene_id = "all_off"

        return {"scene_id": "all_off", "scene_name": "Apagar Tudo", "results": results}
