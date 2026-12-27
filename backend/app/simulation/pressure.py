"""La presión de cada uno y lo que hace con ella.

Las reglas solo suman y restan presión por lo que de verdad le pasa. Qué hacer cuando
pesa demasiado, y en qué consiste perder el norte, lo decide el modelo: aquí no hay
sorteos ni locuras escritas.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.schemas import Mania, Villager, WorldEvent
from app.simulation.limits import _clamp

if TYPE_CHECKING:
    from app.simulation.engine import SimulationEngine

# A partir de aquí se le pregunta qué hace
LOADED = 50.0
# Lo que queda dentro al desahogarse o al pasarse la manía
VENT_RELIEF = 35.0
AFTER_MANIA = 20.0
MAX_MANIA_DAYS = 5
MAX_CAUSES = 5
# Distancia a la que un vecino nota que alguien anda raro
NOTICE_RANGE = 10


def add(engine: SimulationEngine, villager: Villager, amount: float, cause: str) -> None:
    """Suma presión y guarda el motivo, que es lo que se le contará al preguntar."""
    if villager.mania is not None:
        return
    villager.pressure = round(_clamp(villager.pressure + amount), 2)
    villager.strain = [*villager.strain, f"D{engine.state.clock.day}: {cause}"][-MAX_CAUSES:]


def relieve(villager: Villager, amount: float) -> None:
    villager.pressure = round(_clamp(villager.pressure - amount), 2)


def body_tick(engine: SimulationEngine, villager: Villager) -> None:
    """Pasar hambre o no poder con el alma va pesando."""
    needs = villager.needs
    if villager.mania is not None or (needs.hunger >= 20 and needs.energy >= 15):
        return
    villager.pressure = round(_clamp(villager.pressure + 0.1), 2)
    cause = "pasaste hambre" if needs.hunger < 20 else "anduviste sin fuerzas de puro sueño"
    note = f"D{engine.state.clock.day}: {cause}"
    if note not in villager.strain:
        villager.strain = [*villager.strain, note][-MAX_CAUSES:]


def new_day(engine: SimulationEngine) -> None:
    """Un día tranquilo descarga algo y las manías se pasan."""
    day = engine.state.clock.day
    for villager in engine.state.villagers:
        mania = villager.mania
        if mania is None:
            relieve(villager, 4.0 if villager.mood >= 70 else 2.0)
            if villager.pressure == 0:
                villager.strain = []
        elif day > mania.until_day:
            villager.mania = None
            villager.pressure, villager.strain = AFTER_MANIA, []
            villager.needs_reflection = True
            desc = f"A {villager.name} se le ha pasado aquello."
            ev = engine._record_event("social", villager.id, None, desc, metadata={"mania_over": True})
            engine._add_memory(
                villager.id, [villager.id], 8,
                f"Se me ha pasado. Estos días me dio por esto: {mania.text}",
                is_private=True, origin_id=ev.id,
            )


def resolve(
    engine: SimulationEngine,
    villager: Villager,
    choice: str,
    reason: str,
    mania: str = "",
    days: int = 0,
) -> WorldEvent | None:
    """Lleva al mundo lo que el habitante ha decidido hacer con su presión."""
    if choice == "desahogarme":
        relieve(villager, VENT_RELIEF)
        villager.strain = []
        villager.last_speech = reason
        ev = engine._record_event(
            "social", villager.id, None, f"{villager.name} se desahoga.",
            speech=reason or None, metadata={"vent": True, "source": "ollama"},
        )
        _witness(engine, villager, f"{villager.name} se desahogó: «{reason}»", ev.id, 5)
        return ev
    if choice != "perder_el_norte" or not mania:
        return None
    day = engine.state.clock.day
    days = max(1, min(MAX_MANIA_DAYS, days or 2))
    villager.mania = Mania(text=mania, since_day=day, until_day=day + days - 1)
    villager.needs_reflection = True
    desc = f"{villager.name} ha perdido el norte: {mania}"
    ev = engine._record_event(
        "social", villager.id, None, desc,
        speech=reason or None, metadata={"mania": True, "days": days, "source": "ollama"},
    )
    engine._add_memory(villager.id, [villager.id], 9, f"He perdido el norte: {mania}", origin_id=ev.id)
    _witness(engine, villager, desc, ev.id, 7)
    return ev


def _witness(
    engine: SimulationEngine, villager: Villager, desc: str, origin: str, importance: int
) -> None:
    for other in engine.state.villagers:
        if other.id != villager.id and other.position.distance_to(villager.position) <= NOTICE_RANGE:
            engine._add_memory(
                other.id, [other.id, villager.id], importance, desc,
                about_id=villager.id, origin_id=origin,
            )


def context_for(engine: SimulationEngine, villager: Villager) -> dict[str, object]:
    """Lo que pesa sobre su conducta: su manía y las que tiene a la vista."""
    return {
        "my_mania": villager.mania.text if villager.mania else None,
        "odd": [
            f"{other.name} ({other.id}) lleva unos días raro: {other.mania.text}"
            for other in engine.state.villagers
            if other.id != villager.id
            and other.mania is not None
            and other.position.distance_to(villager.position) <= NOTICE_RANGE
        ][:3],
    }
