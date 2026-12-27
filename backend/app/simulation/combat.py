"""Vida, golpes, caída y curación, tanto entre vecinos como contra animales.

El azar de los golpes es propio (`engine._combat_rng`): no altera las rutinas.
"""

from __future__ import annotations

import random
from typing import TYPE_CHECKING

from app.schemas import ActiveAction, Animal, Position, Villager, WorldEvent
from app.simulation import pressure, primitives, relationships, society, wildlife
from app.simulation.limits import _clamp
from app.simulation.pathfinding import find_path

if TYPE_CHECKING:
    from app.simulation.engine import SimulationEngine

REGEN = 0.08
REGEN_SLEEPING = 0.5
RECOVERY_HEALTH = 60.0
RECOVERY_NEEDS = 35.0
RECOVERING_ACTIVITY = "Recuperándose en casa"
WEAK_HEALTH = 40.0
# Por debajo de esto se rinde, huye y no puede empezar una pelea ni una caza
YIELD_HEALTH = 30.0
FIGHT_ROUNDS = 6
# Con tanto odio no se acepta la rendición: la pelea sigue hasta tumbar al otro
MERCILESS_AFFINITY = -45.0
HIT_RANGE = 2
APPROACH_LIMIT = 30
_STRONG = {"fuerte", "robusto", "ágil", "enérgica", "enérgico"}
_FRAIL = {"anciano", "anciana", "débil", "enfermizo"}
# Acciones de otros que dejan de tener sentido si su destinatario cae
_NEEDS_TARGET = frozenset(
    {"talk", "trade", "ask", "promise", "take", "teach", "follow", "court", "break_up"}
)


def is_recovering(villager: Villager) -> bool:
    return villager.recovering_until_tick is not None


def fight_started(act: ActiveAction | None) -> bool:
    return (
        act is not None and act.action == "attack" and act.remaining_ticks < act.duration_ticks
    )


def is_under_attack(engine: SimulationEngine, villager: Villager) -> bool:
    return any(
        v.current_action is not None
        and v.current_action.target_id == villager.id
        and fight_started(v.current_action)
        for v in engine.state.villagers
    )


def is_unavailable(engine: SimulationEngine, villager: Villager) -> bool:
    """No decide ni actúa: se recupera o le están pegando."""
    return is_recovering(villager) or is_under_attack(engine, villager)


def is_armed(villager: Villager) -> bool:
    return villager.inventory.get("weapons", 0) >= 1


def damage(rng: random.Random, villager: Villager) -> float:
    """Daño de un golpe: según lo que lleve, la energía y la complexión."""
    if is_armed(villager):
        low, high = 14.0, 22.0
    elif villager.inventory.get("tools", 0) >= 1:
        low, high = 9.0, 14.0
    else:
        low, high = 6.0, 11.0
    traits = {*villager.personality, *villager.dynamic_traits}
    build = 1.1 if traits & _STRONG else 0.9 if traits & _FRAIL else 1.0
    vigour = 0.7 + 0.3 * villager.needs.energy / 100.0
    return round(rng.uniform(low, high) * vigour * build, 2)


# ----------------------------------------------------------------------
# Vida y caída
# ----------------------------------------------------------------------


def drop_action(engine: SimulationEngine, villager: Villager) -> None:
    """Deja lo que hacía sin que su plan cuente un intento fallido."""
    act = villager.current_action
    if act is None:
        return
    for plan in (villager.side_plan, villager.current_goal):
        if plan is not None and plan.id == act.plan_id:
            for step in plan.steps:
                if step.id == act.step_id:
                    step.spent = max(0, step.spent - 1)
    # El motor aún puede tener la acción en la mano: ya no pertenece a ningún plan
    act.plan_id = act.step_id = None
    villager.current_action = None
    engine._blocked_ticks.pop(villager.id, None)


def interrupt(engine: SimulationEngine, villager: Villager, end_fight: bool = True) -> None:
    """Corta en seco acción, charla y consulta pendiente."""
    act = villager.current_action
    drop_action(engine, villager)
    # Una pelea empezada no se queda sin final
    if end_fight and act is not None and fight_started(act):
        _end_fight(engine, villager, act)
    for other in engine.state.villagers:
        if (
            other.active_conversation_with == villager.id
            or villager.id in other.conversation_participants
        ):
            engine._clear_villager_conversation(other)
    engine._clear_villager_conversation(villager)
    engine.mark_pending_decision(villager.id, False)


