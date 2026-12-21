"""Los habitantes rodean los edificios y entran por la fachada."""

import pytest

from app.schemas import Position
from app.simulation.pathfinding import OPEN_ZONES, find_path
from app.simulation.rules_decider import RuleBasedDecider
from app.simulation.villagers import create_initial_villagers
from app.simulation.world_map import create_world_map, is_walkable, place_scenery


def _inside(zone, pos):
    return (
        zone.x <= pos.x < zone.x + zone.width
        and zone.y <= pos.y < zone.y + zone.height
    )


@pytest.fixture
def world():
    return create_world_map(42)


def _buildings(world):
    return [z for z in world.zones if z.zone_type not in OPEN_ZONES]


def test_route_goes_around_a_building(world):
    for zone in _buildings(world):
        start = Position(x=zone.x - 1, y=zone.y)
        goal = Position(x=zone.x + zone.width, y=zone.y)
        path = find_path(world, start, goal)
        assert path and path[-1] == goal
        assert not any(_inside(z, p) for z in _buildings(world) for p in path)


def test_buildings_are_entered_and_left_through_the_front(world):
    plaza = Position(x=34, y=25)
    for zone in _buildings(world):
        for x in range(zone.x, zone.x + zone.width):
            for y in range(zone.y, zone.y + zone.height):
                room = Position(x=x, y=y)
                for start, goal in ((plaza, room), (room, plaza)):
                    path = [start, *find_path(world, start, goal)]
                    assert path[-1] == goal
                    for a, b in zip(path, path[1:]):
                        assert a.distance_to(b) == 1
                        if _inside(zone, a) != _inside(zone, b):
                            assert a.x == b.x
                            assert max(a.y, b.y) == zone.y + zone.height


def test_walled_front_does_not_trap_anyone(world):
    house = next(z for z in world.zones if z.id == "house-01")
    for x in range(house.x, house.x + house.width):
        world.tiles[house.y + house.height][x] = "tree"
    assert find_path(world, Position(x=house.x, y=house.y), Position(x=34, y=25))


@pytest.mark.parametrize("seed", [1, 42, 7, 2026, 987654])
def test_scenery_blocks_the_way_without_isolating_anything(seed):
    world = create_world_map(seed)
    tiles = [tile for row in world.tiles for tile in row]
    assert tiles.count("fountain") == 4 and tiles.count("tree") > 100
    path = find_path(world, Position(x=36, y=23), Position(x=36, y=29))
    assert path and all(world.tiles[p.y][p.x] not in ("fountain", "tree") for p in path)
    plaza = Position(x=33, y=24)
    for zone in world.zones:
        assert zone.id == "plaza-central" or find_path(world, plaza, zone.center)

    before = [row[:] for row in world.tiles]
    place_scenery(world)
    assert world.tiles == before


def test_scenery_updates_an_old_save_around_its_villagers(world):
    for row in world.tiles:
        row[:] = ["grass" if tile == "tree" else tile for tile in row]
    world.initial_trees = 0  # las partidas antiguas no tenían el bosque fijado
    villagers, _, _ = create_initial_villagers(world)
    villagers[0].position = Position(x=13, y=29)
    place_scenery(world, villagers)
    assert any("tree" in row for row in world.tiles)
    for villager in villagers:
        assert is_walkable(world, villager.position.x, villager.position.y)
        assert find_path(world, villager.position, Position(x=33, y=24))


def test_trade_offer_is_written_in_spanish(world):
    villagers, _, _ = create_initial_villagers(world)
    seller, buyer = villagers[:2]
    seller.inventory = {"wood": 5}
    buyer.inventory = {"stone": 5}
    offer = RuleBasedDecider(seed=1)._try_find_trade(seller, [buyer])
    assert offer is not None and offer.trade_give_resource == "wood"
    assert "1 de madera por 1 de piedra" in offer.speech
    assert "madera por piedra" in offer.intention
