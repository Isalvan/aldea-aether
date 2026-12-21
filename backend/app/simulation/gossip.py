"""Rumores: un recuerdo solo pasa a otro si alguien se lo cuenta, y puede deformarse."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from app.schemas import Memory, Villager, WorldEvent

if TYPE_CHECKING:
    from app.simulation.engine import SimulationEngine

_PREFIX = re.compile(r"^.{0,40}? le contó que ")


def _worth_telling(
    engine: SimulationEngine, speaker: Villager, listener: Villager
) -> Memory | None:
    known = {m.origin_id for m in engine.memories.get(listener.id, []) if m.origin_id}
    options = [
        m
        for m in engine.memories.get(speaker.id, [])
        if m.about_id is not None
        and m.origin_id is not None
        and m.origin_id not in known
        and not m.is_private
        and m.kind in ("fact", "rumor")
        and listener.id not in (m.about_id, m.source_id)
        and speaker.id != m.about_id
        and engine.state.clock.day - m.day <= 6
    ]
    return max(options, key=lambda m: (abs(m.valence), m.importance, m.tick), default=None)


def _distort(engine: SimulationEngine, text: str) -> str:
    """De vez en cuando la historia crece al pasar de boca en boca."""
    if engine._autonomy_rng.random() >= 0.25:
        return text
    return re.sub(r"\b(\d+) de ", lambda m: f"{int(m.group(1)) + 2} de ", text, count=1)


def share(
    engine: SimulationEngine, speaker: Villager, listener: Villager
) -> WorldEvent | None:
    # Aquí para no crear un ciclo: las conversaciones importan este módulo
    from app.simulation import relationships

    memory = _worth_telling(engine, speaker, listener)
    if memory is None or memory.about_id is None:
        return None
    subject = engine.get_villager(memory.about_id)
    if subject is None:
        return None
    story = _distort(engine, _PREFIX.sub("", memory.description))
    bond = engine.relationships.get((listener.id, speaker.id))
    trust = bond.trust if bond else 0.0
    # Se cree más a quien inspira confianza
    credit = max(0.1, min(1.0, 0.4 + trust / 100.0))
    engine._add_memory(
        listener.id,
        [listener.id, speaker.id, subject.id],
        max(4, memory.importance - 1),
        f"{speaker.name} le contó que {story}",
        kind="rumor",
        about_id=subject.id,
        valence=int(round(memory.valence * credit)),
        source_id=speaker.id,
        origin_id=memory.origin_id,
    )
    relationships.adjust(
        engine, listener.id, subject.id, memory.valence * 3.0 * credit, memory.valence * 3.0 * credit
    )
    return engine._record_event(
        "social",
        speaker.id,
        listener.id,
        f"{speaker.name} contó a {listener.name}: «{story}»",
        metadata={"primitive": "rumor", "about_id": subject.id},
    )