def hurt(engine: SimulationEngine, villager: Villager, amount: float, cause: str) -> bool:
    """Resta vida. Devuelve True si con este golpe cae."""
    if is_recovering(villager):
        return False
    villager.health = round(_clamp(villager.health - amount), 2)
    if villager.health > 0:
        return False
    knock_out(engine, villager, cause)
    return True


def knock_out(engine: SimulationEngine, villager: Villager, cause: str) -> None:
    """Nadie muere: 24 h en casa y las monedas al fondo común."""
    if is_recovering(villager):
        return
    act = villager.current_action
    interrupt(engine, villager, end_fight=False)
    for other in engine.state.villagers:
        other_act = other.current_action
        if (
            other_act is not None
            and other_act.target_id == villager.id
            and other_act.action in _NEEDS_TARGET
        ):
            drop_action(engine, other)
            other.current_activity = f"{villager.name} no está para nada ahora"

    lost = villager.coins
    villager.coins = 0
    engine.state.society.treasury += lost
    villager.health = 0.0
    villager.position = engine._resolve_home_tile(villager)
    villager.recovering_until_tick = (
        engine.state.clock.tick + 24 * 60 // engine.settings.minutes_per_tick
    )
    for need in ("hunger", "energy"):
        setattr(villager.needs, need, max(getattr(villager.needs, need), RECOVERY_NEEDS))
    villager.current_activity = RECOVERING_ACTIVITY
    villager.mood = round(_clamp(villager.mood - 12.0), 2)
    villager.needs_reflection = True
    pressure.add(engine, villager, 25, f"caíste sin fuerzas {cause}")

    desc = f"{villager.name} cayó sin fuerzas {cause} y tendrá que pasar un día en casa."
    if lost:
        desc += f" Sus {society.coins_text(lost)} fueron al fondo común."
    ev = engine._record_event(
        "social", villager.id, None, desc, metadata={"knockout": True, "coins_lost": lost}
    )
    engine._add_memory(villager.id, [villager.id], 9, desc, origin_id=ev.id)
    if act is not None and fight_started(act):
        _end_fight(engine, villager, act)


def advance_health(engine: SimulationEngine, villager: Villager) -> None:
    """Un tick de curación natural; al cumplirse las 24 h vuelve a ponerse en pie."""
    until = villager.recovering_until_tick
    if until is None:
        sleeping = primitives.is_asleep(villager) and engine._is_at_own_home(villager)
        if villager.needs.hunger > 20 and villager.health < 100:
            rate = REGEN_SLEEPING if sleeping else REGEN
            villager.health = round(_clamp(villager.health + rate), 2)
        return

    total = 24 * 60 // engine.settings.minutes_per_tick
    villager.health = round(_clamp(villager.health + RECOVERY_HEALTH / total), 2)
    for need in ("hunger", "energy"):
        setattr(villager.needs, need, max(getattr(villager.needs, need), RECOVERY_NEEDS))
    if engine.state.clock.tick < until:
        villager.current_activity = RECOVERING_ACTIVITY
        return
    villager.recovering_until_tick = None
    villager.health = max(villager.health, RECOVERY_HEALTH)
    villager.current_activity = "Ya está en pie"
    villager.next_decision_tick = engine.state.clock.tick + 1
    desc = f"{villager.name} se ha recuperado y vuelve a salir de casa."
    ev = engine._record_event(
        "social", villager.id, None, desc, metadata={"recovered": True}
    )
    engine._add_memory(villager.id, [villager.id], 7, desc, origin_id=ev.id)


# ----------------------------------------------------------------------
# Peleas entre vecinos
# ----------------------------------------------------------------------


