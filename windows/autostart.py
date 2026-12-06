"""Gerenciador de inicialização automática com o Windows (`HKCU\\...\\Run`)."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Any

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_VALUE_NAME = "SetupHub"
ROOT_DIR = Path(__file__).resolve().parent.parent


def build_autostart_command(*, start_in_tray: bool = True) -> str:
    """Monta comando de inicialização preferindo `pythonw.exe` para abrir sem janela de console."""
    exe_path = Path(sys.executable)
    if exe_path.name.lower() == "python.exe":
        pythonw = exe_path.with_name("pythonw.exe")
        if pythonw.exists():
            exe_path = pythonw

    main_script = ROOT_DIR / "main.py"
    flag = " --tray" if start_in_tray else ""
    return f'"{exe_path}" "{main_script}"{flag}'


def is_autostart_enabled() -> bool:
    if sys.platform != "win32":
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
    """Ativa ou desativa a entrada `SetupHub` em `HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run`."""
    if sys.platform != "win32":
        return {"enabled": False, "command": None, "error": "Autostart suportado apenas no Windows."}

    try:
        import winreg

        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER,
            RUN_KEY_PATH,
            0,
            winreg.KEY_SET_VALUE | winreg.KEY_READ,
        ) as key:
            if enabled:
                cmd = build_autostart_command(start_in_tray=start_in_tray)
                winreg.SetValueEx(key, APP_VALUE_NAME, 0, winreg.REG_SZ, cmd)
                return {"enabled": True, "command": cmd, "error": None}

            try:
                winreg.DeleteValue(key, APP_VALUE_NAME)
            except FileNotFoundError:
                pass
            return {"enabled": False, "command": None, "error": None}
    except OSError as exc:
        return {"enabled": is_autostart_enabled(), "command": None, "error": str(exc)}
