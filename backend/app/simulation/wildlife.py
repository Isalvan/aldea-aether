"""Animales salvajes: llegan por el borde, pasean, huyen, atacan y se van.

Su azar es propio (`engine._wild_rng`) para no alterar el resto de la simulación.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, NamedTuple

from app.schemas import Animal, AnimalSpecies, LLMDecision, Position, Villager
from app.simulation import combat, pressure, relationships
from app.simulation.memory_search import _plain
from app.simulation.pathfinding import building_tiles, find_path
from app.simulation.world_map import (
    TOWN_HEIGHT,
    TOWN_WIDTH,
    _reachable,
    get_zone_by_id,
    is_walkable,
)

if TYPE_CHECKING:
    from app.simulation.engine import SimulationEngine


class Species(NamedTuple):
    name: str
    health: float
    damage: float
    food: int
    temper: str  # "flee", "defend", "wolf" o "bear"


SPECIES: dict[AnimalSpecies, Species] = {
    "rabbit": Species("conejo", 8, 0, 1, "flee"),
    "pheasant": Species("faisán", 10, 0, 1, "flee"),
    "fox": Species("zorro", 20, 3, 2, "flee"),
    "goat": Species("cabra montesa", 28, 4, 3, "defend"),
    "deer": Species("ciervo", 36, 4, 4, "flee"),
    "boar": Species("jabalí", 50, 8, 6, "defend"),
    "wolf": Species("lobo", 60, 10, 7, "wolf"),
    "bear": Species("oso", 110, 16, 12, "bear"),
}

MAX_ANIMALS = 5
ARRIVALS_PER_DAY = 2.9
# Franja junto a la linde del pueblo, hacia dentro y hacia el bosque, por la que se dejan
# ver al llegar y al marcharse. Más allá se perderían por los senderos sin cruzarse con nadie
TOWN_EDGE_IN, TOWN_EDGE_OUT = 6, 2
HUNT_RANGE = 15
SIGHT = 6
LOSE_SIGHT = 10
# Un atacante muerde cada tantos ticks: da tiempo a escapar
BITE_EVERY = 2
TIRE_AFTER = 5
_BASE_WEIGHTS: dict[AnimalSpecies, float] = {
    "rabbit": 22, "pheasant": 16, "fox": 11, "goat": 10, "deer": 15,
    "boar": 12, "wolf": 10, "bear": 4,
}
_ANNOUNCED = {"boar", "wolf", "bear"}
FLEE_INTENT = "Huir a casa de un animal."
HELP_INTENT = "Voy a ayudar a"
HELP_RANGE = 10
MAX_HELPERS = 3
FRIEND_AFFINITY = 30.0
# Por tick con alguien a dos casillas o menos
BOAR_CHARGE, BOAR_CHARGE_HURT = 0.05, 0.2
_BRAVE = {"protector", "aventurero", "enérgica", "orgulloso", "tenaz"}


def name_of(animal: Animal) -> str:
    return SPECIES[animal.species].name


def species_from(text: str | None) -> AnimalSpecies | None:
    """Reconoce una especie por su ID o por su nombre en español."""
    wanted = _plain(text or "")
    if not wanted:
        return None
    return next(
        (
            key for key, info in SPECIES.items()
            if key in wanted.split()
            # Palabra entera: «peligroso» no es un oso
            or re.search(rf"\b{_plain(info.name).split()[0]}(e?s)?\b", wanted)
        ),
        None,
    )


def get_animal(engine: SimulationEngine, animal_id: str | None) -> Animal | None:
    return next((a for a in engine.state.animals if a.id == animal_id), None)


def animal_tiles(engine: SimulationEngine) -> set[tuple[int, int]]:
    return {(a.position.x, a.position.y) for a in engine.state.animals}


def is_sheltered(engine: SimulationEngine, villager: Villager) -> bool:
    """Dentro de un edificio los animales no le alcanzan."""
    return (villager.position.x, villager.position.y) in building_tiles(engine.state.world_map)


def threat_to(engine: SimulationEngine, villager: Villager) -> Animal | None:
    if is_sheltered(engine, villager):
        return None
    return next(
        (
            a for a in engine.state.animals
            if a.state == "hunting" and a.target_id == villager.id
            and villager.position.distance_to(a.position) <= SIGHT
        ),
        None,
    )


def _hunters_of(engine: SimulationEngine, animal: Animal) -> list[Villager]:
    return [
        v for v in engine.state.villagers
        if v.current_action is not None
        and v.current_action.action == "hunt"
        and v.current_action.target_id == animal.id
    ]


def _weak(animal: Animal) -> bool:
    return animal.health < animal.max_health * 0.3


# ----------------------------------------------------------------------
# Reacción de los vecinos (reglas, sin modelo)
# ----------------------------------------------------------------------


def _start(engine: SimulationEngine, villager: Villager, decision: LLMDecision) -> None:
    combat.interrupt(engine, villager)
    act = engine._validate_and_build_action(villager, decision, "rules_demo")
    villager.current_action = act
    villager.decision_source = act.source
    villager.last_intention = act.intention or ""
    villager.current_activity = (
        "Huyendo a casa" if decision.intention == FLEE_INTENT
        else engine._describe_activity(villager, act)
    )


def _will_fight(villager: Villager, animal: Animal) -> bool:
    act = villager.current_action
    if (
        act is not None and act.target_id == animal.id
        and (act.intention or "").startswith(HELP_INTENT) and villager.health >= 50
    ):
        return True  # No deja a medias a quien ha ido a ayudar
    bite = SPECIES[animal.species].damage
    traits = {*villager.personality, *villager.dynamic_traits}
    if combat.is_armed(villager):
        return villager.health >= (70 if animal.species == "bear" else 40)
    if bite <= 4:
        return villager.health >= 50
    return bool(traits & _BRAVE) and villager.health >= 55 and bite <= 10


def react(engine: SimulationEngine, villager: Villager, animal: Animal) -> None:
    """Plantar cara o salir corriendo a casa."""
    if combat.is_recovering(villager):
        return
    act = villager.current_action
    fighting = act is not None and act.action == "hunt" and act.target_id == animal.id
    fleeing = act is not None and act.intention == FLEE_INTENT
    if fleeing or (fighting and _will_fight(villager, animal)):
        return
    if _will_fight(villager, animal):
        decision = LLMDecision(
            action="hunt", target_id=animal.id,
            intention=f"Me defiendo del {name_of(animal)}.",
        )
    else:
        decision = LLMDecision(action="walk", target_id=villager.home_id, intention=FLEE_INTENT)
    _start(engine, villager, decision)


def _would_help(engine: SimulationEngine, helper: Villager, victim: Villager, animal: Animal) -> bool:
    """Acude quien va armado; sin arma, solo por alguien querido o por valentía."""
    if combat.is_armed(helper):
        return helper.health >= 55
    if helper.health < 70:
        return False
    rel = engine.relationships.get((helper.id, victim.id))
    affinity = rel.affinity if rel else 0.0
    if helper.partner_id == victim.id:
        return True
    traits = {*helper.personality, *helper.dynamic_traits}
    # Contra un oso y sin arma, solo por la pareja
    return animal.species != "bear" and (
        affinity >= FRIEND_AFFINITY or (bool(traits & _BRAVE) and affinity > -20)
    )


def _call_for_help(engine: SimulationEngine, victim: Villager, animal: Animal) -> None:
    """Los vecinos que andan cerca acuden mientras falten manos."""
    missing = MAX_HELPERS - sum(v.id != victim.id for v in _hunters_of(engine, animal))
    if missing <= 0:
        return
    helpers = [
        v for v in engine.state.villagers
        if v.id != victim.id
        and v.position.distance_to(victim.position) <= HELP_RANGE
        and not combat.is_unavailable(engine, v)
        and not (v.current_action and v.current_action.action in ("hunt", "attack", "sleep"))
        and not (v.current_action and v.current_action.intention == FLEE_INTENT)
        and _would_help(engine, v, victim, animal)
    ]
    helpers.sort(key=lambda v: (v.partner_id != victim.id, v.position.distance_to(victim.position)))
    for helper in helpers[:missing]:
        _start(
            engine, helper,
            LLMDecision(
                action="hunt", target_id=animal.id,
                intention=f"{HELP_INTENT} {victim.name.split()[0]}.",
            ),
        )
        desc = f"{helper.name} acudió a ayudar a {victim.name} contra un {name_of(animal)}."
        ev = engine._record_event(
            "social", helper.id, victim.id, desc,
            metadata={"animal": animal.species, "animal_event": "help", "animal_id": animal.id},
        )
        relationships.adjust(engine, victim.id, helper.id, 8.0, 10.0, "Vino a ayudarme.")
        for person in (victim, helper):
            engine._add_memory(
                person.id, [victim.id, helper.id], 8, desc,
                about_id=helper.id if person is victim else None,
                valence=2 if person is victim else 0, origin_id=ev.id,
            )


# ----------------------------------------------------------------------
# Golpes de los animales
# ----------------------------------------------------------------------


def _bite(engine: SimulationEngine, animal: Animal, victim: Villager) -> None:
    info = SPECIES[animal.species]
    since = engine.state.clock.tick - 30
    known = any(
        ev.tick >= since and ev.target_id == victim.id
        and ev.metadata.get("animal_id") == animal.id
        and ev.metadata.get("animal_event") == "attack"
        for ev in engine.events
    )
    if not known:
        desc = f"Un {info.name} atacó a {victim.name}."
        ev = engine._record_event(
            "social", None, victim.id, desc,
            metadata={"animal": animal.species, "animal_event": "attack", "animal_id": animal.id},
        )
        engine._add_memory(victim.id, [victim.id], 8, desc, origin_id=ev.id)
        pressure.add(engine, victim, 15, f"te atacó un {info.name}")
    amount = info.damage * engine._combat_rng.uniform(0.75, 1.15)
    if not combat.hurt(engine, victim, amount, f"ante un {info.name}"):
        react(engine, victim, animal)
    _call_for_help(engine, victim, animal)


def strike_back(engine: SimulationEngine, animal: Animal, hunter: Villager) -> None:
    """Los que se defienden devuelven el golpe, a un cazador cada vez."""
    info = SPECIES[animal.species]
    if info.temper == "flee" or not info.damage:
        return
    rng = engine._combat_rng
    if rng.random() >= 1 / max(1, len(_hunters_of(engine, animal))):
        return
    amount = info.damage * rng.uniform(0.75, 1.15)
    if not combat.hurt(engine, hunter, amount, f"cazando un {info.name}"):
        if not _will_fight(hunter, animal):
            react(engine, hunter, animal)


# ----------------------------------------------------------------------
# Movimiento
# ----------------------------------------------------------------------


def _built_tiles(engine: SimulationEngine) -> set[tuple[int, int]]:
    """Edificios y la obra en marcha."""
    tiles = set(building_tiles(engine.state.world_map))
    site = engine.state.politics.active_construction
    if site is not None and not site.completed:
        tiles |= {
            (x, y)
            for x in range(site.x, site.x + site.width)
            for y in range(site.y, site.y + site.height)
        }
    return tiles


def off_limits(engine: SimulationEngine) -> set[tuple[int, int]]:
    """Lo construido y una casilla alrededor: un oso ocupa más que la suya."""
    return {
        (x + dx, y + dy)
        for x, y in _built_tiles(engine) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
    }


def _free(engine: SimulationEngine) -> set[tuple[int, int]]:
    """Casillas vetadas a un animal: lo construido, vecinos y otros animales."""
    return off_limits(engine) | engine._occupied_tiles() | animal_tiles(engine)


def _leave_building(engine: SimulationEngine, animal: Animal) -> bool:
    """Si le han puesto una obra encima o al lado, lo primero es apartarse."""
    here, near = animal.position, off_limits(engine)
    if (here.x, here.y) not in near:
        return False
    world = engine.state.world_map
    taken = engine._occupied_tiles() | animal_tiles(engine)
    seen, frontier = {(here.x, here.y)}, [((here.x, here.y), None)]
    for (x, y), first in frontier:
        if (x, y) not in near:
            if first is not None and first not in taken:
                animal.position = Position(x=first[0], y=first[1])
            return True
        for step in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if step not in seen and is_walkable(world, *step):
                seen.add(step)
                frontier.append((step, first or step))
    return False


def _neighbours(
    engine: SimulationEngine, animal: Animal, blocked: set[tuple[int, int]]
) -> list[Position]:
    x, y = animal.position.x, animal.position.y
    return [
        Position(x=nx, y=ny)
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1))
        if (nx, ny) not in blocked and is_walkable(engine.state.world_map, nx, ny)
    ]


def _approach(engine: SimulationEngine, animal: Animal, goal: Position) -> None:
    blocked = _free(engine)
    options = _neighbours(engine, animal, blocked)
    best = min(options, key=goal.distance_to, default=None)
    if best is not None and best.distance_to(goal) < animal.position.distance_to(goal):
        animal.position = best
        return
    # Solo se busca ruta cuando el paso directo choca, y no en cada tick
    if engine.state.clock.tick % 4 == 0:
        path = find_path(
            engine.state.world_map, animal.position, goal, max_expansions=600,
            blocked=blocked - {(goal.x, goal.y)},
        )
        if path and (path[0].x, path[0].y) not in blocked:
            animal.position = path[0]


def _run_from(engine: SimulationEngine, animal: Animal, threat: Position) -> None:
    options = _neighbours(engine, animal, _free(engine))
    if not options:
        return
    open_ways = {
        (p.x, p.y): sum(
            is_walkable(engine.state.world_map, p.x + dx, p.y + dy)
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
        )
        for p in options
    }
    best = max(options, key=lambda p: (p.distance_to(threat), open_ways[(p.x, p.y)]))
    if best.distance_to(threat) >= animal.position.distance_to(threat):
        animal.position = best


def _wander(engine: SimulationEngine, animal: Animal) -> None:
    options = _neighbours(engine, animal, _free(engine))
    if options and engine._wild_rng.random() < 0.7:
        animal.position = engine._wild_rng.choice(options)


def _at_town_edge(engine: SimulationEngine, pos: Position) -> bool:
    """En la franja donde acaba el pueblo y empieza el bosque."""
    world = engine.state.world_map
    left, top = (world.width - TOWN_WIDTH) // 2, (world.height - TOWN_HEIGHT) // 2
    inside = min(
        pos.x - left, left + TOWN_WIDTH - 1 - pos.x,
        pos.y - top, top + TOWN_HEIGHT - 1 - pos.y,
    )
    return -TOWN_EDGE_OUT <= inside <= TOWN_EDGE_IN


def border_tiles(engine: SimulationEngine) -> list[Position]:
    """Las casillas transitables de la linde del pueblo, unidas a la plaza."""
    world = engine.state.world_map
    plaza = get_zone_by_id(world, "plaza-central")
    if plaza is None:
        return []
    closed = off_limits(engine)
    return [
        p for x, y in sorted(_reachable(world, (plaza.x, plaza.y)))
        if (x, y) not in closed and _at_town_edge(engine, p := Position(x=x, y=y))
    ]


# ----------------------------------------------------------------------
# Llegadas
# ----------------------------------------------------------------------


def _weights(engine: SimulationEngine) -> dict[AnimalSpecies, float]:
    weights = dict(_BASE_WEIGHTS)
    season = engine.state.environment.season
    night = engine.state.clock.day_phase == "night"
    if season == "winter":
        weights["wolf"] *= 2.5
        weights["bear"] = 0.0
        weights["rabbit"] *= 0.7
    elif season == "autumn":
        weights["boar"] *= 1.4
    elif season == "spring":
        weights["rabbit"] *= 1.3
    if night:
        weights["wolf"] *= 2.0
        weights["pheasant"] *= 0.3
    return weights


def spawn(engine: SimulationEngine, species: AnimalSpecies, position: Position) -> Animal:
    """Pone un animal en el mundo."""
    info = SPECIES[species]
    rng = engine._wild_rng
    day = 24 * 60 // engine.settings.minutes_per_tick
    tick = engine.state.clock.tick
    animal = Animal(
        id=f"animal-{tick}-{rng.randrange(16**5):05x}",
        species=species,
        position=position.model_copy(),
        health=info.health,
        max_health=info.health,
        leaves_tick=tick + int(day * rng.uniform(0.8, 1.2)),
    )
    engine.state.animals.append(animal)
    return animal


def _maybe_arrive(engine: SimulationEngine) -> None:
    rng = engine._wild_rng
    per_tick = ARRIVALS_PER_DAY * engine.settings.minutes_per_tick / (24 * 60)
    if len(engine.state.animals) >= MAX_ANIMALS or rng.random() >= per_tick:
        return
    weights = _weights(engine)
    species = rng.choices(list(weights), weights=list(weights.values()), k=1)[0]
    taken = engine._occupied_tiles() | animal_tiles(engine)
    tiles = [p for p in border_tiles(engine) if (p.x, p.y) not in taken]
    if not tiles:
        return
    first = rng.choice(tiles)
    count = 2 if species == "wolf" and rng.random() < 0.6 else 1
    spots = [first] + sorted((p for p in tiles if p != first), key=first.distance_to)[:1]
    for spot in spots[: min(count, MAX_ANIMALS - len(engine.state.animals))]:
        animal = spawn(engine, species, spot)
    if species in _ANNOUNCED:
        name = SPECIES[species].name
        desc = (
            f"Se han visto {name}s merodeando cerca de la aldea." if count > 1
            else f"Un {name} ha llegado a los alrededores de la aldea."
        )
        engine._record_event(
            "world", None, None, desc,
            metadata={"animal": species, "animal_event": "arrive", "animal_id": animal.id},
        )


# ----------------------------------------------------------------------
# Un tick de fauna
# ----------------------------------------------------------------------


def _can_target(engine: SimulationEngine, animal: Animal, villager: Villager) -> bool:
    if combat.is_recovering(villager) or is_sheltered(engine, villager):
        return False
    others = [
        a for a in engine.state.animals
        if a.id != animal.id and a.state == "hunting" and a.target_id == villager.id
    ]
    if not others:
        return True
    return animal.species == "wolf" and len(others) == 1 and others[0].species == "wolf"


def _pick_target(engine: SimulationEngine, animal: Animal) -> Villager | None:
    temper = SPECIES[animal.species].temper
    clock = engine.state.clock
    if temper == "wolf":
        hungry = clock.day_phase in ("evening", "night") or engine.state.environment.season == "winter"
        reach = SIGHT if hungry else 0
    else:
        reach = 2 if temper == "bear" or animal.species == "boar" else 0
    if not reach:
        return None
    if animal.species == "boar":
        # Prefiere apartarse; embiste por sorpresa y más si ya está herido
        chance = BOAR_CHARGE_HURT if animal.health < animal.max_health else BOAR_CHARGE
        if engine._wild_rng.random() >= chance:
            return None
    options = [
        v for v in engine.state.villagers
        if animal.position.distance_to(v.position) <= reach and _can_target(engine, animal, v)
    ]
    return min(options, key=lambda v: animal.position.distance_to(v.position), default=None)


def _calm(animal: Animal) -> None:
    animal.state, animal.target_id = "wandering", None


def _advance_one(engine: SimulationEngine, animal: Animal) -> None:
    if _leave_building(engine, animal):
        return
    tick = engine.state.clock.tick
    hunters = _hunters_of(engine, animal)
    temper = SPECIES[animal.species].temper
    nearest = min(
        hunters, key=lambda v: animal.position.distance_to(v.position), default=None
    )
    # Herido o tras una buena carrera, se cansa y corre la mitad
    tired = animal.health < animal.max_health or any(
        tick - v.current_action.started_tick > TIRE_AFTER
        for v in hunters if v.current_action
    )

    if nearest is not None and (temper == "flee" or _weak(animal)):
        animal.state, animal.target_id = "fleeing", None
        if animal.position.distance_to(nearest.position) <= 6 and (not tired or tick % 2 == 0):
            _run_from(engine, animal, nearest.position)
        return
    if nearest is not None:
        if animal.position.distance_to(nearest.position) <= 3:
            animal.state, animal.target_id = "hunting", nearest.id
    elif tick >= animal.leaves_tick:
        _calm(animal)
        if _at_town_edge(engine, animal.position) or tick >= animal.leaves_tick + 60:
            engine.state.animals.remove(animal)
        elif exits := border_tiles(engine):
            _approach(engine, animal, min(exits, key=animal.position.distance_to))
        return

    if animal.state == "hunting":
        target = engine.get_villager(animal.target_id) if animal.target_id else None
        if (
            target is None or _weak(animal)
            or not _can_target(engine, animal, target)
            or animal.position.distance_to(target.position) > LOSE_SIGHT
        ):
            _calm(animal)
    if animal.state != "hunting" and not _weak(animal):
        target = _pick_target(engine, animal)
        if target is not None:
            animal.state, animal.target_id = "hunting", target.id

    if animal.state == "hunting":
        target = engine.get_villager(animal.target_id)
        if target is None:
            return
        adjacent = animal.position.distance_to(target.position) <= 1
        if not adjacent:
            _approach(engine, animal, target.position)
        # A quien le está cazando ya le responde con cada golpe
        elif (tick + len(animal.id)) % BITE_EVERY == 0 and target not in hunters:
            _bite(engine, animal, target)
            if animal.species == "boar" and animal.health > 0:
                _calm(animal)  # Una embestida y se aparta
        return

    near = min(
        engine.state.villagers, key=lambda v: animal.position.distance_to(v.position), default=None
    )
    if _weak(animal) and near is not None and animal.position.distance_to(near.position) <= SIGHT:
        animal.state = "fleeing"
        if tick % 2 == 0:
            _run_from(engine, animal, near.position)
        return
    animal.state = "wandering"
    if tick % 2 == 0:
        if (
            animal.species == "boar" and near is not None
            and animal.position.distance_to(near.position) <= 3
        ):
            _run_from(engine, animal, near.position)
        else:
            _wander(engine, animal)


def advance(engine: SimulationEngine) -> None:
    """Llegadas, movimientos y ataques de un tick."""
    _maybe_arrive(engine)
    for animal in list(engine.state.animals):
        if animal in engine.state.animals and animal.health > 0:
            _advance_one(engine, animal)
