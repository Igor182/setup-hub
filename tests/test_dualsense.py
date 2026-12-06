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
    TRIGGER_PRESETS,
    TriggerEffect,
    USB_OUTPUT_REPORT_LENGTH,
    VALID_FLAG0_TRIGGERS_ONLY,
    VALID_FLAG1_LIGHTBAR,
    compute_bluetooth_crc32,
)


def run_selftest() -> None:
    """Valida geração de pacotes BT/USB e CRC-32 sem exigir o controle físico."""
    builder = DualSensePacketBuilder()
    bt_pkt = builder.build_output_packet(
        transport="bluetooth",
        l2=TriggerEffect("continuous", (30, 140, 0)),
        r2=TriggerEffect("weapon", (40, 120, 200)),
        lightbar_rgb=(0x32, 0x91, 0xFF),
    )
    assert len(bt_pkt) == BT_OUTPUT_REPORT_LENGTH
    assert bt_pkt[0] == BT_REPORT_ID
    assert bt_pkt[2] == BT_OUTPUT_TAG
    assert bt_pkt[3] == VALID_FLAG0_TRIGGERS_ONLY
    assert bt_pkt[4] == VALID_FLAG1_LIGHTBAR
    # R2 weapon block (offset 13)
    assert list(bt_pkt[13:17]) == [0x02, 40, 120, 200]
    # L2 continuous block (offset 24)
    assert list(bt_pkt[24:27]) == [0x01, 30, 140]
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
    )
    assert len(usb_pkt) == USB_OUTPUT_REPORT_LENGTH
    assert usb_pkt[0] == 0x02
    assert usb_pkt[1] == VALID_FLAG0_TRIGGERS_ONLY
    assert list(usb_pkt[22:25]) == [0x01, 20, 200]

    print("[OK] Selftest de pacotes DualSense (BT 0x31 + CRC-32 + USB 0x02 + Lightbar) passou!")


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
