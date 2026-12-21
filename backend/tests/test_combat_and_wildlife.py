"""Pruebas deterministas de vida, peleas, caza, caídas, parejas y fauna."""

from __future__ import annotations

import asyncio
import random
import sqlite3
from pathlib import Path

import pytest

from app.config import Settings
from app.inference.service import InferenceService
from app.persistence.repository import WorldRepository
from app.schemas import Law, LLMDecision, NormRule, Position, Villager
from app.simulation import combat, improvise, planning, relationships, wildlife
from app.simulation.engine import SimulationEngine
from app.simulation.pathfinding import building_tiles
from app.simulation.world_map import OFFSET_X, OFFSET_Y, is_walkable

DAY = 288


def _engine(tmp_path: Path, seed: int = 42) -> SimulationEngine:
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "world.db"
    settings = Settings(database_path=str(path), world_seed=seed, inference_mode="demo")
    return SimulationEngine(settings=settings, repository=WorldRepository(path), seed=seed)


@pytest.fixture
def engine(tmp_path: Path) -> SimulationEngine:
    return _engine(tmp_path)


@pytest.fixture
def quiet(engine: SimulationEngine, monkeypatch: pytest.MonkeyPatch) -> SimulationEngine:
    """Sin llegadas de animales por sorpresa."""
    monkeypatch.setattr(wildlife, "_maybe_arrive", lambda _: None)
    return engine


def _open_spot(engine: SimulationEngine, count: int) -> list[Position]:
    """Casillas libres contiguas, al aire libre."""
    world = engine.state.world_map
    buildings = building_tiles(world)
    # Dentro del pueblo y pasada la antigua linde, donde hay sitio para rodear
    for y in range(OFFSET_Y + 4, world.height - 2):
        for x in range(OFFSET_X + 4, world.width - count - 2):
            row = [Position(x=x + i, y=y) for i in range(count)]
            if all(is_walkable(world, p.x, p.y) and (p.x, p.y) not in buildings for p in row):
                return row
    raise AssertionError("No hay sitio")


def _scene(engine: SimulationEngine, count: int = 2) -> list[Villager]:
    """Los primeros `count` juntos y al aire libre; el resto, lejos."""
    spots = _open_spot(engine, count + 3)
    world = engine.state.world_map
    corners = [Position(x=x, y=y) for x in (0, world.width - 1) for y in (0, world.height - 1)]
    far = max(corners, key=spots[0].distance_to)
    people = engine.state.villagers
    for index, villager in enumerate(people):
        villager.position = (spots[index] if index < count else far).model_copy()
        villager.next_decision_tick = 10**6
    return people[:count]


def _start(engine: SimulationEngine, villager: Villager, **decision: object) -> None:
    villager.current_action = None
    engine.apply_decision(villager.id, LLMDecision(**decision), source="ollama")
    assert villager.current_action is not None
    assert villager.current_action.source == "ollama", villager.current_action.intention


def _run(engine: SimulationEngine, villager: Villager, ticks: int = 60) -> None:
    for _ in range(ticks):
        if villager.current_action is None:
            return
        engine.step(auto_decide_with_rules=False)
    pytest.fail("La acción no terminó")


def _coins(engine: SimulationEngine) -> int:
    society = engine.state.society
    return (
        sum(v.coins for v in engine.state.villagers)
        + society.treasury
        + sum(g.treasury for g in society.groups)
    )


def _events(engine: SimulationEngine, key: str, value: object = True) -> list:
    return [e for e in engine.events if e.metadata.get(key) == value]


def _law(engine: SimulationEngine) -> None:
    engine.state.politics.laws.append(
        Law(
            id="law-assault", title="Nadie pega a nadie", description="", kind="norm",
            enacted_day=1, norm=NormRule(trigger="assault", effect="fine", amount=3),
        )
    )


def _bond(engine: SimulationEngine, a: Villager, b: Villager, value: float) -> None:
    from app.simulation import relationships

    for one, other in ((a, b), (b, a)):
        rel = relationships.adjust(engine, one.id, other.id, 0, 0)
        rel.affinity = rel.trust = value


# --- Golpes y caída ------------------------------------------------------


