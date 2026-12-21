"""Generación reproducible con semilla del mapa 2D de Aldea Aether (72x54).

El pueblo ocupa el centro, con el trazado de 48x36, y lo rodea un anillo de bosque."""

from __future__ import annotations

import heapq
import random
from collections.abc import Iterable

from app.schemas import (
    ConstructionProject,
    MapZone,
    Position,
    ResourceNode,
    TileType,
    Villager,
    WorldMap,
)

MAP_WIDTH = 72
MAP_HEIGHT = 54
# El pueblo de siempre, centrado dentro del mapa
TOWN_WIDTH = 48
TOWN_HEIGHT = 36
OFFSET_X = (MAP_WIDTH - TOWN_WIDTH) // 2
OFFSET_Y = (MAP_HEIGHT - TOWN_HEIGHT) // 2
# Filas del borde en las que no se construye
BUILD_MARGIN = 3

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


def occupied_by_places(world_map: WorldMap) -> set[tuple[int, int]]:
    """Zonas y recursos, con una casilla de respiro alrededor."""
    areas = [(z.x, z.y, z.width, z.height) for z in world_map.zones]
    areas += [(n.position.x, n.position.y, 1, 1) for n in world_map.resource_nodes]
    return {
        (tx, ty)
        for x, y, w, h in areas
        for tx in range(x - 1, x + w + 1)
        for ty in range(y - 1, y + h + 1)
    }


