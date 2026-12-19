"""Testes integrados da Fase 3: ConfigManager, Debouncer, SceneEngine e FastAPI + WebSockets."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import time
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from fastapi.testclient import TestClient

from api.server import create_app
from core.config_manager import ConfigManager
from core.hub import SetupHubManager
from providers.base import BaseProvider, ProviderStatus


class MockProvider(BaseProvider):
    def __init__(self, provider_id: str, display_name: str, *, fail_connect: bool = False) -> None:
        self.provider_id = provider_id
        self.display_name = display_name
        self._fail_connect = fail_connect
        self.connected = not fail_connect
        self.calls: list[dict[str, Any]] = []
        self.state: dict[str, Any] = {"power": False}

    def connect(self) -> bool:
        self.connected = not self._fail_connect
        return self.connected

    def get_status(self) -> ProviderStatus:
        return ProviderStatus(
            provider_id=self.provider_id,
            name=self.display_name,
            connected=self.connected,
            connection_type="mock" if self.connected else "disconnected",
            state=dict(self.state),
            error="offline" if not self.connected else None,
        )

    def set_state(self, payload: dict[str, Any]) -> bool:
        self.calls.append(dict(payload))
        self.state.update(payload)
        return self.connected

    def disconnect(self) -> None:
        self.connected = False


def run_phase3_tests() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        cfg_mgr = ConfigManager(
            devices_file=tmp_path / "devices_cfg.json",
            root_devices_file=ROOT_DIR / "devices.json",
            scenes_file=tmp_path / "scenes.json",
            env_file=tmp_path / ".env",
        )

        # 1) Verifica que tdagger_bora está ativo por padrão junto aos demais providers (não bloqueante)
        default_hub = SetupHubManager(config_manager=cfg_mgr, auto_discover_lamp_ip=False)
        assert "tdagger_bora" in default_hub.providers
        assert "mvave_chocolate" in default_hub.providers
        assert set(default_hub.providers.keys()) == {
            "smart_lamp",
            "rgb_universal",
            "dualsense",
            "tdagger_bora",
            "mvave_chocolate",
        }
        default_hub.shutdown()

        # 2) Testa API REST + Motor de Cenas + Debounce + WebSocket com mocks isolados
        mock_lamp = MockProvider("smart_lamp", "Lâmpadas Smart")
        mock_bora = MockProvider("tdagger_bora", "T-Dagger Bora RGB")
        mock_rgb = MockProvider("rgb_universal", "Periféricos RGB", fail_connect=True)  # offline!
        mock_ds = MockProvider("dualsense", "Sony DualSense")

        hub = SetupHubManager(
            config_manager=cfg_mgr,
            providers={
                "smart_lamp": mock_lamp,
                "tdagger_bora": mock_bora,
                "rgb_universal": mock_rgb,
                "dualsense": mock_ds,
            },
        )
        app = create_app(hub=hub, auto_connect=False)

        with TestClient(app) as client:
            # Health + State + Sanitização de local_key
            r_health = client.get("/api/health")
            assert r_health.status_code == 200 and r_health.json()["status"] == "ok"

            r_state = client.get("/api/state")
            assert r_state.status_code == 200
            state_json = r_state.json()
            assert len(state_json["scenes"]) == 5
            for lamp in state_json["config"]["smart_lamps"]:
                assert "local_key" not in lamp

            # Cena 1: Trabalho / Foco (mesmo com RGB offline, lâmpada, T-Dagger Bora e DualSense aplicam sem travar!)
            r_scene = client.post("/api/scenes/work_focus/apply")
            assert r_scene.status_code == 200
            res_body = r_scene.json()
            assert res_body["results"]["smart_lamp"]["applied"] is True
            assert res_body["results"]["tdagger_bora"]["applied"] is True
            assert res_body["results"]["dualsense"]["applied"] is True
            assert res_body["results"]["rgb_universal"]["applied"] is False
            assert mock_lamp.state["brightness"] == 800 and mock_lamp.state["colour_temp"] == 900
            assert mock_bora.state["color"] == "#ffffff"

            # Cena 3: Modo Slide / RGB
            r_slide = client.post("/api/scenes/slide_rgb/apply")
            assert r_slide.status_code == 200
            assert mock_lamp.state["mode"] == "scene" and mock_lamp.state["scene"] == "slide"
            assert mock_bora.state["mode"] == "grafico_ondulado" and mock_bora.state["colorful"] is True

            # Botão Master: Apagar Tudo
            r_off = client.post("/api/master/off")
            assert r_off.status_code == 200
            assert mock_lamp.state["power"] is False
            assert mock_bora.state["power"] is False
            assert mock_ds.state["reset"] is True

            # Cena personalizada com modo 'Ignorar / Não alterar' e configuração individual por lâmpada
            custom_scene = {
                "id": "custom_partial",
                "name": "Só Quarto (Ignorar Periféricos)",
                "description": "Altera apenas lâmpada 1 e pula lâmpada 2, teclado e DualSense.",
                "actions": {
                    "smart_lamp": {
                        "enabled": True,
                        "lamps": {
                            "lamp_quarto": {
                                "enabled": True,
                                "power": True,
                                "mode": "colour",
                                "color": "#ff8c2b",
                                "brightness": 550,
                            },
                            "lamp_sala": {
                                "enabled": False,
                                "power": False,
                                "mode": "white",
                                "brightness": 100,
                            },
                        },
                    },
                    "tdagger_bora": {
                        "enabled": False,
                        "power": True,
                        "mode": "normalmente_ligado",
                        "color": "#00ff00",
                    },
                    "dualsense": {
                        "action": "ignore",
                        "preset": "shooter",
                        "lightbar": "#ff0000",
                    },
                    "rgb_universal": {
                        "enabled": False,
                        "power": False,
                    },
                },
            }
            r_upsert = client.post("/api/scenes", json=custom_scene)
            assert r_upsert.status_code == 200

            mock_lamp.calls.clear()
            mock_bora.calls.clear()
            mock_ds.calls.clear()
            mock_rgb.calls.clear()

            r_partial = client.post("/api/scenes/custom_partial/apply")
            assert r_partial.status_code == 200
            partial_res = r_partial.json()["results"]
            # Teclado, DualSense e OpenRGB NÃO devem receber nenhum comando!
            assert len(mock_bora.calls) == 0 and partial_res["tdagger_bora"]["ignored"] is True
            assert len(mock_ds.calls) == 0 and partial_res["dualsense"]["ignored"] is True
            assert len(mock_rgb.calls) == 0 and partial_res["rgb_universal"]["ignored"] is True
            # Apenas lamp_quarto foi enviada para o smart_lamp; lamp_sala foi ignorada!
            assert len(mock_lamp.calls) == 1
            sent_lamps = mock_lamp.calls[0]["lamps"]
            assert list(sent_lamps.keys()) == ["lamp_quarto"]
            assert sent_lamps["lamp_quarto"]["color"] == "#ff8c2b"
            assert "enabled" not in sent_lamps["lamp_quarto"]
            assert partial_res["smart_lamp"]["applied_lamps"] == ["lamp_quarto"]
            assert partial_res["smart_lamp"]["ignored_lamps"] == ["lamp_sala"]

            # Caso onde TODAS as lâmpadas individuais estão ignoradas -> nenhum envio para smart_lamp
            all_ignored_lamps_scene = {
                "id": "custom_all_lamps_ignored",
                "name": "Sem Lâmpadas",
                "actions": {
                    "smart_lamp": {
                        "enabled": True,
                        "lamps": {
                            "lamp_quarto": {"enabled": False, "power": False},
                            "lamp_sala": {"action": "ignore", "power": True},
                        },
                    },
                },
            }
            assert client.post("/api/scenes", json=all_ignored_lamps_scene).status_code == 200
            mock_lamp.calls.clear()
            r_none = client.post("/api/scenes/custom_all_lamps_ignored/apply")
            assert r_none.status_code == 200
            assert len(mock_lamp.calls) == 0
            assert r_none.json()["results"]["smart_lamp"]["ignored"] is True

            # Teste de Debounce via WebSocket (5 atualizações rápidas de slider -> coalescidas em 1 envio!)
            mock_lamp.calls.clear()
            with client.websocket_connect("/ws") as ws:
                initial = ws.receive_json()
                assert initial["event"] == "state_snapshot"

                for val in (200, 350, 500, 650, 820):
                    ws.send_json(
                        {
                            "action": "set_state",
                            "provider_id": "smart_lamp",
                            "payload": {"brightness": val, "mode": "white"},
                            "debounce": True,
                            "delay_ms": 60,
                        }
                    )
                    ack = ws.receive_json()
                    assert ack["event"] == "ack" and ack["data"]["queued"] is True

                time.sleep(0.15)
                assert len(mock_lamp.calls) == 1, f"Esperado 1 envio coalescido, recebeu {len(mock_lamp.calls)}"
                assert mock_lamp.calls[0]["brightness"] == 820

                # Ping / Pong WebSocket
                ws.send_json({"action": "ping"})
                # Drena eventual provider_updated antes do pong
                events_seen = []
                for _ in range(3):
                    msg = ws.receive_json()
                    events_seen.append(msg["event"])
                    if msg["event"] == "pong":
                        break
                assert "pong" in events_seen

    print("[OK] Todos os testes da Fase 3 (ConfigManager, SceneEngine, Debounce, REST e WebSockets) passaram!")


if __name__ == "__main__":
    run_phase3_tests()