def test_armed_hits_harder_than_bare_hands(engine: SimulationEngine) -> None:
    villager = engine.state.villagers[0]
    villager.inventory["weapons"] = villager.inventory["tools"] = 0
    bare = [combat.damage(random.Random(i), villager) for i in range(50)]
    villager.inventory["weapons"] = 1
    armed = [combat.damage(random.Random(i), villager) for i in range(50)]
    assert all(a > b for a, b in zip(armed, bare))
    assert villager.inventory["weapons"] == 1


def test_fight_has_one_start_and_one_end_and_hurts_the_bond(quiet: SimulationEngine) -> None:
    a, b = _scene(quiet)
    _start(quiet, b, action="sleep")
    _start(quiet, a, action="attack", target_id=b.id)
    _run(quiet, a)
    attacks = _events(quiet, "primitive", "attack")
    assert [e.metadata["phase"] for e in attacks] == ["start", "end"]
    assert b.health < 100 and b.current_action is None
    assert quiet.relationships[(b.id, a.id)].affinity <= -30


def test_surrender_is_only_ignored_out_of_real_hatred(quiet: SimulationEngine) -> None:
    a, b = _scene(quiet)
    a.inventory["weapons"] = 1
    for affinity, falls in ((0.0, False), (-80.0, True)):
        a.health, b.health = 100.0, 60.0
        a.recovering_until_tick = b.recovering_until_tick = None
        a.position, b.position = _open_spot(quiet, 2)
        b.inventory.update(weapons=0, tools=0)
        b.needs.energy = 0.0
        relationships.adjust(quiet, a.id, b.id, affinity, 0.0, "Prueba.")
        _start(quiet, a, action="attack", target_id=b.id)
        _run(quiet, a)
        assert combat.is_recovering(b) is falls


def test_knockout_sends_home_for_exactly_one_day_without_coins(quiet: SimulationEngine) -> None:
    a, b = _scene(quiet)
    b.health, b.coins = 5.0, 17
    total, treasury = _coins(quiet), quiet.state.society.treasury
    _start(quiet, b, action="wait")
    _start(quiet, a, action="attack", target_id=b.id)
    quiet.step(auto_decide_with_rules=False)

    fell_at = quiet.state.clock.tick
    assert b.health < 1 and b.coins == 0 and b.current_action is None
    assert b.recovering_until_tick == fell_at + DAY
    assert quiet._is_at_own_home(b)
    assert quiet.state.society.treasury == treasury + 17 and _coins(quiet) == total
    assert _events(quiet, "knockout")[0].actor_id == b.id

    # Ni otra caída ni otra pérdida
    b.coins = 4
    assert not combat.hurt(quiet, b, 50, "otra vez")
    assert b.coins == 4 and b.recovering_until_tick == fell_at + DAY
    assert b not in quiet.get_villagers_needing_decision()
    a.current_action = None
    quiet.apply_decision(a.id, LLMDecision(action="talk", target_id=b.id), source="ollama")
    assert a.current_action.source == "engine_fallback"

    for _ in range(DAY - 1):
        quiet.step(auto_decide_with_rules=False)
    assert b.recovering_until_tick is not None
    assert b.needs.hunger >= 35 and b.needs.energy >= 35
    quiet.step(auto_decide_with_rules=False)
    assert b.recovering_until_tick is None and b.health >= 60


def test_plan_survives_a_knockout(quiet: SimulationEngine) -> None:
    a, _ = _scene(quiet)
    a.current_goal = planning.Goal(
        id="goal-x", title="Comida", steps=[improvise.new_step("gather", resource="food", amount=9)]
    )
    quiet.decide_with_rules(a.id)
    planning.advance_plan(quiet, a)
    combat.knock_out(quiet, a, "de prueba")
    for _ in range(20):
        quiet.step()
    step = a.current_goal.steps[0]
    assert a.current_goal.status == "active" and step.status == "pending" and step.attempts == 0


