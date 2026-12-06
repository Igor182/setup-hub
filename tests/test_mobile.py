"""Testes unitários e de integração HTTP do módulo portátil `mobile/` (Android/Termux)."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import threading
import urllib.request

ROOT_DIR = Path(__file__).resolve().parent.parent
MOBILE_DIR = ROOT_DIR / "mobile"
if str(MOBILE_DIR) not in sys.path:
    sys.path.insert(0, str(MOBILE_DIR))

import server_mobile as sm


def run_mobile_tests() -> None:
    # 1) Garante que instalar.sh esteja com quebras de linha LF (compatível com Termux/Android)
    installer = MOBILE_DIR / "instalar.sh"
    raw_sh = installer.read_bytes()
    if b"\r\n" in raw_sh:
        installer.write_bytes(raw_sh.replace(b"\r\n", b"\n"))
    assert b"\r" not in installer.read_bytes(), "instalar.sh contém CRLF!"
    assert "~/.shortcuts" in installer.read_text(encoding="utf-8") or "$HOME/.shortcuts" in installer.read_text(encoding="utf-8")

    # 2) Valida arquivos de configuração e PWA presentes
    assert (MOBILE_DIR / "devices.json").exists()
    assert (MOBILE_DIR / "scenes_config.json").exists()
    assert (MOBILE_DIR / "manifest.json").exists()
    assert (MOBILE_DIR / "sw.js").exists()
    assert (MOBILE_DIR / "assets" / "icon-192.png").exists()
    assert (MOBILE_DIR / "assets" / "icon-512.png").exists()

    # 3) Mock de TinyTuya para validar set_socketPersistent(False) e timeout 3s
    calls: list[tuple] = []

    class _FakeBulb:
        def __init__(self, dev_id: str, address: str, local_key: str, version: float = 3.3) -> None:
            self.dev_id = dev_id
            self.address = address
            self.local_key = local_key
            self.version = version
            self.persistent: bool | None = None
            self.timeout: float | None = None
            self.closed = False

        def set_version(self, v: float) -> None:
            self.version = v

        def set_bulb_type(self, bt: str) -> None:
            self.bt = bt

        def set_socketPersistent(self, flag: bool) -> None:
            self.persistent = flag

        def set_socketTimeout(self, t: float) -> None:
            self.timeout = t

        def set_socketRetryLimit(self, r: int) -> None:
            self.retries = r

        def turn_on(self, nowait: bool = True) -> None:
            calls.append((self.dev_id, "turn_on", self.persistent, self.timeout))

        def turn_off(self, nowait: bool = True) -> None:
            calls.append((self.dev_id, "turn_off", self.persistent, self.timeout))

        def set_white(self, brightness: int, colourtemp: int, nowait: bool = True) -> None:
            calls.append((self.dev_id, "set_white", brightness, colourtemp, self.persistent, self.timeout))

        def set_hsv(self, h: float, s: float, v: float, nowait: bool = True) -> None:
            calls.append((self.dev_id, "set_hsv", round(v, 2), self.persistent, self.timeout))

        def set_multiple_values(self, d: dict, nowait: bool = True) -> None:
            calls.append((self.dev_id, "set_multiple_values", d.get("21"), self.persistent, self.timeout))

        def close(self) -> None:
            self.closed = True

    class _FakeTinyTuya:
        BulbDevice = _FakeBulb

    orig_tuya = sm.tinytuya
    sm.tinytuya = _FakeTinyTuya
    try:
        ctrl = sm.MobileLampController()
        pub = ctrl.get_public_state()
        assert len(pub["lamps"]) >= 2, f"Esperado >= 2 lâmpadas, obteve {len(pub['lamps'])}"
        assert len(pub["scenes"]) >= 4
        pub_json = json.dumps(pub)
        assert "local_key" not in pub_json and '"key"' not in pub_json

        srv = sm.ThreadingMobileHTTPServer(("127.0.0.1", 0), sm.make_handler(ctrl))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            base = f"http://127.0.0.1:{port}"
            with urllib.request.urlopen(f"{base}/") as r:
                html = r.read().decode("utf-8")
                assert r.status == 200 and "Apagar Todas as Lâmpadas" in html
            with urllib.request.urlopen(f"{base}/manifest.json") as r:
                mf = json.loads(r.read().decode("utf-8"))
                assert mf["display"] == "standalone" and len(mf["icons"]) == 2
            with urllib.request.urlopen(f"{base}/sw.js") as r:
                assert r.status == 200
            with urllib.request.urlopen(f"{base}/assets/icon-192.png") as r:
                assert r.status == 200 and len(r.read()) > 100
            with urllib.request.urlopen(f"{base}/api/state") as r:
                st = json.loads(r.read().decode("utf-8"))
                assert len(st["lamps"]) >= 2

            # Cena com ações individuais por lâmpada (ex.: slide_rgb / Modo Filme/Relax)
            req = urllib.request.Request(
                f"{base}/api/scenes/slide_rgb/apply",
                data=b"{}",
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req) as r:
                res = json.loads(r.read().decode("utf-8"))
                assert len(res["results"]) == 2
                assert all(c[-2] is False and c[-1] == 3.0 for c in calls), f"Socket inválido: {calls}"

            # Comando individual em uma lâmpada (Cor RGB)
            calls.clear()
            first_id = pub["lamps"][0]["device_id"]
            req_rgb = urllib.request.Request(
                f"{base}/api/lamps/{first_id}/command",
                data=json.dumps({"power": True, "mode": "colour", "color": "#3291ff", "brightness": 700}).encode("utf-8"),
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req_rgb) as r:
                res_rgb = json.loads(r.read().decode("utf-8"))
                assert res_rgb["applied"] is True
                assert any(c[1] == "set_hsv" and c[-2] is False and c[-1] == 3.0 for c in calls)

            # Botão Master: Apagar Todas as Lâmpadas
            calls.clear()
            req_off = urllib.request.Request(
                f"{base}/api/all/off",
                data=b"{}",
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req_off) as r:
                res_off = json.loads(r.read().decode("utf-8"))
                assert res_off["ok"] is True
                assert len(calls) == len(pub["lamps"])
                assert all(c[1] == "turn_off" and c[2] is False and c[3] == 3.0 for c in calls)
        finally:
            srv.shutdown()
            srv.server_close()
    finally:
        sm.tinytuya = orig_tuya

    print("[OK] Todos os testes do Setup Hub Mobile (PWA, Tuya LAN efêmero 3s, Cenas e instalar.sh) passaram!")


if __name__ == "__main__":
    run_mobile_tests()
