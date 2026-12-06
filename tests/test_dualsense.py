"""Script CLI para validar isoladamente o providers/dualsense_provider.py.

Exemplos:
    python tests/test_dualsense.py --selftest
    python tests/test_dualsense.py --status
    python tests/test_dualsense.py --preset shooter --lightbar "#3291ff" --hold 5
    python tests/test_dualsense.py --reset
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import struct
import sys
import time

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from providers.dualsense_provider import (
    BT_CRC_OFFSET,
    BT_OUTPUT_REPORT_LENGTH,
    BT_OUTPUT_TAG,
    BT_REPORT_ID,
    DualSensePacketBuilder,
    DualSenseProvider,
    MIC_LED_OFF,
    MIC_LED_ON,
    MIC_LED_PULSE,
    PLAYER_LED_OFF,
    PLAYER_LED_P1,
    TRIGGER_PRESETS,
    TriggerEffect,
    USB_OUTPUT_REPORT_LENGTH,
    VALID_FLAG0_TRIGGERS_ONLY,
    VALID_FLAG1_LIGHTBAR,
    VALID_FLAG1_MIC_LED,
    VALID_FLAG1_PLAYER_LEDS,
    compute_bluetooth_crc32,
)


def run_selftest() -> None:
    """Valida geração de pacotes BT/USB, LEDs auxiliares, CRC-32 e preservação de estado."""
    builder = DualSensePacketBuilder()
    bt_pkt = builder.build_output_packet(
        transport="bluetooth",
        l2=TriggerEffect("continuous", (30, 140, 0)),
        r2=TriggerEffect("weapon", (40, 120, 200)),
        lightbar_rgb=(0x32, 0x91, 0xFF),
        mic_led_mode=MIC_LED_PULSE,
        player_leds_mask=PLAYER_LED_OFF,
    )
    assert len(bt_pkt) == BT_OUTPUT_REPORT_LENGTH
    assert bt_pkt[0] == BT_REPORT_ID
    assert bt_pkt[2] == BT_OUTPUT_TAG
    assert bt_pkt[3] == VALID_FLAG0_TRIGGERS_ONLY
    assert bt_pkt[4] == (VALID_FLAG1_MIC_LED | VALID_FLAG1_LIGHTBAR | VALID_FLAG1_PLAYER_LEDS)
    # Mute button LED (offset 11 no BT)
    assert bt_pkt[11] == MIC_LED_PULSE
    # R2 weapon block (offset 13)
    assert list(bt_pkt[13:17]) == [0x02, 40, 120, 200]
    # L2 continuous block (offset 24)
    assert list(bt_pkt[24:27]) == [0x01, 30, 140]
    # Player LEDs (offset 46 no BT)
    assert bt_pkt[46] == PLAYER_LED_OFF
    # Lightbar RGB (offset 47..49)
    assert list(bt_pkt[47:50]) == [0x32, 0x91, 0xFF]
    # CRC-32 validation
    expected_crc = compute_bluetooth_crc32(bt_pkt[:BT_CRC_OFFSET])
    (actual_crc,) = struct.unpack_from("<I", bt_pkt, BT_CRC_OFFSET)
    assert actual_crc == expected_crc

    usb_pkt = builder.build_output_packet(
        transport="usb",
        l2=TriggerEffect("continuous", (20, 200, 0)),
        r2=TriggerEffect("off"),
        lightbar_rgb=(0x00, 0x00, 0x00),
        mic_led_mode=MIC_LED_ON,
        player_leds_mask=PLAYER_LED_P1,
    )
    assert len(usb_pkt) == USB_OUTPUT_REPORT_LENGTH
    assert usb_pkt[0] == 0x02
    assert usb_pkt[1] == VALID_FLAG0_TRIGGERS_ONLY
    assert usb_pkt[2] == (VALID_FLAG1_MIC_LED | VALID_FLAG1_LIGHTBAR | VALID_FLAG1_PLAYER_LEDS)
    assert usb_pkt[9] == MIC_LED_ON
    assert list(usb_pkt[22:25]) == [0x01, 20, 200]
    assert usb_pkt[44] == PLAYER_LED_P1
    assert list(usb_pkt[45:48]) == [0x00, 0x00, 0x00]

    # Valida preservação de estado interno + isolamento multi-controle no DualSenseProvider
    import tempfile
    import providers.dualsense_provider as ds_mod

    class _FakeDev:
        def __init__(self, transport: str, path: str, serial: str, battery_pct: int) -> None:
            self.device_path = path
            self.product_id = 0x0CE6
            self.model_name = "DualSense"
            self.transport = transport
            self.serial_number = serial
            self.bt_mac = ds_mod.extract_dualsense_mac(serial, path)
            self.controller_id = ds_mod.compute_stable_controller_id(
                serial_number=serial, bt_mac=self.bt_mac, device_path=path
            )
            self.battery_pct = battery_pct
            self.lightbar_initialized = False

    class _FakeHid:
        def __init__(self) -> None:
            self.dev1 = _FakeDev("bluetooth", r"\\?\hid#bt#dev_aabbcc112233", "aabbcc112233", 85)
            self.dev2 = _FakeDev("bluetooth", r"\\?\hid#bt#dev_aabbcc445566", "aabbcc445566", 90)
            self.devices = [self.dev1, self.dev2]
            self.sent: list[tuple[str, str, bytes]] = []
            self.closed_paths: list[str] = []
            self.last_write_status = "OK"
            self.last_diagnostics = ""

        def refresh(self) -> int:
            return len(self.devices)

        def send_report(self, dev, report: bytes) -> bool:
            self.sent.append((dev.controller_id, dev.transport, report))
            return True

        def read_battery(self, dev):
            return {"percent": dev.battery_pct, "charging": False, "state": "discharging"}

        def close_device(self, path: str) -> bool:
            self.closed_paths.append(path)
            self.devices = [d for d in self.devices if d.device_path.lower() != path.lower()]
            return True

        def close_all(self) -> None:
            self.devices.clear()

    with tempfile.TemporaryDirectory() as tmp_dir:
        state_path = Path(tmp_dir) / "dualsense_state.json"
        prov = DualSenseProvider(reset_on_disconnect=False, state_file=state_path)
        fake_hid = _FakeHid()
        prov._hid = fake_hid  # type: ignore[assignment]

        init_status = prov.get_status().state
        assert init_status["count"] == 2
        c1, c2 = init_status["controllers"]
        assert c1["controller_id"] == "ds_aabbcc112233" and c1["player_leds_mask"] == 0x04 and c1["battery_percent"] == 85
        assert c2["controller_id"] == "ds_aabbcc445566" and c2["player_leds_mask"] == 0x02 and c2["battery_percent"] == 90

        # 1) Altera APENAS o DualSense #1 (gatilhos + lightbar + player_led=False + mic_led=pulse)
        assert prov.set_triggers(preset="shooter", controller_id=c1["controller_id"]) is True
        assert prov.set_lightbar("#3291ff", controller_id=c1["controller_id"]) is True
        assert prov.set_leds(player_led=False, controller_id=c1["controller_id"]) is True
        assert prov.set_leds(mic_led="pulse", controller_id=c1["controller_id"]) is True

        # Nenhum pacote foi enviado para o DualSense #2!
        assert all(cid == c1["controller_id"] for cid, _, _ in fake_hid.sent)

        last_c1 = [pkt for cid, _, pkt in fake_hid.sent if cid == c1["controller_id"]][-1]
        assert last_c1[3] == VALID_FLAG0_TRIGGERS_ONLY
        assert last_c1[4] == (VALID_FLAG1_MIC_LED | VALID_FLAG1_LIGHTBAR | VALID_FLAG1_PLAYER_LEDS)
        assert last_c1[11] == MIC_LED_PULSE
        assert list(last_c1[13:17]) == [0x02, 40, 120, 200]  # R2 shooter preservado
        assert list(last_c1[24:27]) == [0x01, 30, 140]  # L2 shooter preservado
        assert last_c1[46] == PLAYER_LED_OFF
        assert list(last_c1[47:50]) == [0x32, 0x91, 0xFF]  # Lightbar preservada

        # Verifica que `dualsense_state.json` persistiu o estado do DualSense #1
        assert state_path.exists()
        saved_json = json.loads(state_path.read_text(encoding="utf-8"))
        saved_c1 = saved_json["controllers"][c1["controller_id"]]
        assert saved_c1["lightbar"] == "#3291ff"
        assert saved_c1["mic_led_mode"] == MIC_LED_PULSE
        assert saved_c1["player_leds_mask"] == PLAYER_LED_OFF
        assert saved_c1["preset"] == "shooter"

        # 2) Altera APENAS o DualSense #2
        sent_before_c2 = len(fake_hid.sent)
        assert prov.set_triggers(preset="racing", controller_id=c2["controller_id"]) is True
        assert prov.set_leds(lightbar="#ff0000", mic_led="on", controller_id=c2["controller_id"]) is True
        assert all(cid == c2["controller_id"] for cid, _, _ in fake_hid.sent[sent_before_c2:])

        # Verifica estados totalmente independentes
        st_both = prov.get_status().state["controllers_map"]
        assert st_both[c1["controller_id"]]["preset"] == "shooter"
        assert st_both[c1["controller_id"]]["lightbar"] == "#3291ff"
        assert st_both[c1["controller_id"]]["mic_led"] == "pulse"
        assert st_both[c1["controller_id"]]["player_led"] is False

        assert st_both[c2["controller_id"]]["preset"] == "racing"
        assert st_both[c2["controller_id"]]["lightbar"] == "#ff0000"
        assert st_both[c2["controller_id"]]["mic_led"] == "on"
        assert st_both[c2["controller_id"]]["player_led"] is True
        assert st_both[c2["controller_id"]]["player_leds_mask"] == 0x02

        # 3) Renomeação independente
        renamed = prov.rename_controller(c1["controller_id"], "Controle Branco")
        assert renamed["name"] == "Controle Branco"
        assert prov.get_status().state["controllers_map"][c2["controller_id"]]["name"] == "DualSense #2"

        # 4) Desligamento Bluetooth seletivo apenas do DualSense #1 (MAC específico, preservando #2)
        bth_calls: list[dict] = []
        orig_bth_fn = ds_mod.disconnect_dualsense_bluetooth_windows

        def _fake_bth_disconnect(known_hid_paths=None, *, target_macs=None, strict_target=False):
            bth_calls.append(
                {
                    "paths": list(known_hid_paths or []),
                    "target_macs": list(target_macs or []),
                    "strict_target": strict_target,
                }
            )
            return {"disconnected": True, "devices": [{"name": "DualSense", "mac": "AA:BB:CC:11:22:33"}], "error": None}

        ds_mod.disconnect_dualsense_bluetooth_windows = _fake_bth_disconnect
        try:
            res_off = prov.power_off_bluetooth(controller_id=c1["controller_id"])
        finally:
            ds_mod.disconnect_dualsense_bluetooth_windows = orig_bth_fn

        assert res_off["disconnected"] is True
        assert len(bth_calls) == 1
        assert bth_calls[0]["strict_target"] is True
        assert bth_calls[0]["target_macs"] == ["AA:BB:CC:11:22:33"]
        assert fake_hid.closed_paths == [r"\\?\hid#bt#dev_aabbcc112233"]
        # DualSense #2 continua conectado e intacto!
        after_off = prov.get_status().state
        assert after_off["count"] == 1
        assert after_off["controllers"][0]["controller_id"] == c2["controller_id"]
        assert after_off["controllers"][0]["preset"] == "racing"

        # 5) Auto-Detecção (Hot-Plug) + Restauração Automática ao religar DualSense #1
        hotplug_events: list[tuple[list[str], list[str]]] = []
        prov2 = DualSenseProvider(
            reset_on_disconnect=False,
            state_file=state_path,
            on_hotplug_change=lambda conn, disc: hotplug_events.append((conn, disc)),
        )
        fake_hid2 = _FakeHid()
        fake_hid2.devices = []  # Começa sem nenhum controle ligado
        prov2._hid = fake_hid2  # type: ignore[assignment]

        conn0, disc0 = prov2.poll_hotplug_once(stabilize_delay_s=0.0)
        assert conn0 == [] and disc0 == []
        assert prov2.get_status().connected is False

        # Usuário liga o DualSense #1 -> hot-plug detecta e restaura automaticamente a partir do `dualsense_state.json`
        reconnected_dev1 = _FakeDev("bluetooth", r"\\?\hid#bt#dev_aabbcc112233", "aabbcc112233", 82)
        fake_hid2.devices = [reconnected_dev1]
        conn1, disc1 = prov2.poll_hotplug_once(stabilize_delay_s=0.0)
        assert conn1 == [c1["controller_id"]] and disc1 == []
        assert len(hotplug_events) == 1 and hotplug_events[-1][0] == [c1["controller_id"]]

        # Deve ter enviado setup da Lightbar + pacote com a cor #3291ff, mic_led=pulse, player_led=0x00 e preset=shooter!
        restored_pkts = [pkt for cid, _, pkt in fake_hid2.sent if cid == c1["controller_id"]]
        assert len(restored_pkts) >= 2  # lightbar setup + output report restaurado
        restored_out = restored_pkts[-1]
        assert restored_out[3] == VALID_FLAG0_TRIGGERS_ONLY
        assert restored_out[4] == (VALID_FLAG1_MIC_LED | VALID_FLAG1_LIGHTBAR | VALID_FLAG1_PLAYER_LEDS)
        assert restored_out[11] == MIC_LED_PULSE
        assert restored_out[46] == PLAYER_LED_OFF
        assert list(restored_out[47:50]) == [0x32, 0x91, 0xFF]

        # Segundo ciclo sem mudança NÃO reenvia pacotes desnecessários
        sent_count_after_restore = len(fake_hid2.sent)
        conn2, disc2 = prov2.poll_hotplug_once(stabilize_delay_s=0.0)
        assert conn2 == [] and disc2 == []
        assert len(fake_hid2.sent) == sent_count_after_restore

        # Usuário desliga o controle -> hot-plug remove automaticamente da lista ativa
        fake_hid2.devices = []
        conn3, disc3 = prov2.poll_hotplug_once(stabilize_delay_s=0.0)
        assert conn3 == [] and disc3 == [c1["controller_id"]]
        assert prov2.get_status().connected is False
        assert prov2.get_status().state["count"] == 0

    print("[OK] Selftest Multi-DualSense + Hot-Plug + Restauração Automática (`dualsense_state.json`) passou!")


def main() -> int:
    parser = argparse.ArgumentParser(description="CLI de teste do DualSenseProvider")
    parser.add_argument("--selftest", action="store_true", help="Executa testes unitários de pacotes sem hardware")
    parser.add_argument("--status", action="store_true", help="Mostra status de conexão e bateria")
    parser.add_argument("--preset", choices=sorted(TRIGGER_PRESETS.keys()), help="Aplica um preset de gatilhos")
    parser.add_argument("--lightbar", help="Define cor da Lightbar em HEX (ex: #3291ff)")
    parser.add_argument("--hold", type=float, default=0.0, help="Segura o efeito por N segundos antes de resetar")
    parser.add_argument("--reset", action="store_true", help="Libera gatilhos (off)")
    args = parser.parse_args()

    if args.selftest:
        run_selftest()
        if not (args.status or args.preset or args.lightbar or args.reset):
            return 0

    provider = DualSenseProvider(reset_on_disconnect=args.hold > 0 or args.reset)
    try:
        connected = provider.connect()
        status = provider.get_status()
        print(json.dumps(status.to_dict(), indent=2, ensure_ascii=False))

        if not connected:
            print("\n[INFO] Nenhum DualSense conectado no momento (comportamento seguro validado).")
            return 0

        if args.reset:
            ok = provider.set_state({"reset": True})
            print(f"[{'OK' if ok else 'ERRO'}] Reset de gatilhos enviado.")
            return 0 if ok else 1

        payload: dict[str, object] = {}
        if args.preset:
            payload["preset"] = args.preset
        if args.lightbar:
            payload["lightbar"] = args.lightbar

        if payload:
            ok = provider.set_state(payload)
            print(f"[{'OK' if ok else 'ERRO'}] Estado aplicado: {payload}")
            if ok and args.hold > 0:
                print(f"Aguardando {args.hold:.1f}s para teste físico nos gatilhos...")
                time.sleep(args.hold)
        return 0
    finally:
        provider.disconnect()


if __name__ == "__main__":
    raise SystemExit(main())
