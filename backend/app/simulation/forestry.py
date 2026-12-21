"""Talar árboles para abrir sitio y demoler lo que han levantado los vecinos.

El motor elige el árbol, comprueba los límites del bosque al empezar y al terminar, y
reparte lo que se recupera de un derribo.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from app.schemas import (
    ActiveAction,
    ConstructionProject,
    DecisionSource,
    LLMDecision,
    MapZone,
    Position,
    Villager,
    WorldEvent,
    WorldMap,
)
from app.simulation import construction, relationships, society
from app.simulation.limits import _clamp
from app.simulation.pathfinding import building_tiles, find_path
from app.simulation.world_map import (
    _reachable,
    find_buildable_plot,
    get_zone_by_id,
    is_walkable,
    occupied_by_places,
)

if TYPE_CHECKING:
    from app.simulation.engine import SimulationEngine

# Límites del bosque, para toda la aldea
FELL_PER_DAY = 6
FOREST_MIN_RATIO = 0.5  # parte de los árboles iniciales que nunca se toca
PROTECTED_BORDER = 3  # filas del borde del mapa que nunca se talan

FELL_TICKS = 6
FELL_TICKS_TOOLS = 4
FELL_WOOD = 2
FELL_ENERGY = 4.0

DEMOLISH_WORK = 12  # ticks de trabajo entre todos
DEMOLISH_ENERGY = 0.5  # por tick
DEMOLISH_PATIENCE = 60
MAX_REPOSITIONS = 3
VANDALISM_SIGHT = 6

_ORTHOGONAL = ((1, 0), (-1, 0), (0, 1), (0, -1))


class Site(NamedTuple):
    """Algo que se puede derribar: un edificio hecho o la obra a medias."""

    id: str
    name: str
    building_type: str
    x: int
    y: int
    width: int
    height: int
    data: MapZone | ConstructionProject

    def distance(self, pos: Position) -> int:
        dx = max(self.x - pos.x, 0, pos.x - (self.x + self.width - 1))
        dy = max(self.y - pos.y, 0, pos.y - (self.y + self.height - 1))
        return dx + dy


# ----------------------------------------------------------------------
# Talar
# ----------------------------------------------------------------------


def _new_day(engine: SimulationEngine) -> None:
    world = engine.state.world_map
    if world.felled_day != engine.state.clock.day:
        world.felled_day = engine.state.clock.day
        world.felled_today = 0


def _pending_fells(engine: SimulationEngine, villager_id: str | None) -> list[str]:
    return [
        v.current_action.target_id
        for v in engine.state.villagers
        if v.id != villager_id
        and v.current_action is not None
        and v.current_action.action == "fell_tree"
    ]


def forest_left(engine: SimulationEngine) -> int:
    """Árboles que aún se pueden talar antes de llegar al mínimo del bosque."""
    world = engine.state.world_map
    keep = -int(-world.initial_trees * FOREST_MIN_RATIO // 1)
    return max(0, world.initial_trees - len(world.cleared) - keep)


def felled_today(engine: SimulationEngine) -> int:
    world = engine.state.world_map
    return world.felled_today if world.felled_day == engine.state.clock.day else 0


def fell_block(
    engine: SimulationEngine, villager_id: str | None = None, pending: bool = True
) -> str | None:
    """Motivo por el que ahora no se puede talar, o None."""
    # Al empezar cuentan también los que ya están con el hacha
    others = len(_pending_fells(engine, villager_id)) if pending else 0
    if forest_left(engine) - others <= 0:
        return "No se puede talar más: hay que conservar la mitad del bosque."
    if felled_today(engine) + others >= FELL_PER_DAY:
        return f"Hoy ya se han talado los {FELL_PER_DAY} árboles permitidos en la aldea."
    return None


def _fellable(world: WorldMap, x: int, y: int) -> bool:
    return (
        PROTECTED_BORDER <= x < world.width - PROTECTED_BORDER
        and PROTECTED_BORDER <= y < world.height - PROTECTED_BORDER
        and world.tiles[y][x] == "tree"
    )


def _town_center(world: WorldMap) -> Position:
    plaza = get_zone_by_id(world, "plaza-central")
    return plaza.center if plaza else Position(x=world.width // 2, y=world.height // 2)


def _plot_trees(
    world: WorldMap, reachable_trees: set[tuple[int, int]], width: int = 3, height: int = 2
) -> set[tuple[int, int]]:
    """Árboles que estorban en la parcela que antes se puede despejar."""
    occupied = occupied_by_places(world)
    center = _town_center(world)
    edge = PROTECTED_BORDER
    plots: list[tuple[int, int, list[tuple[int, int]]]] = []
    for y in range(edge, world.height - edge - height):
        for x in range(edge, world.width - edge - width):
            trees: list[tuple[int, int]] = []
            for ty in range(y, y + height + 1):
                front = ty == y + height
                for tx in range(x, x + width):
                    tile = world.tiles[ty][tx]
                    if tile == "tree":
                        trees.append((tx, ty))
                    elif front and not is_walkable(world, tx, ty):
                        break
                    elif not front and (tile != "grass" or (tx, ty) in occupied):
                        break
                else:
                    continue
                break
            else:
                if trees:
                    distance = abs(x - center.x) + abs(y - center.y)
                    plots.append((len(trees) * 4 + distance, distance, trees))
    for _, _, trees in sorted(plots, key=lambda item: item[:2]):
        found = reachable_trees.intersection(trees)
        if found:
            return found
    return set()


def _stands(
    world: WorldMap, tree: tuple[int, int], reach: set[tuple[int, int]], avoid: set
) -> list[Position]:
    x, y = tree
    return [
        Position(x=x + dx, y=y + dy)
        for dx, dy in _ORTHOGONAL
        if (x + dx, y + dy) in reach and (x + dx, y + dy) not in avoid
    ]


def _choose_tree(
    engine: SimulationEngine, villager: Villager
) -> tuple[tuple[int, int], Position, list[Position]] | None:
    """El árbol de la linde que mejor amplía el pueblo: cercano y junto a lo ya abierto."""
    world = engine.state.world_map
    center = _town_center(world)
    buildings = set(building_tiles(world))
    reach = _reachable(world, (center.x, center.y)) - buildings
    taken = set(_pending_fells(engine, villager.id))
    trees: set[tuple[int, int]] = set()
    for x, y in reach:
        for dx, dy in _ORTHOGONAL:
            tx, ty = x + dx, y + dy
            if _fellable(world, tx, ty) and f"tree-{tx}-{ty}" not in taken:
                trees.add((tx, ty))
    if not trees:
        return None
    if find_buildable_plot(world) is None:
        trees = _plot_trees(world, trees) or trees

    cleared = set(world.cleared)

    def score(tree: tuple[int, int]) -> tuple[float, int, int]:
        x, y = tree
        around = [
            (x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy
        ]
        felled = sum(p in cleared for p in around)
        open_ground = sum(p in reach for p in around)
        value = (
            abs(x - center.x) + abs(y - center.y)
            - 3 * felled - 0.3 * open_ground
            + 0.1 * (abs(x - villager.position.x) + abs(y - villager.position.y))
        )
        return (value, y, x)

    avoid = engine._occupied_tiles(villager.id) | engine._reserved_tiles(villager.id)
    for tree in sorted(trees, key=score)[:8]:
        for stand in sorted(
            _stands(world, tree, reach, avoid), key=villager.position.distance_to
        ):
            path = find_path(world, villager.position, stand)
            if path or stand == villager.position:
                return tree, stand, path
    return None


def _build_fell(engine, villager, decision, source, fallback) -> ActiveAction:
    _new_day(engine)
    blocked = fell_block(engine, villager.id)
    if blocked:
        return fallback(blocked)
    choice = _choose_tree(engine, villager)
    if choice is None:
        return fallback("No veo ningún árbol al que pueda llegar.")
    (x, y), stand, path = choice
    duration = FELL_TICKS_TOOLS if villager.inventory.get("tools", 0) else FELL_TICKS
    return ActiveAction(
        action="fell_tree",
        target_id=f"tree-{x}-{y}",
        target_position=stand,
        path=path,
        started_tick=engine.state.clock.tick,
        duration_ticks=duration,
        remaining_ticks=duration,
        intention=decision.intention or "Talar un árbol para ganarle sitio al bosque.",
        source=source,
    )


def _tree_of(act: ActiveAction) -> Position:
    _, x, y = str(act.target_id).split("-")
    return Position(x=int(x), y=int(y))


def reposition(engine: SimulationEngine, villager: Villager, act: ActiveAction) -> bool:
    """Si ha acabado lejos del árbol (camino ocupado), busca otra casilla contigua."""
    tree = _tree_of(act)
    if villager.position.distance_to(tree) == 1 or act.chases >= MAX_REPOSITIONS:
        return False
    world = engine.state.world_map
    reach = _reachable(world, (villager.position.x, villager.position.y))
    avoid = engine._occupied_tiles(villager.id) | set(building_tiles(world))
    for stand in _stands(world, (tree.x, tree.y), reach, avoid):
        path = find_path(world, villager.position, stand)
        if path:
            act.chases += 1
            act.target_position, act.path = stand, path
            return True
    return False


def finish_fell(
    engine: SimulationEngine, villager: Villager, act: ActiveAction
) -> WorldEvent:
    _new_day(engine)
    world = engine.state.world_map
    tree = _tree_of(act)
    problem = fell_block(engine, villager.id, pending=False)
    if problem is None:
        if not _fellable(world, tree.x, tree.y):
            problem = "Ese árbol ya no está."
        elif villager.position.distance_to(tree) != 1:
            problem = "No llegó hasta el árbol."
    if problem:
        villager.current_activity = "Se quedó sin talar"
        return engine._record_event(
            "action", villager.id, act.target_id,
            f"{villager.name} no taló nada. {problem}",
            metadata={"primitive": "fell_tree", "ok": False},
        )
    world.tiles[tree.y][tree.x] = "grass"
    world.cleared.append((tree.x, tree.y))
    world.felled_today += 1
    world.revision += 1
    villager.inventory["wood"] = villager.inventory.get("wood", 0) + FELL_WOOD
    villager.needs.energy = round(_clamp(villager.needs.energy - FELL_ENERGY), 2)
    villager.current_activity = "Taló un árbol"
    desc = f"{villager.name} taló un árbol y sacó {FELL_WOOD} de madera."
    engine._add_memory(villager.id, [villager.id], 3, desc)
    return engine._record_event(
        "action", villager.id, act.target_id, desc,
        metadata={
            "primitive": "fell_tree", "ok": True, "wood": FELL_WOOD,
            "x": tree.x, "y": tree.y,
        },
    )


# ----------------------------------------------------------------------
# Demoler
# ----------------------------------------------------------------------


def find_site(engine: SimulationEngine, reference: str | None) -> Site | None:
    """El edificio demolible con ese ID, o la obra sin terminar."""
    project = engine.state.politics.active_construction
    if (
        project is not None and not project.completed
        and reference in (project.id, f"built-{project.id}")
    ):
        return Site(
            f"built-{project.id}", f"la obra de {project.name}", project.building_type,
            project.x, project.y, project.width, project.height, project,
        )
    zone = get_zone_by_id(engine.state.world_map, reference) if reference else None
    if zone is None or not zone.id.startswith("built-") or zone.owner_id is not None:
        return None
    return Site(
        zone.id, zone.name, zone.zone_type, zone.x, zone.y, zone.width, zone.height, zone
    )


def refusal_reason(engine: SimulationEngine, reference: str | None) -> str:
    """Por qué no se puede derribar."""
    zone = get_zone_by_id(engine.state.world_map, reference) if reference else None
    if zone is None:
        return "No hay ningún edificio así que derribar."
    if zone.zone_type == "plaza":
        return "La plaza es de todos y no se derriba."
    if zone.zone_type in ("food_source", "resource_source"):
        return f"{zone.name} es una fuente de recursos y no se toca."
    if zone.owner_id is not None:
        return f"{zone.name} tiene dueño."
    return f"{zone.name} estaba antes que nosotros y no se derriba."


def demolishable(engine: SimulationEngine) -> list[Site]:
    refs = [z.id for z in engine.state.world_map.zones if z.id.startswith("built-")]
    project = engine.state.politics.active_construction
    if project is not None:
        refs.append(project.id)
    return [site for ref in refs if (site := find_site(engine, ref)) is not None]


def is_approved(engine: SimulationEngine, site_id: str) -> bool:
    return any(
        law.active and law.demolish_id == site_id for law in engine.state.politics.laws
    )


def _around(
    engine: SimulationEngine, villager: Villager, site: Site
) -> tuple[Position, list[Position]] | None:
    """Casilla libre pegada al edificio y el camino hasta ella."""
    world = engine.state.world_map
    if site.distance(villager.position) == 1:
        return villager.position, []
    buildings = building_tiles(world)
    taken = engine._occupied_tiles(villager.id) | engine._reserved_tiles(villager.id)
    ring = [
        Position(x=x, y=y)
        for y in range(site.y - 1, site.y + site.height + 1)
        for x in range(site.x - 1, site.x + site.width + 1)
        if is_walkable(world, x, y) and (x, y) not in buildings and (x, y) not in taken
    ]
    for stand in sorted(
        (p for p in ring if site.distance(p) == 1), key=villager.position.distance_to
    ):
        path = find_path(world, villager.position, stand)
        if path:
            return stand, path
    return None


def _build_demolish(engine, villager, decision, source, fallback) -> ActiveAction:
    site = find_site(engine, decision.target_id)
    if site is None:
        return fallback(refusal_reason(engine, decision.target_id))
    spot = _around(engine, villager, site)
    if spot is None:
        return fallback(f"No encontré camino hasta {site.name}.")
    stand, path = spot
    return ActiveAction(
        action="demolish",
        target_id=site.id,
        target_position=stand,
        path=path,
        started_tick=engine.state.clock.tick,
        duration_ticks=DEMOLISH_WORK,
        remaining_ticks=max(1, DEMOLISH_WORK - site.data.demolition_work),
        intention=decision.intention or f"Derribar {site.name}.",
        source=source,
    )


def advance_demolish(engine: SimulationEngine, villager: Villager, act: ActiveAction) -> bool:
    """Camina hasta el edificio y suma un golpe de trabajo por tick. True al acabar."""
    site = find_site(engine, act.target_id)
    if site is None or engine.state.clock.tick - act.started_tick > DEMOLISH_PATIENCE:
        act.path = []
        return True
    if act.path:
        step = act.path[0]
        if (step.x, step.y) not in engine._occupied_tiles(villager.id):
            villager.position = act.path.pop(0)
            return False
    if site.distance(villager.position) != 1:
        spot = _around(engine, villager, site) if act.chases < MAX_REPOSITIONS * 3 else None
        act.chases += 1
        if spot is None:
            return True
        act.target_position, act.path = spot
        return False
    act.path = []
    work = site.data.demolition_work = site.data.demolition_work + 1
    if villager.id not in site.data.demolition_workers:
        site.data.demolition_workers.append(villager.id)
    villager.needs.energy = round(_clamp(villager.needs.energy - DEMOLISH_ENERGY), 2)
    villager.current_activity = f"Derribando {site.name}"
    engine.state.world_map.revision += 1
    act.remaining_ticks = max(0, DEMOLISH_WORK - work)
    return work >= DEMOLISH_WORK


def finish_demolish(
    engine: SimulationEngine, villager: Villager, act: ActiveAction
) -> WorldEvent:
    site = find_site(engine, act.target_id)
    if site is None or site.data.demolition_work < DEMOLISH_WORK:
        villager.current_activity = "Dejó el derribo a medias"
        return engine._record_event(
            "action", villager.id, act.target_id,
            f"{villager.name} dejó el derribo a medias.",
            metadata={"primitive": "demolish", "ok": False},
        )
    return _collapse(engine, villager, site)


def _salvage(site: Site) -> dict[str, int]:
    """La mitad de los materiales, redondeando hacia abajo."""
    data = site.data
    if isinstance(data, ConstructionProject):
        return {"wood": data.wood_have // 2, "stone": data.stone_have // 2}
    spec = construction.BUILDING_SPECS[site.building_type]
    return {"wood": spec["wood"] // 2, "stone": spec["stone"] // 2}


def _collapse(engine: SimulationEngine, villager: Villager, site: Site) -> WorldEvent:
    world = engine.state.world_map
    workers = [
        v for ref in site.data.demolition_workers if (v := engine.get_villager(ref))
    ] or [villager]
    salvage = _salvage(site)
    turn = 0
    for resource, amount in salvage.items():
        for _ in range(amount):
            worker = workers[turn % len(workers)]
            worker.inventory[resource] = worker.inventory.get(resource, 0) + 1
            turn += 1

    approved = is_approved(engine, site.id)
    mayor = engine.state.politics.mayor_id
    vandals = [] if approved else [w for w in workers if w.id != mayor]
    buildings = building_tiles(world)
    ids = {w.id for w in workers}
    witnesses = [
        v for v in engine.state.villagers
        if v.id not in ids
        and site.distance(v.position) <= VANDALISM_SIGHT
        and not (v.current_action and v.current_action.action == "sleep" and not v.current_action.path)
        and (v.position.x, v.position.y) not in buildings
    ]

    if isinstance(site.data, ConstructionProject):
        engine.state.politics.active_construction = None
    else:
        world.zones.remove(site.data)
    for y in range(site.y, site.y + site.height):
        for x in range(site.x, site.x + site.width):
            world.tiles[y][x] = "grass"
    world.revision += 1
    for law in engine.state.politics.laws:
        if law.demolish_id == site.id:
            law.active = False

    names = ", ".join(w.name for w in workers)
    got = [
        society.goods_text(resource, amount)
        for resource, amount in salvage.items() if amount
    ]
    desc = f"{names} derribaron {site.name}." if len(workers) > 1 else f"{names} derribó {site.name}."
    if got:
        desc += f" Se recuperó {' y '.join(got)}."
    event = engine._record_event(
        "world", villager.id, site.id, desc,
        metadata={
            "primitive": "demolish", "ok": True, "zone_id": site.id,
            "workers": [w.id for w in workers], "salvage": salvage,
            "vandalism": bool(vandals),
        },
    )
    for worker in workers:
        worker.current_activity = f"Derribó {site.name}"
        engine._add_memory(worker.id, [w.id for w in workers], 7, desc, origin_id=event.id)

    outcomes: list[str] = []
    for vandal in vandals:
        deed = f"{vandal.name} derribó {site.name} sin permiso de nadie."
        for witness in witnesses:
            relationships.adjust(
                engine, witness.id, vandal.id, -10.0, -16.0, f"Le vio derribar {site.name}."
            )
            engine._add_memory(
                witness.id, [witness.id, vandal.id], 7, deed,
                about_id=vandal.id, valence=-2, origin_id=f"{event.id}:{vandal.id}",
            )
        incident = society.judge(engine, "vandalism", vandal, None, witnesses)
        outcomes.append(f"{vandal.name}: {incident.outcome}")
    if outcomes:
        event.metadata["outcome"] = "; ".join(outcomes)

    _release(engine, villager, site, event)
    engine.save()
    return event


def _release(
    engine: SimulationEngine, finisher: Villager, site: Site, event: WorldEvent
) -> None:
    """Suelta a quien tenía ese edificio entre manos."""
    from app.simulation import planning

    refs = {site.id, site.id.removeprefix("built-")}
    for other in engine.state.villagers:
        act = other.current_action
        if other.id == finisher.id:
            continue
        if act is None:
            continue
        pos = act.target_position
        inside = pos is not None and site.distance(pos) == 0
        if act.target_id not in refs and not inside:
            continue
        other.current_action = None
        other.next_decision_tick = engine.state.clock.tick + 1
        if other.current_activity.startswith("Derribando") and act.action == "demolish":
            other.current_activity = f"Derribó {site.name}"
        else:
            other.current_activity = "Se quedó sin sitio al que ir"
        if act.plan_id is not None:
            planning.on_action_finished(
                engine, other, act, event if act.action == "demolish" else None
            )


# ----------------------------------------------------------------------


def build_action(
    engine: SimulationEngine,
    villager: Villager,
    decision: LLMDecision,
    source: DecisionSource,
    fallback,
) -> ActiveAction:
    builder = _build_fell if decision.action == "fell_tree" else _build_demolish
    return builder(engine, villager, decision, source, fallback)
