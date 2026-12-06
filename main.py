"""Ponto de entrada desktop do Setup Hub (FastAPI + WebView2/PyWebView + Windows System Tray).

Modos de execução:
    SetupHub.exe / python main.py          # Janela nativa WebView2 + System Tray
    SetupHub.exe / python main.py --tray   # Inicia minimizado na bandeja do Windows (Autostart)
    SetupHub.exe / python main.py --web    # Apenas servidor local FastAPI (http://127.0.0.1:8765)
"""

from __future__ import annotations

import argparse
import ctypes
import os
from pathlib import Path
import sys
import threading
import time
import urllib.request

APP_USER_MODEL_ID = "Igor182.SetupHub.1"

# Define AppUserModelID antes de inicializar qualquer janela/ícone para identidade própria na barra de tarefas
if sys.platform == "win32":
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass

from dotenv import load_dotenv
import uvicorn

from api.server import create_app
from core.hub import SetupHubManager
from core.paths import get_app_dir, get_resource_dir
from windows.tray import SystemTrayController


def _resolve_icon_path() -> Path | None:
    res = get_resource_dir()
    for rel in ("assets/icon.ico", "assets/icon.png"):
        candidate = res / rel
        if candidate.exists():
            return candidate
    return None


def _apply_win32_window_icon(title: str, icon_path: Path | None) -> None:
    """Aplica explicitamente `assets/icon.ico` na barra de título e barra de tarefas via WM_SETICON."""
    if sys.platform != "win32" or icon_path is None or icon_path.suffix.lower() != ".ico":
        return
    try:
        user32 = ctypes.windll.user32
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        LR_DEFAULTSIZE = 0x0040
        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1

        hwnd = user32.FindWindowW(None, title)
        if not hwnd:
            return
        hicon_big = user32.LoadImageW(0, str(icon_path), IMAGE_ICON, 48, 48, LR_LOADFROMFILE)
        hicon_small = user32.LoadImageW(0, str(icon_path), IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        if not hicon_big:
            hicon_big = user32.LoadImageW(0, str(icon_path), IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)
        if hicon_big:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, hicon_big)
        if hicon_small:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, hicon_small)
    except Exception:
        pass


def _wait_for_server(url: str, timeout_s: float = 8.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=0.6) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.12)
    return False


def _run_web_only(host: str, port: int) -> None:
    hub = SetupHubManager()
    app = create_app(hub=hub, auto_connect=True)
    print(f"Setup Hub rodando em modo web: http://{host}:{port}")
    uvicorn.run(app, host=host, port=port, reload=False, log_level="info")


def _run_desktop(host: str, port: int, *, start_hidden: bool) -> None:
    import webview

    hub = SetupHubManager()
    app = create_app(hub=hub, auto_connect=True)
    icon_path = _resolve_icon_path()

    uv_config = uvicorn.Config(app, host=host, port=port, log_level="warning")
    server = uvicorn.Server(uv_config)
    server_thread = threading.Thread(target=server.run, name="setup-hub-api", daemon=True)
    server_thread.start()

    base_url = f"http://{host}:{port}"
    _wait_for_server(f"{base_url}/api/health", timeout_s=8.0)

    force_quit = {"value": False}
    window_holder: dict[str, webview.Window | None] = {"window": None}

    def _show_window() -> None:
        win = window_holder["window"]
        if win is not None:
            try:
                win.show()
                win.restore()
                _apply_win32_window_icon("Setup Hub", icon_path)
            except Exception:
                pass

    def _quit_app() -> None:
        force_quit["value"] = True
        win = window_holder["window"]
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass
        server.should_exit = True

    tray = SystemTrayController(hub, on_open=_show_window, on_quit=_quit_app)
    tray.start()

    window = webview.create_window(
        title="Setup Hub",
        url=base_url,
        width=1160,
        height=760,
        min_size=(920, 620),
        background_color="#0a0a0a",
        hidden=start_hidden,
    )
    window_holder["window"] = window

    def _on_shown() -> None:
        _apply_win32_window_icon("Setup Hub", icon_path)

    def _on_closing() -> bool:
        if force_quit["value"]:
            return True
        cfg = hub.config_manager.load_devices_config()
        minimize_to_tray = bool((cfg.get("app") or {}).get("minimize_to_tray", True))
        if minimize_to_tray:
            window.hide()
            return False
        force_quit["value"] = True
        return True

    window.events.shown += _on_shown
    window.events.closing += _on_closing

    try:
        webview.start(
            gui="edgechromium",
            debug=False,
            icon=str(icon_path) if icon_path is not None else None,
        )
    finally:
        tray.stop()
        server.should_exit = True
        hub.shutdown()


def main() -> None:
    env_file = get_app_dir() / ".env"
    if env_file.exists():
        load_dotenv(env_file, override=False)

    parser = argparse.ArgumentParser(description="Setup Hub — Centralizador de Periféricos & Automação")
    parser.add_argument("--tray", action="store_true", help="Inicia minimizado na bandeja do Windows")
    parser.add_argument("--web", action="store_true", help="Executa apenas o servidor local FastAPI sem PyWebView")
    parser.add_argument("--host", default=os.getenv("HUB_HOST", "127.0.0.1"), help="Host local (padrão 127.0.0.1)")
    parser.add_argument("--port", type=int, default=int(os.getenv("HUB_PORT", "8765")), help="Porta local (padrão 8765)")
    args = parser.parse_args()

    if args.web:
        _run_web_only(args.host, args.port)
    else:
        _run_desktop(args.host, args.port, start_hidden=args.tray)


if __name__ == "__main__":
    main()