def find_buildable_plot(
    world_map: WorldMap,
    width: int = 3,
    height: int = 2,
    prefer_near: Position | None = None,
) -> tuple[int, int] | None:
    """Encuentra una parcela de pradera vacía edificable (sin superponer zonas ni recursos)."""
    occupied = occupied_by_places(world_map)
    plaza = get_zone_by_id(world_map, "plaza-central")
    # Solo sirven los claros a los que se llega andando
    reach = _reachable(world_map, (plaza.x, plaza.y)) if plaza else None

    ref = prefer_near or Position(x=world_map.width // 2, y=world_map.height // 2)
    candidates: list[tuple[int, int, int]] = []
    for y in range(BUILD_MARGIN, world_map.height - height - BUILD_MARGIN):
        for x in range(BUILD_MARGIN, world_map.width - width - BUILD_MARGIN):
            ok = True
            for ty in range(y, y + height):
                for tx in range(x, x + width):
                    if world_map.tiles[ty][tx] != "grass" or (tx, ty) in occupied:
                        ok = False
                        break
                if not ok:
                    break
            # La fachada sur es la entrada y debe quedar libre
            ok = ok and all(
                is_walkable(world_map, tx, y + height)
                and (reach is None or (tx, y + height) in reach)
                for tx in range(x, x + width)
            )
            if ok:
                cx, cy = x + width // 2, y + height // 2
                dist = abs(cx - ref.x) + abs(cy - ref.y)
                candidates.append((dist, x, y))

    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    _, bx, by = candidates[0]
    return bx, by


def _reachable(world_map: WorldMap, start: tuple[int, int]) -> set[tuple[int, int]]:
    seen = {start}
    pending = [start]
    while pending:
        x, y = pending.pop()
        for pos in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if pos not in seen and is_walkable(world_map, *pos):
                seen.add(pos)
                pending.append(pos)
    return seen


def place_scenery(
    world_map: WorldMap,
    villagers: Iterable[Villager] = (),
    project: ConstructionProject | None = None,
) -> None:
    """Fija la fuente y la arboleda como obstáculos reales.

    Depende solo de la semilla y de cada casilla, así que repetirla al cargar una
    partida antigua la actualiza y en una ya actualizada no cambia nada. Con el bosque
    ya fijado no se planta más: lo talado y lo derribado se quedan despejados.
    """
    tiles = world_map.tiles
    plaza = get_zone_by_id(world_map, "plaza-central")
    if plaza is not None:
        cx, cy = plaza.x + plaza.width // 2, plaza.y + plaza.height // 2
        _paint_rect(tiles, cx - 1, cy, 2, 2, "fountain")
    if world_map.initial_trees:
        return

    areas = [(z.x, z.y, z.width, z.height) for z in world_map.zones]
    areas += [(n.position.x, n.position.y, 1, 1) for n in world_map.resource_nodes]
    residents = [(v.position.x, v.position.y) for v in villagers]
    areas += [(x, y, 1, 1) for x, y in residents]
    if project is not None:
        areas.append((project.x, project.y, project.width, project.height))
    protected = {
        (tx, ty)
        for x, y, w, h in areas
        for tx in range(x - 1, x + w + 1)
        for ty in range(y - 1, y + h + 1)
    }

    before = [row[:] for row in tiles]
    for y in range(world_map.height):
        for x in range(world_map.width):
            if before[y][x] != "grass" or (x, y) in protected:
                continue
            # La copa ocupa las dos casillas de arriba: no debe tapar caminos ni casas
            if any(before[ty][x] not in ("grass", "tree") for ty in range(max(0, y - 2), y)):
                continue
            edge = min(x, y, world_map.width - 1 - x, world_map.height - 1 - y)
            density = 1.0 if edge == 0 else 0.5 if edge < 3 else 1 / 12
            if random.Random(f"{world_map.seed}:{x}:{y}").random() < density:
                tiles[y][x] = "tree"

    if plaza is None:
        return
    connected = _reachable(world_map, (plaza.x, plaza.y))
    must_reach = [(z.x, z.y) for z in world_map.zones]
    must_reach += [pos for pos in residents if is_walkable(world_map, *pos)]
    if not connected.issuperset(must_reach):
        for y, row in enumerate(before):
            tiles[y][:] = row
        return
    # Los claros cerrados por la arboleda también son bosque, nunca un destino
    for y in range(world_map.height):
        for x in range(world_map.width):
            if tiles[y][x] == "grass" and (x, y) not in connected:
                tiles[y][x] = "tree"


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
    world_map.revision += 1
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
    """Construye el mapa: el pueblo en el centro y el bosque alrededor."""
    world_map = create_town_map(seed)
    expand_map(world_map)
    return world_map


# Senderos que salen del pueblo hasta los bordes, en coordenadas del mapa grande
_TRAIL_ENDS = [(35, 0), (36, MAP_HEIGHT - 1), (0, 26), (MAP_WIDTH - 1, 27)]
# (id, nombre de la zona, tipo de zona, recurso, nombre del recurso, x, y)
_WILD = [
    ("wild-berries", "Claro de las Moras", "food_source", "food", "Moras silvestres", 4, 6),
    ("wild-herbs", "Hondonada Umbría", "resource_source", "herbs", "Hierbas del bosque", 63, 6),
    ("wild-stone", "Peñas del Bosque", "resource_source", "stone", "Piedra suelta", 5, 45),
]
_CLEARINGS = 7


def _carve(world_map: WorldMap, start: tuple[int, int], goal: tuple[int, int]) -> None:
    """Abre una senda hasta `goal` por donde menos árboles haya que quitar."""
    tiles = world_map.tiles
    best = {start: 0}
    came: dict[tuple[int, int], tuple[int, int]] = {}
    pending = [(0, start)]
    while pending:
        cost, current = heapq.heappop(pending)
        if current == goal:
            break
        if cost > best[current]:
            continue
        x, y = current
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if not (0 <= nx < world_map.width and 0 <= ny < world_map.height):
                continue
            tile = tiles[ny][nx]
            if tile in ("water", "fountain"):
                continue
            step = 6 if tile in ("tree", "rock") else 1
            if cost + step < best.get((nx, ny), 10**9):
                best[(nx, ny)] = cost + step
                came[(nx, ny)] = current
                heapq.heappush(pending, (cost + step, (nx, ny)))
    node = goal
    while node in came:
        x, y = node
        inside_town = (
            OFFSET_X <= x < OFFSET_X + TOWN_WIDTH and OFFSET_Y <= y < OFFSET_Y + TOWN_HEIGHT
        )
        if tiles[y][x] in ("tree", "rock") or (tiles[y][x] == "grass" and not inside_town):
            tiles[y][x] = "path"
        node = came[node]


def expand_map(world_map: WorldMap) -> None:
    """Rodea de bosque un mapa de 48x36, desplazando todo lo que contiene.

    Sirve igual para un mundo nuevo y para una partida antigua.
    """
    dx, dy = OFFSET_X, OFFSET_Y
    rng = random.Random(f"{world_map.seed}:bosque")
    tiles: list[list[TileType]] = [
        ["tree" for _ in range(MAP_WIDTH)] for _ in range(MAP_HEIGHT)
    ]
    ring = [
        (x, y)
        for y in range(MAP_HEIGHT)
        for x in range(MAP_WIDTH)
        if not (dx <= x < dx + TOWN_WIDTH and dy <= y < dy + TOWN_HEIGHT)
    ]
    for x, y in ring:
        if rng.random() < 0.04:
            tiles[y][x] = "rock"
    for y, row in enumerate(world_map.tiles):
        tiles[y + dy][dx : dx + TOWN_WIDTH] = row

    # Claros repartidos por el anillo, lejos de las filas del borde
    open_ring = [
        (x, y) for x, y in ring if 5 <= x < MAP_WIDTH - 5 and 4 <= y < MAP_HEIGHT - 4
    ]
    clearings: list[tuple[int, int]] = []
    for _ in range(200):
        cx, cy = rng.choice(open_ring)
        if any(abs(cx - x) + abs(cy - y) < 14 for x, y in clearings):
            continue
        clearings.append((cx, cy))
        rx, ry = rng.randint(2, 3), 2
        for x, y in ring:
            if ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1.1 and 3 <= y < MAP_HEIGHT - 3:
                tiles[y][x] = "grass"
        if len(clearings) == _CLEARINGS:
            break

    world_map.width, world_map.height, world_map.tiles = MAP_WIDTH, MAP_HEIGHT, tiles
    for zone in world_map.zones:
        zone.x += dx
        zone.y += dy
    for node in world_map.resource_nodes:
        node.position = Position(x=node.position.x + dx, y=node.position.y + dy)

    for zone_id, name, zone_type, resource, node_name, x, y in _WILD:
        _paint_rect(tiles, x - 1, y - 1, 3, 3, "farm" if resource == "food" else "forest_resource")
        world_map.zones.append(
            MapZone(id=zone_id, name=name, zone_type=zone_type, x=x - 1, y=y - 1, width=3, height=3)
        )
        world_map.resource_nodes.append(
            ResourceNode(
                id=f"node-{zone_id}", name=node_name, resource_type=resource,
                position=Position(x=x, y=y), amount=8, max_amount=10, regen_rate=0.08,
            )
        )

    plaza = get_zone_by_id(world_map, "plaza-central")
    if plaza is not None:
        hub = (plaza.x, plaza.y)
        goals = [*_TRAIL_ENDS, *((x, y) for *_, x, y in _WILD), *clearings]
        for goal in goals:
            _carve(world_map, hub, goal)

    world_map.initial_trees = sum(row.count("tree") for row in tiles)
    world_map.cleared = []
    world_map.revision += 1


def create_town_map(seed: int = 42) -> WorldMap:
    """El pueblo original de 48x36, determinista y con amplias praderas edificables."""
    rng = random.Random(seed)
    tiles: list[list[TileType]] = [
        ["grass" for _ in range(TOWN_WIDTH)] for _ in range(TOWN_HEIGHT)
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

    for y in range(TOWN_HEIGHT):
        for x in range(TOWN_WIDTH):
            if tiles[y][x] != "grass" or (x, y) in protected:
                continue
            # Mantener amplios claros edificables cerca de la aldea (densidad baja de árboles/rocas)
            near_border = x < 4 or x >= TOWN_WIDTH - 4 or y < 4 or y >= TOWN_HEIGHT - 4
            tree_prob = 0.14 if near_border else 0.025
            rock_prob = 0.03 if near_border else 0.01
            roll = rng.random()
            if roll < tree_prob:
                tiles[y][x] = "tree"
            elif roll < tree_prob + rock_prob:
                tiles[y][x] = "rock"

    world_map = WorldMap(
        width=TOWN_WIDTH,
        height=TOWN_HEIGHT,
        seed=seed,
        tiles=tiles,
        zones=zones,
        resource_nodes=resource_nodes,
    )
    place_scenery(world_map)
    return world_map