def test_late_model_answer_is_discarded(quiet: SimulationEngine) -> None:
    a, _ = _scene(quiet)
    service = InferenceService(settings=quiet.settings)
    context = quiet.build_decision_context(a.id)

    async def scenario() -> None:
        quiet.mark_pending_decision(a.id, True)
        service.set_mode("demo")
        service.submit_decision(
            context=context,
            apply_decision=quiet.apply_decision,
            fallback_decision=quiet.decide_with_rules,
            clear_pending=lambda vid: quiet.mark_pending_decision(vid, False),
            is_paused=lambda: False,
            current_tick=lambda: quiet.state.clock.tick,
        )
        combat.knock_out(quiet, a, "de prueba")
        await asyncio.gather(*service._tasks.values())

    asyncio.run(scenario())
    assert quiet.apply_decision(a.id, LLMDecision(action="walk"), source="ollama") is None
    assert a.current_action is None and not a.pending_decision


def test_heal_raises_health_without_shortening_recovery(quiet: SimulationEngine) -> None:
    a, b = _scene(quiet)
    combat.knock_out(quiet, b, "de prueba")
    until = b.recovering_until_tick
    a.position = b.position.model_copy()
    a.inventory["remedy"], a.skills = 1, {"healing": 3}
    _start(quiet, a, action="heal", target_id=b.id)
    _run(quiet, a)
    assert b.health >= 45 and a.inventory["remedy"] == 0
    assert b.recovering_until_tick == until


def test_assault_norm_needs_witnesses(quiet: SimulationEngine) -> None:
    a, b = _scene(quiet)
    _law(quiet)
    _start(quiet, b, action="sleep")
    b.current_action.path = []
    a.coins = 10
    _start(quiet, a, action="attack", target_id=b.id)
    _run(quiet, a)
    assert a.coins == 10
    assert quiet.state.society.incidents[-1].outcome == "nadie lo vio"

    a.health = b.health = 100.0
    _start(quiet, a, action="attack", target_id=b.id)
    _run(quiet, a)
    assert a.coins == 7


def test_partner_steps_in_once(quiet: SimulationEngine) -> None:
    a, b, c = _scene(quiet, 3)
    b.partner_id, c.partner_id = c.id, b.id
    _start(quiet, a, action="attack", target_id=b.id)
    _run(quiet, a)
    start = _events(quiet, "primitive", "attack")[0]
    assert start.metadata["defender"] == c.id


# --- Parejas -------------------------------------------------------------


def test_courtship_rejection_acceptance_and_break_up(quiet: SimulationEngine) -> None:
    a, b = _scene(quiet)
    _bond(quiet, a, b, 10)
    _start(quiet, a, action="court", target_id=b.id)
    _run(quiet, a)
    assert a.partner_id is None
    assert _events(quiet, "primitive", "court")[-1].metadata["accepted"] is False

    _bond(quiet, a, b, 60)
    quiet.apply_decision(a.id, LLMDecision(action="court", target_id=b.id), source="ollama")
    assert a.current_action.source == "engine_fallback"  # Hay que esperar tres días

    quiet.state.clock.tick += 3 * DAY + 1
    _start(quiet, a, action="court", target_id=b.id)
    _run(quiet, a)
    assert (a.partner_id, b.partner_id) == (b.id, a.id)
    assert a.partner_since_day == b.partner_since_day == quiet.state.clock.day

    _start(quiet, b, action="break_up", target_id=a.id)
    _run(quiet, b)
    assert a.partner_id is None and b.partner_id is None

    a.partner_id, b.partner_id = b.id, a.id
    quiet.relationships[(a.id, b.id)].affinity = -20
    quiet.step(auto_decide_with_rules=False)
    assert a.partner_id is None and b.partner_id is None


# --- Caza y fauna --------------------------------------------------------


def test_food_is_split_exactly_among_hunters(quiet: SimulationEngine) -> None:
    assert combat.share_food(7, {"a": 1, "b": 1, "c": 1}) == {"a": 3, "b": 2, "c": 2}
    assert sum(combat.share_food(12, {"a": 90.5, "b": 3.2, "c": 16.3}).values()) == 12

    a, b = _scene(quiet)
    for hunter in (a, b):
        hunter.inventory["weapons"], hunter.inventory["food"] = 1, 0
    deer = wildlife.spawn(quiet, "deer", _open_spot(quiet, 5)[3])
    for hunter in (a, b):
        _start(quiet, hunter, action="hunt", target_id=deer.id)
    _run(quiet, a)
    assert not quiet.state.animals and b.current_action is None
    assert a.inventory["food"] + b.inventory["food"] == 4
    assert _events(quiet, "primitive", "hunt")[-1].metadata["food"] == 4


