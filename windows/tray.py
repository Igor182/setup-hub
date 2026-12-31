"""Ícone na bandeja do sistema do Windows (System Tray) com acesso rápido às Cenas sincronizado."""

from __future__ import annotations

import sys
import threading
from typing import Any, Callable

from PIL import Image, ImageDraw

try:
    import pystray
except ImportError:  # pragma: no cover
    pystray = None

from core.hub import SetupHubManager
from core.paths import get_resource_dir
from windows.autostart import is_autostart_enabled, set_autostart


def create_tray_icon_image(size: int = 64, *, accent: str = "#3291ff") -> Image.Image:
    """Carrega `assets/icon.png` / `assets/icon.ico` quando disponível ou gera o ícone Geist Dark."""
    res_dir = get_resource_dir()
    for candidate in (res_dir / "assets" / "icon.png", res_dir / "assets" / "icon.ico"):
        if candidate.exists():
            try:
                img = Image.open(candidate).convert("RGBA")
                if img.size != (size, size):
                    img = img.resize((size, size), Image.Resampling.LANCZOS)
                return img
            except Exception:
                pass

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pad = max(2, size // 16)
    radius = max(8, size // 5)
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=radius,
        fill=(14, 15, 18, 255),
        outline=(54, 54, 54, 255),
        width=max(2, size // 32),
    )
    bar_x1, bar_x2 = int(size * 0.27), int(size * 0.73)
    bar_h = max(3, size // 14)
    for idx, frac in enumerate((0.33, 0.50, 0.67)):
        y = int(size * frac)
        draw.rounded_rectangle([bar_x1, y - bar_h // 2, bar_x2, y + bar_h // 2], radius=bar_h // 2, fill=(237, 237, 237, 235))
        kx = int(size * (0.40, 0.64, 0.46)[idx])
        kr = max(4, size // 11)
        draw.ellipse([kx - kr, y - kr, kx + kr, y + kr], fill=accent if idx == 1 else "#ededed", outline=(14, 15, 18, 255), width=2)
    return img


class SystemTrayController:
    """Gerencia o ícone na bandeja do Windows, menu dinâmico de Cenas, autostart e encerramento."""

    def __init__(
        self,
        hub: SetupHubManager,
        *,
        on_open: Callable[[], None],
        on_quit: Callable[[], None],
    ) -> None:
        self._hub = hub
        self._on_open = on_open
        self._on_quit = on_quit
        self._icon: Any = None
        self._running = False
        self._unsubscribe: Callable[[], None] | None = None

    def _run_bg(self, fn: Callable[[], Any]) -> None:
        threading.Thread(target=fn, daemon=True).start()

    def _make_scene_handler(self, scene_id: str) -> Callable[[Any, Any], None]:
        def _handler(_icon: Any, _item: Any) -> None:
            self._run_bg(lambda: self._hub.apply_scene(scene_id))

        return _handler

    def _make_scene_checked(self, scene_id: str) -> Callable[[Any], bool]:
        return lambda _item: self._hub.scene_engine.active_scene_id == scene_id

    def _toggle_autostart(self, _icon: Any, _item: Any) -> None:
        target = not is_autostart_enabled()
        res = set_autostart(target)
        self._hub.config_manager.save_devices_config({"app": {"autostart": bool(res.get("enabled", False))}})

    def _build_menu(self) -> Any:
        assert pystray is not None
        items: list[Any] = [
            pystray.MenuItem("Abrir Setup Hub", lambda _i, _m: self._on_open(), default=True),
            pystray.Menu.SEPARATOR,
        ]

        scenes = self._hub.scene_engine.list_scenes()
        for scene in scenes:
            if scene.get("is_master_off"):
                continue
            sid = str(scene.get("id", ""))
            sname = str(scene.get("name", sid))
            items.append(
                pystray.MenuItem(
                    sname,
                    self._make_scene_handler(sid),
                    checked=self._make_scene_checked(sid),
                )
            )

        items.extend(
            [
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Apagar Tudo", lambda _i, _m: self._run_bg(self._hub.turn_off_all)),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(
                    "Iniciar com o Windows" if sys.platform == "win32" else "Iniciar com o sistema",
                    self._toggle_autostart,
                    checked=lambda _item: is_autostart_enabled(),
                ),
                pystray.MenuItem("Sair", lambda _i, _m: self._handle_quit()),
            ]
        )
        return pystray.Menu(*items)

    def refresh_menu(self) -> None:
        """Reconstrói e atualiza o menu da bandeja (ex.: após editar ou renomear uma cena na UI)."""
        if self._icon is None or not self._running:
            return
        try:
            self._icon.menu = self._build_menu()
            self._icon.update_menu()
        except Exception:
            pass

    def _on_hub_event(self, message: dict[str, Any]) -> None:
        if message.get("event") in ("scenes_updated", "scene_applied"):
            self.refresh_menu()

    def _handle_quit(self) -> None:
        self.stop()
        self._on_quit()

    def start(self) -> bool:
        if pystray is None or self._running:
            return False
        self._icon = pystray.Icon(
            name="SetupHub",
            icon=create_tray_icon_image(64),
            title="Setup Hub — Centralizador de Periféricos",
            menu=self._build_menu(),
        )
        self._running = True
        self._unsubscribe = self._hub.subscribe(self._on_hub_event)
        self._icon.run_detached()
        return True

    def stop(self) -> None:
        self._running = False
        if self._unsubscribe is not None:
            try:
                self._unsubscribe()
            except Exception:
                pass
            self._unsubscribe = None
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                pass
            self._icon = None
