"""Los animales no entran ni se pegan a lo construido."""

from __future__ import annotations

from app.config import Settings
from app.simulation import wildlife
from app.simulation.engine import SimulationEngine
from app.simulation.pathfinding import building_tiles
from app.schemas import Position


def _engine(seed: int = 1) -> SimulationEngine:
    return SimulationEngine(settings=Settings(inference_mode="demo"), repository=None, seed=seed)


def test_animals_keep_one_tile_away_from_buildings() -> None:
    engine = _engine()
    seen = 0
    while engine.state.clock.day < 8:
        project = engine.state.politics.active_construction
        engine.step()
        # Una obra recién empezada puede pillarles encima: tienen que irse
        if engine.state.politics.active_construction is not project:
            continue
        buildings = building_tiles(engine.state.world_map)
        for animal in engine.state.animals:
            seen += 1
            assert (animal.position.x, animal.position.y) not in buildings
    assert seen > 500


def test_an_animal_caught_by_a_building_walks_away() -> None:
    engine = _engine()
    home = next(z for z in engine.state.world_map.zones if z.zone_type == "house")
    animal = wildlife.spawn(engine, "bear", Position(x=home.x, y=home.y + home.height))
    for _ in range(12):
        wildlife._advance_one(engine, animal)
        engine.state.clock.tick += 1
        if (animal.position.x, animal.position.y) not in wildlife.off_limits(engine):
            break
    else:
        raise AssertionError("sigue pegado a la casa")
