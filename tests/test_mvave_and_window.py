"""Testes unitários de `window_state.json` (centralização/multi-monitor) e `M-Vave Chocolate (MIDI)`."""

from __future__ import annotations

import json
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
from providers.mvave_chocolate import (
    MVaveChocolateProvider,
    decode_raw_midi_bytes,
    parse_ble_midi_packet,
)
from windows.window_state import (
    WindowGeometry,
    compute_centered_geometry,
    is_geometry_visible,
    load_window_state,
    save_window_state,
)


def run_window_state_tests() -> None:
    monitors_single = [(0, 0, 1920, 1040)]
    monitors_dual = [(0, 0, 1920, 1040), (1920, 0, 3840, 1040)]

    with tempfile.TemporaryDirectory() as tmp:
        state_file = Path(tmp) / "window_state.json"

        # 1) Primeira abertura (sem arquivo): centralizado no monitor principal, maximized=False
        g1 = load_window_state(state_file, default_width=1160, default_height=760, monitors=monitors_single)
        assert g1.width == 1160 and g1.height == 760
        assert g1.x == (1920 - 1160) // 2
        assert g1.y == (1040 - 760) // 2
        assert g1.maximized is False

        # 2) Salva posição personalizada + maximized=True e restaura exatamente
        saved = WindowGeometry(x=240, y=120, width=1280, height=800, maximized=True)
        assert save_window_state(saved, state_file) is True
        g2 = load_window_state(state_file, monitors=monitors_single)
        assert g2 == saved

        # 3) Posição no monitor secundário é válida quando dual-monitor está ativo
        saved_mon2 = WindowGeometry(x=2100, y=100, width=1160, height=760, maximized=False)
        save_window_state(saved_mon2, state_file)
        assert is_geometry_visible(saved_mon2, monitors=monitors_dual) is True
        g_dual = load_window_state(state_file, monitors=monitors_dual)
        assert g_dual == saved_mon2

        # 4) Quando o monitor secundário é desconectado, protege e centraliza no monitor principal!
        assert is_geometry_visible(saved_mon2, monitors=monitors_single) is False
        g_recovered = load_window_state(state_file, monitors=monitors_single)
        expected_center = compute_centered_geometry(1160, 760, work_area=monitors_single[0], maximized=False)
        assert g_recovered == expected_center

    print("[OK] Testes de window_state.json (centralização, maximização e proteção multi-monitor) passaram!")


