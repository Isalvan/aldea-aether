"""Pruebas deterministas de reloj, acciones, conservación de recursos, pausa y SQLite."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.config import Settings
from app.persistence.repository import WorldRepository
from app.schemas import LLMDecision, Position, WorldClock
from app.simulation.clock import advance_clock, compute_day_phase
from app.simulation.engine import ACTION_DURATIONS, SimulationEngine


def _make_engine(tmp_path: Path, seed: int = 42) -> tuple[SimulationEngine, WorldRepository]:
    db_path = tmp_path / "test_world.db"
    settings = Settings(
        database_path=str(db_path),
        world_seed=seed,
        inference_mode="demo",
        minutes_per_tick=5,
        autosave_interval_ticks=5,
    )
    repo = WorldRepository(db_path)
    engine = SimulationEngine(settings=settings, repository=repo, seed=seed)
    return engine, repo


def test_clock_advance_and_day_night_cycle() -> None:
    clock = WorldClock(tick=0, day=1, hour=5, minute=0, time_str="05:00", day_phase="dawn")
    seen_phases: set[str] = {clock.day_phase}

    # 24 horas en pasos de 30 minutos = 48 ticks
    for _ in range(48):
        clock = advance_clock(clock, minutes_per_tick=30)
        seen_phases.add(clock.day_phase)

    assert clock.tick == 48
    assert clock.day == 2
    assert clock.hour == 5
    assert clock.minute == 0
    assert clock.time_str == "05:00"
    assert seen_phases == {"dawn", "morning", "afternoon", "evening", "night"}
    assert compute_day_phase(2) == "night"
    assert compute_day_phase(6) == "dawn"
    assert compute_day_phase(10) == "morning"
    assert compute_day_phase(15) == "afternoon"
    assert compute_day_phase(20) == "evening"


def test_seeded_reproducibility_and_ten_villagers(tmp_path: Path) -> None:
    engine_a, _ = _make_engine(tmp_path / "a", seed=123)
    engine_b, _ = _make_engine(tmp_path / "b", seed=123)

    assert len(engine_a.state.villagers) == 10
    assert engine_a.state.world_map.model_dump() == engine_b.state.world_map.model_dump()
    assert [v.name for v in engine_a.state.villagers] == [
        v.name for v in engine_b.state.villagers
    ]


def test_action_validation_rejects_invalid_and_stale_decisions(tmp_path: Path) -> None:
    engine, _ = _make_engine(tmp_path)
    v1 = engine.state.villagers[0]
    v2 = engine.state.villagers[1]

    # 1. Comer sin comida -> fallback seguro a wait (engine_fallback)
    v1.inventory["food"] = 0
    ev = engine.apply_decision(
        v1.id,
        LLMDecision(action="eat", intention="Tengo hambre"),
        source="ollama",
        requested_tick=engine.state.clock.tick,
    )
    assert ev is not None
    assert v1.current_action is not None
    assert v1.current_action.action == "wait"
    assert v1.current_action.source == "engine_fallback"

    # 2. Habitante ya ocupado -> decisión ignorada
    ignored = engine.apply_decision(
        v1.id,
        LLMDecision(action="sleep", intention="Dormir"),
        source="ollama",
        requested_tick=engine.state.clock.tick,
    )
    assert ignored is None
    assert v1.current_action.action == "wait"

    # 3. Hablar consigo mismo o con objetivo inexistente -> fallback seguro
    v1.current_action = None
    engine.apply_decision(
        v1.id,
        LLMDecision(action="talk", target_id=v1.id, speech="Hola yo"),
        source="ollama",
        requested_tick=engine.state.clock.tick,
    )
    assert v1.current_action is not None
    assert v1.current_action.action == "wait"
    assert v1.current_action.source == "engine_fallback"

    # 4. Trueque inválido (mismo recurso o sin existencias) -> fallback seguro
    v1.current_action = None
    v1.inventory["wood"] = 0
    engine.apply_decision(
        v1.id,
        LLMDecision(
            action="trade",
            target_id=v2.id,
            trade_give_resource="wood",
            trade_give_amount=2,
            trade_receive_resource="food",
            trade_receive_amount=1,
        ),
        source="ollama",
        requested_tick=engine.state.clock.tick,
    )
    assert v1.current_action is not None
    assert v1.current_action.action == "wait"
    assert v1.current_action.source == "engine_fallback"

    # 5. Decisión atrasada (>20 ticks de retraso) -> descartada
    v1.current_action = None
    engine.state.clock.tick = 30
    stale = engine.apply_decision(
        v1.id,
        LLMDecision(action="wait", intention="Tarde"),
        source="ollama",
        requested_tick=5,
    )
    assert stale is None
    assert v1.current_action is None


def test_resource_conservation_gather_eat_work_and_trade(tmp_path: Path) -> None:
    engine, _ = _make_engine(tmp_path)
    v1 = engine.state.villagers[0]
    v2 = engine.state.villagers[1]

    # --- Recolección (gather): lo que sale del nodo entra exacto al inventario ---
    node = engine.state.world_map.resource_nodes[0]
    node.amount = 10
    node.regen_rate = 0.0  # Sin regeneración para medir conservación exacta
    v1.position = Position(x=node.position.x, y=node.position.y)
    initial_inv = v1.inventory.get(node.resource_type, 0)
    initial_node = node.amount

    engine.apply_decision(
        v1.id,
        LLMDecision(action="gather", target_id=node.id, intention="Recolectar"),
        source="ollama",
        requested_tick=engine.state.clock.tick,
    )
    for _ in range(5):
        engine.step(auto_decide_with_rules=False)

    gained = v1.inventory.get(node.resource_type, 0) - initial_inv
    lost_from_node = initial_node - node.amount
    assert gained > 0
    assert gained == lost_from_node

    # --- Comer (eat): consume exactamente 1 comida y sube hambre ---
    v1.current_action = None
    v1.inventory["food"] = 3
    v1.needs.hunger = 40.0
    engine.apply_decision(
        v1.id,
        LLMDecision(action="eat", intention="Comer"),
        source="ollama",
        requested_tick=engine.state.clock.tick,
    )
    for _ in range(ACTION_DURATIONS["eat"]):
        engine.step(auto_decide_with_rules=False)
    assert v1.inventory["food"] == 2
    assert v1.needs.hunger > 70.0

    # --- Trabajar (work): transforma 1 materia prima en 1 craft ---
    v1.current_action = None
    work_zone = next(z for z in engine.state.world_map.zones if z.zone_type == "work_zone")
    v1.position = work_zone.center
    v1.inventory["wood"] = 2
    v1.inventory["craft"] = 0
    engine.apply_decision(
        v1.id,
        LLMDecision(action="work", target_id=work_zone.id, intention="Trabajar"),
        source="ollama",
        requested_tick=engine.state.clock.tick,
    )
    for _ in range(6):
        engine.step(auto_decide_with_rules=False)
    assert v1.inventory["wood"] == 1
    assert v1.inventory["craft"] == 1

    # --- Trueque (trade): suma total de ambos recursos estrictamente conservada ---
    v1.current_action = None
    v2.current_action = None
    v2.position = Position(x=v1.position.x, y=v1.position.y)
    v1.inventory["wood"] = 4
    v1.inventory["food"] = 1
    v2.inventory["wood"] = 1
    v2.inventory["food"] = 5

    total_wood_before = v1.inventory["wood"] + v2.inventory["wood"]
    total_food_before = v1.inventory["food"] + v2.inventory["food"]

    engine.apply_decision(
        v1.id,
        LLMDecision(
            action="trade",
            target_id=v2.id,
            trade_give_resource="wood",
            trade_give_amount=2,
            trade_receive_resource="food",
            trade_receive_amount=2,
            intention="Intercambiar madera por comida",
        ),
        source="ollama",
        requested_tick=engine.state.clock.tick,
    )
    for _ in range(4):
        engine.step(auto_decide_with_rules=False)

    assert v1.inventory["wood"] == 2
    assert v1.inventory["food"] == 3
    assert v2.inventory["wood"] == 3
    assert v2.inventory["food"] == 3
    assert v1.inventory["wood"] + v2.inventory["wood"] == total_wood_before
    assert v1.inventory["food"] + v2.inventory["food"] == total_food_before


def test_private_memory_preserved_for_owner_only(tmp_path: Path) -> None:
    engine, _ = _make_engine(tmp_path)
    v1 = engine.state.villagers[0]
    engine._add_memory(
        v1.id,
        [v1.id],
        importance=9,
        description="Secreto personal guardado en el diario.",
        is_private=True,
    )

    # El contexto de decisión del dueño sí incluye su recuerdo privado
    ctx = engine.build_decision_context(v1.id)
    assert any(m.is_private and "Secreto personal" in m.description for m in ctx.memories)

    # La vista pública del espectador no expone recuerdos privados
    detail = engine.get_villager_detail(v1.id)
    assert detail is not None
    assert all(not m.is_private for m in detail.memories)


def test_sqlite_persistence_and_full_recovery_across_restart(tmp_path: Path) -> None:
    engine, _ = _make_engine(tmp_path, seed=99)

    for _ in range(15):
        engine.step(auto_decide_with_rules=True)

    # Guardar dos veces para verificar ausencia de duplicados en recuerdos y eventos
    engine.save()
    engine.save()

    snapshot_before = engine.get_world_state().model_dump()
    v0_id = engine.state.villagers[0].id
    rels_before = [r.model_dump() for r in engine.get_relationships(v0_id)]
    mems_before = [
        m.model_dump() for m in engine.get_memories(v0_id, limit=50, include_private=True)
    ]

    # Simular reinicio completo con nueva instancia de repositorio y motor
    restarted_settings = Settings(
        database_path=str(tmp_path / "test_world.db"),
        world_seed=99,
        inference_mode="demo",
    )
    restarted_repo = WorldRepository(tmp_path / "test_world.db")
    restarted_engine = SimulationEngine(
        settings=restarted_settings, repository=restarted_repo, seed=99
    )

    snapshot_after = restarted_engine.get_world_state().model_dump()
    assert snapshot_after["clock"]["tick"] == snapshot_before["clock"]["tick"]
    assert snapshot_after["clock"]["day"] == snapshot_before["clock"]["day"]
    assert snapshot_after["seed"] == 99
    assert snapshot_after["global_resources"] == snapshot_before["global_resources"]
    assert len(snapshot_after["villagers"]) == 10
    assert [v["inventory"] for v in snapshot_after["villagers"]] == [
        v["inventory"] for v in snapshot_before["villagers"]
    ]
    assert [v["position"] for v in snapshot_after["villagers"]] == [
        v["position"] for v in snapshot_before["villagers"]
    ]

    rels_after = [r.model_dump() for r in restarted_engine.get_relationships(v0_id)]
    mems_after = [
        m.model_dump()
        for m in restarted_engine.get_memories(v0_id, limit=50, include_private=True)
    ]
    assert rels_after == rels_before
    assert len({m["id"] for m in mems_after}) == len(mems_after)
    assert len(mems_after) == len(mems_before)


def test_engine_pause_blocks_ticks_and_inflight_decisions(tmp_path: Path) -> None:
    engine, _ = _make_engine(tmp_path)
    v1 = engine.state.villagers[0]
    engine.mark_pending_decision(v1.id, True)
    engine.pause()

    tick_before = engine.state.clock.tick
    events = engine.step(auto_decide_with_rules=True)
    assert events == []
    assert engine.state.clock.tick == tick_before
    assert engine.get_villagers_needing_decision() == []

    # Llega una decisión en vuelo mientras está en pausa: no debe mutar acciones ni eventos
    events_count_before = len(engine.events)
    res = engine.apply_decision(
        v1.id,
        LLMDecision(action="walk", target_id="plaza-central", intention="Pasear"),
        source="ollama",
        requested_tick=tick_before,
    )
    assert res is None
    assert v1.current_action is None
    assert v1.pending_decision is False
    assert len(engine.events) == events_count_before
