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
from windows.window_state import (
    DEFAULT_WINDOW_HEIGHT,
    DEFAULT_WINDOW_WIDTH,
    MIN_WINDOW_HEIGHT,
    MIN_WINDOW_WIDTH,
    WindowGeometry,
    get_win32_window_geometry,
    load_window_state,
    maximize_win32_window,
    save_window_state,
)


def _resolve_icon_path() -> Path | None:
    res = get_resource_dir()
    candidates = (
        ("assets/icon.ico", "assets/icon.png")
        if sys.platform == "win32"
        else ("assets/icon.png", "assets/icon.ico")
    )
    for rel in candidates:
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

    window_title = "Setup Hub"
    state_file = get_app_dir() / "window_state.json"
    initial_geom = load_window_state(
        state_file,
        default_width=DEFAULT_WINDOW_WIDTH,
        default_height=DEFAULT_WINDOW_HEIGHT,
    )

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
    geom_lock = threading.Lock()
    current_geom = {"value": initial_geom}
    save_timer: dict[str, threading.Timer | None] = {"timer": None}

    def _capture_current_geometry(*, force_maximized: bool | None = None) -> WindowGeometry:
        win32_geom = get_win32_window_geometry(window_title)
        if win32_geom is not None:
            geom = win32_geom
        elif sys.platform != "win32" and threading.current_thread() is threading.main_thread():
            # No Linux/GTK, ler win.x/win.width na thread principal do GTK causa deadlock
            # porque pywebview usa GLib.idle_add + Semaphore.acquire().
            prev = current_geom["value"]
            geom = WindowGeometry(
                x=prev.x,
                y=prev.y,
                width=prev.width,
                height=prev.height,
                maximized=prev.maximized,
            )
        else:
            win = window_holder["window"]
            prev = current_geom["value"]
            if win is not None:
                try:
                    x = int(getattr(win, "x", prev.x))
                    y = int(getattr(win, "y", prev.y))
                    w = max(MIN_WINDOW_WIDTH, int(getattr(win, "width", prev.width)))
                    h = max(MIN_WINDOW_HEIGHT, int(getattr(win, "height", prev.height)))
                    geom = WindowGeometry(x=x, y=y, width=w, height=h, maximized=prev.maximized)
                except Exception:
                    geom = prev
            else:
                geom = prev

        if force_maximized is not None:
            geom.maximized = bool(force_maximized)
        return geom

    def _persist_now(*, force_maximized: bool | None = None) -> None:
        with geom_lock:
            old = save_timer["timer"]
            if old is not None:
                old.cancel()
                save_timer["timer"] = None
            geom = _capture_current_geometry(force_maximized=force_maximized)
            current_geom["value"] = geom
            save_window_state(geom, state_file)

    def _schedule_persist() -> None:
        with geom_lock:
            old = save_timer["timer"]
            if old is not None:
                old.cancel()
            t = threading.Timer(0.25, _persist_now)
            t.daemon = True
            save_timer["timer"] = t
            t.start()

    def _show_window() -> None:
        win = window_holder["window"]
        if win is not None:
            try:
                was_max = current_geom["value"].maximized
                win.show()
                if was_max:
                    if not maximize_win32_window(window_title):
                        win.maximize()
                else:
                    win.restore()
                _apply_win32_window_icon(window_title, icon_path)
            except Exception:
                pass

    def _quit_app() -> None:
        _persist_now()
        force_quit["value"] = True
        win = window_holder["window"]
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass
        server.should_exit = True

    tray = SystemTrayController(hub, on_open=_show_window, on_quit=_quit_app)
    tray_active = False
    try:
        tray_active = bool(tray.start())
    except Exception:
        tray_active = False

    window = webview.create_window(
        title=window_title,
        url=base_url,
        x=initial_geom.x,
        y=initial_geom.y,
        width=initial_geom.width,
        height=initial_geom.height,
        min_size=(MIN_WINDOW_WIDTH, MIN_WINDOW_HEIGHT),
        maximized=initial_geom.maximized and not start_hidden,
        background_color="#0a0a0a",
        hidden=start_hidden,
    )
    window_holder["window"] = window

    def _on_shown() -> None:
        _apply_win32_window_icon(window_title, icon_path)
        if current_geom["value"].maximized and not start_hidden:
            try:
                if not maximize_win32_window(window_title):
                    window.maximize()
            except Exception:
                pass

    def _on_moved(*args) -> None:
        if len(args) >= 2:
            try:
                prev = current_geom["value"]
                current_geom["value"] = WindowGeometry(
                    x=int(args[0]),
                    y=int(args[1]),
                    width=prev.width,
                    height=prev.height,
                    maximized=prev.maximized,
                )
            except Exception:
                pass
        _schedule_persist()

    def _on_resized(*args) -> None:
        if len(args) >= 2:
            try:
                prev = current_geom["value"]
                current_geom["value"] = WindowGeometry(
                    x=prev.x,
                    y=prev.y,
                    width=max(MIN_WINDOW_WIDTH, int(args[0])),
                    height=max(MIN_WINDOW_HEIGHT, int(args[1])),
                    maximized=prev.maximized,
                )
            except Exception:
                pass
        _schedule_persist()

    def _on_maximized(*_args) -> None:
        _persist_now(force_maximized=True)

    def _on_restored(*_args) -> None:
        _persist_now(force_maximized=False)

    def _on_closing() -> bool:
        _persist_now()
        if force_quit["value"]:
            return True
        cfg = hub.config_manager.load_devices_config()
        minimize_to_tray = bool((cfg.get("app") or {}).get("minimize_to_tray", True))
        if minimize_to_tray and tray_active:
            window.hide()
            return False
        force_quit["value"] = True
        return True

    window.events.shown += _on_shown
    window.events.closing += _on_closing
    if hasattr(window.events, "moved"):
        window.events.moved += _on_moved
    if hasattr(window.events, "resized"):
        window.events.resized += _on_resized
    if hasattr(window.events, "maximized"):
        window.events.maximized += _on_maximized
    if hasattr(window.events, "restored"):
        window.events.restored += _on_restored

    try:
        webview.start(
            gui="edgechromium" if sys.platform == "win32" else None,
            debug=False,
            icon=str(icon_path) if icon_path is not None else None,
        )
    finally:
        with geom_lock:
            old = save_timer["timer"]
            if old is not None:
                old.cancel()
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