def test_tougher_species_never_give_less_food() -> None:
    by_toughness = sorted(wildlife.SPECIES.values(), key=lambda s: (s.health, s.damage))
    foods = [s.food for s in by_toughness]
    assert foods == sorted(foods)


def test_a_fast_animal_can_be_caught(quiet: SimulationEngine) -> None:
    a, _ = _scene(quiet)
    a.inventory["food"] = 0
    wildlife.spawn(quiet, "rabbit", _open_spot(quiet, 8)[6])
    _start(quiet, a, action="hunt")
    _run(quiet, a)
    assert a.inventory["food"] == 1


def test_aggressive_animals_never_enter_buildings(engine: SimulationEngine) -> None:
    buildings = building_tiles(engine.state.world_map)
    engine.state.environment.season = "winter"
    for index in range(4):
        wildlife.spawn(engine, "wolf", wildlife.border_tiles(engine)[index * 7])
    for _ in range(600):
        engine.step()
        engine.state.environment.season = "winter"
        for animal in engine.state.animals:
            spot = (animal.position.x, animal.position.y)
            assert spot not in buildings
            assert is_walkable(engine.state.world_map, *spot)


def test_attacked_villager_reacts_and_recovering_one_is_ignored(quiet: SimulationEngine) -> None:
    [a] = _scene(quiet, 1)
    a.inventory["weapons"] = 0
    quiet.state.environment.season = "winter"
    wolf = wildlife.spawn(quiet, "wolf", _open_spot(quiet, 5)[2])
    for _ in range(4):
        quiet.step(auto_decide_with_rules=False)
    assert wolf.target_id == a.id and _events(quiet, "animal_event", "attack")
    assert a.current_action is None or a.current_action.intention == wildlife.FLEE_INTENT
    assert len(_events(quiet, "animal_event", "attack")) == 1

    combat.knock_out(quiet, a, "de prueba")
    quiet.step(auto_decide_with_rules=False)
    assert wolf.target_id != a.id


def test_friends_come_to_help_against_an_animal(quiet: SimulationEngine) -> None:
    victim, friend, stranger = _scene(quiet, 3)
    for person in (victim, friend, stranger):
        person.inventory.update(weapons=0, tools=0)
        person.personality, person.dynamic_traits = ["tranquilo"], []
    relationships.adjust(quiet, friend.id, victim.id, 50.0, 0.0, "Prueba.")
    quiet.relationships.pop((stranger.id, victim.id), None)
    wolf = wildlife.spawn(quiet, "wolf", _open_spot(quiet, 5)[4])

    wildlife._bite(quiet, wolf, victim)
    act = friend.current_action
    assert act is not None and act.action == "hunt" and act.target_id == wolf.id
    assert stranger.current_action is None
    assert len(_events(quiet, "animal_event", "help")) == 1
    assert quiet.relationships[(victim.id, friend.id)].affinity >= 8

    # Otro mordisco no vuelve a avisar a quien ya está ayudando
    wildlife._bite(quiet, wolf, victim)
    assert len(_events(quiet, "animal_event", "help")) == 1

    # Contra un oso, un amigo desarmado no se juega la vida
    quiet.state.animals.clear()
    friend.current_action = victim.current_action = None
    bear = wildlife.spawn(quiet, "bear", _open_spot(quiet, 5)[4])
    wildlife._bite(quiet, bear, victim)
    assert friend.current_action is None


