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

from openrgb.utils import ModeColors, ModeFlags, RGBColor

from providers.rgb_universal import (
    EFFECT_ALIASES,
    RGBUniversalConfig,
    RGBUniversalProvider,
    build_hid_packet_from_template,
    clamp_to_mode_bounds,
    match_openrgb_mode,
    parse_rgb,
    pct_to_mode_bounds,
    scale_rgb,
    serialize_openrgb_mode,
)


def run_selftest() -> None:
    """Valida serialização dinâmica de modos (Redragon M808 Storm), limites, mode.colors+device.colors e fallback."""
    assert parse_rgb("#3291ff") == (0x32, 0x91, 0xFF)
    assert scale_rgb((200, 100, 50), 50) == (100, 50, 25)
    assert clamp_to_mode_bounds(9, 0, 4) == 4
    assert clamp_to_mode_bounds(2, 5, 0) == 2  # faixa invertida
    assert pct_to_mode_bounds(100, 5, 0) == 0
    assert pct_to_mode_bounds(0, 5, 0) == 5

    # Simula os 8 modos nativos do Redragon M808 Storm no OpenRGB
    m808_modes = [
        SimpleNamespace(
            id=0, name="Breathing",
            flags=ModeFlags.HAS_SPEED | ModeFlags.HAS_BRIGHTNESS | ModeFlags.HAS_MODE_SPECIFIC_COLOR | ModeFlags.HAS_RANDOM_COLOR,
            speed_min=0, speed_max=4, speed=2, brightness_min=0, brightness_max=4, brightness=4,
            colors_min=1, colors_max=1, color_mode=ModeColors.RANDOM, colors=[RGBColor(255, 0, 0)],
        ),
        SimpleNamespace(
            id=1, name="Rainbow",
            flags=ModeFlags.HAS_SPEED | ModeFlags.HAS_BRIGHTNESS,
            speed_min=0, speed_max=4, speed=2, brightness_min=0, brightness_max=4, brightness=4,
            colors_min=0, colors_max=0, color_mode=ModeColors.NONE, colors=[],
        ),
        SimpleNamespace(
            id=2, name="Full Lighted",
            flags=ModeFlags.HAS_BRIGHTNESS | ModeFlags.HAS_MODE_SPECIFIC_COLOR,
            speed_min=None, speed_max=None, speed=None, brightness_min=0, brightness_max=4, brightness=4,
            colors_min=1, colors_max=1, color_mode=ModeColors.MODE_SPECIFIC, colors=[RGBColor(0, 0, 255)],
        ),
        SimpleNamespace(
            id=3, name="Wave",
            flags=ModeFlags.HAS_SPEED | ModeFlags.HAS_BRIGHTNESS | ModeFlags.HAS_DIRECTION_LR,
            speed_min=0, speed_max=4, speed=2, brightness_min=0, brightness_max=4, brightness=4,
            colors_min=0, colors_max=0, color_mode=ModeColors.NONE, colors=[],
        ),
        SimpleNamespace(
            id=4, name="Go Without Trace",
            flags=ModeFlags.HAS_SPEED | ModeFlags.HAS_BRIGHTNESS | ModeFlags.HAS_MODE_SPECIFIC_COLOR,
            speed_min=0, speed_max=4, speed=2, brightness_min=0, brightness_max=4, brightness=4,
            colors_min=1, colors_max=1, color_mode=ModeColors.MODE_SPECIFIC, colors=[RGBColor(0, 255, 0)],
        ),
        SimpleNamespace(
            id=5, name="Reactive",
            flags=ModeFlags.HAS_SPEED | ModeFlags.HAS_BRIGHTNESS | ModeFlags.HAS_MODE_SPECIFIC_COLOR,
            speed_min=0, speed_max=4, speed=2, brightness_min=0, brightness_max=4, brightness=4,
            colors_min=1, colors_max=1, color_mode=ModeColors.MODE_SPECIFIC, colors=[RGBColor(255, 255, 0)],
        ),
        SimpleNamespace(
            id=6, name="Flash",
            flags=ModeFlags.HAS_SPEED | ModeFlags.HAS_BRIGHTNESS | ModeFlags.HAS_MODE_SPECIFIC_COLOR,
            speed_min=0, speed_max=4, speed=2, brightness_min=0, brightness_max=4, brightness=4,
            colors_min=1, colors_max=1, color_mode=ModeColors.MODE_SPECIFIC, colors=[RGBColor(255, 0, 255)],
        ),
        SimpleNamespace(
            id=7, name="Off",
            flags=ModeFlags(0),
            speed_min=None, speed_max=None, speed=None, brightness_min=None, brightness_max=None, brightness=None,
            colors_min=0, colors_max=0, color_mode=ModeColors.NONE, colors=[],
        ),
    ]

    assert match_openrgb_mode(m808_modes, "static").name == "Full Lighted"
    assert match_openrgb_mode(m808_modes, "Go Without Trace").id == 4
    assert match_openrgb_mode(m808_modes, None, mode_id=6).name == "Flash"

    ser_breathing = serialize_openrgb_mode(m808_modes[0], 0)
    assert ser_breathing["has_speed"] is True and ser_breathing["has_brightness"] is True
    assert ser_breathing["has_color"] is True and ser_breathing["has_random_color"] is True
    assert ser_breathing["color_mode"] == "RANDOM"

    ser_full = serialize_openrgb_mode(m808_modes[2], 2)
    assert ser_full["has_speed"] is False and ser_full["has_brightness"] is True and ser_full["has_direction"] is False

    ser_wave = serialize_openrgb_mode(m808_modes[3], 3)
    assert ser_wave["has_direction"] is True and ser_wave["has_color"] is False

    # Valida que mode.colors e device.colors são atualizados ANTES de set_mode(...)
    call_order: list[tuple[str, tuple[int, int, int] | None]] = []

    class FakeM808Device:
        name = "Redragon M808 Storm"
        type = SimpleNamespace(name="MOUSE")
        leds = [object()]
        modes = m808_modes
        active_mode = 0
        colors = [RGBColor(0, 0, 0)]

        def set_mode(self, mode):
            self.active_mode = mode.id
            c = mode.colors[0] if mode.colors else None
            call_order.append(("set_mode", (c.red, c.green, c.blue) if c else None))

        def set_color(self, color):
            self.colors = [color]
            call_order.append(("set_color", (color.red, color.green, color.blue)))

    fake_dev = FakeM808Device()
    fake_client = SimpleNamespace(devices=[fake_dev], update=lambda: None, disconnect=lambda: None)
    prov = RGBUniversalProvider()
    prov._client = fake_client
    prov._openrgb_connected = True

    assert prov.set_state({"device_index": 0, "mode_id": 0, "color": "#12ab34", "brightness_raw": 3, "speed_raw": 4}) is True
    assert fake_dev.modes[0].color_mode == ModeColors.MODE_SPECIFIC
    assert fake_dev.modes[0].brightness == 3 and fake_dev.modes[0].speed == 4
    assert call_order[0] == ("set_mode", (0x12, 0xAB, 0x34))
    assert call_order[1] == ("set_color", (0x12, 0xAB, 0x34))
    assert (fake_dev.colors[0].red, fake_dev.colors[0].green, fake_dev.colors[0].blue) == (0x12, 0xAB, 0x34)

    status = prov.get_status().to_dict()
    assert len(status["state"]["devices"][0]["modes_meta"]) == 8

    pkt = build_hid_packet_from_template(
        [0x00, 0x07, "{r}", "{g}", "{b}", "{brightness}"],
        r=10, g=20, b=30, brightness=100, report_length=8,
    )
    assert pkt == bytes([0x00, 0x07, 10, 20, 30, 255, 0, 0])

    # Fallback seguro com porta fechada
    offline = RGBUniversalProvider(
        config=RGBUniversalConfig(openrgb_host="127.0.0.1", openrgb_port=65499, connect_timeout=0.2)
    )
    assert offline.connect() is False
    st = offline.get_status()
    assert st.connected is False and st.error is not None
    print("[OK] Selftest do RGBUniversalProvider (8 modos M808, flags, faixas exatas, mode.colors+device.colors e fallback) passou!")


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