def _defender(
    engine: SimulationEngine, attacker: Villager, victim: Villager, seen: list[Villager]
) -> Villager | None:
    """Quien no consiente que peguen a su pareja o a un amigo. Como mucho uno."""

    def closeness(witness: Villager) -> float:
        if witness.partner_id == victim.id:
            return 200.0
        rel = engine.relationships.get((witness.id, victim.id))
        return rel.affinity if rel else 0.0

    options = [
        w for w in seen
        if w.id not in (victim.id, attacker.id)
        and not is_recovering(w)
        and w.health >= WEAK_HEALTH
        and w.position.distance_to(attacker.position) <= 4
        and closeness(w) >= 40
    ]
    return max(options, key=closeness, default=None)


def _start_fight(
    engine: SimulationEngine, villager: Villager, act: ActiveAction, victim: Villager
) -> None:
    witnesses = primitives.witnesses_of(engine, villager, victim)
    defender = _defender(engine, villager, victim, witnesses)
    interrupt(engine, victim)
    for other in engine.state.villagers:
        if other.id == villager.id or other.active_conversation_with == villager.id:
            engine._clear_villager_conversation(other)

    desc = f"{villager.name} se lanzó a pegar a {victim.name}."
    ev = engine._record_event(
        "social", villager.id, victim.id, desc,
        metadata={
            "primitive": "attack", "ok": True, "phase": "start", "armed": is_armed(villager),
            "damage": 0, "knockout": False, "witnesses": [w.id for w in witnesses],
        },
    )
    for witness in witnesses:
        is_victim = witness.id == victim.id
        relationships.adjust(
            engine, witness.id, villager.id,
            -30.0 if is_victim else -8.0, -30.0 if is_victim else -10.0,
            "Le pegó." if is_victim else f"Le vio pegar a {victim.name}.",
        )
        engine._add_memory(
            witness.id, [witness.id, villager.id, victim.id], 9 if is_victim else 7, desc,
            about_id=villager.id, valence=-3 if is_victim else -2, origin_id=ev.id,
        )
    if victim not in witnesses:
        relationships.adjust(engine, victim.id, villager.id, -30.0, -30.0, "Le pegó.")
        engine._add_memory(
            victim.id, [victim.id, villager.id], 9, desc,
            about_id=villager.id, valence=-3, origin_id=ev.id,
        )
    pressure.add(engine, victim, 18, f"{villager.name} te pegó")
    pressure.add(engine, villager, 6, f"acabaste a golpes con {victim.name}")
    relationships.adjust(engine, villager.id, victim.id, -8.0, -6.0, "Se peleó con él o ella.")
    engine._add_memory(
        villager.id, [villager.id, victim.id], 8, desc,
        about_id=victim.id, valence=-1, origin_id=ev.id,
    )
    victim.needs_reflection = True
    victim.mood = round(_clamp(victim.mood - 10.0), 2)
    victim.current_activity = f"Peleando con {villager.name}"
    villager.current_activity = f"Peleando con {victim.name}"
    incident = society.judge(engine, "assault", villager, victim, witnesses)
    ev.metadata["outcome"] = incident.outcome

    if defender is not None:
        note = f"{defender.name} salió en defensa de {victim.name} contra {villager.name}."
        for person in (defender, victim, villager):
            engine._add_memory(
                person.id, [defender.id, victim.id, villager.id], 8, note, origin_id=ev.id
            )
        relationships.adjust(engine, victim.id, defender.id, 10.0, 10.0, "Le defendió.")
        ev.metadata["defender"] = defender.id
        ev.description = f"{desc} {note}"
        hurt(engine, villager, damage(engine._combat_rng, defender), "en una pelea")


def _merciless(engine: SimulationEngine, villager: Villager, victim: Villager) -> bool:
    rel = engine.relationships.get((villager.id, victim.id))
    return rel is not None and rel.affinity <= MERCILESS_AFFINITY


