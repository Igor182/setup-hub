"""Validação da Fase 4: UI estática Geist Dark, endpoints de sistema, System Tray e Autostart."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from fastapi.testclient import TestClient

from api.server import create_app
from core.config_manager import ConfigManager
from core.hub import SetupHubManager
from tests.test_phase3_backend import MockProvider
from windows.autostart import build_autostart_command, is_autostart_enabled
from windows.tray import SystemTrayController, create_tray_icon_image


def run_phase4_tests() -> None:
    # 1) Verifica remoção de _refs/ e existência do README.md
    assert not (ROOT_DIR / "_refs").exists(), "_refs/ deveria ter sido removida na Fase 4"
    assert (ROOT_DIR / "README.md").exists(), "README.md não encontrado"

    # 2) Verifica geração dinâmica do ícone da bandeja (Pillow) e comando de autostart
    icon_img = create_tray_icon_image(64)
    assert icon_img.size == (64, 64) and icon_img.mode == "RGBA"

    cmd = build_autostart_command(start_in_tray=True)
    assert "main.py" in cmd and "--tray" in cmd
    assert isinstance(is_autostart_enabled(), bool)

    # 3) Verifica entrega da UI estática (index.html, styles.css, app.js, api.js) e /api/system/autostart
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        cfg_mgr = ConfigManager(
            devices_file=tmp_path / "devices_cfg.json",
            root_devices_file=ROOT_DIR / "devices.json",
            scenes_file=tmp_path / "scenes.json",
            env_file=tmp_path / ".env",
        )
        hub = SetupHubManager(
            config_manager=cfg_mgr,
            providers={
                "smart_lamp": MockProvider("smart_lamp", "Lâmpadas Smart"),
                "tdagger_bora": MockProvider("tdagger_bora", "T-Dagger Bora RGB"),
                "dualsense": MockProvider("dualsense", "Sony DualSense"),
                "rgb_universal": MockProvider("rgb_universal", "Periféricos RGB"),
            },
        )
        # Valida construção do menu do SystemTrayController sem abrir loop bloqueante
        tray = SystemTrayController(hub, on_open=lambda: None, on_quit=lambda: None)
        menu = tray._build_menu()
        assert menu is not None

        app = create_app(hub=hub, auto_connect=False)
        with TestClient(app) as client:
            r_index = client.get("/")
            assert r_index.status_code == 200 and "Setup Hub" in r_index.text

            r_css = client.get("/css/styles.css")
            assert r_css.status_code == 200 and "--brand: #3291ff" in r_css.text

            r_js = client.get("/js/app.js")
            assert r_js.status_code == 200 and "renderDualSenseView" in r_js.text

            r_api_js = client.get("/js/api.js")
            assert r_api_js.status_code == 200 and "class HubClient" in r_api_js.text

            r_auto = client.get("/api/system/autostart")
            assert r_auto.status_code == 200 and "enabled" in r_auto.json()

    print("[OK] Todos os testes da Fase 4 (UI estática, System Tray, Autostart, README e limpeza de _refs/) passaram!")


if __name__ == "__main__":
    run_phase4_tests()
