"""Testes do Perfil de Plataforma (Windows vs. Arch Linux / override manual) e do Updater."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from fastapi.testclient import TestClient

from api.server import create_app
from core.config_manager import ConfigManager
from core.hub import SetupHubManager
from core.platform_profile import build_platform_info, detect_os_profile
from core.updater import apply_update, check_for_updates
from tests.test_phase3_backend import MockProvider


def _cp(returncode: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=["git"], returncode=returncode, stdout=stdout, stderr=stderr)


def run_platform_and_updater_tests() -> None:
    # 1) Detecção automática de OS
    assert detect_os_profile("Windows") == "windows"
    assert detect_os_profile("Linux") == "linux"
    assert detect_os_profile("Darwin") == "linux"

    # 2) Filtro de módulos em Windows vs. Linux (laptop)
    statuses_disconnected = {
        "smart_lamp": {"connected": True, "state": {}},
        "tdagger_bora": {"connected": False, "state": {}},
        "dualsense": {"connected": False, "state": {}},
        "rgb_universal": {"connected": False, "state": {}},
        "mvave_chocolate": {"connected": False, "state": {}},
    }
    win_info = build_platform_info("auto", providers_status=statuses_disconnected, system_name="Windows")
    assert win_info["active"] == "windows"
    assert len(win_info["visible_providers"]) == 5
    assert win_info["hidden_providers"] == []
    assert "tdagger_bora" in win_info["visible_tabs"] and "mvave_chocolate" in win_info["visible_tabs"]

    linux_info = build_platform_info("auto", providers_status=statuses_disconnected, system_name="Linux")
    assert linux_info["active"] == "linux"
    assert linux_info["visible_providers"] == ["smart_lamp", "dualsense", "mvave_chocolate"]
    assert set(linux_info["hidden_providers"]) == {"tdagger_bora", "rgb_universal"}
    assert linux_info["visible_tabs"] == ["scenes", "smart_lamp", "dualsense", "mvave_chocolate", "settings"]

    # No perfil Linux, OpenRGB aparece automaticamente se conectado; T-Dagger Bora continua oculto
    statuses_with_ds_and_rgb = {
        **statuses_disconnected,
        "dualsense": {"connected": True, "state": {}},
        "rgb_universal": {"connected": True, "state": {}},
        "tdagger_bora": {"connected": True, "state": {}},
        "mvave_chocolate": {"connected": True, "state": {}},
    }
    linux_active_extras = build_platform_info("linux", providers_status=statuses_with_ds_and_rgb, system_name="Windows")
    assert linux_active_extras["active"] == "linux"
    assert linux_active_extras["visible_providers"] == ["smart_lamp", "dualsense", "rgb_universal", "mvave_chocolate"]
    assert set(linux_active_extras["hidden_providers"]) == {"tdagger_bora"}
    assert linux_active_extras["visible_tabs"] == ["scenes", "smart_lamp", "dualsense", "rgb_universal", "mvave_chocolate", "settings"]

    # 3) API de Perfil de Plataforma + persistência + Override Manual + UI assets
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        cfg_mgr = ConfigManager(
            devices_file=tmp_path / "config" / "devices.json",
            root_devices_file=tmp_path / "devices.json",
            scenes_file=tmp_path / "scenes.json",
            env_file=tmp_path / ".env",
        )
        hub = SetupHubManager(
            config_manager=cfg_mgr,
            providers={
                "smart_lamp": MockProvider("smart_lamp", "Lâmpadas Smart"),
                "tdagger_bora": MockProvider("tdagger_bora", "T-Dagger Bora RGB", fail_connect=True),
                "dualsense": MockProvider("dualsense", "Sony DualSense", fail_connect=True),
                "rgb_universal": MockProvider("rgb_universal", "Periféricos RGB", fail_connect=True),
                "mvave_chocolate": MockProvider("mvave_chocolate", "M-Vave Chocolate", fail_connect=True),
            },
        )
        app = create_app(hub=hub, auto_connect=False)

        with TestClient(app) as client:
            r_plat = client.get("/api/system/platform")
            assert r_plat.status_code == 200
            assert r_plat.json()["mode"] == "auto"

            # Override para Linux (enxuto: mantém lâmpadas, DualSense e M-Vave Chocolate)
            r_set_linux = client.put("/api/system/platform", json={"mode": "linux"})
            assert r_set_linux.status_code == 200
            assert r_set_linux.json()["platform"]["active"] == "linux"
            assert r_set_linux.json()["platform"]["visible_providers"] == ["smart_lamp", "dualsense", "mvave_chocolate"]
            assert cfg_mgr.get_platform_profile_mode() == "linux"

            # Override para Windows (completo)
            r_set_win = client.put("/api/system/platform", json={"mode": "windows"})
            assert r_set_win.status_code == 200
            assert r_set_win.json()["platform"]["active"] == "windows"
            assert len(r_set_win.json()["platform"]["visible_providers"]) == 5

            # Modo inválido retorna 400
            assert client.put("/api/system/platform", json={"mode": "invalid_os"}).status_code == 400

            # /api/state inclui `platform` e `version`
            st = client.get("/api/state").json()
            assert "platform" in st and "version" in st
            assert st["platform"]["mode"] == "windows"

            # UI expõe os novos controles e desabilita cache para refletir atualizações imediatamente
            r_html = client.get("/")
            assert r_html.status_code == 200 and 'id="brand-platform-badge"' in r_html.text
            assert "no-store" in r_html.headers.get("cache-control", "")
            r_js = client.get("/js/app.js")
            assert r_js.status_code == 200
            assert "no-store" in r_js.headers.get("cache-control", "")
            for needle in (
                "data-platform-mode",
                "btn-check-update",
                "btn-apply-update",
                "btn-reload-ui",
                "btn-create-scene",
                "btn-import-devices-json",
                "btn-import-scenes-json",
                "getPlatformInfo",
            ):
                assert needle in r_js.text, f"Ausente em app.js: {needle}"

            # Importação direta de devices.json e scenes.json via API desktop
            r_imp_dev = client.post(
                "/api/lamps/import",
                json={
                    "content": '[{"name":"Luminária Importada","id":"eb_imp_01","key":"0123456789abcdef","ip":"192.168.1.77","version":"3.4","category":"dj"}]',
                },
            )
            assert r_imp_dev.status_code == 200
            assert r_imp_dev.json()["imported"] == 1
            assert r_imp_dev.json()["lamps"][0]["device_id"] == "eb_imp_01"

            r_imp_sc = client.post(
                "/api/scenes/import",
                json={
                    "content": '{"scenes":[{"id":"leitura_imp","name":"Leitura","actions":{"smart_lamp":{"power":true,"mode":"white","brightness":600,"colour_temp":300}}}]}',
                },
            )
            assert r_imp_sc.status_code == 200
            assert r_imp_sc.json()["imported"] == 1
            assert any(s["id"] == "leitura_imp" for s in r_imp_sc.json()["scenes"])

            # 4) Endpoint /api/update/check com mock de git (atualização disponível)
            with patch(
                "api.server.check_for_updates",
                return_value={
                    "status": "update_available",
                    "current_commit": "ac828dd",
                    "latest_commit": "ff00112",
                    "latest_message": "feat: suporte Arch Linux",
                    "behind_count": 2,
                    "source": "git",
                    "message": "Nova atualização disponível",
                    "error": None,
                },
            ):
                r_chk = client.get("/api/update/check")
                assert r_chk.status_code == 200
                assert r_chk.json()["status"] == "update_available"
                assert r_chk.json()["latest_commit"] == "ff00112"

    # 5) Testes diretos de core.updater (git up_to_date, update_available, fallback GitHub API, erro, apply git/frozen)
    with tempfile.TemporaryDirectory() as tmp:
        fake_repo = Path(tmp)
        (fake_repo / ".git").mkdir()

        def fake_git_up_to_date(args, cwd, timeout_s=8.0):
            if args[:2] == ["rev-parse", "--short"] and args[2] == "HEAD":
                return _cp(0, "ac828dd\n")
            if args == ["rev-parse", "HEAD"]:
                return _cp(0, "ac828dd000000000000000000000000000000000\n")
            if args[:2] == ["rev-parse", "--abbrev-ref"]:
                return _cp(0, "main\n")
            if args[:1] == ["log"] and "HEAD" in args:
                return _cp(0, "feat: initial|2026-12-30\n")
            if args[:1] == ["fetch"]:
                return _cp(0, "")
            if args == ["rev-parse", "origin/main"]:
                return _cp(0, "ac828dd000000000000000000000000000000000\n")
            if args == ["rev-parse", "--short", "origin/main"]:
                return _cp(0, "ac828dd\n")
            if args[:2] == ["rev-list", "--count"]:
                return _cp(0, "0\n")
            if args[:1] == ["log"] and "origin/main" in args:
                return _cp(0, "feat: initial|2026-12-30\n")
            return _cp(0, "")

        with patch("core.updater._run_git", side_effect=fake_git_up_to_date), patch("core.updater.is_frozen", return_value=False):
            res_ok = check_for_updates(fake_repo)
            assert res_ok["status"] == "up_to_date"
            assert res_ok["source"] == "git"
            assert res_ok["behind_count"] == 0

        # Fallback GitHub API quando git fetch falha
        def fake_git_fetch_fails(args, cwd, timeout_s=8.0):
            if args[:1] == ["fetch"]:
                return _cp(128, "", "fatal: unable to access remote")
            return fake_git_up_to_date(args, cwd, timeout_s)

        with (
            patch("core.updater._run_git", side_effect=fake_git_fetch_fails),
            patch("core.updater.is_frozen", return_value=False),
            patch(
                "core.updater._fetch_github_latest_commit",
                return_value={
                    "sha_full": "9999999000000000000000000000000000000000",
                    "sha_short": "9999999",
                    "message": "feat: nova versao",
                    "date": "2026-12-31T00:00:00Z",
                },
            ),
        ):
            res_api = check_for_updates(fake_repo)
            assert res_api["status"] == "update_available"
            assert res_api["source"] == "github_api"
            assert res_api["latest_commit"] == "9999999"

        # Erro quando git fetch e GitHub API falham
        with (
            patch("core.updater._run_git", side_effect=fake_git_fetch_fails),
            patch("core.updater.is_frozen", return_value=False),
            patch("core.updater._fetch_github_latest_commit", side_effect=RuntimeError("sem internet")),
        ):
            res_err = check_for_updates(fake_repo)
            assert res_err["status"] == "error"
            assert "sem internet" in (res_err["error"] or "")

        # apply_update em clone Git -> executa `git pull --ff-only`
        head_state = {"short": "ac828dd", "full": "ac828dd000000000000000000000000000000000"}

        def fake_git_pull(args, cwd, timeout_s=8.0):
            if args[:2] == ["pull", "--ff-only"]:
                head_state["short"] = "beef123"
                head_state["full"] = "beef123000000000000000000000000000000000"
                return _cp(0, "Updating ac828dd..beef123\n")
            if args[:2] == ["rev-parse", "--short"] and args[2] == "HEAD":
                return _cp(0, head_state["short"] + "\n")
            if args == ["rev-parse", "HEAD"]:
                return _cp(0, head_state["full"] + "\n")
            return fake_git_up_to_date(args, cwd, timeout_s)

        with patch("core.updater._run_git", side_effect=fake_git_pull), patch("core.updater.is_frozen", return_value=False):
            res_pull = apply_update(fake_repo)
            assert res_pull["ok"] is True
            assert res_pull["updated"] is True
            assert res_pull["needs_restart"] is True
            assert res_pull["previous_commit"] == "ac828dd"
            assert res_pull["current_commit"] == "beef123"

        # apply_update quando executando como SetupHub.exe (frozen) -> orienta .\build.ps1
        with patch("core.updater.is_frozen", return_value=True):
            res_frozen = apply_update(fake_repo)
            assert res_frozen["ok"] is False
            assert res_frozen["manual_required"] is True
            assert "build.ps1" in res_frozen["message"]

    # 6) Autostart Linux via XDG (~/.config/autostart/SetupHub.desktop)
    if sys.platform != "win32":
        import os
        from windows.autostart import get_linux_autostart_file, is_autostart_enabled, set_autostart

        with tempfile.TemporaryDirectory() as tmp_xdg:
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp_xdg}):
                assert is_autostart_enabled() is False
                r_on = set_autostart(True, start_in_tray=True)
                assert r_on["enabled"] is True and r_on["error"] is None
                desktop_path = get_linux_autostart_file()
                assert desktop_path.exists()
                assert "--tray" in desktop_path.read_text(encoding="utf-8")
                assert is_autostart_enabled() is True

                r_off = set_autostart(False)
                assert r_off["enabled"] is False
                assert not desktop_path.exists()

    print("[OK] Todos os testes de Perfil de Plataforma (Windows/Arch Linux) e Updater passaram!")


if __name__ == "__main__":
    run_platform_and_updater_tests()