def advance_attack(engine: SimulationEngine, villager: Villager, act: ActiveAction) -> bool:
    """Un asalto, o un paso hacia la víctima. Devuelve True cuando ha terminado."""
    victim = engine.get_villager(act.target_id) if act.target_id else None
    started = fight_started(act)
    if victim is None or is_recovering(victim) or is_recovering(villager):
        return True
    if not started and (villager.health < YIELD_HEALTH or is_under_attack(engine, victim)):
        return True

    if villager.position.distance_to(victim.position) > HIT_RANGE:
        if started or engine.state.clock.tick - act.started_tick > APPROACH_LIMIT:
            return True
        dest, path = primitives.approach(engine, villager, victim)
        occupied = engine._occupied_tiles(villager.id)
        if path and (path[0].x, path[0].y) not in occupied:
            villager.position, act.path, act.target_position = path[0], path[1:], dest
        return False

    act.path, act.target_position = [], villager.position
    act.remaining_ticks = max(0, act.remaining_ticks - 1)
    if not started:
        _start_fight(engine, villager, act, victim)
        if is_recovering(villager):
            _end_fight(engine, villager, act)
            return True

    dealt = damage(engine._combat_rng, villager)
    act.amount = min(9999, act.amount + round(min(dealt, victim.health)))
    hurt(engine, victim, dealt, f"a golpes con {villager.name}")
    if is_recovering(victim):
        return True
    if victim.health < YIELD_HEALTH and not _merciless(engine, villager, victim):
        return True
    if not primitives.is_asleep(victim):
        hurt(engine, villager, damage(engine._combat_rng, victim), f"peleando con {victim.name}")
    return is_recovering(villager) or villager.health < YIELD_HEALTH or act.remaining_ticks == 0


def _end_fight(
    engine: SimulationEngine, villager: Villager, act: ActiveAction
) -> WorldEvent | None:
    victim = engine.get_villager(act.target_id) if act.target_id else None
    if victim is None or act.status != "in_progress":
        return None  # Ya se dio por terminada
    act.status = "completed"
    knockout = is_recovering(victim) or is_recovering(villager)
    winner = None
    if villager.health != victim.health:
        winner = max(villager, victim, key=lambda v: v.health)
    result = f"ganó {winner.name}" if winner else "quedó en tablas"
    desc = f"Terminó la pelea entre {villager.name} y {victim.name}: {result}."
    armed = is_armed(villager)
    ev = engine._record_event(
        "social", villager.id, victim.id, desc,
        metadata={
            "primitive": "attack", "ok": True, "phase": "end", "armed": armed,
            "damage": act.amount, "knockout": knockout,
            "winner": winner.id if winner else None,
        },
    )
    for person in (villager, victim):
        engine._add_memory(person.id, [villager.id, victim.id], 7, desc, origin_id=ev.id)
        if not is_recovering(person):
            person.current_activity = "Recuperando el aliento tras la pelea"
            person.next_decision_tick = (
                engine.state.clock.tick + engine.settings.decision_cooldown_ticks
            )
    engine.save()
    return ev


def finish_attack(
    engine: SimulationEngine, villager: Villager, act: ActiveAction
) -> WorldEvent | None:
    if fight_started(act):
        return _end_fight(engine, villager, act)
    victim = engine.get_villager(act.target_id) if act.target_id else None
    name = victim.name if victim else "nadie"
    villager.current_activity = "Se le pasó el arrebato"
    return engine._record_event(
        "social", villager.id, act.target_id, f"{villager.name} no llegó a pelearse con {name}.",
        metadata={"primitive": "attack", "ok": False},
    )


# ----------------------------------------------------------------------
# Caza
# ----------------------------------------------------------------------


def _chase_step(engine: SimulationEngine, villager: Villager, goal: Position) -> bool:
    world = engine.state.world_map
    blocked = engine._occupied_tiles(villager.id) | wildlife.animal_tiles(engine)
    blocked.discard((goal.x, goal.y))
    path = find_path(world, villager.position, goal, blocked=blocked)
    if not path:
        path = find_path(world, villager.position, goal)
    if not path:
        return False
    if (path[0].x, path[0].y) not in blocked and path[0] != goal:
        villager.position = path[0]
    return True


