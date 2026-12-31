"""Gerenciador de inicialização automática com o sistema (Windows Registry e Linux XDG Autostart)."""

from __future__ import annotations

import os
from pathlib import Path
import sys
from typing import Any

from core.paths import get_app_dir, get_resource_dir, is_frozen

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_VALUE_NAME = "SetupHub"
LINUX_DESKTOP_FILENAME = "SetupHub.desktop"
ROOT_DIR = get_app_dir()


def get_linux_autostart_file() -> Path:
    """Retorna o caminho padrão XDG Autostart (`~/.config/autostart/SetupHub.desktop`)."""
    xdg_config = os.getenv("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg_config) if xdg_config else (Path.home() / ".config")
    return base / "autostart" / LINUX_DESKTOP_FILENAME


def find_compiled_exe() -> Path | None:
    """Retorna o caminho de `SetupHub.exe` se rodando empacotado ou se `dist\\SetupHub.exe` existir."""
    if is_frozen():
        return Path(sys.executable).resolve()
    candidate = ROOT_DIR / "dist" / "SetupHub.exe"
    if candidate.exists():
        return candidate.resolve()
    return None


def build_autostart_command(*, start_in_tray: bool = True, prefer_exe: bool = True) -> str:
    """Monta comando de inicialização (SetupHub.exe/pythonw.exe no Windows ou .venv/python no Linux)."""
    flag = " --tray" if start_in_tray else ""
    if sys.platform == "win32":
        if prefer_exe:
            compiled = find_compiled_exe()
            if compiled is not None:
                return f'"{compiled}"{flag}'

        exe_path = Path(sys.executable)
        if exe_path.name.lower() == "python.exe":
            pythonw = exe_path.with_name("pythonw.exe")
            if pythonw.exists():
                exe_path = pythonw

        main_script = ROOT_DIR / "main.py"
        return f'"{exe_path}" "{main_script}"{flag}'

    # Não usar .resolve() em sys.executable para preservar o symlink do .venv/bin/python
    exe_path = Path(os.path.abspath(sys.executable))
    main_script = (ROOT_DIR / "main.py").resolve()
    return f"{exe_path} {main_script}{flag}"


def is_autostart_enabled() -> bool:
    if sys.platform != "win32":
        desktop_file = get_linux_autostart_file()
        if not desktop_file.exists():
            return False
        try:
            text = desktop_file.read_text(encoding="utf-8", errors="ignore")
            for line in text.splitlines():
                clean = line.strip().lower()
                if clean in ("hidden=true", "x-gnome-autostart-enabled=false"):
                    return False
            return True
        except OSError:
            return False

    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, APP_VALUE_NAME)
            return bool(str(val).strip())
    except FileNotFoundError:
        return False
    except OSError:
        return False


def set_autostart(enabled: bool, *, start_in_tray: bool = True) -> dict[str, Any]:
    """Ativa ou desativa a inicialização automática (Windows Registry ou Linux XDG Autostart)."""
    if sys.platform != "win32":
        desktop_file = get_linux_autostart_file()
        try:
            if enabled:
                cmd = build_autostart_command(start_in_tray=start_in_tray, prefer_exe=False)
                icon_path = get_resource_dir() / "assets" / "icon.png"
                desktop_file.parent.mkdir(parents=True, exist_ok=True)
                content = (
                    "[Desktop Entry]\n"
                    "Version=1.0\n"
                    "Type=Application\n"
                    "Name=Setup Hub\n"
                    "Comment=Centralizador de iluminação inteligente, DualSense e periféricos\n"
                    f"Exec={cmd}\n"
                    f"Path={ROOT_DIR.resolve()}\n"
                    f"Icon={icon_path.resolve()}\n"
                    "Terminal=false\n"
                    "Categories=Utility;\n"
                    "X-GNOME-Autostart-enabled=true\n"
                )
                desktop_file.write_text(content, encoding="utf-8")
                desktop_file.chmod(0o755)
                return {"enabled": True, "command": cmd, "path": str(desktop_file), "error": None}

            if desktop_file.exists():
                desktop_file.unlink()
            return {"enabled": False, "command": None, "path": str(desktop_file), "error": None}
        except OSError as exc:
            return {"enabled": is_autostart_enabled(), "command": None, "error": str(exc)}

    try:
        import winreg

        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER,
            RUN_KEY_PATH,
            0,
            winreg.KEY_SET_VALUE | winreg.KEY_READ,
        ) as key:
            if enabled:
                cmd = build_autostart_command(start_in_tray=start_in_tray, prefer_exe=True)
                winreg.SetValueEx(key, APP_VALUE_NAME, 0, winreg.REG_SZ, cmd)
                return {"enabled": True, "command": cmd, "error": None}

            try:
                winreg.DeleteValue(key, APP_VALUE_NAME)
            except FileNotFoundError:
                pass
            return {"enabled": False, "command": None, "error": None}
    except OSError as exc:
        return {"enabled": is_autostart_enabled(), "command": None, "error": str(exc)}
