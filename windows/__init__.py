"""Integração nativa com Windows: System Tray (pystray) e Autostart no Registro."""

from .autostart import build_autostart_command, is_autostart_enabled, set_autostart
from .tray import SystemTrayController, create_tray_icon_image

__all__ = [
    "SystemTrayController",
    "build_autostart_command",
    "create_tray_icon_image",
    "is_autostart_enabled",
    "set_autostart",
]
