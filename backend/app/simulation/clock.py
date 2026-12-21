"""Reloj simulado y ciclo de día y noche desacoplado de la interfaz."""

from __future__ import annotations

from app.schemas import DayPhase, WorldClock


def compute_day_phase(hour: int) -> DayPhase:
    if 5 <= hour < 7:
        return "dawn"
    if 7 <= hour < 12:
        return "morning"
    if 12 <= hour < 18:
        return "afternoon"
    if 18 <= hour < 21:
        return "evening"
    return "night"


def format_time(hour: int, minute: int) -> str:
    return f"{hour:02d}:{minute:02d}"


def advance_clock(clock: WorldClock, minutes_per_tick: int = 5) -> WorldClock:
    """Avanza el reloj simulado un tick si no está en pausa."""
    if clock.paused:
        return clock

    total_minutes = clock.hour * 60 + clock.minute + minutes_per_tick
    day_increment, rem_minutes = divmod(total_minutes, 24 * 60)
    new_hour, new_minute = divmod(rem_minutes, 60)
    new_day = clock.day + day_increment

    return clock.model_copy(
        update={
            "tick": clock.tick + 1,
            "day": new_day,
            "hour": new_hour,
            "minute": new_minute,
            "time_str": format_time(new_hour, new_minute),
            "day_phase": compute_day_phase(new_hour),
        }
    )
