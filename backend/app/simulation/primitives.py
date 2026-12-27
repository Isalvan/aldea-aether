"""Piezas básicas de comportamiento: dar, pedir, prometer, quitar, enseñar...

De su combinación surgen préstamos, robos, negocios o huelgas. Cada pieza comprueba
sus requisitos al empezar y otra vez al terminar, y nunca crea bienes de la nada.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING
import uuid

from app.schemas import (
    ActiveAction,
    DecisionSource,
    Group,
    LLMDecision,
    Position,
    Refusal,
    SocialRequest,
    Villager,
    WorldEvent,
)
from app.simulation import pressure, relationships, society
from app.simulation.limits import _clamp
from app.simulation.pathfinding import building_tiles, find_path

if TYPE_CHECKING:
    from app.simulation.engine import SimulationEngine

DURATIONS = {
    "give": 1,
    "ask": 1,
    "promise": 1,
    "take": 2,
    "teach": 4,
    "follow": 10,
    "refuse": 1,
    "found_group": 2,
    "join_group": 1,
    "leave_group": 1,
    "invent": 2,
    "attack": 6,  # asaltos de la pelea
    "hunt": 40,  # ticks antes de dejarlo
    "heal": 2,
    "court": 2,
    "break_up": 1,
    "fell_tree": 6,  # 4 con herramientas
    "demolish": 12,  # entre todos los que participen
}
PRIMITIVES = frozenset(DURATIONS)
# Las que se hacen cara a cara: si el otro se ha movido, hay que alcanzarlo
FACE_TO_FACE = frozenset(
    {"give", "ask", "promise", "take", "teach", "heal", "court", "break_up"}
)
REACH = 3
MAX_CHASES = 3
MAX_SKILL = 3
FOUNDING_COST = 2


def is_asleep(villager: Villager) -> bool:
    act = villager.current_action
    return act is not None and act.action == "sleep" and not act.path


def approach(
    engine: SimulationEngine, villager: Villager, target: Villager
) -> tuple[Position, list[Position]]:
    if 1 <= villager.position.distance_to(target.position) <= 2:
        return villager.position, []
    avoid = engine._occupied_tiles(villager.id) | engine._reserved_tiles(villager.id)
    dest = engine._find_free_tile_near(
        target.position, villager, avoid, prefer_adjacent=True
    )
    return dest, find_path(engine.state.world_map, villager.position, dest)


def chase(engine: SimulationEngine, villager: Villager, act: ActiveAction) -> bool:
    """Vuelve a acercarse a quien se movió. Devuelve True si sigue persiguiéndolo."""
    if act.action not in FACE_TO_FACE or act.chases >= MAX_CHASES:
        return False
    target = engine.get_villager(act.target_id) if act.target_id else None
    if target is None or villager.position.distance_to(target.position) <= REACH:
        return False
    dest, path = approach(engine, villager, target)
    if not path:
        return False
    act.chases += 1
    act.target_position, act.path, act.remaining_ticks = dest, path, 1
    return True


def advance_follow(
    engine: SimulationEngine, villager: Villager, act: ActiveAction
) -> bool:
    """Da un paso tras el vecino seguido. Devuelve True cuando ha terminado."""
    target = engine.get_villager(act.target_id) if act.target_id else None
    # El tiempo cuenta desde que lo alcanza, sin perseguirlo eternamente
    if target is not None and villager.position.distance_to(target.position) <= REACH:
        act.remaining_ticks = max(0, act.remaining_ticks - 1)
    lost = engine.state.clock.tick - act.started_tick > 60
    if target is None or lost or act.remaining_ticks == 0:
        act.path = []
        return True
    if villager.position.distance_to(target.position) > 2:
        dest, path = approach(engine, villager, target)
        occupied = engine._occupied_tiles(villager.id)
        if path and (path[0].x, path[0].y) not in occupied:
            villager.position = path[0]
            act.path = path[1:]
            act.target_position = dest
    else:
        act.path = []
    return False


def build_action(
    engine: SimulationEngine,
    villager: Villager,
    decision: LLMDecision,
    source: DecisionSource,
    fallback: Callable[[str], ActiveAction],
) -> ActiveAction:
    """Comprueba los requisitos de una pieza y la convierte en acción en curso."""
    action = decision.action
    if action in ("fell_tree", "demolish"):
        return forestry.build_action(engine, villager, decision, source, fallback)
    target = engine.get_villager(decision.target_id) if decision.target_id else None
    group = society.find_group(engine, decision.target_id)
    if action == "heal" and (target is None or target.id == villager.id):
        target = None
        decision = decision.model_copy(update={"target_id": None})
    if target is not None and target.id == villager.id:
        return fallback("No puedo hacer eso conmigo mismo.")
    if target is not None and combat.is_recovering(target) and action not in ("give", "heal"):
        return fallback(f"{target.name} está recuperándose en casa.")
    resource, amount, coins = decision.resource, decision.amount, decision.coins
    if resource is not None and amount == 0:
        amount = 1

    if action in FACE_TO_FACE or action in ("follow", "attack"):
        if target is None and action != "heal" and not (action == "give" and group is not None):
            return fallback("No encuentro a la persona con la que quería tratar.")

    if action == "give":
        if group is not None:
            resource, amount = None, 0
        has_goods = resource is None or villager.inventory.get(resource, 0) >= amount
        if not (amount or coins) or not has_goods or villager.coins < coins:
            return fallback("Quería dar algo que no tengo.")
    elif action == "take":
        assert target is not None
        if resource is None or target.inventory.get(resource, 0) < 1:
            return fallback(f"{target.name} no lleva lo que quería quitarle.")
        amount, coins = min(amount, 3), 0
    elif action == "ask":
        assert target is not None
        wanted_group = society.find_group(engine, decision.group_name)
        if not (resource or coins or decision.skill or wanted_group):
            return fallback("No tengo claro qué quería pedir.")
        pending = society.open_requests_for(engine, target.id)
        if any(r.from_id == villager.id for r in pending) or len(pending) >= 4:
            return fallback(f"{target.name} aún tiene peticiones por responder.")
    elif action == "promise":
        if not (resource or coins or decision.speech):
            return fallback("No tengo claro qué quería prometer.")
        if len(society.open_promises_of(engine, villager.id)) >= 4:
            return fallback("Ya tengo demasiadas promesas por cumplir.")
    elif action == "teach":
        assert target is not None
        skill = decision.skill
        if skill is None or villager.skills.get(skill, 0) <= target.skills.get(skill, 0):
            return fallback(f"No tengo nada nuevo que enseñarle a {target.name}.")
    elif action == "refuse":
        has_request = any(
            target is None or r.from_id == target.id
            for r in society.open_requests_for(engine, villager.id)
        )
        if decision.refuse_what is None and not has_request:
            return fallback("No hay nada a lo que negarme ahora mismo.")
        if decision.refuse_what == "trade" and target is None:
            return fallback("No sé con quién quería dejar de comerciar.")
    elif action == "found_group":
        name = (decision.group_name or "").strip()
        active = [g for g in engine.state.society.groups if g.active]
        if not name or any(g.name.lower() == name.lower() for g in active):
            return fallback("Ese grupo ya existe o no tiene nombre.")
        if len(active) >= society.MAX_GROUPS or (
            sum(g.founder_id == villager.id for g in active) >= 2
        ):
            return fallback("Ya hay demasiados grupos en marcha.")
        if villager.coins < FOUNDING_COST:
            return fallback(f"Fundar un grupo cuesta {FOUNDING_COST} monedas y no las tengo.")
    elif action == "join_group":
        if group is None or villager.id in group.members:
            return fallback("No puedo unirme a ese grupo.")
    elif action == "leave_group":
        if group is None or villager.id not in group.members:
            return fallback("No pertenezco a ese grupo.")
    elif action == "invent" and not (decision.attempt or "").strip():
        return fallback("Se me ocurrió algo, pero no supe explicarlo.")
    elif action == "attack":
        assert target is not None
        if villager.health < combat.YIELD_HEALTH:
            return fallback("Estoy demasiado maltrecho para pelearme.")
        if combat.is_under_attack(engine, target):
            return fallback(f"{target.name} ya está metido en una pelea.")
    elif action == "hunt":
        if villager.health < combat.YIELD_HEALTH:
            return fallback("Estoy demasiado maltrecho para cazar.")
        prey = combat.huntable(engine, villager, decision.target_id)
        if prey is None:
            return fallback("No veo ningún animal que cazar.")
        decision = decision.model_copy(update={"target_id": prey.id})
    elif action == "heal":
        if villager.inventory.get("remedy", 0) < 1:
            return fallback("No me queda ningún remedio.")
        if (target or villager).health >= 95:
            return fallback("No hay ninguna herida que curar.")
    elif action == "court":
        assert target is not None
        problem = relationships.court_problem(engine, villager, target)
        if problem:
            return fallback(problem)
    elif action == "break_up":
        assert target is not None
        if villager.partner_id != target.id:
            return fallback(f"{target.name} y yo no somos pareja.")

    dest, path = villager.position, []
    if target is not None and (action in FACE_TO_FACE or action in ("follow", "attack")):
        dest, path = approach(engine, villager, target)
        if not path and villager.position.distance_to(target.position) > REACH:
            return fallback(f"No encontré camino hasta {target.name}.")

    params = decision.model_dump(
        include={
            "due_days", "skill", "group_name", "group_kind", "refuse_what", "norm",
            "target_id", "speech", "attempt",
        }
    )
    if target is not None and params["speech"]:
        params["speech"] = relationships.address_to(engine, target, params["speech"])
    return ActiveAction(
        action=action,
        **params,
        resource=resource,
        amount=amount,
        coins=coins,
        target_position=dest,
        path=path if action not in ("follow", "attack") else [],
        started_tick=engine.state.clock.tick,
        duration_ticks=DURATIONS[action],
        remaining_ticks=DURATIONS[action],
        intention=decision.intention or decision.attempt or "Tengo un asunto entre manos.",
        invented_steps=decision.steps,
        source=source,
    )


def complete(
    engine: SimulationEngine, villager: Villager, act: ActiveAction
) -> WorldEvent | None:
    target = engine.get_villager(act.target_id) if act.target_id else None
    if act.action in FACE_TO_FACE and target is not None:
        if combat.is_recovering(target) and act.action not in ("give", "heal"):
            return _failed(engine, villager, act, f"{target.name} no estaba para eso.")
        if villager.position.distance_to(target.position) > REACH:
            return _failed(engine, villager, act, f"{villager.name} no alcanzó a {target.name}.")
    return _COMPLETERS[act.action](engine, villager, act, target)


def _failed(
    engine: SimulationEngine, villager: Villager, act: ActiveAction, desc: str
) -> WorldEvent:
    villager.current_activity = "No pudo hacer lo que quería"
    return engine._record_event(
        "social", villager.id, act.target_id, desc,
        metadata={"primitive": act.action, "ok": False},
    )


def _done(
    engine: SimulationEngine,
    villager: Villager,
    act: ActiveAction,
    desc: str,
    **metadata: object,
) -> WorldEvent:
    other = engine.get_villager(act.target_id) if act.target_id else None
    if other is not None and act.action in FACE_TO_FACE - {"take", "break_up"}:
        # Tratar con alguien acompaña, igual que comerciar o conversar
        for person in (villager, other):
            person.needs.social = round(_clamp(person.needs.social + 10.0), 2)
    return engine._record_event(
        "social", villager.id, act.target_id, desc, speech=act.speech,
        metadata={"primitive": act.action, "ok": True, **metadata},
    )


def _give(
    engine: SimulationEngine, villager: Villager, act: ActiveAction, target: Villager | None
) -> WorldEvent:
    group = society.find_group(engine, act.target_id)
    enough = villager.coins >= act.coins and (
        act.resource is None or villager.inventory.get(act.resource, 0) >= act.amount
    )
    if not enough or (target is None and group is None):
        return _failed(engine, villager, act, f"{villager.name} ya no tenía lo que iba a dar.")

    goods = society.goods_text(act.resource, act.amount, act.coins)
    villager.coins -= act.coins
    if target is None:
        assert group is not None
        group.treasury += act.coins
        villager.current_activity = f"Aportó a {group.name}"
        ev = _done(engine, villager, act, f"{villager.name} aportó {goods} a la caja de {group.name}.")
        engine.save()
        return ev

    target.coins += act.coins
    if act.resource is not None:
        villager.inventory[act.resource] -= act.amount
        target.inventory[act.resource] = target.inventory.get(act.resource, 0) + act.amount
    villager.current_activity = f"Dio algo a {target.name}"

    kept = society.settle_promises(
        engine, villager, target, act.resource, act.amount, act.coins
    )
    request = next(
        (
            r
            for r in society.open_requests_for(engine, villager.id)
            if r.from_id == target.id
            and ((r.resource is not None and r.resource == act.resource) or (r.coins and act.coins))
        ),
        None,
    )
    if kept:
        desc = f"{villager.name} cumplió su palabra y entregó {goods} a {target.name}."
        relationships.adjust(engine, target.id, villager.id, 6.0, 14.0, "Cumplió lo prometido.")
    else:
        desc = f"{villager.name} dio {goods} a {target.name}."
        relationships.adjust(engine, target.id, villager.id, 9.0, 6.0, "Le ayudó cuando hacía falta.")
        relationships.adjust(engine, villager.id, target.id, 3.0, 1.0)
        if request is not None:
            request.status = "accepted"
            if request.repay_days > 0:
                society.add_promise(
                    engine, target, villager, act.resource, act.amount, act.coins,
                    request.repay_days, f"devolver {goods}",
                )
                desc = f"{villager.name} prestó {goods} a {target.name}, que se comprometió a devolverlo."
    ev = _done(engine, villager, act, desc)
    engine._add_memory(
        target.id, [target.id, villager.id], 7, desc,
        about_id=villager.id, valence=2, origin_id=ev.id,
    )
    engine._add_memory(villager.id, [target.id, villager.id], 6, desc, origin_id=ev.id)
    if not kept:
        incident = society.judge(engine, "help", villager, target, [target])
        if incident.norm_id is not None:
            ev.metadata["outcome"] = incident.outcome
    engine.save()
    return ev


def _ask(
    engine: SimulationEngine, villager: Villager, act: ActiveAction, target: Villager | None
) -> WorldEvent:
    assert target is not None
    group = society.find_group(engine, act.group_name)
    if group is not None:
        what = f"que se una a {group.name}"
    elif act.skill is not None:
        what = f"que le enseñe a {society.SKILL_NAMES[act.skill]}"
    else:
        what = society.goods_text(act.resource, act.amount, act.coins)
        if act.due_days:
            what += " a devolver"
    engine.state.society.requests.append(
        SocialRequest(
            id=f"req-{engine.state.clock.tick}-{uuid.uuid4().hex[:5]}",
            from_id=villager.id,
            to_id=target.id,
            resource=act.resource,
            amount=act.amount,
            coins=act.coins,
            skill=act.skill,
            group_id=group.id if group else None,
            repay_days=act.due_days,
            text=act.speech or "",
            created_day=engine.state.clock.day,
        )
    )
    target.next_decision_tick = min(target.next_decision_tick, engine.state.clock.tick + 1)
    villager.current_activity = f"Pidió algo a {target.name}"
    desc = f"{villager.name} pidió a {target.name} {what}."
    ev = _done(engine, villager, act, desc)
    for owner in (villager, target):
        engine._add_memory(owner.id, [villager.id, target.id], 5, desc, origin_id=ev.id)
    return ev


def _promise(
    engine: SimulationEngine, villager: Villager, act: ActiveAction, target: Villager | None
) -> WorldEvent:
    assert target is not None
    # El motor solo puede comprobar entregas; una promesa sin bienes es conversación
    tangible = bool(act.resource or act.coins)
    goods = society.goods_text(act.resource, act.amount, act.coins)
    what = f"entregarle {goods}" if tangible else f"«{act.speech}»"
    if tangible:
        society.add_promise(
            engine, villager, target, act.resource, act.amount, act.coins,
            act.due_days or 2, f"entregar {goods}",
        )
    relationships.adjust(engine, target.id, villager.id, 2.0, 3.0, "Le hizo una promesa.")
    villager.current_activity = f"Dio su palabra a {target.name}"
    desc = f"{villager.name} prometió a {target.name} {what}."
    ev = _done(engine, villager, act, desc)
    for owner in (villager, target):
        engine._add_memory(owner.id, [villager.id, target.id], 7, desc, origin_id=ev.id)
    return ev


def witnesses_of(
    engine: SimulationEngine, villager: Villager, victim: Villager
) -> list[Villager]:
    """Quién se entera: la víctima despierta y los vecinos cercanos sin pared por medio."""
    buildings = building_tiles(engine.state.world_map)
    room = buildings.get((villager.position.x, villager.position.y))
    seen = [] if is_asleep(victim) else [victim]
    for other in engine.state.villagers:
        if other.id in (villager.id, victim.id) or is_asleep(other):
            continue
        if (
            villager.position.distance_to(other.position) <= 5
            and buildings.get((other.position.x, other.position.y)) is room
        ):
            seen.append(other)
    return seen


def _take(
    engine: SimulationEngine, villager: Villager, act: ActiveAction, target: Villager | None
) -> WorldEvent:
    assert target is not None and act.resource is not None
    amount = min(act.amount, target.inventory.get(act.resource, 0))
    if amount < 1:
        return _failed(engine, villager, act, f"{villager.name} no encontró nada que quitarle a {target.name}.")
    target.inventory[act.resource] -= amount
    villager.inventory[act.resource] = villager.inventory.get(act.resource, 0) + amount
    goods = society.goods_text(act.resource, amount)
    witnesses = witnesses_of(engine, villager, target)
    villager.current_activity = "Ocupado en sus asuntos"
    desc = f"{villager.name} robó {goods} a {target.name}."
    ev = _done(engine, villager, act, desc, witnesses=[w.id for w in witnesses])

    for witness in witnesses:
        is_victim = witness.id == target.id
        relationships.adjust(
            engine, witness.id, villager.id,
            -26.0 if is_victim else -10.0, -34.0 if is_victim else -16.0,
            "Le robó." if is_victim else f"Le vio robar a {target.name}.",
        )
        engine._add_memory(
            witness.id, [witness.id, villager.id, target.id], 9 if is_victim else 7, desc,
            about_id=villager.id, valence=-3, origin_id=ev.id,
        )
    pressure.add(engine, target, 16, "te robaron")
    if target not in witnesses:
        engine._add_memory(
            target.id, [target.id], 7,
            f"A {target.name} le faltan {goods} y no sabe quién se lo llevó.",
        )
    target.needs_reflection = True
    engine._add_memory(villager.id, [villager.id, target.id], 7, desc, is_private=True)
    incident = society.judge(
        engine, "steal", villager, target, witnesses, act.resource, amount
    )
    ev.metadata["outcome"] = incident.outcome
    ev.description = f"{desc[:-1]}: {incident.outcome}."
    engine.save()
    return ev


def _teach(
    engine: SimulationEngine, villager: Villager, act: ActiveAction, target: Villager | None
) -> WorldEvent:
    assert target is not None
    if act.skill is None or villager.skills.get(act.skill, 0) <= target.skills.get(act.skill, 0):
        return _failed(engine, villager, act, f"{villager.name} no tenía nada nuevo que enseñar a {target.name}.")
    target.skills[act.skill] = target.skills.get(act.skill, 0) + 1
    for request in society.open_requests_for(engine, villager.id):
        if request.from_id == target.id and request.skill == act.skill:
            request.status = "accepted"
    relationships.adjust(engine, target.id, villager.id, 8.0, 8.0, "Le enseñó su oficio.")
    relationships.adjust(engine, villager.id, target.id, 4.0, 3.0)
    villager.current_activity = f"Enseñó a {target.name}"
    desc = f"{villager.name} enseñó a {target.name} a {society.SKILL_NAMES[act.skill]}."
    ev = _done(engine, villager, act, desc)
    engine._add_memory(
        target.id, [villager.id, target.id], 7, desc,
        about_id=villager.id, valence=2, origin_id=ev.id,
    )
    engine._add_memory(villager.id, [villager.id, target.id], 6, desc, origin_id=ev.id)
    return ev


def _follow(
    engine: SimulationEngine, villager: Villager, act: ActiveAction, target: Villager | None
) -> WorldEvent:
    if target is None or villager.position.distance_to(target.position) > 6:
        return _failed(engine, villager, act, f"{villager.name} perdió de vista a quien seguía.")
    villager.needs.social = round(_clamp(villager.needs.social + 6.0), 2)
    villager.current_activity = f"Acompañó a {target.name}"
    desc = f"{villager.name} siguió un rato a {target.name}, que estaba: {target.current_activity.lower()}."
    engine._add_memory(villager.id, [villager.id, target.id], 5, desc)
    return _done(engine, villager, act, desc)


def _refuse(
    engine: SimulationEngine, villager: Villager, act: ActiveAction, target: Villager | None
) -> WorldEvent:
    reason = (act.speech or act.intention or "").strip()
    if act.refuse_what is not None:
        villager.refusals = [
            r for r in villager.refusals
            if (r.what, r.target_id) != (act.refuse_what, act.target_id)
        ][-2:]
        villager.refusals.append(
            Refusal(
                what=act.refuse_what,
                target_id=act.target_id if act.refuse_what == "trade" else None,
                until_day=engine.state.clock.day + (act.due_days or 2),
                reason=reason[:160],
            )
        )
        label = {
            "work": "se niega a trabajar",
            "tax": "se niega a pagar impuestos",
            "trade": f"se niega a comerciar con {target.name if target else 'nadie'}",
        }[act.refuse_what]
        villager.current_activity = label[:1].upper() + label[1:]
        ev = _done(engine, villager, act, f"{villager.name} {label}.", refuse_what=act.refuse_what)
        audience = [target] if act.refuse_what == "trade" and target else [
            v for v in engine.state.villagers if v.id != villager.id
        ]
        for other in audience:
            engine._add_memory(
                other.id, [other.id, villager.id], 6, ev.description, origin_id=ev.id,
            )
        if act.refuse_what == "work":
            incident = society.judge(engine, "refuse_work", villager, None, audience)
            ev.metadata["outcome"] = incident.outcome
        return ev

    request = next(
        (
            r for r in society.open_requests_for(engine, villager.id)
            if target is None or r.from_id == target.id
        ),
        None,
    )
    asker = engine.get_villager(request.from_id) if request else None
    if request is None or asker is None:
        return _failed(engine, villager, act, f"{villager.name} ya no tenía nada que rechazar.")
    request.status = "refused"
    relationships.adjust(engine, asker.id, villager.id, -5.0, -4.0, "Le negó un favor.")
    villager.current_activity = f"Dijo que no a {asker.name}"
    pressure.add(engine, asker, 10, f"{villager.name} te negó lo que le pedías")
    desc = f"{villager.name} dijo que no a lo que le pedía {asker.name}."
    ev = _done(engine, villager, act, desc)
    engine._add_memory(
        asker.id, [asker.id, villager.id], 6, desc,
        about_id=villager.id, valence=-1, origin_id=ev.id,
    )
    engine._add_memory(villager.id, [asker.id, villager.id], 5, desc, origin_id=ev.id)
    if request.group_id is None:
        incident = society.judge(engine, "refuse_help", villager, asker, [asker])
        ev.metadata["outcome"] = incident.outcome
    return ev


def _found_group(
    engine: SimulationEngine, villager: Villager, act: ActiveAction, target: Villager | None
) -> WorldEvent:
    name = (act.group_name or "").strip()
    groups = engine.state.society.groups
    taken = any(g.active and g.name.lower() == name.lower() for g in groups)
    if taken or villager.coins < FOUNDING_COST:
        return _failed(engine, villager, act, f"{villager.name} no pudo fundar {name}.")
    villager.coins -= FOUNDING_COST
    kind = act.group_kind or "guild"
    group = Group(
        id=f"group-{engine.state.clock.tick}-{uuid.uuid4().hex[:5]}",
        name=name,
        kind=kind,
        purpose=(act.speech or act.intention or "")[:200],
        resource=act.resource if kind == "business" else None,
        founder_id=villager.id,
        members=[villager.id],
        treasury=FOUNDING_COST,
        founded_day=engine.state.clock.day,
    )
    groups.append(group)
    villager.current_activity = f"Fundó {name}"
    desc = f"{villager.name} fundó {name} ({society.GROUP_KIND_NAMES[kind]})."
    ev = _done(engine, villager, act, desc, group_id=group.id)
    for v in engine.state.villagers:
        engine._add_memory(v.id, [v.id, villager.id], 6, desc, origin_id=ev.id)
    engine.save()
    return ev


def _join_group(
    engine: SimulationEngine, villager: Villager, act: ActiveAction, target: Villager | None
) -> WorldEvent:
    group = society.find_group(engine, act.target_id)
    if group is None or villager.id in group.members:
        return _failed(engine, villager, act, f"{villager.name} no pudo unirse al grupo.")
    for request in society.open_requests_for(engine, villager.id):
        if request.group_id == group.id:
            request.status = "accepted"
    for member_id in group.members:
        relationships.adjust(engine, member_id, villager.id, 5.0, 4.0)
        relationships.adjust(engine, villager.id, member_id, 5.0, 4.0)
    group.members.append(villager.id)
    villager.current_activity = f"Se unió a {group.name}"
    desc = f"{villager.name} se unió a {group.name}."
    ev = _done(engine, villager, act, desc, group_id=group.id)
    for member_id in group.members:
        engine._add_memory(member_id, list(group.members), 6, desc, origin_id=ev.id)
    return ev


def _leave_group(
    engine: SimulationEngine, villager: Villager, act: ActiveAction, target: Villager | None
) -> WorldEvent:
    group = society.find_group(engine, act.target_id)
    if group is None or villager.id not in group.members:
        return _failed(engine, villager, act, f"{villager.name} ya no estaba en el grupo.")
    members = list(group.members)
    society.leave_group(engine, group, villager)
    villager.current_activity = f"Dejó {group.name}"
    desc = f"{villager.name} dejó {group.name}."
    if not group.active:
        desc = f"{villager.name} dejó {group.name}, que se disolvió."
    ev = _done(engine, villager, act, desc, group_id=group.id)
    for member_id in members:
        engine._add_memory(member_id, members, 6, desc, origin_id=ev.id)
    engine.save()
    return ev


def _heal(
    engine: SimulationEngine, villager: Villager, act: ActiveAction, target: Villager | None
) -> WorldEvent:
    patient = target or villager
    if villager.inventory.get("remedy", 0) < 1 or patient.health >= 95:
        return _failed(engine, villager, act, f"{villager.name} no pudo curar a nadie.")
    villager.inventory["remedy"] -= 1
    # Cura, pero no acorta las 24 horas de quien se recupera
    gain = 35.0 + (10.0 if villager.skills.get("healing", 0) else 0.0)
    patient.health = round(_clamp(patient.health + gain), 2)
    if target is None:
        villager.current_activity = "Se curó las heridas"
        desc = f"{villager.name} se curó las heridas con un remedio."
        engine._add_memory(villager.id, [villager.id], 5, desc)
        return _done(engine, villager, act, desc)
    villager.current_activity = f"Curó a {target.name}"
    desc = f"{villager.name} curó las heridas de {target.name}."
    relationships.adjust(engine, target.id, villager.id, 10.0, 9.0, "Le curó.")
    relationships.adjust(engine, villager.id, target.id, 4.0, 2.0)
    ev = _done(engine, villager, act, desc)
    engine._add_memory(
        target.id, [target.id, villager.id], 7, desc,
        about_id=villager.id, valence=2, origin_id=ev.id,
    )
    engine._add_memory(villager.id, [target.id, villager.id], 6, desc, origin_id=ev.id)
    incident = society.judge(engine, "help", villager, target, [target])
    if incident.norm_id is not None:
        ev.metadata["outcome"] = incident.outcome
    return ev


def _court(
    engine: SimulationEngine, villager: Villager, act: ActiveAction, target: Villager | None
) -> WorldEvent:
    assert target is not None
    problem = relationships.court_problem(engine, villager, target)
    if problem:
        return _failed(engine, villager, act, f"{villager.name} no llegó a declararse.")
    if relationships.would_accept(engine, target, villager):
        relationships.make_couple(engine, villager, target)
        desc = f"{villager.name} se declaró a {target.name} y ahora son pareja."
        villager.current_activity = f"Feliz con {target.name}"
        ev = _done(engine, villager, act, desc, accepted=True)
        for owner, other in ((villager, target), (target, villager)):
            engine._add_memory(
                owner.id, [villager.id, target.id], 9, desc,
                about_id=other.id, valence=3, origin_id=ev.id,
            )
        engine.save()
        return ev
    villager.mood = round(_clamp(villager.mood - 6.0), 2)
    villager.current_activity = "Con el corazón un poco encogido"
    pressure.add(engine, villager, 18, f"te declaraste a {target.name} y te dijo que no")
    desc = f"{villager.name} se declaró a {target.name}, que le dijo con cariño que no."
    ev = _done(engine, villager, act, desc, accepted=False)
    engine._add_memory(
        villager.id, [villager.id, target.id], 7, desc,
        is_private=True, origin_id=f"court-no:{target.id}:{ev.id}",
    )
    engine._add_memory(target.id, [villager.id, target.id], 6, desc, origin_id=ev.id)
    return ev


def _break_up(
    engine: SimulationEngine, villager: Villager, act: ActiveAction, target: Villager | None
) -> WorldEvent:
    if target is None or villager.partner_id != target.id:
        return _failed(engine, villager, act, f"{villager.name} ya no tenía pareja.")
    relationships.end_couple(engine, villager, target)
    desc = f"{villager.name} rompió con {target.name}."
    villager.current_activity = "Pasando página"
    ev = _done(engine, villager, act, desc)
    for owner in (villager, target):
        engine._add_memory(owner.id, [villager.id, target.id], 9, desc, origin_id=ev.id)
    engine.save()
    return ev


def _attack(
    engine: SimulationEngine, villager: Villager, act: ActiveAction, target: Villager | None
) -> WorldEvent | None:
    return combat.finish_attack(engine, villager, act)


def _hunt(
    engine: SimulationEngine, villager: Villager, act: ActiveAction, target: Villager | None
) -> WorldEvent | None:
    return combat.finish_hunt(engine, villager, act)


def _fell_tree(
    engine: SimulationEngine, villager: Villager, act: ActiveAction, target: Villager | None
) -> WorldEvent:
    return forestry.finish_fell(engine, villager, act)


def _demolish(
    engine: SimulationEngine, villager: Villager, act: ActiveAction, target: Villager | None
) -> WorldEvent:
    return forestry.finish_demolish(engine, villager, act)


def _invent(
    engine: SimulationEngine, villager: Villager, act: ActiveAction, target: Villager | None
) -> WorldEvent:
    from app.simulation import planning

    return planning.start_invention(engine, villager, act)


_COMPLETERS = {
    "give": _give,
    "ask": _ask,
    "promise": _promise,
    "take": _take,
    "teach": _teach,
    "follow": _follow,
    "refuse": _refuse,
    "found_group": _found_group,
    "join_group": _join_group,
    "leave_group": _leave_group,
    "invent": _invent,
    "attack": _attack,
    "hunt": _hunt,
    "heal": _heal,
    "court": _court,
    "break_up": _break_up,
    "fell_tree": _fell_tree,
    "demolish": _demolish,
}


def describe(engine: SimulationEngine, act: ActiveAction) -> str:
    target = engine.get_villager(act.target_id) if act.target_id else None
    name = target.name if target else "alguien"
    goods = society.goods_text(act.resource, act.amount, act.coins)
    prey = wildlife.get_animal(engine, act.target_id) if act.action == "hunt" else None
    site = forestry.find_site(engine, act.target_id) if act.action == "demolish" else None
    return {
        "attack": f"Buscando pelea con {name}",
        "hunt": f"Cazando un {wildlife.name_of(prey)}" if prey else "Cazando",
        "heal": f"Curando a {name}" if target else "Curándose",
        "court": f"Yendo a declararse a {name}",
        "break_up": f"Hablando en serio con {name}",
        "give": f"Llevando {goods} a {name}" if target else "Aportando a su grupo",
        "ask": f"Yendo a pedir algo a {name}",
        "promise": f"Dando su palabra a {name}",
        # Los vecinos perciben la actividad: un ladrón no anuncia lo que hace
        "take": f"Rondando cerca de {name}",
        "teach": f"Enseñando a {name}",
        "follow": f"Siguiendo a {name}",
        "refuse": "Plantándose",
        "found_group": f"Fundando {act.group_name}",
        "join_group": "Uniéndose a un grupo",
        "leave_group": "Dejando un grupo",
        "invent": "Dándole vueltas a una idea",
        "fell_tree": "Talando un árbol",
        "demolish": f"Derribando {site.name}" if site else "Derribando",
    }[act.action]


# Al final: combate y fauna importan este módulo
from app.simulation import combat, forestry, wildlife  # noqa: E402
