"""Conversaciones y vínculos entre habitantes."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.schemas import ActiveAction, Relationship, Villager, WorldEvent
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
    return engine._record_event(
        "conversation",
        villager.id,
        target.id,
        desc,
        speech=speech,
        metadata=turn_meta,
    )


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
