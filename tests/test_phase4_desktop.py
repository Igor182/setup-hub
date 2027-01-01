"""Validação completa da Fase 4 + Evoluções Finais:
- Editor de Cenas (`scenes_config.json`, `PUT /api/scenes/{id}`, sync System Tray)
- Mapeamento Automático por Jogo no DualSense (`game_profiles.json`, monitor com transição única, APIs)
- Ícones (`assets/icon.ico` multi-resolução e `assets/icon.png`), `AppUserModelID`, Autostart e `build.ps1`
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile

from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from fastapi.testclient import TestClient

from api.server import create_app
from core.config_manager import ConfigManager
from core.game_monitor import DualSenseGameMonitor
from core.hub import SetupHubManager
import main as app_main
from tests.test_phase3_backend import MockProvider
from windows.autostart import build_autostart_command, is_autostart_enabled
from windows.tray import SystemTrayController, create_tray_icon_image


def run_phase4_tests() -> None:
    # 1) Verifica limpeza de _refs/, README.md, build.ps1 e ícones oficiais multi-resolução
    assert not (ROOT_DIR / "_refs").exists(), "_refs/ deveria ter sido removida na Fase 4"
    assert (ROOT_DIR / "README.md").exists(), "README.md não encontrado"
    assert (ROOT_DIR / "build.ps1").exists(), "build.ps1 não encontrado"
    assert app_main.APP_USER_MODEL_ID == "Igor182.SetupHub.1"

    ico_path = ROOT_DIR / "assets" / "icon.ico"
    png_path = ROOT_DIR / "assets" / "icon.png"
    assert ico_path.exists() and png_path.exists(), "Ícones assets/icon.ico e assets/icon.png devem existir"
    with Image.open(ico_path) as ico_img:
        sizes = set(ico_img.info.get("sizes") or [])
        assert {(16, 16), (32, 32), (48, 48), (256, 256)}.issubset(sizes), f"Tamanhos faltando no ICO: {sizes}"

    icon_img = create_tray_icon_image(64)
    assert icon_img.size == (64, 64) and icon_img.mode == "RGBA"

    cmd = build_autostart_command(start_in_tray=True, prefer_exe=False)
    assert "main.py" in cmd and "--tray" in cmd
    assert isinstance(is_autostart_enabled(), bool)

    # 2) Testa Editor de Cenas (scenes_config.json), Monitor de Jogos (game_profiles.json) e Rotas API + UI
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        scenes_file = tmp_path / "scenes_config.json"
        gp_file = tmp_path / "game_profiles.json"

        cfg_mgr = ConfigManager(
            devices_file=tmp_path / "devices_cfg.json",
            root_devices_file=ROOT_DIR / "devices.json",
            scenes_file=scenes_file,
            game_profiles_file=gp_file,
            env_file=tmp_path / ".env",
        )
        mock_ds = MockProvider("dualsense", "Sony DualSense")
        hub = SetupHubManager(
            config_manager=cfg_mgr,
            providers={
                "smart_lamp": MockProvider("smart_lamp", "Lâmpadas Smart"),
                "tdagger_bora": MockProvider("tdagger_bora", "T-Dagger Bora RGB"),
                "dualsense": mock_ds,
                "rgb_universal": MockProvider("rgb_universal", "Periféricos RGB"),
            },
        )

        # Testa transição única do monitor de processos (sem flood HID)
        fake_procs: list[str] = ["notepad.exe"]
        monitor = DualSenseGameMonitor(
            cfg_mgr,
            mock_ds,
            process_lister=lambda: list(fake_procs),
        )
        cfg_mgr.set_dualsense_auto_mode(True)
        mock_ds.calls.clear()

        assert monitor.evaluate_once() is False and len(mock_ds.calls) == 0
        # Jogo abre -> envia preset UMA vez
        fake_procs.append("RainbowSix.exe")
        assert monitor.evaluate_once() is True
        assert len(mock_ds.calls) == 1 and mock_ds.calls[0]["preset"] == "shooter"
        assert monitor.get_state_dict()["active_game"]["exe"] == "RainbowSix.exe"
        # Continua aberto -> ZERO novos envios HID
        assert monitor.evaluate_once() is False and len(mock_ds.calls) == 1
        # Jogo fecha -> envia reset UMA vez
        fake_procs.remove("RainbowSix.exe")
        assert monitor.evaluate_once() is True
        assert len(mock_ds.calls) == 2 and mock_ds.calls[1].get("reset") is True
        assert monitor.get_state_dict()["active_game"] is None

        # Valida construção do menu do SystemTrayController
        tray = SystemTrayController(hub, on_open=lambda: None, on_quit=lambda: None)
        assert tray._build_menu() is not None

        app = create_app(hub=hub, auto_connect=False)
        with TestClient(app) as client:
            # UI estática servindo Editor de Cenas + Mapeamento Automático por Jogo
            r_index = client.get("/")
            assert r_index.status_code == 200 and "Setup Hub" in r_index.text

            r_css = client.get("/css/styles.css")
            assert r_css.status_code == 200 and ".modal-dialog" in r_css.text

            r_js = client.get("/js/app.js")
            assert r_js.status_code == 200
            for needle in (
                "renderSceneEditorModal",
                "renderDualSenseGameProfilesCard",
                "Mapeamento Automático por Jogo",
                "Desligar Controle",
                "renderColorControl",
                "ds-player-led-switch",
                "data-ds-mic-led",
                "ed-ds-player-led",
                "ed-ds-mic-led",
                "ds-controller-selector",
                "data-select-ds",
                "sel-gp-controller",
                "ed-ds-controller",
                "btn-ds-rename",
                "pollDualSenseStatus",
                "ed-lamps-enabled",
                "ed-bora-enabled",
                "ed-rgb-enabled",
                "ed-ds-enabled",
                "data-ed-lamp-card",
                "data-ed-lamp-enabled",
                "getRegisteredLampsForModal",
                "renderMidiView",
                "btn-midi-ble-toggle",
                "btn-midi-cubesuite",
                "data-midi-capture",
                "midi-live-box",
                "btn-sync-tuya-cloud",
            ):
                assert needle in r_js.text, f"Trecho ausente em app.js: {needle}"

            r_api_js = client.get("/js/api.js")
            assert (
                r_api_js.status_code == 200
                and "updateScene" in r_api_js.text
                and "saveGameProfile" in r_api_js.text
                and "setDualSenseLeds" in r_api_js.text
                and "setDualSenseTriggers" in r_api_js.text
                and "setDualSenseLightbar" in r_api_js.text
                and "renameDualSenseController" in r_api_js.text
            )

            # Rotas multi-controle DualSense (status, triggers, lightbar, leds, disconnect)
            r_ds_st = client.get("/api/dualsense/status")
            assert r_ds_st.status_code == 200 and r_ds_st.json()["provider_id"] == "dualsense"

            r_ds_trig = client.post(
                "/api/dualsense/triggers",
                json={"controller_id": "all", "preset": "shooter"},
            )
            assert r_ds_trig.status_code == 200

            r_ds_lb = client.post(
                "/api/dualsense/lightbar",
                json={"controller_id": "all", "lightbar": "#3291ff"},
            )
            assert r_ds_lb.status_code == 200

            r_ds_leds = client.post(
                "/api/dualsense/leds",
                json={"controller_id": "all", "lightbar": "#000000", "mic_led": "pulse", "player_led": 0x00},
            )
            assert r_ds_leds.status_code == 200

            # Cena Conforto / Noturno já traz LEDs DualSense apagados por padrão
            scenes_before = client.get("/api/scenes").json()["scenes"]
            night_scene = next(s for s in scenes_before if s["id"] == "comfort_night")
            assert night_scene["actions"]["dualsense"]["player_led"] is False
            assert night_scene["actions"]["dualsense"]["mic_led"] == "off"

            # PUT /api/scenes/{id} persiste em scenes_config.json
            target_scene = dict(scenes_before[0])
            target_scene["name"] = "Foco Personalizado"
            r_put = client.put(f"/api/scenes/{target_scene['id']}", json=target_scene)
            assert r_put.status_code == 200 and r_put.json()["name"] == "Foco Personalizado"
            persisted = json.loads(scenes_file.read_text(encoding="utf-8"))
            assert any(s["name"] == "Foco Personalizado" for s in persisted["scenes"])

            # Rotas de perfis de jogo DualSense + processos abertos (com controller_id)
            r_gp_get = client.get("/api/dualsense/game-profiles")
            assert r_gp_get.status_code == 200 and len(r_gp_get.json()["profiles"]) >= 3

            r_gp_post = client.post(
                "/api/dualsense/game-profiles",
                json={
                    "exe": "Cyberpunk2077.exe",
                    "name": "Cyberpunk 2077",
                    "preset": "shooter",
                    "lightbar": "#ffff00",
                    "controller_id": "ds_aabbcc112233",
                },
            )
            assert r_gp_post.status_code == 200
            saved_cp = next(p for p in r_gp_post.json()["profiles"] if p["exe"] == "Cyberpunk2077.exe")
            assert saved_cp["controller_id"] == "ds_aabbcc112233"

            r_auto_mode = client.post("/api/dualsense/auto-mode", json={"enabled": False})
            assert r_auto_mode.status_code == 200 and r_auto_mode.json()["auto_mode"] is False

            r_gp_del = client.delete("/api/dualsense/game-profiles/Cyberpunk2077.exe")
            assert r_gp_del.status_code == 200 and r_gp_del.json()["deleted"] is True

            r_procs = client.get("/api/system/running-processes")
            assert r_procs.status_code == 200 and isinstance(r_procs.json()["processes"], list)

            r_ds_off = client.post("/api/dualsense/disconnect")
            assert r_ds_off.status_code == 200 and "disconnected" in r_ds_off.json()

            r_ds_off_target = client.post("/api/dualsense/disconnect", json={"controller_id": "ds_0"})
            assert r_ds_off_target.status_code == 200 and "disconnected" in r_ds_off_target.json()

            r_auto = client.get("/api/system/autostart")
            assert r_auto.status_code == 200 and "enabled" in r_auto.json()

    print("[OK] Todos os testes da Fase 4 + Evoluções Finais (Editor de Cenas, Monitor de Jogos, Ícones e APIs) passaram!")


if __name__ == "__main__":
    run_phase4_tests()
