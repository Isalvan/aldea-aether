"""Pruebas deterministas de la tala, la ampliación del mapa y los derribos."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.api.runtime import AppRuntime
from app.config import Settings
from app.persistence.repository import WorldRepository
from app.schemas import (
    ConstructionProject,
    Goal,
    Law,
    LLMDecision,
    NormRule,
    Position,
    Villager,
)
from app.simulation import engine as engine_module
from app.simulation import forestry, improvise, planning, wildlife
from app.simulation.engine import SimulationEngine
from app.simulation.improvise import new_step
from app.simulation.pathfinding import building_tiles, find_path
from app.simulation.world_map import (
    OFFSET_X,
    OFFSET_Y,
    _reachable,
    create_town_map,
    create_world_map,
    find_buildable_plot,
    is_walkable,
    materialize_building,
)


def _engine(tmp_path: Path, seed: int = 42) -> SimulationEngine:
    path = tmp_path / "world.db"
    settings = Settings(database_path=str(path), world_seed=seed, inference_mode="demo")
    return SimulationEngine(settings=settings, repository=WorldRepository(path), seed=seed)


@pytest.fixture(autouse=True)
def _no_arrivals(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wildlife, "_maybe_arrive", lambda _: None)


@pytest.fixture
def engine(tmp_path: Path) -> SimulationEngine:
    return _engine(tmp_path)


def _trees(engine: SimulationEngine) -> int:
    return sum(row.count("tree") for row in engine.state.world_map.tiles)


def _start(engine: SimulationEngine, villager: Villager, **decision: object) -> None:
    villager.current_action = None
    engine.apply_decision(villager.id, LLMDecision(**decision), source="ollama")


def _run(engine: SimulationEngine, *villagers: Villager, ticks: int = 80) -> None:
    for _ in range(ticks):
        if all(v.current_action is None for v in villagers):
            return
        engine.step(auto_decide_with_rules=False)
    pytest.fail("La acción no terminó")


def _fell(engine: SimulationEngine, villager: Villager) -> None:
    _start(engine, villager, action="fell_tree")
    assert villager.current_action.action == "fell_tree", villager.current_action.intention
    _run(engine, villager)


def _tavern(engine: SimulationEngine, kind: str = "tavern"):
    """Un edificio ya levantado cerca de la plaza."""
    plot = find_buildable_plot(engine.state.world_map)
    assert plot is not None
    project = ConstructionProject(
        id=f"proj-{len(engine.state.world_map.zones)}", building_type=kind, name="Taberna",
        x=plot[0], y=plot[1],
    )
    return materialize_building(engine.state.world_map, project)


def _beside(engine: SimulationEngine, zone, count: int) -> list[Position]:
    world = engine.state.world_map
    buildings = building_tiles(world)
    spots = [
        Position(x=x, y=y)
        for y in range(zone.y - 1, zone.y + zone.height + 1)
        for x in range(zone.x - 1, zone.x + zone.width + 1)
        if is_walkable(world, x, y) and (x, y) not in buildings
        and (zone.x <= x < zone.x + zone.width or zone.y <= y < zone.y + zone.height)
    ]
    assert len(spots) >= count
    return spots[:count]


def _scene(engine: SimulationEngine, zone, near: int) -> list[Villager]:
    """`near` vecinos pegados al edificio y el resto en un rincón lejano."""
    spots = _beside(engine, zone, near)
    for index, villager in enumerate(engine.state.villagers):
        villager.position = spots[index] if index < near else Position(x=index, y=0)
        villager.current_action = None
        villager.inventory = {}
    return engine.state.villagers


# --- Mapa ----------------------------------------------------------------


@pytest.mark.parametrize("seed", range(1, 21))
def test_every_zone_and_resource_can_be_reached(seed: int) -> None:
    world = create_world_map(seed)
    assert (world.width, world.height) == (72, 54)
    assert world.initial_trees == sum(row.count("tree") for row in world.tiles)
    plaza = Position(x=21 + OFFSET_X, y=15 + OFFSET_Y)
    for zone in world.zones:
        assert zone.id == "plaza-central" or find_path(world, plaza, zone.center), zone.id
    for node in world.resource_nodes:
        assert find_path(world, plaza, node.position), node.id
    assert create_world_map(seed) == world


# --- Talar -----------------------------------------------------------------


def test_felling_gives_exact_wood_and_opens_the_tile(engine: SimulationEngine) -> None:
    villager = engine.state.villagers[0]
    villager.inventory["wood"] = 1
    before, revision = _trees(engine), engine.state.world_map.revision
    _fell(engine, villager)
    world = engine.state.world_map
    assert villager.inventory["wood"] == 3
    assert _trees(engine) == before - 1
    assert world.revision > revision
    [(x, y)] = world.cleared
    assert world.tiles[y][x] == "grass"
    assert villager.position.distance_to(Position(x=x, y=y)) == 1


def test_tools_make_felling_faster(engine: SimulationEngine) -> None:
    villager = engine.state.villagers[0]
    _start(engine, villager, action="fell_tree")
    assert villager.current_action.duration_ticks == forestry.FELL_TICKS
    villager.inventory["tools"] = 1
    _start(engine, villager, action="fell_tree")
    assert villager.current_action.duration_ticks == forestry.FELL_TICKS_TOOLS


def test_daily_limit_holds_even_for_the_model(engine: SimulationEngine) -> None:
    villager = engine.state.villagers[0]
    for _ in range(forestry.FELL_PER_DAY):
        villager.needs.energy = 90
        _fell(engine, villager)
    _start(engine, villager, action="fell_tree")
    assert villager.current_action.source == "engine_fallback"
    assert "6 árboles" in villager.current_action.intention
    engine.state.clock.day += 1
    _start(engine, villager, action="fell_tree")
    assert villager.current_action.action == "fell_tree"


def test_two_finishing_at_once_cannot_pass_the_limit(engine: SimulationEngine) -> None:
    a, b = engine.state.villagers[:2]
    engine.state.world_map.felled_day = engine.state.clock.day
    engine.state.world_map.felled_today = 4
    _start(engine, a, action="fell_tree")
    _start(engine, b, action="fell_tree")
    assert a.current_action.target_id != b.current_action.target_id
    engine.state.world_map.felled_today = 5
    _run(engine, a, b)
    assert engine.state.world_map.felled_today == 6
    assert len(engine.state.world_map.cleared) == 1


def test_half_of_the_forest_is_never_touched(engine: SimulationEngine) -> None:
    world = engine.state.world_map
    villager = engine.state.villagers[0]
    a, b = engine.state.villagers[1:3]
    # Queda un único árbol por encima del mínimo
    world.initial_trees = 100
    world.cleared = [(0, 0)] * 49
    _start(engine, a, action="fell_tree")
    _start(engine, b, action="fell_tree")
    assert b.current_action.source == "engine_fallback"
    _run(engine, a)
    assert len(world.cleared) == 50 and forestry.forest_left(engine) == 0
    _start(engine, villager, action="fell_tree")
    assert "mitad del bosque" in villager.current_action.intention


def test_border_rows_are_never_felled(engine: SimulationEngine) -> None:
    world = engine.state.world_map
    edge = forestry.PROTECTED_BORDER
    for y in range(edge, world.height - edge):
        for x in range(edge, world.width - edge):
            if world.tiles[y][x] == "tree":
                world.tiles[y][x] = "grass"
    villager = engine.state.villagers[0]
    _start(engine, villager, action="fell_tree")
    assert villager.current_action.source == "engine_fallback"

    # Tampoco si la acción llegara a terminar apuntando a uno del borde
    world.tiles[10][2] = "tree"
    villager.position = Position(x=3, y=10)
    _start(engine, villager, action="wait")
    villager.current_action.action = "fell_tree"
    villager.current_action.target_id = "tree-2-10"
    assert forestry.finish_fell(engine, villager, villager.current_action).metadata["ok"] is False
    assert world.tiles[10][2] == "tree"


def test_felled_trees_are_not_replanted_on_load(tmp_path: Path) -> None:
    engine = _engine(tmp_path)
    villager = engine.state.villagers[0]
    for _ in range(3):
        _fell(engine, villager)
    zone = _tavern(engine)
    for x in range(zone.x, zone.x + zone.width):
        engine.state.world_map.tiles[zone.y][x] = "grass"
    engine.state.world_map.zones.remove(zone)
    engine.save()
    before = engine.state.world_map.model_copy(deep=True)
    restored = _engine(tmp_path).state.world_map
    assert restored.tiles == before.tiles
    assert restored.cleared == before.cleared
    assert (restored.initial_trees, restored.felled_today) == (before.initial_trees, 3)


def test_paused_world_does_not_fell_or_demolish(engine: SimulationEngine) -> None:
    villager = engine.state.villagers[0]
    _start(engine, villager, action="fell_tree")
    engine.pause()
    before, wood = _trees(engine), villager.inventory.get("wood", 0)
    for _ in range(40):
        engine.step()
    assert _trees(engine) == before and villager.inventory.get("wood", 0) == wood
    assert engine.apply_decision(villager.id, LLMDecision(action="fell_tree")) is None


def test_a_goal_clears_land_and_counts_each_tree(engine: SimulationEngine) -> None:
    villager = engine.state.villagers[0]
    step = new_step("fell_tree", amount=2)
    villager.current_goal = Goal(id="g1", title="Abrir un claro", steps=[step])
    for _ in range(2):
        villager.decision_source = "rules_demo"
        villager.needs.hunger = villager.needs.energy = 90
        planning.advance_plan(engine, villager)
        _run(engine, villager)
    assert len(engine.state.world_map.cleared) == 2
    assert villager.current_goal is None and villager.past_goals[-1].status == "completed"


def test_ideas_in_words_become_felling_and_demolishing(engine: SimulationEngine) -> None:
    villager = engine.state.villagers[0]
    zone = _tavern(engine)
    assert [s.kind for s in improvise.interpret(engine, villager, "Talar árboles")] == ["fell_tree"]
    [step] = improvise.interpret(engine, villager, "Derribar la taberna")
    assert (step.kind, step.target_id) == ("demolish", zone.id)


# --- Migración ------------------------------------------------------------


def test_old_save_is_widened_once_with_everything_in_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(engine_module, "create_world_map", create_town_map)
        old = _engine(tmp_path)
    assert old.state.world_map.width == 48
    walker, builder = old.state.villagers[:2]
    _start(old, walker, action="walk", target_id="farm-east")
    builder.inventory["wood"] = 5
    _start(old, builder, action="build", building_type="tavern")
    animal = wildlife.spawn(old, "deer", Position(x=20, y=17))
    old.save()
    was = old.state.model_copy(deep=True)

    engine = _engine(tmp_path)
    world = engine.state.world_map

    def moved(pos: Position) -> Position:
        return Position(x=pos.x + OFFSET_X, y=pos.y + OFFSET_Y)

    assert (world.width, world.height) == (72, 54)
    for before, after in zip(was.villagers, engine.state.villagers):
        assert after.position == moved(before.position)
        assert after.home_position == moved(before.home_position)
        if before.current_action:
            assert after.current_action.path == [moved(p) for p in before.current_action.path]
            assert after.current_action.target_position == moved(
                before.current_action.target_position
            )
    project, previous = engine.state.politics.active_construction, was.politics.active_construction
    assert (project.x, project.y) == (previous.x + OFFSET_X, previous.y + OFFSET_Y)
    assert world.tiles[project.y][project.x] == "construction"
    assert engine.state.animals[0].position == moved(animal.position)
    for zone in was.world_map.zones:
        now = next(z for z in world.zones if z.id == zone.id)
        assert (now.x, now.y) == (zone.x + OFFSET_X, zone.y + OFFSET_Y)
    assert [e.description for e in engine.events] == [e.description for e in old.events]

    again = _engine(tmp_path)
    assert again.state.world_map == world
    assert [v.position for v in again.state.villagers] == [v.position for v in engine.state.villagers]
    # La obra y el paseo siguen su curso en el mapa nuevo
    _run(again, *again.state.villagers[:2])


# --- Demoler ----------------------------------------------------------------


def test_demolition_work_persists_and_splits_half_the_materials(tmp_path: Path) -> None:
    engine = _engine(tmp_path)
    zone = _tavern(engine)
    a, b = _scene(engine, zone, 2)[:2]
    _start(engine, a, action="demolish", target_id=zone.id)
    for _ in range(5):
        engine.step(auto_decide_with_rules=False)
    a.current_action = None
    engine.save()

    engine = _engine(tmp_path)
    zone = next(z for z in engine.state.world_map.zones if z.id == zone.id)
    assert zone.demolition_work == 5
    a, b = engine.state.villagers[:2]
    _start(engine, a, action="demolish", target_id=zone.id)
    _start(engine, b, action="demolish", target_id=zone.id)
    revision = engine.state.world_map.revision
    ticks = 0
    while any(z.id == zone.id for z in engine.state.world_map.zones):
        engine.step(auto_decide_with_rules=False)
        ticks += 1
    assert ticks == 4  # 7 golpes que faltaban entre dos
    assert engine.state.world_map.revision > revision
    assert a.current_action is None and b.current_action is None
    # Taberna: 4 de madera y 2 de piedra; vuelve la mitad
    assert a.inventory.get("wood", 0) + b.inventory.get("wood", 0) == 2
    assert a.inventory.get("stone", 0) + b.inventory.get("stone", 0) == 1
    for x in range(zone.x, zone.x + zone.width):
        assert engine.state.world_map.tiles[zone.y][x] == "grass"


def test_unfinished_work_returns_half_of_what_was_given(engine: SimulationEngine) -> None:
    builder = engine.state.villagers[0]
    builder.inventory = {"wood": 2}
    _start(engine, builder, action="build", building_type="town_hall")
    _run(engine, builder)
    project = engine.state.politics.active_construction
    assert project.wood_have == 2
    a = _scene(engine, project, 1)[0]
    _start(engine, a, action="demolish", target_id=project.id)
    _run(engine, a)
    assert engine.state.politics.active_construction is None
    assert a.inventory.get("wood") == 1
    assert engine.state.world_map.tiles[project.y][project.x] == "grass"


@pytest.mark.parametrize(
    "zone_id", ["plaza-central", "work-smithy", "farm-east", "wild-stone", "house-01", "nada"]
)
def test_protected_places_are_refused_with_a_reason(engine: SimulationEngine, zone_id: str) -> None:
    villager = engine.state.villagers[0]
    _start(engine, villager, action="demolish", target_id=zone_id)
    assert villager.current_action.source == "engine_fallback"
    assert "derrib" in villager.current_action.intention or "toca" in villager.current_action.intention \
        or "dueño" in villager.current_action.intention


def _demolish(engine: SimulationEngine, villager: Villager, zone) -> None:
    _start(engine, villager, action="demolish", target_id=zone.id)
    _run(engine, villager)


def _vandalism_law(engine: SimulationEngine) -> None:
    engine.state.politics.laws.append(
        Law(
            id="law-v", title="Lo construido se respeta", description="", kind="norm",
            enacted_day=1, norm=NormRule(trigger="vandalism", effect="fine", amount=3),
        )
    )


def test_vandalism_with_witnesses_costs_coins_and_trust(engine: SimulationEngine) -> None:
    _vandalism_law(engine)
    zone = _tavern(engine)
    vandal, witness = _scene(engine, zone, 2)[:2]
    coins, fund = vandal.coins, engine.state.society.treasury
    _demolish(engine, vandal, zone)
    assert vandal.coins == coins - 3 and engine.state.society.treasury == fund + 3
    incident = engine.state.society.incidents[-1]
    assert incident.trigger == "vandalism" and witness.id in incident.witnesses
    assert engine.relationships[(witness.id, vandal.id)].affinity < 0
    assert any(m.about_id == vandal.id and m.valence < 0 for m in engine.memories[witness.id])


def test_vandalism_nobody_saw_has_no_consequences(engine: SimulationEngine) -> None:
    _vandalism_law(engine)
    zone = _tavern(engine)
    vandal = _scene(engine, zone, 1)[0]
    coins = vandal.coins
    _demolish(engine, vandal, zone)
    assert vandal.coins == coins
    incident = engine.state.society.incidents[-1]
    assert incident.outcome == "nadie lo vio" and not incident.witnesses


def test_the_mayor_may_demolish(engine: SimulationEngine) -> None:
    _vandalism_law(engine)
    zone = _tavern(engine)
    mayor = _scene(engine, zone, 2)[0]
    engine.state.politics.mayor_id = mayor.id
    _demolish(engine, mayor, zone)
    assert not engine.state.society.incidents


@pytest.mark.parametrize("action", ["decree", "propose_law"])
def test_a_construction_law_can_order_a_demolition(engine: SimulationEngine, action: str) -> None:
    zone = _tavern(engine)
    people = engine.state.villagers
    engine.state.politics.mayor_id = people[0].id
    _start(engine, people[0], action=action, law_kind="construction", target_id=zone.id)
    _run(engine, people[0])
    if action == "propose_law":
        assert not forestry.is_approved(engine, zone.id)
        proposal = engine.state.politics.proposals[-1]
        assert proposal.demolish_id == zone.id
        for voter in people[1:5]:
            _start(engine, voter, action="vote", target_id=proposal.id)
            _run(engine, voter)
    assert forestry.is_approved(engine, zone.id)
    assert engine.state.politics.active_construction is None
    worker = _scene(engine, zone, 2)[1]
    engine.state.politics.mayor_id = None
    _demolish(engine, worker, zone)
    assert not engine.state.society.incidents


def test_demolishing_releases_whoever_was_going_there(engine: SimulationEngine) -> None:
    zone = _tavern(engine, "work_zone")
    vandal, worker = _scene(engine, zone, 2)[:2]
    _start(engine, worker, action="work", target_id=zone.id)
    worker.current_action.remaining_ticks = 99
    _demolish(engine, vandal, zone)
    assert worker.current_action is None


async def _broadcasts(tmp_path: Path) -> list[bool]:
    import asyncio

    path = tmp_path / "world.db"
    runtime = AppRuntime(
        Settings(database_path=str(path), inference_mode="demo"), start_background_loop=False
    )
    sent: list[bool] = []

    class Spectator:
        async def accept(self): ...
        async def send_text(self, text): ...
        async def close(self, code=1000): ...

    # Sin nadie mirando no se calcula ningún delta
    await runtime.ws_manager.connect(Spectator())
    await asyncio.sleep(0)

    async def capture(message):
        sent.append("world_map" in message.payload)

    runtime.ws_manager.broadcast = capture
    await runtime.broadcast_tick_update([])
    # Se construye y se derriba a la vez: igual número de zonas, mapa distinto
    zone = _tavern(runtime.engine)
    runtime.engine.state.world_map.zones.remove(zone)
    await runtime.broadcast_tick_update([])
    await runtime.broadcast_tick_update([])
    await runtime.ws_manager.close_all()
    return sent


def test_the_map_is_sent_when_its_revision_changes(tmp_path: Path) -> None:
    import asyncio

    assert asyncio.run(_broadcasts(tmp_path)) == [False, True, False]


def test_new_clearings_can_be_built_on(engine: SimulationEngine) -> None:
    world = engine.state.world_map
    reach = _reachable(world, (21 + OFFSET_X, 15 + OFFSET_Y))
    plot = find_buildable_plot(world, prefer_near=Position(x=4, y=6))
    assert plot is not None and (plot[0], plot[1] + 2) in reach
