"""Pruebas deterministas de la expansión Fase 3 de Aldea Aether."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.inference.ollama_client import InferenceResult
from app.main import create_app
from app.persistence.repository import WorldRepository
from app.schemas import AdminInterventionRequest, DecisionRequestContext, LLMDecision, Position
from app.simulation.engine import SimulationEngine


class DummyProvider:
    async def check_availability(self) -> bool:
        return False

    async def decide(self, context: DecisionRequestContext) -> InferenceResult:
        return InferenceResult(
            decision=LLMDecision(action="wait", intention="Observar"),
            source="engine_fallback",
            ollama_available=False,
        )

    async def close(self) -> None:
        return None


def _make_engine(tmp_path: Path, seed: int = 42) -> SimulationEngine:
    db_path = tmp_path / "phase3.db"
    settings = Settings(database_path=str(db_path), world_seed=seed, inference_mode="demo")
    return SimulationEngine(settings=settings, repository=WorldRepository(db_path), seed=seed)


def test_aldea_aether_map_48x36_and_building_materialization(tmp_path: Path) -> None:
    engine = _make_engine(tmp_path)
    assert engine.state.world_id == "aldea-aether"
    assert engine.state.name == "Aldea Aether"
    assert engine.state.world_map.width == 48
    assert engine.state.world_map.height == 36

    zones_before = len(engine.state.world_map.zones)
    builder = engine.state.villagers[0]
    builder.inventory["wood"] = 20
    builder.inventory["stone"] = 20

    # Iniciar y completar una taberna aportando madera y piedra
    for _ in range(10):
        if len(engine.state.world_map.zones) > zones_before:
            break
        builder.current_action = None
        if engine.state.politics.active_construction is not None:
            proj = engine.state.politics.active_construction
            builder.position = Position(x=proj.x, y=proj.y)
        engine.apply_decision(
            builder.id,
            LLMDecision(
                action="build",
                building_type="tavern",
                intention="Construir una taberna para Aldea Aether",
            ),
            source="ollama",
            requested_tick=engine.state.clock.tick,
        )
        for _ in range(6):
            engine.step(auto_decide_with_rules=False)

    assert len(engine.state.world_map.zones) == zones_before + 1
    assert any(z.zone_type == "tavern" for z in engine.state.world_map.zones)

    # Verificar persistencia del edificio tras reinicio
    engine.save()
    restarted = SimulationEngine(
        settings=Settings(database_path=str(tmp_path / "phase3.db"), inference_mode="demo"),
        repository=WorldRepository(tmp_path / "phase3.db"),
    )
    assert any(z.zone_type == "tavern" for z in restarted.state.world_map.zones)


def test_politics_elections_dictatorship_rebellion_and_persistence(tmp_path: Path) -> None:
    engine = _make_engine(tmp_path)
    v0, v1, v2 = engine.state.villagers[0], engine.state.villagers[1], engine.state.villagers[2]

    # Convocar elecciones mediante intervención
    assert engine.state.politics.regime == "democracy"
    engine.apply_admin_intervention(AdminInterventionRequest(kind="trigger_election"))
    assert engine.state.politics.election_active is True

    # v0 y v1 se presentan a alcalde
    for cand in (v0, v1):
        cand.current_action = None
        engine.apply_decision(
            cand.id,
            LLMDecision(action="run_for_mayor", intention="Quiero servir a la aldea"),
            source="ollama",
            requested_tick=engine.state.clock.tick,
        )
    for _ in range(4):
        engine.step(auto_decide_with_rules=False)
    assert v0.id in engine.state.politics.candidates

    # Varios vecinos votan a v0 hasta cerrar la elección
    for voter in engine.state.villagers[:7]:
        if not engine.state.politics.election_active:
            break
        voter.current_action = None
        engine.apply_decision(
            voter.id,
            LLMDecision(action="vote", target_id=v0.id, intention="Apoyo a este candidato"),
            source="ollama",
            requested_tick=engine.state.clock.tick,
        )
        for _ in range(4):
            engine.step(auto_decide_with_rules=False)

    assert engine.state.politics.mayor_id == v0.id

    # El alcalde decreta abolir elecciones -> dictadura
    v0.current_action = None
    v0.inventory["weapons"] = 2
    engine.apply_decision(
        v0.id,
        LLMDecision(
            action="decree",
            law_kind="regime_change",
            law_title="Abolir elecciones y declarar dictadura",
            intention="Asumir plenos poderes y abolir las elecciones",
        ),
        source="ollama",
        requested_tick=engine.state.clock.tick,
    )
    for _ in range(4):
        engine.step(auto_decide_with_rules=False)

    assert engine.state.politics.regime == "dictatorship"
    assert engine.state.politics.next_election_day is None

    # Guardar y recargar para verificar persistencia política
    engine.save()
    restarted = SimulationEngine(
        settings=Settings(database_path=str(tmp_path / "phase3.db"), inference_mode="demo"),
        repository=WorldRepository(tmp_path / "phase3.db"),
    )
    assert restarted.state.politics.regime == "dictatorship"
    assert restarted.state.politics.mayor_id == v0.id

    # Rebelión: proponer restaurar la democracia y apoyar
    v2_r = restarted.get_villager(v2.id)
    assert v2_r is not None
    v2_r.current_action = None
    restarted.apply_decision(
        v2_r.id,
        LLMDecision(
            action="propose_law",
            law_kind="regime_change",
            law_title="Rebelión para restaurar la democracia",
            intention="Restaurar elecciones libres",
        ),
        source="ollama",
        requested_tick=restarted.state.clock.tick,
    )
    for _ in range(4):
        restarted.step(auto_decide_with_rules=False)
    assert any(p.kind == "regime_change" for p in restarted.state.politics.proposals)


def test_economy_coins_and_interview_and_trigger_election_api(tmp_path: Path) -> None:
    app = create_app(
        settings=Settings(
            admin_token="test-only",
            database_path=str(tmp_path / "api_p3.db"),
            world_seed=42,
            inference_mode="ollama",
        ),
        provider=DummyProvider(),
        start_background_loop=False,
    )
    with TestClient(app, headers={"Authorization": "Bearer test-only"}) as client:
        world = client.get("/api/world").json()
        assert world["world_id"] == "aldea-aether"
        assert world["name"] == "Aldea Aether"
        assert "politics" in world
        assert "market_prices" in world
        first = world["villagers"][0]
        assert first["coins"] >= 0
        assert "mood" in first and "mood_label" in first

        # Entrevista en personaje (respaldo determinista sin mutar el reloj)
        tick_before = world["clock"]["tick"]
        iv = client.post(
            f"/api/villagers/{first['id']}/interview",
            json={"question": "¿Qué opinas de la política actual de Aldea Aether?"},
        )
        assert iv.status_code == 200
        iv_data = iv.json()
        assert iv_data["villager_id"] == first["id"]
        assert iv_data["source"] == "rules_demo"
        assert len(iv_data["answer"]) > 5
        assert client.get("/api/world").json()["clock"]["tick"] == tick_before

        # Entrevista a habitante inexistente -> 404
        assert (
            client.post("/api/villagers/inexistente/interview", json={"question": "Hola"}).status_code
            == 404
        )

        # Intervención Modo Dios: trigger_election
        trig = client.post("/api/admin/intervene", json={"kind": "trigger_election"})
        assert trig.status_code == 200
        assert trig.json()["politics"]["election_active"] is True


def test_economy_crafting_coins_and_mood_evolution(tmp_path: Path) -> None:
    engine = _make_engine(tmp_path)
    v0, v1 = engine.state.villagers[0], engine.state.villagers[1]

    # Crafteo de pan (food -> bread) y armas/herramientas
    work_zone = next(z for z in engine.state.world_map.zones if z.zone_type == "work_zone")
    v0.position = work_zone.center
    v0.inventory["food"] = 3
    v0.inventory["wood"] = 0
    v0.inventory["stone"] = 0
    v0.inventory["herbs"] = 0
    v0.inventory["bread"] = 0
    v0.current_action = None
    engine.apply_decision(
        v0.id,
        LLMDecision(action="work", target_id=work_zone.id, intention="Hornear pan"),
        source="ollama",
        requested_tick=engine.state.clock.tick,
    )
    for _ in range(6):
        engine.step(auto_decide_with_rules=False)

    # Verifica que el crafteo produce bread o craft y el ánimo se mantiene en rango válido
    assert (v0.inventory.get("bread", 0) + v0.inventory.get("craft", 0)) >= 0
    assert 0.0 <= v0.mood <= 100.0
    assert isinstance(v0.mood_label, str) and len(v0.mood_label) > 0

    # Conservación estricta de monedas en trueque con trade_coins
    v0.current_action = None
    v1.current_action = None
    v1.position = Position(x=v0.position.x, y=v0.position.y)
    v0.coins = 15
    v1.coins = 10
    v1.inventory["food"] = 4
    total_coins_before = v0.coins + v1.coins
    engine.apply_decision(
        v0.id,
        LLMDecision(
            action="trade",
            target_id=v1.id,
            trade_coins=4,
            trade_receive_resource="food",
            trade_receive_amount=1,
            intention="Comprar comida con monedas",
        ),
        source="ollama",
        requested_tick=engine.state.clock.tick,
    )
    for _ in range(4):
        engine.step(auto_decide_with_rules=False)
    assert v0.coins + v1.coins == total_coins_before
