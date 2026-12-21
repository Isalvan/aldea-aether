"""Traduce ideas en lenguaje libre a las piezas que el motor sabe ejecutar.

El modelo suele traer ya los pasos. Este intérprete por palabras clave cubre el modo
demo y los casos en que el modelo describe la idea pero no la desglosa. Nada de lo
escrito se ejecuta: solo se reconocen piezas del catálogo.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING
import uuid

from app.schemas import BuildingType, NormRule, PlanStep, ResourceType, Villager
from app.simulation import forestry, society, wildlife
from app.simulation.memory_search import _plain

if TYPE_CHECKING:
    from app.simulation.engine import SimulationEngine

MAX_STEPS = 6

# El orden importa: lo más concreto va antes («pedir prestado» antes que «dar»)
_VERBS: list[tuple[str, str]] = [
    ("take", r"\b(rob|hurt|quit(ar|o|e|arle)\b|birl|mang)"),
    ("propose_norm", r"\b(norma|ley\b|prohib|castig|multa)"),
    ("demolish", r"\b(derrib|demol|tirar abajo|echar abajo)"),
    ("fell_tree", r"\b(tal(ar|o)\b|despej|abrir (un )?claro|ampliar el pueblo)"),
    ("break_up", r"\b(romper con|cortar con)"),
    ("court", r"\b(declarar(me|se)|conquist|enamor|cortej)"),
    ("hunt", r"\bcaz(a|ar|o)\b"),
    ("heal", r"\bcur(ar|o|arle|arme|arse)\b"),
    ("attack", r"\b(pegar|peg(o|arle)\b|pelea|golpe|atac)"),
    ("refuse", r"\b(huelga|boicot|negar(me|se)|plantar(me|se)|dejar de (trabajar|pagar|comerciar))"),
    ("found_group", r"\b(fund|cre(ar|o) (un|una) (grupo|gremio|club|faccion|familia|negocio|hermandad)|abrir (un|una)|montar (un|una) (puesto|negocio|taller|tienda|grupo|club))"),
    ("ask", r"\b(ped|pid|colecta|solicit|rog)"),
    ("teach", r"\b(ensen|instru|dar clase)"),
    ("follow", r"\b(segu|sigo|espi|vigil|acompan)"),
    ("promise", r"\b(promet|jur(ar|o)\b)"),
    ("give", r"\b(regal|dar(le|les)?\b|repart|invit|compart|cena|banquete|don(ar|o)\b)"),
    ("craft", r"\b(horne|cocin|fabric|forj|prepar|elabor)"),
    ("build", r"\b(constru|levant|edific)"),
    ("gather", r"\b(recog|recolect|busc|cosech|pic(ar|o)\b)"),
    ("talk", r"\b(habl|convenc|cont(ar|o|arle)\b|charl|organi|reun|disculp|reconcili)"),
    ("go", r"\b(ir\b|visit|pase)"),
]

_RESOURCES: list[tuple[ResourceType, str]] = [
    ("bread", r"\b(pan|panes|cena|banquete)\b"),
    ("remedy", r"\bremedi"),
    ("tools", r"\bherramient"),
    ("weapons", r"\b(arma|armas|espada)\b"),
    ("craft", r"\b(artesani|mueble|adorno)"),
    ("wood", r"\b(madera|lena)\b"),
    ("stone", r"\bpiedra"),
    ("herbs", r"\bhierba"),
    ("food", r"\b(comida|fruta|manzana|alimento|provision)"),
]

_BUILDINGS: list[tuple[BuildingType, str]] = [
    ("tavern", r"\btaberna"),
    ("granary", r"\bgranero"),
    ("town_hall", r"\bayuntamiento"),
    ("watchtower", r"\b(atalaya|torre)"),
    ("work_zone", r"\btaller"),
    ("house", r"\b(casa|vivienda)"),
]

_CRAFTED = {"bread", "remedy", "tools", "weapons", "craft"}


def new_step(kind: str, description: str = "", **params: object) -> PlanStep:
    return PlanStep(
        id=f"step-{uuid.uuid4().hex[:8]}", kind=kind, description=description[:140], **params
    )


def _match(options: list[tuple], text: str):
    return next((value for value, pattern in options if re.search(pattern, text)), None)


def interpret(engine: SimulationEngine, villager: Villager, text: str) -> list[PlanStep]:
    """Convierte una idea escrita en pasos. Devuelve una lista vacía si es imposible."""
    plain = _plain(text)
    others = [v for v in engine.state.villagers if v.id != villager.id]
    named = next(
        (v for v in others if re.search(rf"\b{_plain(v.name.split()[0])}\b", plain)), None
    )
    friends = engine.get_relationships(villager.id)
    friend = next(
        (engine.get_villager(r.target_id) for r in friends if r.affinity > 0), None
    )
    target = named or friend or (others[0] if others else None)
    whole_resource = _match(_RESOURCES, plain)

    steps: list[PlanStep] = []
    for clause in re.split(r",|;|\by\b|\bpara\b|\bluego\b|\bdespues\b", plain):
        kind = _match(_VERBS, clause)
        if kind is None or len(steps) >= MAX_STEPS:
            continue
        resource = _match(_RESOURCES, clause) or whole_resource
        building = _match(_BUILDINGS, clause) or _match(_BUILDINGS, plain)
        target_id = target.id if target else None
        species = wildlife.species_from(clause)
        if kind == "demolish":
            sites = forestry.demolishable(engine)
            named_site = next(
                (s for s in sites if (_match(_BUILDINGS, clause) or "") == s.building_type),
                sites[-1] if sites else None,
            )
            if named_site is not None:
                steps.append(new_step("demolish", target_id=named_site.id))
            continue
        if kind == "attack" and species is not None:
            kind = "hunt"
        if kind == "fell_tree":
            steps.append(new_step("fell_tree", amount=2))
        elif kind == "hunt":
            steps.append(new_step("hunt", target_id=species))
        elif kind == "heal":
            steps.append(new_step("heal", target_id=named.id if named else None))
        elif kind == "break_up":
            steps.append(new_step("break_up", target_id=villager.partner_id))
        elif kind == "build":
            steps.append(new_step("build", building_type=building or "tavern", amount=1))
        elif kind in ("gather", "craft"):
            if kind == "gather" and resource in _CRAFTED:
                kind = "craft"
            if kind == "craft" and resource not in _CRAFTED:
                resource = "craft"
            steps.append(new_step(kind, resource=resource or "food", amount=2))
        elif kind == "give":
            steps.append(new_step("give", target_id=target_id, resource=resource or "food", amount=1))
        elif kind == "ask":
            steps.append(new_step("ask", target_id=target_id, resource=resource or "food", amount=1))
        elif kind == "take":
            steps.append(new_step("take", target_id=target_id, resource=resource or "food", amount=1))
        elif kind == "promise":
            steps.append(new_step("promise", target_id=target_id, resource=resource or "food", amount=1))
        elif kind == "teach":
            skill = max(villager.skills, key=lambda s: villager.skills[s], default=None)
            steps.append(new_step("teach", target_id=target_id, skill=skill))
        elif kind == "refuse":
            what = "tax" if "impuesto" in plain or "pagar" in plain else (
                "trade" if "comerci" in plain or "boicot" in plain else "work"
            )
            steps.append(new_step("refuse", refuse_what=what, target_id=target_id if what == "trade" else None))
        elif kind == "found_group":
            is_business = re.search(r"\b(negocio|puesto|taller|tienda|panaderia|abrir)", plain)
            steps.append(
                new_step(
                    "found_group",
                    group_kind="business" if is_business else "guild",
                    group_name=f"{'Casa' if is_business else 'Círculo'} de {villager.name.split()[0]}",
                    resource=resource,
                )
            )
        elif kind == "propose_norm":
            trigger = _match(
                [
                    ("steal", r"\brob|hurt"), ("carry_weapons", r"\barma"),
                    ("break_promise", r"\bpromesa|palabra"), ("refuse_work", r"\btrabaj|vag"),
                    ("vandalism", r"derrib|demol|destroz"),
                    ("help", r"\bayud|premi"), ("assault", r"\bpeg|agred|pelea"),
                ],
                plain,
            )
            if trigger is None:
                continue
            steps.append(new_step("propose_norm", norm=NormRule(trigger=trigger)))
        elif kind == "go":
            steps.append(new_step("go", target_id="plaza-central"))
        else:
            steps.append(new_step(kind, target_id=target_id))
    return clean_steps(engine, villager, steps)


def clean_steps(
    engine: SimulationEngine, villager: Villager, steps: list[PlanStep]
) -> list[PlanStep]:
    """Descarta pasos incoherentes y rehace los campos que solo controla el motor."""
    people = {v.id for v in engine.state.villagers if v.id != villager.id}
    zones = {z.id for z in engine.state.world_map.zones}
    result: list[PlanStep] = []
    for step in steps:
        step = step.model_copy(
            update={
                "id": f"step-{uuid.uuid4().hex[:8]}", "status": "pending", "progress": 0,
                "attempts": 0, "spent": 0, "is_alternative": False,
                "description": step.description[:140],
            }
        )
        kind = step.kind
        group = society.find_group(engine, step.target_id)
        if kind in ("gather", "craft") and step.resource is not None:
            step.kind = "craft" if step.resource in _CRAFTED else "gather"
            step.amount = min(max(step.amount, 1), 8)
        elif kind in ("gather", "craft"):
            continue
        elif kind == "talk":
            if step.target_id not in people:
                step.target_id = None
        elif kind in ("give", "ask", "promise", "take", "teach", "follow"):
            if step.target_id not in people and not (kind == "give" and group):
                continue
            step.amount = min(max(step.amount, 1 if step.resource else 0), 5)
            has_goods = step.resource is not None or step.coins > 0
            if kind == "take" and step.resource is None:
                continue
            if kind == "teach" and step.skill is None:
                continue
            if kind in ("give", "promise") and not has_goods:
                continue
            if kind == "ask" and not (has_goods or step.skill or step.group_name):
                continue
        elif kind in ("attack", "court") and step.target_id not in people:
            continue
        elif kind == "hunt":
            step.target_id = wildlife.species_from(step.target_id) or (
                step.target_id if wildlife.get_animal(engine, step.target_id) else None
            )
        elif kind == "heal" and step.target_id not in people:
            step.target_id = None
        elif kind == "break_up":
            if villager.partner_id is None:
                continue
            step.target_id = villager.partner_id
        elif kind == "refuse" and step.refuse_what is None:
            continue
        elif kind == "refuse" and step.refuse_what == "trade" and step.target_id not in people:
            continue
        elif kind == "found_group" and not (step.group_name or "").strip():
            continue
        elif kind in ("join_group", "leave_group") and group is None:
            continue
        elif kind == "propose_norm" and step.norm is None:
            continue
        elif kind == "build":
            step.building_type = step.building_type or "tavern"
            step.amount = min(max(step.amount, 1), 4)
        elif kind == "fell_tree":
            step.amount = min(max(step.amount, 1), 6)
        elif kind == "demolish" and forestry.find_site(engine, step.target_id) is None:
            continue
        elif kind == "go" and step.target_id not in zones:
            continue
        if not step.description:
            step.description = describe_step(engine, step)
        result.append(step)
        if len(result) == MAX_STEPS:
            break
    return result


def describe_step(engine: SimulationEngine, step: PlanStep) -> str:
    target = engine.get_villager(step.target_id) if step.target_id else None
    group = society.find_group(engine, step.target_id)
    name = target.name.split()[0] if target else group.name if group else "un vecino"
    goods = society.goods_text(step.resource, step.amount, step.coins)
    if step.kind == "ask" and step.skill:
        return f"Pedir a {name} que me enseñe a {society.SKILL_NAMES[step.skill]}"
    if step.kind == "ask" and step.group_name:
        return f"Invitar a {name} al grupo"
    if step.kind == "refuse":
        return {
            "work": "Negarme a trabajar",
            "tax": "Negarme a pagar impuestos",
            "trade": f"No comerciar con {name}",
        }[step.refuse_what or "work"]
    species = wildlife.species_from(step.target_id) if step.kind == "hunt" else None
    prey = wildlife.SPECIES[species].name if species else "animal"
    site = forestry.find_site(engine, step.target_id) if step.kind == "demolish" else None
    return {
        "attack": f"Pelearme con {name}",
        "hunt": f"Cazar un {prey}",
        "heal": f"Curar a {name}" if target else "Curarme",
        "court": f"Declararme a {name}",
        "break_up": f"Romper con {name}",
        "go": "Ir al lugar",
        "fell_tree": "Talar árboles",
        "demolish": f"Derribar {site.name}" if site else "Derribar un edificio",
        "gather": f"Reunir {goods}",
        "craft": f"Elaborar {goods}",
        "build": "Aportar a la obra",
        "talk": f"Hablar con {name}",
        "give": f"Dar {goods} a {name}",
        "ask": f"Pedir {goods} a {name}",
        "promise": f"Prometer {goods} a {name}",
        "take": f"Quitarle {goods} a {name}",
        "teach": f"Enseñar a {name} a {society.SKILL_NAMES[step.skill]}" if step.skill else "Enseñar",
        "follow": f"Seguir a {name}",
        "found_group": f"Fundar {step.group_name}",
        "join_group": f"Unirme a {name}",
        "leave_group": f"Dejar {name}",
        "propose_norm": "Proponer una norma en la plaza",
        "run_for_mayor": "Presentarme a la alcaldía",
    }[step.kind]
