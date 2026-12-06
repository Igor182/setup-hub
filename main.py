"""Ponto de entrada desktop do Setup Hub (FastAPI + WebView2/PyWebView + Windows System Tray).

Modos de execução:
    python main.py          # Abre janela nativa WebView2 + ícone na bandeja do Windows
    python main.py --tray   # Inicia minimizado na bandeja do Windows (usado pelo Autostart)
    python main.py --web    # Inicia apenas o servidor web local (http://127.0.0.1:8765)
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import threading
import time
import urllib.request

from dotenv import load_dotenv
import uvicorn

from api.server import create_app
from core.hub import SetupHubManager
from windows.tray import SystemTrayController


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
        height=740,
        min_size=(920, 620),
        background_color="#0a0a0a",
        hidden=start_hidden,
    )
    window_holder["window"] = window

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

    window.events.closing += _on_closing

    try:
        webview.start(gui="edgechromium", debug=False)
    finally:
        tray.stop()
        server.should_exit = True
        hub.shutdown()


def main() -> None:
    env_file = Path(__file__).resolve().parent / ".env"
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
