"""Script CLI para validar todas as 9 cores predefinidas e os 19 modos oficiais do T-Dagger Bora RGB.

Exemplos:
    python tests/test_tdagger_bora.py --selftest
    python tests/test_tdagger_bora.py --list-modes
    python tests/test_tdagger_bora.py --demo-colors
    python tests/test_tdagger_bora.py --mode grafico_ondulado --colorful
    python tests/test_tdagger_bora.py --mode normalmente_ligado --color "#ff0000"
    python tests/test_tdagger_bora.py --off
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from providers.tdagger_bora import (
    BoraModeId,
    COLOR_REPORT_LENGTH,
    COMMIT_PAYLOAD,
    DiscoveredInterface,
    OFFICIAL_MODES,
    PALETTE_START_OFFSET,
    PALETTE_STRIDE,
    PRESET_COLORS,
    TDAGGER_PID,
    TDAGGER_VID,
    TDaggerBoraProvider,
    build_matrix1_report,
    build_matrix2_report,
    build_mode_config_report,
    build_palette_report,
    parse_hex_rgb,
)


def run_selftest() -> None:
    """Valida match exato com captura_completa.json (offset 29 RGB puro + 9 cores + 19 modos 0x01..0x13)."""
    assert len(OFFICIAL_MODES) == 19
    assert len(PRESET_COLORS) == 9

    # Valida todas as 9 cores oficiais nos bytes [71, 72, 73] (slot 3 = 29 + 2*21 = 71)
    for preset in PRESET_COLORS:
        rgb = parse_hex_rgb(preset["hex"])
        pal = build_palette_report(mode_code=int(BoraModeId.NORMALMENTE_LIGADO), rgb=rgb)
        assert len(pal) == COLOR_REPORT_LENGTH == 1032
        assert pal[71:74] == bytes(rgb), f"Cor {preset['label']} desalinhada em [71:74]"

    # Valida os 19 modos no bloco mestre 06 03 b6 (byte[21] = 0x01..0x13; byte[20] = 0x01 no Modo de jogo)
    for idx, spec in enumerate(OFFICIAL_MODES, start=1):
        code = spec["code"]
        assert code == idx
        cfg = build_mode_config_report(mode_code=code, colorful=spec["default_colorful"])
        assert len(cfg) == 1032
        assert cfg[14:18] == bytes.fromhex("5aa50303")
        assert cfg[21] == code
        assert cfg[20] == (0x01 if code == 0x13 else 0x00)
        assert cfg[137:141] == bytes.fromhex("5aa50303")

        # Verifica slot de paleta correspondente ao modo
        off = PALETTE_START_OFFSET + (code - 1) * PALETTE_STRIDE
        pal = build_palette_report(mode_code=code, rgb=(0x12, 0x34, 0x56))
        assert pal[off : off + 3] == bytes([0x12, 0x34, 0x56])

    # Valida sequência completa de 5 pacotes enviados em set_state
    sent: list[bytes] = []

    class FakeDev:
        def send_feature_report(self, data: bytes) -> int:
            sent.append(bytes(data))
            return len(data)

        def error(self) -> str:
            return ""

        def close(self) -> None:
            pass

    prov = TDaggerBoraProvider(packet_delay_ms=0)
    fake = FakeDev()
    prov._dev_commit = fake
    prov._dev_color = fake
    prov._iface_commit = DiscoveredInterface(b"col05", 1, 0xFF00, 1, "Bora", "BY Tech", 560, feature_report_length=6)
    prov._iface_color = DiscoveredInterface(b"col06", 1, 0xFF00, 1, "Bora", "BY Tech", 630, feature_report_length=1032)

    assert prov.set_state({"power": True, "mode": "normalmente_ligado", "color": "#ff8000", "colorful": False}) is True
    assert len(sent) == 5
    assert sent[0] == COMMIT_PAYLOAD
    assert sent[1][71:74] == bytes([0xFF, 0x80, 0x00])  # Laranja RGB puro
    assert sent[2] == build_matrix1_report()
    assert sent[3] == build_matrix2_report()
    assert sent[4][21] == 0x03 and sent[4][42] == 0x00  # Modo 0x03, Colorido OFF

    print("[OK] Selftest do TDaggerBoraProvider (9 cores RGB em [71:74] + 19 modos oficiais 0x01..0x13) passou!")


def main() -> int:
    parser = argparse.ArgumentParser(description="CLI de teste para o T-Dagger Bora RGB (258A:0049)")
    parser.add_argument("--selftest", action="store_true", help="Valida 9 cores RGB e 19 modos contra a captura")
    parser.add_argument("--list-modes", action="store_true", help="Lista os 19 modos oficiais e 9 cores")
    parser.add_argument("--inspect", action="store_true", help="Lista coleções HID de 258A:0049")
    parser.add_argument("--demo-colors", action="store_true", help="Percorre todas as 9 cores predefinidas no teclado")
    parser.add_argument("--demo-modes", action="store_true", help="Percorre todos os 19 modos oficiais no teclado")
    parser.add_argument("--mode", help="ID, nome ou código hex do modo (ex: normalmente_ligado, grafico_ondulado, 0x04)")
    parser.add_argument("--color", help="Cor HEX RGB (ex: #ff0000, #00ff00, #0000ff, #ff8000)")
    parser.add_argument("--colorful", action="store_true", help="Ativa flag Colorido (arco-íris) no modo escolhido")
    parser.add_argument("--fixed-color", action="store_true", help="Desativa flag Colorido (usa a cor escolhida)")
    parser.add_argument("--brightness", type=int, default=100, help="Brilho (0-100)")
    parser.add_argument("--speed", type=int, default=100, help="Velocidade (0-100)")
    parser.add_argument("--off", action="store_true", help="Apaga os LEDs do teclado")
    args = parser.parse_args()

    if args.selftest:
        run_selftest()
        if not any([args.list_modes, args.inspect, args.demo_colors, args.demo_modes, args.mode, args.color, args.off]):
            return 0

    if args.list_modes:
        print("=== 19 Modos Oficiais T-Dagger Bora ===")
        for m in OFFICIAL_MODES:
            print(f"  0x{m['code']:02X} | {m['id']:<22} | {m['label']}")
        print("\n=== 9 Cores Predefinidas ===")
        for c in PRESET_COLORS:
            print(f"  {c['hex']} | {c['label']}")
        return 0

    provider = TDaggerBoraProvider(vid=TDAGGER_VID, pid=TDAGGER_PID)
    if args.inspect:
        print(json.dumps([i.to_dict() for i in provider.enumerate_interfaces()], indent=2, ensure_ascii=False))
        return 0

    try:
        if not provider.connect():
            print(json.dumps(provider.get_status().to_dict(), indent=2, ensure_ascii=False))
            return 0

        if args.demo_colors:
            print("Testando as 9 cores predefinidas no modo Normalmente ligado (0x03)...")
            for c in PRESET_COLORS:
                ok = provider.set_state({"power": True, "mode": "normalmente_ligado", "color": c["hex"], "colorful": False})
                print(f"  [{'OK' if ok else 'ERRO'}] {c['label']} ({c['hex']})")
                time.sleep(1.2)
            return 0

        if args.demo_modes:
            print("Testando todos os 19 modos oficiais...")
            for m in OFFICIAL_MODES:
                ok = provider.set_state({"power": True, "mode": m["id"]})
                print(f"  [{'OK' if ok else 'ERRO'}] 0x{m['code']:02X} — {m['label']}")
                time.sleep(1.5)
            return 0

        if args.off:
            ok = provider.set_state({"power": False})
            print(f"[{'OK' if ok else 'ERRO'}] LEDs apagados.")
            return 0 if ok else 1

        if args.mode or args.color:
            payload: dict[str, object] = {
                "power": True,
                "brightness": args.brightness,
                "speed": args.speed,
            }
            if args.mode:
                payload["mode"] = args.mode
            if args.color:
                payload["color"] = args.color
            if args.colorful:
                payload["colorful"] = True
            elif args.fixed_color:
                payload["colorful"] = False
            ok = provider.set_state(payload)
            print(f"[{'OK' if ok else 'ERRO'}] Estado aplicado: {provider.get_status().state['mode_label']} ({provider.get_status().state['color_hex']})")
            return 0 if ok else 1

        print(json.dumps(provider.get_status().to_dict(), indent=2, ensure_ascii=False))
        return 0
    finally:
        provider.disconnect()


if __name__ == "__main__":
    raise SystemExit(main())
