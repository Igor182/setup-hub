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


class SceneEngine:
    """Orquestra cenas salvas em `config/scenes.json` e o botão Master 'Apagar Tudo'."""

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
        """Executa todas as ações de uma cena em paralelo nos providers ativos."""
        scene = self.get_scene(scene_id)
        if scene is None:
            raise KeyError(f"Cena não encontrada: {scene_id!r}")

        actions: dict[str, Any] = scene.get("actions") or {}
        results: dict[str, dict[str, Any]] = {}

        def _run_action(provider_id: str, payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
            provider = self._providers.get(provider_id)
            if provider is None:
                return (
                    provider_id,
                    {"applied": False, "skipped": True, "reason": "provider não habilitado"},
                )
            try:
                ok = provider.set_state(payload)
                return (
                    provider_id,
                    {
                        "applied": bool(ok),
                        "skipped": False,
                        "error": None if ok else provider.get_status().error,
                    },
                )
            except Exception as exc:
                return (
                    provider_id,
                    {"applied": False, "skipped": False, "error": str(exc)},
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
