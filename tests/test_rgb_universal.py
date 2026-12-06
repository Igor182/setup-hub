"""Script CLI para testar isoladamente o providers/rgb_universal.py.

Exemplos:
    python tests/test_rgb_universal.py --selftest
    python tests/test_rgb_universal.py --status
    python tests/test_rgb_universal.py --color "#3291ff" --mode static --brightness 80
    python tests/test_rgb_universal.py --mode wave --speed 70
    python tests/test_rgb_universal.py --off
    python tests/test_rgb_universal.py --list-hid
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from providers.rgb_universal import (
    EFFECT_ALIASES,
    RGBUniversalConfig,
    RGBUniversalProvider,
    build_hid_packet_from_template,
    match_openrgb_mode,
    parse_rgb,
    scale_rgb,
)


def run_selftest() -> None:
    """Valida utilitários de cor, matching de modos OpenRGB, template HID e fallback offline."""
    assert parse_rgb("#3291ff") == (0x32, 0x91, 0xFF)
    assert scale_rgb((200, 100, 50), 50) == (100, 50, 25)

    fake_modes = [
        SimpleNamespace(name="Direct"),
        SimpleNamespace(name="Breathing"),
        SimpleNamespace(name="Rainbow Wave"),
        SimpleNamespace(name="Off"),
    ]
    assert match_openrgb_mode(fake_modes, "static").name == "Direct"
    assert match_openrgb_mode(fake_modes, "wave").name == "Rainbow Wave"
    assert match_openrgb_mode(fake_modes, "breathing").name == "Breathing"
    assert match_openrgb_mode(fake_modes, "off").name == "Off"

    pkt = build_hid_packet_from_template(
        [0x00, 0x07, "{r}", "{g}", "{b}", "{brightness}"],
        r=10,
        g=20,
        b=30,
        brightness=100,
        report_length=8,
    )
    assert pkt == bytes([0x00, 0x07, 10, 20, 30, 255, 0, 0])

    # Fallback seguro com porta fechada (não deve lançar exceção)
    offline = RGBUniversalProvider(
        config=RGBUniversalConfig(openrgb_host="127.0.0.1", openrgb_port=65499, connect_timeout=0.2)
    )
    assert offline.connect() is False
    st = offline.get_status()
    assert st.connected is False
    assert st.error is not None
    print("[OK] Selftest do RGBUniversalProvider (cores, modos, HID template e fallback seguro) passou!")


def main() -> int:
    parser = argparse.ArgumentParser(description="CLI de teste do RGBUniversalProvider")
    parser.add_argument("--selftest", action="store_true", help="Valida lógica e fallback sem servidor OpenRGB")
    parser.add_argument("--status", action="store_true", help="Mostra status e dispositivos OpenRGB/HID detectados")
    parser.add_argument("--list-hid", action="store_true", help="Lista dispositivos HID para mapeamento de contingência")
    parser.add_argument("--mode", choices=sorted(EFFECT_ALIASES.keys()), help="Modo de efeito RGB")
    parser.add_argument("--color", help="Cor HEX (ex: #3291ff)")
    parser.add_argument("--brightness", type=int, default=100, help="Brilho (0-100)")
    parser.add_argument("--speed", type=int, default=50, help="Velocidade do efeito (0-100)")
    parser.add_argument("--device-index", type=int, default=None, help="Índice de um dispositivo específico no OpenRGB")
    parser.add_argument("--off", action="store_true", help="Apaga LEDs de todos os periféricos RGB")
    args = parser.parse_args()

    if args.selftest:
        run_selftest()
        if not any([args.status, args.list_hid, args.mode, args.color, args.off]):
            return 0

    if args.list_hid:
        devices = RGBUniversalProvider.list_hid_devices()
        print(json.dumps(devices, indent=2, ensure_ascii=False))
        return 0

    provider = RGBUniversalProvider()
    try:
        connected = provider.connect()
        print(json.dumps(provider.get_status().to_dict(), indent=2, ensure_ascii=False))
        if not connected:
            print("\n[INFO] Servidor OpenRGB indisponível no momento (fallback seguro validado).")
            return 0

        if args.off:
            ok = provider.set_state({"power": False, "device_index": args.device_index})
            print(f"[{'OK' if ok else 'ERRO'}] LEDs desligados.")
            return 0 if ok else 1

        if args.mode or args.color:
            payload: dict[str, object] = {
                "power": True,
                "brightness": args.brightness,
                "speed": args.speed,
                "device_index": args.device_index,
            }
            if args.mode:
                payload["mode"] = args.mode
            if args.color:
                payload["color"] = args.color
            ok = provider.set_state(payload)
            print(f"[{'OK' if ok else 'ERRO'}] Estado RGB aplicado: {payload}")
            return 0 if ok else 1

        return 0
    finally:
        provider.disconnect()


if __name__ == "__main__":
    raise SystemExit(main())