def run_mvave_ble_midi_tests() -> None:
    # 1) Decodificação BLE-MIDI: Program Change (CH 1, PC #5)
    pc_events = parse_ble_midi_packet(bytes([0x80, 0x80, 0xC0, 0x05]), source="BLE")
    assert len(pc_events) == 1
    assert pc_events[0].msg_type == "PC"
    assert pc_events[0].channel == 1
    assert pc_events[0].number == 5
    assert pc_events[0].value is None
    assert pc_events[0].raw_bytes == (0xC0, 0x05)

    # 2) Decodificação BLE-MIDI: Control Change (CH 2, CC #20 = 127)
    cc_events = parse_ble_midi_packet(bytes([0x81, 0x92, 0xB1, 20, 127]), source="BLE")
    assert len(cc_events) == 1
    assert cc_events[0].msg_type == "CC"
    assert cc_events[0].channel == 2
    assert cc_events[0].number == 20
    assert cc_events[0].value == 127

    # 3) Múltiplas mensagens + Running Status no mesmo pacote GATT (Note On CH 1 #60 vel 100 + #64 vel 0 -> Note Off)
    multi_pkt = bytes([0x80, 0x80, 0x90, 60, 100, 0x85, 64, 0])
    multi_events = parse_ble_midi_packet(multi_pkt, source="BLE")
    assert len(multi_events) == 2
    assert multi_events[0].msg_type == "Note On" and multi_events[0].number == 60 and multi_events[0].value == 100
    assert multi_events[1].msg_type == "Note Off" and multi_events[1].number == 64 and multi_events[1].value == 0

    # 4) Encaminhamento para porta virtual + Captura de Mapeamento + Persistência em `midi_config.json` + API REST
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        midi_cfg_file = tmp_path / "midi_config.json"
        provider = MVaveChocolateProvider(config_file=midi_cfg_file)

        # Mock de porta MIDI virtual de saída (`loopMIDI`)
        sent_messages: list[list[int]] = []

        class _FakeMidiOut:
            def send(self, msg) -> None:
                sent_messages.append(list(msg.bytes()))

            def close(self) -> None:
                pass

        provider._midi_out = _FakeMidiOut()
        provider._midi_out_name = "loopMIDI Port 1"

        # Arma captura para o Botão A e simula o pedal físico enviando PC #3 via BLE
        provider.arm_capture("btn_a")
        assert provider.get_status().state["capturing_slot_id"] == "btn_a"

        ev = parse_ble_midi_packet(bytes([0x80, 0x80, 0xC0, 0x03]), source="BLE")[0]
        res = provider.handle_midi_event(ev, forward_to_virtual=True)

        assert res["captured_slot"] is not None and res["captured_slot"]["id"] == "btn_a"
        assert res["captured_slot"]["midi"]["type"] == "PC"
        assert res["captured_slot"]["midi"]["number"] == 3
        assert sent_messages == [[0xC0, 0x03]]
        assert provider.get_status().state["forwarded_count"] == 1
        assert provider.get_status().state["capturing_slot_id"] is None

        # Confirma persistência em `midi_config.json`
        persisted = json.loads(midi_cfg_file.read_text(encoding="utf-8"))
        btn_a = next(m for m in persisted["mappings"] if m["id"] == "btn_a")
        assert btn_a["midi"]["summary"] == "CH 1 · PC #3"

        # Testa rotas REST `/api/midi/*`
        cfg_mgr = ConfigManager(
            devices_file=tmp_path / "devices_cfg.json",
            root_devices_file=tmp_path / "root_devices.json",
            scenes_file=tmp_path / "scenes_config.json",
            game_profiles_file=tmp_path / "game_profiles.json",
            env_file=tmp_path / ".env",
        )
        hub = SetupHubManager(config_manager=cfg_mgr, providers={"mvave_chocolate": provider})
        app = create_app(hub=hub, auto_connect=False)
        with TestClient(app) as client:
            r_st = client.get("/api/midi/status")
            assert r_st.status_code == 200 and r_st.json()["state"]["last_event"]["number"] == 3

            r_cfg = client.put("/api/midi/config", json={"virtual_port": "loopMIDI Port", "auto_reconnect": False})
            assert r_cfg.status_code == 200 and r_cfg.json()["config"]["auto_reconnect"] is False

            r_add = client.post(
                "/api/midi/mappings",
                json={"button": "B2-A", "label": "Banco 2 · A", "amplitube_role": "Solo High Gain"},
            )
            assert r_add.status_code == 200
            new_id = r_add.json()["mapping"]["id"]

            r_cap = client.post(f"/api/midi/capture/{new_id}")
            assert r_cap.status_code == 200 and r_cap.json()["capturing_slot_id"] == new_id

            ev_cc = decode_raw_midi_bytes([0xB0, 14, 127], source="USB")
            assert ev_cc is not None
            provider.handle_midi_event(ev_cc, forward_to_virtual=False)

            r_st2 = client.get("/api/midi/status").json()["state"]
            saved_new = next(m for m in r_st2["config"]["mappings"] if m["id"] == new_id)
            assert saved_new["midi"]["type"] == "CC" and saved_new["midi"]["number"] == 14

            r_del = client.delete(f"/api/midi/mappings/{new_id}")
            assert r_del.status_code == 200 and r_del.json()["deleted"] is True

            r_clr = client.post("/api/midi/log/clear")
            assert r_clr.status_code == 200 and r_clr.json()["status"]["state"]["last_event"] is None

    print("[OK] Testes do M-Vave Chocolate (BLE-MIDI 1.0, Forwarding loopMIDI, Captura, midi_config.json e APIs) passaram!")


if __name__ == "__main__":
    run_window_state_tests()
    run_mvave_ble_midi_tests()