def advance_hunt(engine: SimulationEngine, villager: Villager, act: ActiveAction) -> bool:
    """Persigue a la presa y le da un golpe por tick. Devuelve True al terminar."""
    animal = wildlife.get_animal(engine, act.target_id)
    act.remaining_ticks = max(0, act.remaining_ticks - 1)
    if animal is None or is_recovering(villager) or villager.health < YIELD_HEALTH:
        return True
    if villager.position.distance_to(animal.position) > HIT_RANGE:
        reachable = _chase_step(engine, villager, animal.position)
        if villager.position.distance_to(animal.position) > HIT_RANGE:
            return not reachable or act.remaining_ticks == 0

    dealt = min(damage(engine._combat_rng, villager), animal.health)
    animal.health = round(animal.health - dealt, 2)
    animal.hunters[villager.id] = round(animal.hunters.get(villager.id, 0.0) + dealt, 2)
    villager.current_activity = f"Luchando contra un {wildlife.name_of(animal)}"
    if animal.health <= 0:
        return True
    wildlife.strike_back(engine, animal, villager)
    return (
        is_recovering(villager) or villager.health < YIELD_HEALTH or act.remaining_ticks == 0
    )


def share_food(total: int, hunters: dict[str, float]) -> dict[str, int]:
    """Reparto exacto según el daño hecho, por el método del resto mayor."""
    whole = sum(hunters.values())
    if whole <= 0:
        return {}
    quotas = {hid: total * dealt / whole for hid, dealt in hunters.items()}
    shares = {hid: int(quota) for hid, quota in quotas.items()}
    rest = sorted(quotas, key=lambda hid: (shares[hid] - quotas[hid], hid))
    for hid in rest[: total - sum(shares.values())]:
        shares[hid] += 1
    return shares


def finish_hunt(
    engine: SimulationEngine, villager: Villager, act: ActiveAction
) -> WorldEvent | None:
    from app.simulation import planning

    animal = wildlife.get_animal(engine, act.target_id)
    if animal is None or animal.health > 0:
        name = wildlife.name_of(animal) if animal else "animal"
        villager.current_activity = "Volvió sin presa"
        return engine._record_event(
            "social", villager.id, None, f"{villager.name} dejó escapar al {name}.",
            metadata={
                "primitive": "hunt", "ok": False,
                "species": animal.species if animal else None,
            },
        )

    engine.state.animals.remove(animal)
    food = wildlife.SPECIES[animal.species].food
    people = {v.id: v for v in engine.state.villagers}
    shares = share_food(food, {k: v for k, v in animal.hunters.items() if k in people})
    for hid, amount in shares.items():
        people[hid].inventory["food"] = people[hid].inventory.get("food", 0) + amount
    parts = ", ".join(f"{people[hid].name.split()[0]} {n}" for hid, n in shares.items() if n)
    name = wildlife.name_of(animal)
    desc = f"{villager.name} abatió un {name}. Reparto de {food} de comida: {parts}."
    villager.current_activity = f"Cazó un {name}"
    ev = engine._record_event(
        "social", villager.id, None, desc,
        metadata={
            "primitive": "hunt", "ok": True, "species": animal.species, "food": food,
            "shares": shares,
        },
    )
    for hid in shares:
        engine._add_memory(hid, list(shares), 7, desc, origin_id=ev.id)
    # Los demás cazadores de esta presa ya han terminado
    for other in engine.state.villagers:
        other_act = other.current_action
        if (
            other.id != villager.id and other_act is not None
            and other_act.action == "hunt" and other_act.target_id == animal.id
        ):
            if other.id in shares:
                other.current_activity = f"Cazó un {name}"
                planning.on_action_finished(engine, other, other_act, ev)
                other.current_action = None
            else:
                drop_action(engine, other)
            other.next_decision_tick = (
                engine.state.clock.tick + engine.settings.decision_cooldown_ticks
            )
    engine.save()
    return ev


def huntable(engine: SimulationEngine, villager: Villager, reference: str | None) -> Animal | None:
    """El animal pedido por ID o especie; sin referencia, el más cercano a tiro."""
    exact = wildlife.get_animal(engine, reference)
    if exact is not None:
        return exact
    species = wildlife.species_from(reference)
    options = [
        a for a in engine.state.animals
        if villager.position.distance_to(a.position) <= wildlife.HUNT_RANGE
        and (species is None or a.species == species)
    ]
    return min(options, key=lambda a: villager.position.distance_to(a.position), default=None)
