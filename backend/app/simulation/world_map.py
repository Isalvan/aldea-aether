"""Generación reproducible con semilla del mapa 2D de Aldea Aether (48x36)."""

from __future__ import annotations

import random

from app.schemas import (
    ConstructionProject,
    MapZone,
    Position,
    ResourceNode,
    TileType,
    WorldMap,
)

MAP_WIDTH = 48
MAP_HEIGHT = 36

WALKABLE_TILES: set[TileType] = {
    "grass",
    "path",
    "house",
    "work_zone",
    "plaza",
    "farm",
    "forest_resource",
    "tavern",
    "granary",
    "town_hall",
    "watchtower",
    "construction",
}


def is_walkable(world_map: WorldMap, x: int, y: int) -> bool:
    if x < 0 or y < 0 or x >= world_map.width or y >= world_map.height:
        return False
    return world_map.tiles[y][x] in WALKABLE_TILES


def find_nearest_walkable(world_map: WorldMap, target: Position) -> Position:
    if is_walkable(world_map, target.x, target.y):
        return target
    for radius in range(1, max(world_map.width, world_map.height)):
        for dx in range(-radius, radius + 1):
            for dy in range(-radius, radius + 1):
                if abs(dx) != radius and abs(dy) != radius:
                    continue
                nx, ny = target.x + dx, target.y + dy
                if is_walkable(world_map, nx, ny):
                    return Position(x=nx, y=ny)
    return Position(x=world_map.width // 2, y=world_map.height // 2)


def get_zone_by_id(world_map: WorldMap, zone_id: str) -> MapZone | None:
    for zone in world_map.zones:
        if zone.id == zone_id:
            return zone
    return None


def get_resource_node(world_map: WorldMap, node_id: str) -> ResourceNode | None:
    for node in world_map.resource_nodes:
        if node.id == node_id:
            return node
    return None


def _paint_rect(
    tiles: list[list[TileType]],
    x: int,
    y: int,
    w: int,
    h: int,
    tile: TileType,
) -> None:
    for ty in range(y, min(y + h, len(tiles))):
        for tx in range(x, min(x + w, len(tiles[0]))):
            tiles[ty][tx] = tile


def find_buildable_plot(
    world_map: WorldMap,
    width: int = 3,
    height: int = 2,
    prefer_near: Position | None = None,
) -> tuple[int, int] | None:
    """Encuentra una parcela de pradera vacía edificable (sin superponer zonas ni recursos)."""
    occupied: set[tuple[int, int]] = set()
    for z in world_map.zones:
        for tx in range(z.x - 1, z.x + z.width + 1):
            for ty in range(z.y - 1, z.y + z.height + 1):
                occupied.add((tx, ty))
    for n in world_map.resource_nodes:
        for dx in range(-1, 2):
            for dy in range(-1, 2):
                occupied.add((n.position.x + dx, n.position.y + dy))

    ref = prefer_near or Position(x=world_map.width // 2, y=world_map.height // 2)
    candidates: list[tuple[int, int, int]] = []
    for y in range(2, world_map.height - height - 2):
        for x in range(2, world_map.width - width - 2):
            ok = True
            for ty in range(y, y + height):
                for tx in range(x, x + width):
                    if world_map.tiles[ty][tx] != "grass" or (tx, ty) in occupied:
                        ok = False
                        break
                if not ok:
                    break
            if ok:
                cx, cy = x + width // 2, y + height // 2
                dist = abs(cx - ref.x) + abs(cy - ref.y)
                candidates.append((dist, x, y))

    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    _, bx, by = candidates[0]
    return bx, by


def materialize_building(world_map: WorldMap, project: ConstructionProject) -> MapZone:
    """Materializa un proyecto completado en tiles y zonas permanentes del mapa."""
    tile_type: TileType = project.building_type  # type: ignore[assignment]
    _paint_rect(
        world_map.tiles,
        project.x,
        project.y,
        project.width,
        project.height,
        tile_type,
    )
    zone = MapZone(
        id=f"built-{project.id}",
        name=project.name,
        zone_type=project.building_type,
        x=project.x,
        y=project.y,
        width=project.width,
        height=project.height,
    )
    world_map.zones.append(zone)
    return zone


def create_world_map(seed: int = 42) -> WorldMap:
    """Construye un mapa 2D determinista de 48x36 con amplias praderas edificables."""
    rng = random.Random(seed)
    tiles: list[list[TileType]] = [
        ["grass" for _ in range(MAP_WIDTH)] for _ in range(MAP_HEIGHT)
    ]

    # Estanque pintoresco al noreste y arroyo al suroeste (en los márgenes)
    _paint_rect(tiles, 40, 2, 6, 5, "water")
    _paint_rect(tiles, 2, 29, 5, 4, "water")

    # Plaza central (centro social en 21..26, 15..19)
    _paint_rect(tiles, 21, 15, 6, 5, "plaza")

    # Caminos principales (cruz + anillos hacia barrios, talleres y recursos)
    _paint_rect(tiles, 23, 6, 2, 24, "path")   # Norte-Sur
    _paint_rect(tiles, 9, 17, 30, 2, "path")   # Este-Oeste
    _paint_rect(tiles, 12, 10, 24, 1, "path")  # Camino norte
    _paint_rect(tiles, 12, 24, 24, 1, "path")  # Camino sur

    # Zonas del mapa (centradas dejando praderas edificables alrededor)
    zones: list[MapZone] = [
        MapZone(
            id="plaza-central",
            name="Plaza del Sol",
            zone_type="plaza",
            x=21,
            y=15,
            width=6,
            height=5,
        ),
        MapZone(
            id="work-carpentry",
            name="Taller de Carpintería",
            zone_type="work_zone",
            x=14,
            y=14,
            width=3,
            height=2,
        ),
        MapZone(
            id="work-smithy",
            name="Forja y Cantera",
            zone_type="work_zone",
            x=30,
            y=14,
            width=3,
            height=2,
        ),
        MapZone(
            id="work-market",
            name="Mercado y Botica",
            zone_type="work_zone",
            x=22,
            y=21,
            width=4,
            height=2,
        ),
        MapZone(
            id="farm-east",
            name="Huerto del Este",
            zone_type="food_source",
            x=34,
            y=19,
            width=5,
            height=4,
        ),
        MapZone(
            id="orchard-north",
            name="Manzanar del Norte",
            zone_type="food_source",
            x=28,
            y=6,
            width=5,
            height=3,
        ),
        MapZone(
            id="forest-west",
            name="Bosque de Pinos",
            zone_type="resource_source",
            x=6,
            y=12,
            width=5,
            height=5,
        ),
        MapZone(
            id="quarry-south",
            name="Cantera del Sur",
            zone_type="resource_source",
            x=33,
            y=26,
            width=5,
            height=3,
        ),
        MapZone(
            id="herbs-south",
            name="Jardín de Hierbas",
            zone_type="resource_source",
            x=13,
            y=26,
            width=4,
            height=3,
        ),
    ]

    # Pintar zonas de trabajo y recursos
    for z in zones:
        if z.zone_type == "work_zone":
            _paint_rect(tiles, z.x, z.y, z.width, z.height, "work_zone")
        elif z.zone_type == "food_source":
            _paint_rect(tiles, z.x, z.y, z.width, z.height, "farm")
        elif z.zone_type == "resource_source":
            _paint_rect(tiles, z.x, z.y, z.width, z.height, "forest_resource")

    # 10 casas (5 al norte, 5 al sur) con dueños villager-01 .. villager-10
    house_specs = [
        ("house-01", "Casa de Lucía", 11, 7, "villager-01"),
        ("house-02", "Casa de Mateo", 15, 7, "villager-02"),
        ("house-03", "Casa de Carmen", 19, 7, "villager-03"),
        ("house-04", "Casa de Diego", 28, 11, "villager-04"),
        ("house-05", "Casa de Sofía", 33, 11, "villager-05"),
        ("house-06", "Casa de Javier", 11, 20, "villager-06"),
        ("house-07", "Casa de Elena", 15, 20, "villager-07"),
        ("house-08", "Casa de Tomás", 19, 26, "villager-08"),
        ("house-09", "Casa de Clara", 26, 26, "villager-09"),
        ("house-10", "Casa de Andrés", 29, 20, "villager-10"),
    ]
    for hid, hname, hx, hy, owner_id in house_specs:
        _paint_rect(tiles, hx, hy, 2, 2, "house")
        zones.append(
            MapZone(
                id=hid,
                name=hname,
                zone_type="house",
                x=hx,
                y=hy,
                width=2,
                height=2,
                owner_id=owner_id,
            )
        )

    # Nodos de recursos accesibles
    resource_nodes: list[ResourceNode] = [
        ResourceNode(
            id="node-food-farm",
            name="Cosecha del Huerto",
            resource_type="food",
            position=Position(x=36, y=20),
            amount=18,
            max_amount=24,
            regen_rate=0.25,
        ),
        ResourceNode(
            id="node-food-orchard",
            name="Manzanos del Norte",
            resource_type="food",
            position=Position(x=30, y=7),
            amount=15,
            max_amount=20,
            regen_rate=0.20,
        ),
        ResourceNode(
            id="node-wood-forest",
            name="Pinos del Oeste",
            resource_type="wood",
            position=Position(x=8, y=14),
            amount=20,
            max_amount=25,
            regen_rate=0.15,
        ),
        ResourceNode(
            id="node-stone-quarry",
            name="Piedra de la Cantera",
            resource_type="stone",
            position=Position(x=35, y=27),
            amount=16,
            max_amount=20,
            regen_rate=0.10,
        ),
        ResourceNode(
            id="node-herbs-garden",
            name="Hierbas Silvestres",
            resource_type="herbs",
            position=Position(x=15, y=27),
            amount=14,
            max_amount=18,
            regen_rate=0.18,
        ),
    ]

    # Obstáculos decorativos solo en los bordes exteriores para dejar amplias parcelas edificables
    protected: set[tuple[int, int]] = set()
    for node in resource_nodes:
        for dx in range(-1, 2):
            for dy in range(-1, 2):
                protected.add((node.position.x + dx, node.position.y + dy))
    for z in zones:
        for tx in range(z.x - 1, z.x + z.width + 1):
            for ty in range(z.y - 1, z.y + z.height + 1):
                protected.add((tx, ty))

    for y in range(MAP_HEIGHT):
        for x in range(MAP_WIDTH):
            if tiles[y][x] != "grass" or (x, y) in protected:
                continue
            # Mantener amplios claros edificables cerca de la aldea (densidad baja de árboles/rocas)
            near_border = x < 4 or x >= MAP_WIDTH - 4 or y < 4 or y >= MAP_HEIGHT - 4
            tree_prob = 0.14 if near_border else 0.025
            rock_prob = 0.03 if near_border else 0.01
            roll = rng.random()
            if roll < tree_prob:
                tiles[y][x] = "tree"
            elif roll < tree_prob + rock_prob:
                tiles[y][x] = "rock"

    return WorldMap(
        width=MAP_WIDTH,
        height=MAP_HEIGHT,
        seed=seed,
        tiles=tiles,
        zones=zones,
        resource_nodes=resource_nodes,
    )
