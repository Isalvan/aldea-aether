"""Conversaciones y vínculos entre habitantes."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from app.schemas import ActiveAction, Relationship, Villager, WorldEvent
from app.simulation import gossip, pressure
from app.simulation.limits import _clamp

if TYPE_CHECKING:
    from app.simulation.engine import SimulationEngine


def complete_conversation(
    engine: SimulationEngine, villager: Villager, act: ActiveAction
) -> WorldEvent | None:
    tick = engine.state.clock.tick
    day = engine.state.clock.day
    time_str = engine.state.clock.time_str
    target = engine.get_villager(act.target_id) if act.target_id else None
    if target is None:
        return None
    if villager.position.distance_to(target.position) > 4:
        villager.current_activity = f"No alcanzó a {target.name}"
        if villager.active_conversation_with == target.id:
            engine._clear_villager_conversation(villager)
        return engine._record_event(
            "social",
            villager.id,
            target.id,
            f"{villager.name} quiso hablar con {target.name}, pero ya se había marchado.",
        )
    speech = act.speech or f"Hola {target.name.split()[0]}, qué gusto verte."
    villager.needs.social = round(_clamp(villager.needs.social + 18.0), 2)
    target.needs.social = round(_clamp(target.needs.social + 14.0), 2)
    villager.last_speech = speech

    # Determinar si es continuación, suma a charla grupal (máx. 4) o nueva charla 1:1
    in_same_conv = (
        villager.active_conversation_with == target.id
        or (
            villager.conversation_participants
            and target.id in villager.conversation_participants
        )
    )
    joining_existing = (
        not in_same_conv
        and target.active_conversation_with is not None
        and villager.id not in target.conversation_participants
    )

    if joining_existing:
        base_parts = list(target.conversation_participants) or [
            target.id,
            target.active_conversation_with,
        ]
        participants = sorted(set(base_parts) | {villager.id})[:4]
        conv_type = "group" if len(participants) >= 3 else "one_on_one"
        turns = 2
        for pid in participants:
            member = engine.get_villager(pid)
            if member is None:
                continue
            member.conversation_type = conv_type
            member.conversation_participants = list(participants)
            member.conversation_turns_left = turns
            if pid != villager.id:
                member.active_conversation_with = villager.id
                member.last_heard_speech = speech
                member.next_decision_tick = min(member.next_decision_tick, tick + 1)
                member.needs.social = round(_clamp(member.needs.social + 8.0), 2)
            else:
                member.active_conversation_with = target.id
        aff_delta, trust_delta = 5.0, 3.5
        turn_meta = {
            "multi_turn": True,
            "conversation_type": conv_type,
            "participants": participants,
            "turns_left": turns,
            "closed": False,
        }
    elif in_same_conv and villager.conversation_turns_left > 0:
        participants = (
            list(villager.conversation_participants)
            if villager.conversation_participants
            else sorted({villager.id, target.id})
        )
        conv_type = "group" if len(participants) >= 3 else "one_on_one"
        next_turns = max(0, villager.conversation_turns_left - 1)
        if next_turns > 0:
            for pid in participants:
                member = engine.get_villager(pid)
                if member is None:
                    continue
                member.conversation_type = conv_type
                member.conversation_participants = list(participants)
                member.conversation_turns_left = next_turns
                if pid != villager.id:
                    member.active_conversation_with = villager.id
                    member.last_heard_speech = speech
                    member.next_decision_tick = min(
                        member.next_decision_tick, tick + 1
                    )
            aff_delta, trust_delta = 5.0, 3.5
            turn_meta = {
                "multi_turn": True,
                "conversation_type": conv_type,
                "participants": participants,
                "turns_left": next_turns,
                "closed": False,
            }
        else:
            # Cierre de diálogo multi-turno (1:1 o grupal)
            name_by_id = {v.id: v.name for v in engine.state.villagers}
            names = ", ".join(name_by_id.get(pid, pid) for pid in participants)
            close_desc = (
                f"Concluyó una charla grupal entre {names}."
                if conv_type == "group"
                else f"{villager.name} y {target.name} concluyeron una animada conversación 1:1."
            )
            for pid in participants:
                member = engine.get_villager(pid)
                if member is not None:
                    engine._clear_villager_conversation(member)
                    engine._add_memory(pid, participants, 7, close_desc)
            aff_delta, trust_delta = 7.5, 5.0
            turn_meta = {
                "multi_turn": True,
                "conversation_type": conv_type,
                "participants": participants,
                "turns_left": 0,
                "closed": True,
            }
    else:
        # Abrir nueva conversación 1:1 limpia
        participants = sorted({villager.id, target.id})
        conv_type = "one_on_one"
        initial_turns = 2
        villager.active_conversation_with = target.id
        villager.conversation_type = conv_type
        villager.conversation_participants = list(participants)
        villager.conversation_turns_left = initial_turns
        target.active_conversation_with = villager.id
        target.conversation_type = conv_type
        target.conversation_participants = list(participants)
        target.conversation_turns_left = initial_turns
        target.last_heard_speech = speech
        target.next_decision_tick = min(target.next_decision_tick, tick + 1)
        aff_delta, trust_delta = 4.5, 3.0
        turn_meta = {
            "multi_turn": True,
            "conversation_type": conv_type,
            "participants": participants,
            "turns_left": initial_turns,
            "closed": False,
        }

    villager.current_activity = (
        "En charla grupal"
        if conv_type == "group"
        else f"Conversó con {target.name}"
    )

    # Actualizar vínculos y recuerdos con todos los participantes
    for pid in participants:
        if pid == villager.id:
            continue
        peer = engine.get_villager(pid)
        if peer is not None:
            update_pair(
                engine,
                villager,
                peer,
                affinity_delta=aff_delta if pid == target.id else aff_delta * 0.5,
                trust_delta=trust_delta if pid == target.id else trust_delta * 0.5,
                summary=f"Conversaron el día {day} a las {time_str}.",
            )

    group_label = " (charla grupal)" if conv_type == "group" else ""
    desc = f"{villager.name} conversó con {target.name}{group_label}: «{speech}»"
    for pid in participants:
        engine._add_memory(pid, participants, 6, desc)
    event = engine._record_event(
        "conversation",
        villager.id,
        target.id,
        desc,
        speech=speech,
        metadata=turn_meta,
    )
    gossip.share(engine, villager, target)
    return event


# ----------------------------------------------------------------------
# Parejas
# ----------------------------------------------------------------------

COURT_AFFINITY = 35.0
COURT_TRUST = 25.0
COURT_WAIT_DAYS = 3


def court_problem(engine: SimulationEngine, suitor: Villager, other: Villager) -> str | None:
    """Por qué no puede declararse ahora, o None si puede."""
    if suitor.partner_id is not None:
        return "Ya tengo pareja."
    if other.partner_id is not None:
        return f"{other.name} ya tiene pareja."
    since = engine.state.clock.tick - COURT_WAIT_DAYS * 24 * 60 // engine.settings.minutes_per_tick
    if any(
        m.tick > since and (m.origin_id or "").startswith(f"court-no:{other.id}:")
        for m in engine.memories.get(suitor.id, [])
    ):
        return f"{other.name} me dijo que no hace poco; esperaré."
    return None


def would_accept(engine: SimulationEngine, chosen: Villager, suitor: Villager) -> bool:
    rel = engine.relationships.get((chosen.id, suitor.id))
    return rel is not None and rel.affinity >= COURT_AFFINITY and rel.trust >= COURT_TRUST


def make_couple(engine: SimulationEngine, a: Villager, b: Villager) -> None:
    for one, other in ((a, b), (b, a)):
        one.partner_id = other.id
        one.partner_since_day = engine.state.clock.day
        one.mood = round(_clamp(one.mood + 15.0), 2)
        adjust(engine, one.id, other.id, 12.0, 10.0, "Son pareja.")


def end_couple(engine: SimulationEngine, a: Villager, b: Villager) -> None:
    for one, other in ((a, b), (b, a)):
        one.partner_id = one.partner_since_day = None
        one.mood = round(_clamp(one.mood - 10.0), 2)
        one.needs_reflection = True
        adjust(engine, one.id, other.id, -6.0, -4.0, "Fueron pareja.")


def check_couples(engine: SimulationEngine) -> None:
    """Una pareja en la que alguien ya no soporta al otro se rompe sola."""
    for villager in engine.state.villagers:
        partner = engine.get_villager(villager.partner_id) if villager.partner_id else None
        if partner is None:
            continue
        rel = engine.relationships.get((villager.id, partner.id))
        if rel is None or rel.affinity >= -10:
            continue
        end_couple(engine, villager, partner)
        desc = f"{villager.name} y {partner.name} ya no son pareja."
        ev = engine._record_event(
            "social", villager.id, partner.id, desc,
            metadata={"primitive": "break_up", "ok": True},
        )
        for owner in (villager, partner):
            engine._add_memory(owner.id, [villager.id, partner.id], 9, desc, origin_id=ev.id)
            pressure.add(engine, owner, 20, "rompiste con tu pareja")


def update_pair(
    engine: SimulationEngine,
    a: Villager,
    b: Villager,
    affinity_delta: float,
    trust_delta: float,
    summary: str,
) -> tuple[Relationship, Relationship]:
    tick = engine.state.clock.tick
    rel_ab = engine.relationships.get((a.id, b.id)) or Relationship(
        villager_id=a.id, target_id=b.id
    )
    rel_ba = engine.relationships.get((b.id, a.id)) or Relationship(
        villager_id=b.id, target_id=a.id
    )

    for rel in (rel_ab, rel_ba):
        rel.affinity = round(_clamp(rel.affinity + affinity_delta, -100.0, 100.0), 2)
        rel.trust = round(_clamp(rel.trust + trust_delta, -100.0, 100.0), 2)
        rel.interactions_count += 1
        rel.last_interaction_tick = tick
        rel.summary = summary

    engine.relationships[(a.id, b.id)] = rel_ab
    engine.relationships[(b.id, a.id)] = rel_ba
    return rel_ab, rel_ba


def _vocative(engine: SimulationEngine, speech: str) -> tuple[re.Match[str], Villager] | None:
    """A quién se dirige una frase que empieza por «Sofía, …» u «Hola, Sofía…»."""
    match = re.match(r"\W*(?:(?:hola|oye|buenos días|buenas)\W+)?(\w+)(?=\s*[,:!.…])", speech, re.I)
    if match is None:
        return None
    word = match.group(1).lower()
    person = next(
        (v for v in engine.state.villagers if v.name.split()[0].lower() == word), None
    )
    return (match, person) if person else None


def addressee(engine: SimulationEngine, speaker: Villager, speech: str | None) -> Villager | None:
    """El vecino al que nombra la frase, si anda lo bastante cerca para hablarle."""
    found = _vocative(engine, speech or "")
    if found is None or found[1].id == speaker.id:
        return None
    return found[1] if speaker.position.distance_to(found[1].position) <= 15 else None


def address_to(engine: SimulationEngine, target: Villager, speech: str) -> str:
    """Si la frase llama por su nombre a otro, la dirige a quien va a oírla."""
    found = _vocative(engine, speech)
    if found is None or found[1].id == target.id:
        return speech
    start, end = found[0].span(1)
    return speech[:start] + target.name.split()[0] + speech[end:]


def adjust(
    engine: SimulationEngine,
    villager_id: str,
    target_id: str,
    affinity_delta: float,
    trust_delta: float,
    summary: str | None = None,
) -> Relationship:
    """Cambia lo que uno siente por otro sin suponer que es recíproco."""
    rel = engine.relationships.get((villager_id, target_id)) or Relationship(
        villager_id=villager_id, target_id=target_id
    )
    rel.affinity = round(_clamp(rel.affinity + affinity_delta, -100.0, 100.0), 2)
    rel.trust = round(_clamp(rel.trust + trust_delta, -100.0, 100.0), 2)
    if summary:
        rel.summary = summary
        rel.interactions_count += 1
        rel.last_interaction_tick = engine.state.clock.tick
    engine.relationships[(villager_id, target_id)] = rel
    return rel
