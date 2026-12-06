"""Script CLI para inspecionar e validar o T-Dagger Bora RGB (SinoWealth 258A:0049 / MI_01).

Exemplos:
    python tests/test_tdagger_bora.py --selftest
    python tests/test_tdagger_bora.py --inspect
    python tests/test_tdagger_bora.py --replay-frame185
    python tests/test_tdagger_bora.py --replay-capture
    python tests/test_tdagger_bora.py --demo
    python tests/test_tdagger_bora.py --color "#ff0000" --brightness 100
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
    AVAILABLE_MODES,
    COLOR_REPORT_LENGTH,
    COMMIT_PAYLOAD,
    COMMIT_REPORT_LENGTH,
    DEFAULT_FRAME185_PALETTE,
    DiscoveredInterface,
    HidCapsInfo,
    MATRIX_HEADER,
    PALETTE_HEADER,
    RGB_DATA_END,
    RGB_DATA_OFFSET,
    TDAGGER_INTERFACE,
    TDAGGER_PID,
    TDAGGER_VID,
    TDaggerBoraProvider,
    build_color_matrix_report,
    build_commit_report,
    build_default_frame185_report,
    build_palette_report,
)


def run_selftest() -> None:
    """Valida sequência de 4 passos (Frame 171 + Frame 185 + Frame 451) e offsets 28..538."""
    commit_pkt = build_commit_report()
    assert len(commit_pkt) == COMMIT_REPORT_LENGTH == 6
    assert commit_pkt == bytes.fromhex("0583b6000000") == COMMIT_PAYLOAD

    # Frame 185 bruto com paleta padrão de 7 cores
    f185 = build_default_frame185_report()
    assert len(f185) == COLOR_REPORT_LENGTH == 1032
    assert f185[:5] == PALETTE_HEADER == bytes.fromhex("0608b80040")
    assert f185[5:28] == bytes(23)
    assert f185[28 : 28 + len(DEFAULT_FRAME185_PALETTE)] == DEFAULT_FRAME185_PALETTE
    assert f185[RGB_DATA_END:] == bytes(COLOR_REPORT_LENGTH - RGB_DATA_END)

    # Paleta + Matriz em vermelho (#ff0000) gravados em ordem BGR ([0x00, 0x00, 0xFF]) nos 170 slots [28:538]
    pal_red = build_palette_report(255, 0, 0)
    mat_red = build_color_matrix_report(255, 0, 0)
    assert len(pal_red) == 1032 and pal_red[:5] == PALETTE_HEADER and pal_red[5:28] == bytes(23)
    assert len(mat_red) == 1032 and mat_red[:5] == MATRIX_HEADER == bytes.fromhex("0609bc0040")
    assert mat_red[5:28] == bytes(23)
    assert mat_red[RGB_DATA_OFFSET:RGB_DATA_END] == bytes([0x00, 0x00, 0xFF]) * 170
    assert mat_red[RGB_DATA_END:] == bytes(1032 - 538)

    # Verifica azul Geist (#3291ff) -> BGR = [0xFF, 0x91, 0x32]
    mat_blue = build_color_matrix_report(0x32, 0x91, 0xFF)
    assert mat_blue[RGB_DATA_OFFSET : RGB_DATA_OFFSET + 3] == bytes([0xFF, 0x91, 0x32])

    # Valida ordem exata dos 4 envios em set_color(255, 0, 0)
    received: list[bytes] = []

    class FakeSinoWealthDev:
        def send_feature_report(self, data: bytes) -> int:
            received.append(bytes(data))
            return len(data)

        def error(self) -> str:
            return ""

        def close(self) -> None:
            pass

    score_vendor_1032 = TDaggerBoraProvider._score_interface(
        {"interface_number": 1, "usage_page": 0xFF00, "path": b"\\\\?\\HID#VID_258A&PID_0049&MI_01&Col05"},
        TDAGGER_INTERFACE,
        HidCapsInfo(feature_report_length=1032),
    )

    prov = TDaggerBoraProvider(packet_delay_ms=0)
    fake = FakeSinoWealthDev()
    prov._dev_commit = fake
    prov._dev_color = fake
    prov._iface_color = DiscoveredInterface(
        path=b"mi_01&col05",
        interface_number=1,
        usage_page=0xFF00,
        usage=1,
        product_string="T-Dagger Bora",
        manufacturer_string="SinoWealth",
        score=score_vendor_1032,
        feature_report_length=1032,
    )
    prov._iface_commit = prov._iface_color

    assert prov.set_color(255, 0, 0) is True
    assert len(received) == 4, f"Esperado 4 pacotes, enviado {len(received)}"
    assert received[0] == COMMIT_PAYLOAD
    assert received[1] == pal_red
    assert received[2] == COMMIT_PAYLOAD
    assert received[3] == mat_red

    print("[OK] Selftest do TDaggerBoraProvider (4 passos: 0x05 + Frame 185 + 0x05 + Frame 451 [28:538]) passou!")


def run_color_demo(provider: TDaggerBoraProvider, delay_s: float = 1.5) -> int:
    steps = [
        ("Vermelho estático (#ff0000)", {"power": True, "mode": "static", "color": "#ff0000", "brightness": 100}),
        ("Verde estático (#00ff00)", {"power": True, "mode": "static", "color": "#00ff00", "brightness": 100}),
        ("Azul Geist (#3291ff)", {"power": True, "mode": "static", "color": "#3291ff", "brightness": 100}),
        ("Branco 50% (#ffffff)", {"power": True, "mode": "static", "color": "#ffffff", "brightness": 50}),
        ("Âmbar Noturno (#ff8c2b)", {"power": True, "mode": "static", "color": "#ff8c2b", "brightness": 80}),
    ]
    print("Iniciando demo visual (4 passos / 2 estágios) no T-Dagger Bora RGB (258A:0049 / MI_01)...")
    for label, payload in steps:
        ok = provider.set_state(payload)
        print(f"  [{'OK' if ok else 'ERRO'}] {label}")
        if not ok:
            print("  Detalhe:", provider.get_status().error)
            return 1
        time.sleep(delay_s)
    print("Demo concluída!")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="CLI de teste para o T-Dagger Bora RGB (SinoWealth 258A:0049)")
    parser.add_argument("--selftest", action="store_true", help="Valida os 4 passos (Frame 171/185/451) sem hardware")
    parser.add_argument("--inspect", action="store_true", help="Lista coleções HID de 258A:0049 com HidP_GetCaps")
    parser.add_argument("--status", action="store_true", help="Conecta e exibe status das coleções MI_01")
    parser.add_argument(
        "--replay-frame185",
        action="store_true",
        help="Envia exatamente 05 83 b6 00 00 00 + payload bruto do Frame 185 (06 08 b8 00 40 + paleta padrão 7 cores)",
    )
    parser.add_argument(
        "--replay-capture",
        action="store_true",
        help="Envia os 4 passos completos (0x05 + Paleta 06 08 b8 + 0x05 + Matriz 06 09 bc em vermelho #ff0000)",
    )
    parser.add_argument("--demo", action="store_true", help="Cicla Vermelho -> Verde -> Azul -> Branco 50% -> Âmbar")
    parser.add_argument("--color", help="Cor estática HEX (ex: #ff0000 ou #3291ff)")
    parser.add_argument("--mode", choices=list(AVAILABLE_MODES), default="static", help="Modo de efeito")
    parser.add_argument("--brightness", type=int, default=100, help="Brilho de 0 a 100")
    parser.add_argument("--speed", type=int, default=50, help="Velocidade do efeito (0-100)")
    parser.add_argument("--hold", type=float, default=6.0, help="Duração (s) ao testar modo dinâmico")
    parser.add_argument("--off", action="store_true", help="Apaga os LEDs do teclado")
    parser.add_argument("--interface-index", type=int, default=None, help="Índice da coleção listada em --inspect")
    parser.add_argument("--vid", type=lambda x: int(x, 0), default=TDAGGER_VID, help="VID (padrão 0x258A)")
    parser.add_argument("--pid", type=lambda x: int(x, 0), default=TDAGGER_PID, help="PID (padrão 0x0049)")
    args = parser.parse_args()

    if args.selftest:
        run_selftest()
        if not any([args.inspect, args.status, args.replay_frame185, args.replay_capture, args.demo, args.color, args.off]):
            return 0

    provider = TDaggerBoraProvider(vid=args.vid, pid=args.pid)

    if args.inspect:
        interfaces = provider.enumerate_interfaces(mi01_only=False)
        print(f"Coleções HID encontradas para 0x{args.vid:04X}:0x{args.pid:04X}: {len(interfaces)}")
        print(json.dumps([{"index": idx, **i.to_dict()} for idx, i in enumerate(interfaces)], indent=2, ensure_ascii=False))
        if not any([args.status, args.replay_frame185, args.replay_capture, args.demo, args.color, args.off]):
            return 0

    try:
        connected = provider.connect(interface_index=args.interface_index)
        status = provider.get_status()
        print(json.dumps(status.to_dict(), indent=2, ensure_ascii=False))

        if not connected:
            print("\n[INFO] Teclado 258A:0049 não conectado/acessível neste ambiente (fallback seguro validado).")
            return 0

        if args.replay_frame185:
            print("Enviando Frame 185 bruto: 05 83 b6 00 00 00 + 06 08 b8 00 40 (paleta padrão 7 cores em [28:538])...")
            ok = provider.send_frame185_default()
            print(f"[{'OK' if ok else 'ERRO'}] Frame 185 enviado!")
            if not ok:
                print(provider.get_status().error)
                return 1
            return 0

        if args.replay_capture:
            print("Enviando os 4 passos completos em Vermelho (#ff0000): 0x05 + 06 08 b8 + 0x05 + 06 09 bc [28:538]...")
            ok = provider.set_color(255, 0, 0)
            print(f"[{'OK' if ok else 'ERRO'}] Sequência de 4 passos enviada!")
            if not ok:
                print(provider.get_status().error)
                return 1
            return 0

        if args.demo:
            return run_color_demo(provider)

        if args.off:
            ok = provider.set_state({"power": False})
            print(f"[{'OK' if ok else 'ERRO'}] LEDs do teclado apagados.")
            if not ok:
                print(provider.get_status().error)
            return 0 if ok else 1

        if args.color or args.mode != "static":
            payload: dict[str, object] = {
                "power": True,
                "mode": args.mode,
                "brightness": args.brightness,
                "speed": args.speed,
            }
            if args.color:
                payload["color"] = args.color
            ok = provider.set_state(payload)
            print(f"[{'OK' if ok else 'ERRO'}] Estado aplicado: {payload}")
            if not ok:
                print(provider.get_status().error)
                return 1
            if args.mode in ("wave", "rainbow", "breathing"):
                print(f"Executando efeito '{args.mode}' por {args.hold:.1f}s...")
                time.sleep(args.hold)
            return 0

        return 0
    finally:
        provider.disconnect()


if __name__ == "__main__":
    raise SystemExit(main())
