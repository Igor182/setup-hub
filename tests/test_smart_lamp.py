"""Script CLI para escanear, configurar e testar uma ou múltiplas lâmpadas no providers/smart_lamp.py.

Exemplos:
    python tests/test_smart_lamp.py --selftest
    python tests/test_smart_lamp.py --list
    python tests/test_smart_lamp.py --status
    python tests/test_smart_lamp.py --demo
    python tests/test_smart_lamp.py --white --brightness 800 --temp 900
    python tests/test_smart_lamp.py --color "#3291ff" --brightness 900
    python tests/test_smart_lamp.py --slide --speed 75
    python tests/test_smart_lamp.py --lamp "Quarto" --off
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tempfile
import time

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from providers.smart_lamp import (
    NATIVE_SCENES,
    SmartLampConfig,
    SmartLampProvider,
    build_tuya_slide_scene_v2,
    load_lamp_configs,
    parse_color_rgb,
    save_lamp_config,
    scan_lan_devices,
)


def run_selftest() -> None:
    """Valida leitura multi-lâmpada do devices.json (wizard), payloads DP25 e fallback seguro."""
    assert parse_color_rgb("#3291ff") == (0x32, 0x91, 0xFF)
    assert parse_color_rgb([255, 128, 0]) == (255, 128, 0)

    scene_payload = build_tuya_slide_scene_v2(scene_id=6, speed=70, brightness=1000, saturation=1000)
    assert len(scene_payload) == 2 + 6 * 26
    assert scene_payload.startswith("06")

    # Simula devices.json do tinytuya wizard com 2 lâmpadas (uma sem IP fixo -> auto-IP)
    with tempfile.TemporaryDirectory() as tmp:
        wizard_file = Path(tmp) / "devices.json"
        wizard_file.write_text(
            json.dumps(
                [
                    {
                        "name": "Quarto - lâmpada",
                        "id": "lamp_01",
                        "key": "fake_key_1",
                        "ip": "192.168.1.14",
                        "version": "3.3",
                        "category": "dj",
                        "mapping": {"20": {"code": "switch_led"}},
                    },
                    {
                        "name": "Luminária Mesa",
                        "id": "lamp_02",
                        "key": "fake_key_2",
                        "ip": "",
                        "version": "3.4",
                        "category": "dj",
                        "mapping": {"20": {"code": "switch_led"}},
                    },
                ]
            ),
            encoding="utf-8",
        )
        loaded = load_lamp_configs(
            root_devices_file=wizard_file,
            config_devices_file=Path(tmp) / "missing.json",
            env_file=Path(tmp) / "missing.env",
        )
        assert len(loaded) == 2
        assert loaded[0].name == "Quarto - lâmpada" and loaded[0].bulb_type == "B"
        assert loaded[1].name == "Luminária Mesa" and loaded[1].ip_address == "" and loaded[1].is_configured

        multi = SmartLampProvider(configs=loaded, auto_discover_ip=False)
        st = multi.get_status(refresh_hardware=False)
        assert st.state["lamp_count"] == 2
        assert all("local_key" not in lamp for lamp in st.state["lamps"])
        assert len(multi._resolve_target_units({"lamp": "Luminária"})) == 1
        assert len(multi._resolve_target_units({})) == 2

        # Testa sync_tuya_cloud_keys_and_ips (rotação de chave + novo IP sem expor segredos)
        import providers.smart_lamp as sl_mod

        tt_path = Path(tmp) / "tinytuya.json"
        tt_path.write_text(
            json.dumps({"apiKey": "fake_key", "apiSecret": "fake_secret", "apiRegion": "us", "apiDeviceID": "lamp_01"}),
            encoding="utf-8",
        )
        orig_tuya = sl_mod.tinytuya

        class _FakeCloud:
            def __init__(self, **_kwargs):
                pass

            def getdevices(self):
                return [
                    {"id": "lamp_01", "name": "Quarto - lâmpada", "key": "NEW_ROTATED_KEY_1", "category": "dj", "mac": "aa:bb:cc:11:22:33"},
                    {"id": "lamp_02", "name": "Luminária Mesa", "key": "NEW_ROTATED_KEY_2", "category": "dj", "mac": "aa:bb:cc:44:55:66"},
                ]

        class _FakeTinyTuya:
            Cloud = _FakeCloud

            @staticmethod
            def deviceScan(verbose=False, maxretry=6):
                return {
                    "192.168.1.33": {"gwId": "lamp_01", "version": "3.3", "mac": "aa:bb:cc:11:22:33"},
                    "192.168.1.44": {"gwId": "lamp_02", "version": "3.4", "mac": "aa:bb:cc:44:55:66"},
                }

        sl_mod.tinytuya = _FakeTinyTuya
        try:
            sync_res = sl_mod.sync_tuya_cloud_keys_and_ips(
                app_dir=Path(tmp),
                tinytuya_file=tt_path,
                devices_files=[wizard_file],
                max_retry=2,
            )
        finally:
            sl_mod.tinytuya = orig_tuya

        assert sync_res["synced_count"] == 2
        assert sync_res["keys_updated"] == 2
        assert sync_res["ips_updated"] == 2
        raw_res = json.dumps(sync_res)
        assert "NEW_ROTATED_KEY" not in raw_res and "fake_secret" not in raw_res
        updated_disk = json.loads(wizard_file.read_text(encoding="utf-8"))
        assert updated_disk[0]["key"] == "NEW_ROTATED_KEY_1" and updated_disk[0]["ip"] == "192.168.1.33"
        assert updated_disk[1]["key"] == "NEW_ROTATED_KEY_2" and updated_disk[1]["ip"] == "192.168.1.44"

        # Provider sem credenciais degrada graciosamente
        empty = SmartLampProvider(
            configs=[],
            root_devices_file=Path(tmp) / "none.json",
            devices_file=Path(tmp) / "none_cfg.json",
            env_file=Path(tmp) / "none.env",
            auto_discover_ip=False,
        )
        assert empty.connect() is False
    print("[OK] Selftest do SmartLampProvider (multi-lâmpada, auto-IP, DP25 Slide, Tuya Cloud Sync e proteção de chaves) passou!")


def run_scan(timeout: int = 8) -> list[dict[str, object]]:
    print(f"Escaneando rede local por dispositivos Tuya (aguarde até {timeout}s)...")
    devices = scan_lan_devices(max_retry=timeout)
    if not devices:
        print("Nenhum dispositivo Tuya respondeu ao broadcast UDP na LAN.")
    else:
        print(f"Encontrados {len(devices)} dispositivo(s):")
        for idx, dev in enumerate(devices, start=1):
            print(
                f"  [{idx}] IP={dev['ip_address']} | ID={dev['device_id']} | "
                f"Ver={dev['version']} | MAC={dev['mac']}"
            )
    return devices


def run_wizard() -> int:
    print("=== Setup Hub — Wizard de Adição de Lâmpada Smart (Tuya LAN) ===\n")
    found = run_scan(timeout=8)

    selected: dict[str, object] = {}
    if found:
        choice = input("\nEscolha o número do dispositivo descoberto (ou Enter para digitar manualmente): ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(found):
            selected = found[int(choice) - 1]

    name = input("Nome da lâmpada [Luminária]: ").strip() or "Luminária"
    device_id = input(f"DEVICE_ID [{selected.get('device_id', '')}]: ").strip() or str(selected.get("device_id", ""))
    ip_address = input(f"IP_ADDRESS (deixe vazio para auto-descoberta) [{selected.get('ip_address', '')}]: ").strip()
    if not ip_address and selected.get("ip_address"):
        ip_address = str(selected["ip_address"])
    version_str = input(f"VERSION [{selected.get('version', '3.3')}]: ").strip() or str(selected.get("version", "3.3"))
    local_key = input("LOCAL_KEY: ").strip()

    cfg = SmartLampConfig(
        name=name,
        device_id=device_id,
        local_key=local_key,
        ip_address=ip_address,
        version=float(version_str),
        mac=str(selected.get("mac", "")),
    )
    saved_path = save_lamp_config(cfg)
    print(f"\n[OK] Lâmpada salva em {saved_path} (arquivo protegido no .gitignore).")
    return 0


def run_demo(provider: SmartLampProvider, target: str | None) -> int:
    steps = [
        ("Branco Frio 80% (Trabalho/Foco)", {"power": True, "mode": "white", "brightness": 800, "colour_temp": 900}),
        ("Amarelo Quente 40% (Conforto/Noturno)", {"power": True, "mode": "white", "brightness": 400, "colour_temp": 100}),
        ("Azul Geist (#3291ff)", {"power": True, "mode": "colour", "color": "#3291ff", "brightness": 900}),
        ("Modo Slide Nativo (Arco-íris Suave)", {"power": True, "mode": "scene", "scene": "slide", "speed": 75, "brightness": 900}),
    ]
    print("Iniciando demo visual na(s) lâmpada(s) smart...")
    for label, payload in steps:
        if target:
            payload = {**payload, "lamp": target}
        ok = provider.set_state(payload)
        print(f"  [{'OK' if ok else 'ERRO'}] {label}")
        if not ok:
            print("  Detalhe:", provider.get_status(refresh_hardware=False).error)
            return 1
        time.sleep(2.5)
    print("Demo concluída!")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="CLI de teste multi-lâmpada do SmartLampProvider")
    parser.add_argument("--selftest", action="store_true", help="Valida parser multi-lâmpada e payloads sem rede")
    parser.add_argument("--list", action="store_true", help="Lista lâmpadas carregadas de devices.json (sem exibir keys)")
    parser.add_argument("--scan", action="store_true", help="Escaneia dispositivos Tuya na rede local")
    parser.add_argument("--wizard", action="store_true", help="Assistente interativo para salvar em config/devices.json")
    parser.add_argument("--status", action="store_true", help="Conecta (com auto-IP se preciso) e exibe status")
    parser.add_argument("--demo", action="store_true", help="Executa sequência visual (Frio -> Quente -> Azul -> Slide)")
    parser.add_argument("--lamp", default=None, help="Alvo opcional: device_id, nome parcial ou índice (padrão: todas)")
    parser.add_argument("--on", action="store_true", help="Liga a(s) lâmpada(s)")
    parser.add_argument("--off", action="store_true", help="Desliga a(s) lâmpada(s)")
    parser.add_argument("--white", action="store_true", help="Ativa modo Branco")
    parser.add_argument("--brightness", type=int, default=800, help="Brilho (10-1000)")
    parser.add_argument("--temp", type=int, default=500, help="Temperatura de cor (0=Quente .. 1000=Fria)")
    parser.add_argument("--color", help="Define cor em HEX (ex: #3291ff)")
    parser.add_argument("--slide", action="store_true", help="Ativa cena nativa Slide (transição suave)")
    parser.add_argument("--scene", choices=sorted(NATIVE_SCENES.keys()), help="Ativa uma cena nativa Tuya")
    parser.add_argument("--slide-software", action="store_true", help="Ativa modo Slide controlado via PC")
    parser.add_argument("--speed", type=int, default=70, help="Velocidade do modo Slide (10-100)")
    parser.add_argument("--hold", type=float, default=10.0, help="Duração (s) do teste --slide-software")
    args = parser.parse_args()

    if args.selftest:
        run_selftest()
        if not any(
            [
                args.list,
                args.scan,
                args.wizard,
                args.status,
                args.demo,
                args.on,
                args.off,
                args.white,
                args.color,
                args.slide,
                args.scene,
                args.slide_software,
            ]
        ):
            return 0

    if args.list:
        cfgs = load_lamp_configs()
        print(f"Lâmpadas carregadas dinamicamente: {len(cfgs)}")
        print(json.dumps([c.to_dict(include_secret=False) for c in cfgs], indent=2, ensure_ascii=False))
        if not any([args.status, args.demo, args.on, args.off, args.white, args.color, args.slide, args.scene, args.slide_software]):
            return 0

    if args.wizard:
        return run_wizard()

    if args.scan:
        run_scan()
        return 0

    provider = SmartLampProvider()
    try:
        connected = provider.connect()
        print(json.dumps(provider.get_status(refresh_hardware=False).to_dict(), indent=2, ensure_ascii=False))
        if not connected:
            print("\n[INFO] Nenhuma lâmpada alcançável neste ambiente (fallback seguro validado).")
            return 0

        if args.demo:
            return run_demo(provider, args.lamp)

        base_target: dict[str, object] = {"lamp": args.lamp} if args.lamp else {}

        if args.off:
            ok = provider.set_state({**base_target, "power": False})
            print(f"[{'OK' if ok else 'ERRO'}] Lâmpada(s) desligada(s).")
            return 0 if ok else 1

        if args.white:
            ok = provider.set_state(
                {**base_target, "power": True, "mode": "white", "brightness": args.brightness, "colour_temp": args.temp}
            )
            print(f"[{'OK' if ok else 'ERRO'}] Modo Branco aplicado (brilho={args.brightness}, temp={args.temp}).")
            return 0 if ok else 1

        if args.color:
            ok = provider.set_state(
                {**base_target, "power": True, "mode": "colour", "color": args.color, "brightness": args.brightness}
            )
            print(f"[{'OK' if ok else 'ERRO'}] Cor {args.color} aplicada.")
            return 0 if ok else 1

        if args.slide or args.scene:
            scene_name = args.scene or "slide"
            ok = provider.set_state(
                {
                    **base_target,
                    "power": True,
                    "mode": "scene",
                    "scene": scene_name,
                    "speed": args.speed,
                    "brightness": args.brightness,
                }
            )
            print(f"[{'OK' if ok else 'ERRO'}] Cena nativa '{scene_name}' aplicada (velocidade={args.speed}).")
            return 0 if ok else 1

        if args.slide_software:
            ok = provider.set_state(
                {
                    **base_target,
                    "power": True,
                    "mode": "slide_software",
                    "speed": args.speed,
                    "brightness": args.brightness,
                }
            )
            print(f"[{'OK' if ok else 'ERRO'}] Slide via software iniciado por {args.hold:.1f}s...")
            if ok:
                time.sleep(args.hold)
            return 0 if ok else 1

        if args.on:
            ok = provider.set_state({**base_target, "power": True})
            print(f"[{'OK' if ok else 'ERRO'}] Lâmpada(s) ligada(s).")
            return 0 if ok else 1

        return 0
    finally:
        provider.disconnect()


if __name__ == "__main__":
    raise SystemExit(main())
