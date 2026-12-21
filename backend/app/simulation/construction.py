"""Edificios y aportaciones a las obras comunes."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.schemas import BuildingType, Villager, WorldEvent
from app.simulation.world_map import materialize_building
from app.simulation.limits import _clamp

if TYPE_CHECKING:
    from app.simulation.engine import SimulationEngine


BUILDING_SPECS: dict[BuildingType, dict] = {
    "tavern": {"name": "Taberna del Sol", "width": 3, "height": 2, "wood": 4, "stone": 2},
    "granary": {"name": "Granero Comunal", "width": 3, "height": 2, "wood": 4, "stone": 2},
    "town_hall": {"name": "Ayuntamiento", "width": 3, "height": 2, "wood": 5, "stone": 4},
    "watchtower": {"name": "Atalaya de Guardia", "width": 2, "height": 2, "wood": 3, "stone": 4},
    "work_zone": {"name": "Nuevo Taller", "width": 3, "height": 2, "wood": 4, "stone": 2},
    "house": {"name": "Nueva Vivienda", "width": 2, "height": 2, "wood": 3, "stone": 2},
}


def complete_building(
    engine: SimulationEngine, villager: Villager
) -> WorldEvent | None:
    project = engine.state.politics.active_construction
    if project is None or project.completed:
        villager.current_activity = "La obra ya estaba concluida"
        return None
    wood_rem = max(0, project.wood_needed - project.wood_have)
    stone_rem = max(0, project.stone_needed - project.stone_have)
    wood_give = min(wood_rem, villager.inventory.get("wood", 0), 2)
    stone_give = min(stone_rem, villager.inventory.get("stone", 0), 2)
    villager.inventory["wood"] = villager.inventory.get("wood", 0) - wood_give
    villager.inventory["stone"] = villager.inventory.get("stone", 0) - stone_give
    project.wood_have += wood_give
    project.stone_have += stone_give
    villager.coins += wood_give + stone_give
    engine._grant_trait(villager, "solidario")

    if (
        project.wood_have >= project.wood_needed
        and project.stone_have >= project.stone_needed
    ):
        project.completed = True
        new_zone = materialize_building(engine.state.world_map, project)
        engine.state.politics.active_construction = None
        desc = (
            f"¡Construcción completada! {villager.name} finalizó {new_zone.name} "
            f"({new_zone.zone_type}) en ({new_zone.x}, {new_zone.y})."
        )
        for v in engine.state.villagers:
            v.mood = round(_clamp(v.mood + 15.0), 2)
            engine._add_memory(v.id, [v.id, villager.id], 8, desc)
        villager.current_activity = f"Inauguró {new_zone.name}"
        engine.save()
        return engine._record_event(
            "world",
            villager.id,
            new_zone.id,
            desc,
            metadata={"building_type": project.building_type, "zone_id": new_zone.id},
        )

    desc = (
        f"{villager.name} aportó {wood_give} madera y {stone_give} piedra a "
        f"{project.name} ({project.wood_have}/{project.wood_needed} madera, "
        f"{project.stone_have}/{project.stone_needed} piedra)."
    )
    villager.current_activity = f"Construyendo {project.name}"
    engine._add_memory(villager.id, [villager.id], 6, desc)
    return engine._record_event("action", villager.id, project.id, desc)
