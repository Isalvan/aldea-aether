"""Paquete de simulación del mundo, mapa, habitantes y motor."""

from app.simulation.clock import advance_clock, compute_day_phase, format_time
from app.simulation.engine import SimulationEngine
from app.simulation.pathfinding import find_path
from app.simulation.rules_decider import RuleBasedDecider
from app.simulation.villagers import create_initial_villagers
from app.simulation.world_map import (
    create_world_map,
    find_buildable_plot,
    find_nearest_walkable,
    get_resource_node,
    get_zone_by_id,
    is_walkable,
    materialize_building,
)

__all__ = [
    "SimulationEngine",
    "RuleBasedDecider",
    "advance_clock",
    "compute_day_phase",
    "format_time",
    "find_path",
    "create_initial_villagers",
    "create_world_map",
    "find_buildable_plot",
    "find_nearest_walkable",
    "get_resource_node",
    "get_zone_by_id",
    "is_walkable",
    "materialize_building",
]
