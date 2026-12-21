"""Población inicial de 10 habitantes en español con identidad, historia y vínculos."""

from __future__ import annotations

import uuid

from app.schemas import (
    Memory,
    Position,
    Relationship,
    Villager,
    VillagerAppearance,
    VillagerNeeds,
    WorldMap,
)
from app.simulation.world_map import find_nearest_walkable, get_zone_by_id, is_walkable


def create_initial_villagers(
    world_map: WorldMap,
) -> tuple[list[Villager], dict[tuple[str, str], Relationship], dict[str, list[Memory]]]:
    """Crea los 10 habitantes iniciales, sus vínculos base y sus recuerdos iniciales."""
    specs = [
        {
            "id": "villager-01",
            "name": "Lucía Herrera",
            "role": "Panadera",
            "personality": ["cálida", "trabajadora", "observadora"],
            "backstory": "Creció aprendiendo a hornear con su abuela y sueña con que nadie pase hambre en Aldea Aether.",
            "appearance": VillagerAppearance(
                skin_tone="#f2c9a0",
                hair_color="#5a3825",
                shirt_color="#e07a5f",
                pants_color="#3d405b",
                accessory="delantal",
            ),
            "home_id": "house-01",
            "needs": VillagerNeeds(hunger=84, energy=88, social=74),
            "inventory": {"food": 4, "wood": 1, "stone": 0, "herbs": 1, "craft": 1, "bread": 0, "remedy": 0, "tools": 0, "weapons": 0},
            "goals": ["Mantener bien surtida la despensa", "Charlar con los vecinos en la plaza"],
            "preferences": ["food", "talk", "work"],
            "start_offset": (22, 16),
        },
        {
            "id": "villager-02",
            "name": "Mateo Navarro",
            "role": "Carpintero",
            "personality": ["metódico", "paciente", "leal"],
            "backstory": "Llegó hace años buscando madera noble y construyó la mitad de los tejados del pueblo.",
            "appearance": VillagerAppearance(
                skin_tone="#e5b88b",
                hair_color="#2f2926",
                shirt_color="#2a9d8f",
                pants_color="#5c4033",
                accessory="gorra",
            ),
            "home_id": "house-02",
            "needs": VillagerNeeds(hunger=78, energy=90, social=62),
            "inventory": {"food": 2, "wood": 4, "stone": 1, "herbs": 0, "craft": 2, "bread": 0, "remedy": 0, "tools": 1, "weapons": 0},
            "goals": ["Reunir madera del bosque", "Fabricar muebles útiles en el taller"],
            "preferences": ["wood", "work", "trade"],
            "start_offset": (15, 15),
        },
        {
            "id": "villager-03",
            "name": "Carmen Vega",
            "role": "Herbolaria",
            "personality": ["curiosa", "serena", "empática"],
            "backstory": "Conoce cada planta del valle y guarda un cuaderno secreto con remedios antiguos.",
            "appearance": VillagerAppearance(
                skin_tone="#f0c39a",
                hair_color="#8c4a27",
                shirt_color="#6a994e",
                pants_color="#386641",
                accessory="bolso",
            ),
            "home_id": "house-03",
            "needs": VillagerNeeds(hunger=80, energy=82, social=68),
            "inventory": {"food": 2, "wood": 1, "stone": 0, "herbs": 4, "craft": 1, "bread": 0, "remedy": 1, "tools": 0, "weapons": 0},
            "goals": ["Recolectar hierbas frescas", "Intercambiar remedios por provisiones"],
            "preferences": ["herbs", "gather", "trade"],
            "start_offset": (16, 26),
        },
        {
            "id": "villager-04",
            "name": "Diego Morales",
            "role": "Herrero",
            "personality": ["directo", "orgulloso", "protector"],
            "backstory": "Forjó las herramientas con las que se fundó el huerto; habla poco pero siempre cumple su palabra.",
            "appearance": VillagerAppearance(
                skin_tone="#d9a577",
                hair_color="#1f1f1f",
                shirt_color="#6c757d",
                pants_color="#2b2d42",
                accessory="martillo",
            ),
            "home_id": "house-04",
            "needs": VillagerNeeds(hunger=72, energy=86, social=54),
            "inventory": {"food": 2, "wood": 1, "stone": 4, "herbs": 0, "craft": 2, "bread": 0, "remedy": 0, "tools": 1, "weapons": 0},
            "goals": ["Conseguir piedra de la cantera", "Forjar herramientas resistentes"],
            "preferences": ["stone", "work", "trade"],
            "start_offset": (31, 15),
        },
        {
            "id": "villager-05",
            "name": "Sofía Delgado",
            "role": "Agricultora",
            "personality": ["optimista", "enérgica", "generosa"],
            "backstory": "Convirtió un terreno pedregoso en el Huerto del Este y celebra cada buena cosecha con todos.",
            "appearance": VillagerAppearance(
                skin_tone="#e8b88f",
                hair_color="#b5651d",
                shirt_color="#e9c46a",
                pants_color="#4a5759",
                accessory="sombrero",
            ),
            "home_id": "house-05",
            "needs": VillagerNeeds(hunger=86, energy=84, social=76),
            "inventory": {"food": 5, "wood": 1, "stone": 0, "herbs": 1, "craft": 0, "bread": 0, "remedy": 0, "tools": 0, "weapons": 0},
            "goals": ["Cuidar el huerto del este", "Compartir fruta con los vecinos"],
            "preferences": ["food", "gather", "talk"],
            "start_offset": (35, 20),
        },
        {
            "id": "villager-06",
            "name": "Javier Ruiz",
            "role": "Leñador",
            "personality": ["aventurero", "burlón", "independiente"],
            "backstory": "Prefiere el olor del pino al bullicio, aunque nunca se pierde una buena historia en la plaza.",
            "appearance": VillagerAppearance(
                skin_tone="#d49e72",
                hair_color="#4a3728",
                shirt_color="#bc4749",
                pants_color="#343a40",
                accessory="pañuelo",
            ),
            "home_id": "house-06",
            "needs": VillagerNeeds(hunger=76, energy=92, social=60),
            "inventory": {"food": 2, "wood": 5, "stone": 0, "herbs": 0, "craft": 0, "bread": 0, "remedy": 0, "tools": 0, "weapons": 0},
            "goals": ["Talar madera en el bosque oeste", "Intercambiar madera por comida"],
            "preferences": ["wood", "gather", "trade"],
            "start_offset": (9, 15),
        },
        {
            "id": "villager-07",
            "name": "Elena Castro",
            "role": "Comerciante",
            "personality": ["astuta", "sociable", "ambiciosa"],
            "backstory": "Organiza los trueques de la aldea y conoce los gustos, necesidades y rumores de cada casa.",
            "appearance": VillagerAppearance(
                skin_tone="#f1c7a4",
                hair_color="#3b2314",
                shirt_color="#9b5de5",
                pants_color="#2b2d42",
                accessory="bufanda",
            ),
            "home_id": "house-07",
            "needs": VillagerNeeds(hunger=82, energy=80, social=82),
            "inventory": {"food": 3, "wood": 2, "stone": 2, "herbs": 2, "craft": 2, "bread": 0, "remedy": 0, "tools": 0, "weapons": 0},
            "goals": ["Impulsar el trueque en el mercado", "Conocer los planes de los vecinos"],
            "preferences": ["trade", "talk", "work"],
            "start_offset": (23, 21),
        },
        {
            "id": "villager-08",
            "name": "Tomás Serrano",
            "role": "Cantero",
            "personality": ["reflexivo", "tenaz", "reservado"],
            "backstory": "Esculpe los adoquines de la plaza y disfruta observando el cielo al atardecer.",
            "appearance": VillagerAppearance(
                skin_tone="#cfa078",
                hair_color="#6c757d",
                shirt_color="#457b9d",
                pants_color="#264653",
                accessory="chaleco",
            ),
            "home_id": "house-08",
            "needs": VillagerNeeds(hunger=74, energy=85, social=52),
            "inventory": {"food": 2, "wood": 0, "stone": 4, "herbs": 0, "craft": 1, "bread": 0, "remedy": 0, "tools": 0, "weapons": 0},
            "goals": ["Extraer piedra de la cantera", "Mantener firmes los caminos de la aldea"],
            "preferences": ["stone", "gather", "work"],
            "start_offset": (34, 26),
        },
        {
            "id": "villager-09",
            "name": "Clara Mendoza",
            "role": "Cronista",
            "personality": ["creativa", "curiosa", "conversadora"],
            "backstory": "Anota en su diario cada conversación memorable y sueña con escribir la historia de Aldea Aether.",
            "appearance": VillagerAppearance(
                skin_tone="#f4cfb0",
                hair_color="#2b1b17",
                shirt_color="#f4a261",
                pants_color="#4a4e69",
                accessory="libreta",
            ),
            "home_id": "house-09",
            "needs": VillagerNeeds(hunger=80, energy=78, social=85),
            "inventory": {"food": 3, "wood": 1, "stone": 0, "herbs": 2, "craft": 1, "bread": 0, "remedy": 0, "tools": 0, "weapons": 0},
            "goals": ["Escuchar historias en la plaza", "Registrar los sucesos importantes del día"],
            "preferences": ["talk", "walk", "trade"],
            "start_offset": (25, 17),
        },
        {
            "id": "villager-10",
            "name": "Andrés Molina",
            "role": "Explorador",
            "personality": ["inquieto", "ingenioso", "amigable"],
            "backstory": "Recorre los límites de la aldea buscando fruta silvestre, atajos y noticias nuevas.",
            "appearance": VillagerAppearance(
                skin_tone="#dfb086",
                hair_color="#5c4033",
                shirt_color="#3a86ff",
                pants_color="#3d405b",
                accessory="capa",
            ),
            "home_id": "house-10",
            "needs": VillagerNeeds(hunger=75, energy=90, social=70),
            "inventory": {"food": 3, "wood": 2, "stone": 1, "herbs": 1, "craft": 0, "bread": 0, "remedy": 0, "tools": 0, "weapons": 0},
            "goals": ["Explorar el manzanar del norte", "Ayudar a conseguir recursos escasos"],
            "preferences": ["gather", "walk", "talk"],
            "start_offset": (29, 8),
        },
    ]

    villagers: list[Villager] = []
    memories: dict[str, list[Memory]] = {}
    used_start_tiles: set[tuple[int, int]] = set()

    for idx, spec in enumerate(specs):
        home_zone = get_zone_by_id(world_map, spec["home_id"])
        home_pos = home_zone.center if home_zone else Position(x=15, y=11)
        sx, sy = spec["start_offset"]
        start_pos = Position(x=sx, y=sy)
        if not is_walkable(world_map, sx, sy) or (sx, sy) in used_start_tiles:
            candidate = find_nearest_walkable(world_map, start_pos)
            for radius in range(0, 6):
                found = None
                for dx in range(-radius, radius + 1):
                    for dy in range(-radius, radius + 1):
                        nx, ny = candidate.x + dx, candidate.y + dy
                        if (
                            is_walkable(world_map, nx, ny)
                            and (nx, ny) not in used_start_tiles
                        ):
                            found = Position(x=nx, y=ny)
                            break
                    if found is not None:
                        break
                if found is not None:
                    start_pos = found
                    break
        used_start_tiles.add((start_pos.x, start_pos.y))
        villager = Villager(
            id=spec["id"],
            name=spec["name"],
            role=spec["role"],
            personality=spec["personality"],
            backstory=spec["backstory"],
            appearance=spec["appearance"],
            position=start_pos,
            home_id=spec["home_id"],
            home_position=home_pos,
            needs=spec["needs"],
            inventory=spec["inventory"],
            goals=spec["goals"],
            preferences=spec["preferences"],
            current_activity="Iniciando el día en Aldea Aether",
            next_decision_tick=idx % 3,
        )
        villagers.append(villager)
        memories[villager.id] = [
            Memory(
                id=f"mem-init-{villager.id}-{uuid.uuid4().hex[:6]}",
                owner_id=villager.id,
                tick=0,
                day=1,
                time_str="07:00",
                participants=[villager.id],
                importance=6,
                description=f"Amanece un nuevo día en Aldea Aether. {villager.backstory}",
                is_private=False,
            )
        ]

    # Vínculos iniciales orgánicos (amistades, cooperación y una leve rivalidad)
    relationships: dict[tuple[str, str], Relationship] = {}
    initial_links = [
        ("villager-01", "villager-05", 35.0, 30.0, "Colaboran a menudo entre el huerto y la panadería."),
        ("villager-02", "villager-06", 28.0, 25.0, "Javier abastece de madera el taller de Mateo."),
        ("villager-03", "villager-07", 24.0, 20.0, "Comparten espacio en el mercado y la botica."),
        ("villager-04", "villager-08", 30.0, 32.0, "Trabajan juntos con la piedra de la cantera."),
        ("villager-09", "villager-01", 26.0, 22.0, "A Clara le encanta conversar con Lucía en la plaza."),
        ("villager-07", "villager-04", -12.0, -5.0, "Discutieron hace poco por el precio de unas herramientas."),
        ("villager-10", "villager-05", 20.0, 18.0, "Andrés suele traer noticias del manzanar del norte."),
    ]
    for a, b, aff, trust, summary in initial_links:
        relationships[(a, b)] = Relationship(
            villager_id=a,
            target_id=b,
            affinity=aff,
            trust=trust,
            interactions_count=2,
            last_interaction_tick=0,
            summary=summary,
        )
        relationships[(b, a)] = Relationship(
            villager_id=b,
            target_id=a,
            affinity=aff,
            trust=trust,
            interactions_count=2,
            last_interaction_tick=0,
            summary=summary,
        )

    return villagers, relationships, memories
