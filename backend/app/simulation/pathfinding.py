"""Búsqueda de rutas A* sobre el mapa 2D de casillas."""

from __future__ import annotations

import heapq

from app.schemas import MapZone, Position, WorldMap
from app.simulation.world_map import find_nearest_walkable, is_walkable


OPEN_ZONES = {"plaza", "food_source", "resource_source"}


def building_tiles(world_map: WorldMap) -> dict[tuple[int, int], MapZone]:
    return {
        (x, y): zone
        for zone in world_map.zones
        if zone.zone_type not in OPEN_ZONES
        for y in range(zone.y, zone.y + zone.height)
        for x in range(zone.x, zone.x + zone.width)
    }


def _can_step(
    buildings: dict[tuple[int, int], MapZone],
    allowed: set[str],
    current: tuple[int, int],
    neighbor: tuple[int, int],
) -> bool:
    """Los edificios solo se pisan si son origen o destino, y se cruzan por la fachada sur."""
    inside, entering = buildings.get(current), buildings.get(neighbor)
    if entering is not None and entering.id not in allowed:
        return False
    if inside is entering:
        return True
    if inside is not None and neighbor != (current[0], inside.y + inside.height):
        return False
    return entering is None or current == (neighbor[0], entering.y + entering.height)


def find_path(
    world_map: WorldMap,
    start: Position,
    goal: Position,
    max_expansions: int = 4500,  # sobra para todo lo transitable del mapa
    blocked: set[tuple[int, int]] | None = None,
) -> list[Position]:
    """Ruta sin incluir start, o []. Rodea los edificios ajenos al trayecto."""
    path = _search(world_map, start, goal, max_expansions, blocked, building_tiles(world_map))
    if not path and not blocked:
        # Una fachada tapiada por árboles o agua no debe dejar a nadie encerrado.
        path = _search(world_map, start, goal, max_expansions, blocked, {})
    return path


def _search(
    world_map: WorldMap,
    start: Position,
    goal: Position,
    max_expansions: int,
    blocked: set[tuple[int, int]] | None,
    buildings: dict[tuple[int, int], MapZone],
) -> list[Position]:
    """Devuelve la secuencia de casillas (sin incluir start, incluyendo goal) o []."""
    if start == goal:
        return []

    blocked_set = blocked or set()
    resolved_goal = goal
    if not is_walkable(world_map, goal.x, goal.y):
        resolved_goal = find_nearest_walkable(world_map, goal)
        if start == resolved_goal:
            return []

    start_key = (start.x, start.y)
    goal_key = (resolved_goal.x, resolved_goal.y)
    if goal_key in blocked_set:
        return []
    allowed = {buildings[key].id for key in (start_key, goal_key) if key in buildings}

    open_heap: list[tuple[int, int, tuple[int, int]]] = []
    heapq.heappush(open_heap, (start.distance_to(resolved_goal), 0, start_key))

    came_from: dict[tuple[int, int], tuple[int, int]] = {}
    g_score: dict[tuple[int, int], int] = {start_key: 0}
    closed: set[tuple[int, int]] = set()
    expansions = 0

    while open_heap and expansions < max_expansions:
        _, current_g, current = heapq.heappop(open_heap)
        if current in closed:
            continue
        if current == goal_key:
            path: list[Position] = []
            node = current
            while node != start_key:
                path.append(Position(x=node[0], y=node[1]))
                node = came_from[node]
            path.reverse()
            return path

        closed.add(current)
        expansions += 1
        cx, cy = current

        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = cx + dx, cy + dy
            neighbor = (nx, ny)
            if (
                neighbor in closed
                or neighbor in blocked_set
                or not is_walkable(world_map, nx, ny)
                or not _can_step(buildings, allowed, current, neighbor)
            ):
                continue
            tentative_g = current_g + 1
            if tentative_g < g_score.get(neighbor, 10**9):
                came_from[neighbor] = current
                g_score[neighbor] = tentative_g
                h = abs(nx - goal_key[0]) + abs(ny - goal_key[1])
                heapq.heappush(open_heap, (tentative_g + h, tentative_g, neighbor))

    return []
