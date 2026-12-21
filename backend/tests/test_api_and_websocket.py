"""Pruebas deterministas de endpoints REST, recuperación tras reinicio y WebSockets multi-cliente."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.inference.ollama_client import InferenceResult
from app.main import create_app
from app.schemas import DecisionRequestContext, LLMDecision


class DeterministicProvider:
    async def check_availability(self) -> bool:
        return False

    async def decide(self, context: DecisionRequestContext) -> InferenceResult:
        return InferenceResult(
            decision=LLMDecision(action="wait", intention="Esperar"),
            source="engine_fallback",
            ollama_available=False,
        )

    async def close(self) -> None:
        return None


def _make_settings(db_path: Path, seed: int = 42) -> Settings:
    return Settings(
        admin_token="test-only",
        database_path=str(db_path),
        world_seed=seed,
        inference_mode="ollama",
        tick_interval_seconds=0.05,
    )


def test_rest_endpoints_and_controls(tmp_path: Path) -> None:
    app = create_app(
        settings=_make_settings(tmp_path / "api.db"),
        provider=DeterministicProvider(),
        start_background_loop=False,
    )
    with TestClient(app, headers={"Authorization": "Bearer test-only"}) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        hdata = health.json()
        assert hdata["status"] == "ok"
        assert hdata["population"] == 10
        assert hdata["ollama_available"] is False
        assert hdata["active_mode"] == "demo_rules"

        world = client.get("/api/world")
        assert world.status_code == 200
        wdata = world.json()
        assert len(wdata["villagers"]) == 10
        first_id = wdata["villagers"][0]["id"]

        detail = client.get(f"/api/villagers/{first_id}")
        assert detail.status_code == 200
        assert detail.json()["villager"]["id"] == first_id

        missing = client.get("/api/villagers/no-existe")
        assert missing.status_code == 404

        metrics = client.get("/api/metrics")
        assert metrics.status_code == 200
        assert "ollama_base_url" not in metrics.json()
        assert metrics.json()["active_mode"] == "demo_rules"

        # Controles: pausa, velocidad, modo demo, reanudar, guardar
        r_pause = client.post("/api/control", json={"action": "pause"})
        assert r_pause.status_code == 200
        assert r_pause.json()["clock"]["paused"] is True

        r_speed = client.post("/api/control", json={"action": "set_speed", "speed": 2.0})
        assert r_speed.status_code == 200
        assert r_speed.json()["clock"]["speed"] == 2.0

        r_mode = client.post(
            "/api/control", json={"action": "set_inference_mode", "inference_mode": "demo"}
        )
        assert r_mode.status_code == 200
        assert r_mode.json()["inference_metrics"]["status"] == "demo_mode"

        r_resume = client.post("/api/control", json={"action": "resume"})
        assert r_resume.status_code == 200
        assert r_resume.json()["clock"]["paused"] is False

        r_save = client.post("/api/control", json={"action": "save"})
        assert r_save.status_code == 200
        assert r_save.json()["saved"] is True

        events = client.get("/api/events?limit=20")
        assert events.status_code == 200
        assert isinstance(events.json(), list)
        assert len(events.json()) >= 1


def test_server_restart_recovers_persisted_world(tmp_path: Path) -> None:
    db_path = tmp_path / "restart.db"

    app1 = create_app(
        settings=_make_settings(db_path, seed=77),
        provider=DeterministicProvider(),
        start_background_loop=False,
    )
    with TestClient(app1, headers={"Authorization": "Bearer test-only"}) as client1:
        runtime1 = app1.state.runtime
        # Avanzar 8 ticks de forma determinista
        for _ in range(8):
            runtime1.engine.step(auto_decide_with_rules=True)
        client1.post("/api/control", json={"action": "set_speed", "speed": 4.0})
        client1.post("/api/control", json={"action": "save"})
        before = client1.get("/api/world").json()

    # Reiniciar creando una app nueva sobre el mismo SQLite
    app2 = create_app(
        settings=_make_settings(db_path, seed=77),
        provider=DeterministicProvider(),
        start_background_loop=False,
    )
    with TestClient(app2, headers={"Authorization": "Bearer test-only"}) as client2:
        after = client2.get("/api/world").json()
        assert after["seed"] == 77
        assert after["clock"]["tick"] == before["clock"]["tick"]
        assert after["clock"]["speed"] == 4.0
        assert after["global_resources"] == before["global_resources"]
        assert [v["inventory"] for v in after["villagers"]] == [
            v["inventory"] for v in before["villagers"]
        ]


def test_multi_client_websocket_synchronization(tmp_path: Path) -> None:
    app = create_app(
        settings=_make_settings(tmp_path / "ws.db"),
        provider=DeterministicProvider(),
        start_background_loop=False,
    )
    with TestClient(app, headers={"Authorization": "Bearer test-only"}) as client:
        with client.websocket_connect("/ws") as ws1, client.websocket_connect("/ws") as ws2:
            snap1 = ws1.receive_json()
            snap2 = ws2.receive_json()

            assert snap1["type"] == "world_snapshot"
            assert snap2["type"] == "world_snapshot"
            assert snap1["payload"]["clock"] == snap2["payload"]["clock"]
            assert len(snap1["payload"]["villagers"]) == 10
            assert snap1["payload"]["villagers"] == snap2["payload"]["villagers"]

            # Un comando de control se difunde por igual a ambos clientes
            res = client.post("/api/control", json={"action": "set_speed", "speed": 2.0})
            assert res.status_code == 200

            ack1 = ws1.receive_json()
            ack2 = ws2.receive_json()
            assert ack1["type"] == "control_ack"
            assert ack2["type"] == "control_ack"
            assert ack1["payload"] == ack2["payload"]
            assert ack1["payload"]["clock"]["speed"] == 2.0


def test_spectator_permissions(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path / "read.db"), DeterministicProvider(), False)
    with TestClient(app) as client:
        before = client.get("/api/world").json()["clock"]
        for method, path in [
            ("GET", "/api/saves"),
            ("POST", "/api/control"),
            ("POST", "/api/admin/intervene"),
            ("POST", "/api/villagers/1/interview"),
            ("POST", "/api/saves"),
            ("POST", "/api/saves/1/load"),
            ("DELETE", "/api/saves/1"),
        ]:
            assert client.request(method, path).status_code == 401
        path = "/api/admin/session"
        assert client.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert client.get(path, headers={"Authorization": "Bearer test-only"}).status_code == 200
        with client.websocket_connect("/ws") as ws:
            assert ws.receive_json()["type"] == "world_snapshot"
            ws.send_json({"type": "control", "payload": {"action": "set_speed", "speed": 8}})
            assert ws.receive_json()["type"] == "error"
        assert client.get("/api/world").json()["clock"] == before


def test_unconfigured_admin_is_disabled(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path / "disabled.db")
    settings.admin_token = None
    app = create_app(settings, DeterministicProvider(), False)
    with TestClient(app, headers={"Authorization": "Bearer test-only"}) as client:
        assert client.get("/api/world").status_code == 200
        assert client.post("/api/control", json={"action": "pause"}).status_code == 403