def test_boar_steps_aside_but_may_charge_once(
    quiet: SimulationEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    (villager,) = _scene(quiet, 1)
    boar = wildlife.spawn(quiet, "boar", _open_spot(quiet, 3)[2])
    monkeypatch.setattr(wildlife, "BOAR_CHARGE", 0.0)
    for _ in range(6):
        quiet.state.clock.tick += 1
        wildlife._advance_one(quiet, boar)
    assert villager.health == 100 and boar.state == "wandering"
    assert villager.position.distance_to(boar.position) > 2

    monkeypatch.setattr(wildlife, "BOAR_CHARGE", 1.0)
    boar.position = _open_spot(quiet, 3)[1]
    for _ in range(4):
        if villager.health < 100:
            break
        quiet.state.clock.tick += 1
        wildlife._advance_one(quiet, boar)
    assert villager.health < 100 and boar.state == "wandering" and boar.target_id is None


def test_ideas_and_model_know_the_new_pieces(quiet: SimulationEngine) -> None:
    a, b = _scene(quiet)
    wildlife.spawn(quiet, "deer", _open_spot(quiet, 5)[4])
    kinds = [s.kind for s in improvise.interpret(quiet, a, f"Cazar un ciervo y declararme a {b.name}")]
    assert kinds == ["hunt", "court"]
    norm = improvise.interpret(quiet, a, "Proponer una norma para que nadie pegue")
    assert norm[0].norm.trigger == "assault"
    assert wildlife.species_from("algo peligroso") is None
    actions = {x["action"] for x in quiet.build_decision_context(a.id).available_actions}
    assert {"attack", "hunt", "court"} <= actions and "heal" not in actions


# --- Persistencia, pausa y semilla ---------------------------------------


def test_saving_and_loading_in_the_middle_of_everything(
    quiet: SimulationEngine,
) -> None:
    a, b, c, d, e = _scene(quiet, 5)
    combat.knock_out(quiet, c, "de prueba")
    d.partner_id, e.partner_id = e.id, d.id
    boar = wildlife.spawn(quiet, "boar", _open_spot(quiet, 9)[8])
    _start(quiet, d, action="hunt", target_id=boar.id)
    _start(quiet, a, action="attack", target_id=b.id)
    quiet.step(auto_decide_with_rules=False)
    quiet.save()

    loaded = SimulationEngine(settings=quiet.settings, repository=quiet.repository)
    assert loaded.state.animals == quiet.state.animals
    for before, after in zip(quiet.state.villagers, loaded.state.villagers):
        for field in ("health", "recovering_until_tick", "partner_id", "current_action"):
            assert getattr(before, field) == getattr(after, field), field
    fighter = loaded.get_villager(a.id)
    _run(loaded, fighter)
    assert [e.metadata["phase"] for e in _events(loaded, "primitive", "attack")] == ["start", "end"]


def test_old_save_without_the_new_fields_loads(engine: SimulationEngine) -> None:
    path = engine.repository.db_path
    with sqlite3.connect(path) as conn:
        conn.execute("ALTER TABLE world_meta DROP COLUMN animals_json")
        conn.execute(
            "UPDATE villagers SET data_json = json_remove(data_json, '$.health',"
            " '$.recovering_until_tick', '$.partner_id', '$.partner_since_day')"
        )
    loaded = SimulationEngine(settings=engine.settings, repository=WorldRepository(path))
    assert loaded.state.animals == []
    assert all(v.health == 100 and v.partner_id is None for v in loaded.state.villagers)


def test_pause_freezes_animals_and_fights(quiet: SimulationEngine) -> None:
    a, b = _scene(quiet)
    wildlife.spawn(quiet, "rabbit", _open_spot(quiet, 9)[8])
    _start(quiet, a, action="attack", target_id=b.id)
    quiet.step(auto_decide_with_rules=False)
    quiet.pause()
    before = quiet.state.model_dump(include={"animals", "villagers"})
    for _ in range(20):
        quiet.step()
    assert quiet.state.model_dump(include={"animals", "villagers"}) == before


def test_same_seed_gives_the_same_story(tmp_path: Path) -> None:
    def story(name: str) -> tuple:
        engine = _engine(tmp_path / name, seed=7)
        for _ in range(DAY * 2):
            engine.step()
        return (
            [(a.species, a.position, a.health) for a in engine.state.animals],
            [(v.position, v.health, v.coins, v.partner_id, v.inventory) for v in engine.state.villagers],
        )

    assert story("a") == story("b")
