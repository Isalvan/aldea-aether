"""Construcción compacta de prompts en español, entrevistas y parseo estructurado."""

from __future__ import annotations

import json
import re
from typing import Any, get_args

from pydantic import ValidationError

from app.schemas import (
    ActionType,
    CivicQuestion,
    DecisionRequestContext,
    LLMDecision,
    NormRule,
    PlanStep,
    SkillType,
    StepKind,
)
from app.simulation.planning import REFLECTION_TRAITS

DECISION_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "action": {
            "type": "string",
            "enum": list(get_args(ActionType)),
        },
        "target_id": {"type": ["string", "null"]},
        "speech": {"type": ["string", "null"]},
        "intention": {"type": "string"},
        "trade_give_resource": {"type": ["string", "null"]},
        "trade_give_amount": {"type": "integer"},
        "trade_receive_resource": {"type": ["string", "null"]},
        "trade_receive_amount": {"type": "integer"},
        "trade_coins": {"type": "integer"},
        "building_type": {"type": ["string", "null"]},
        "law_title": {"type": ["string", "null"]},
        "law_kind": {"type": ["string", "null"]},
        "resource": {"type": ["string", "null"]},
        "amount": {"type": "integer"},
        "coins": {"type": "integer"},
        "due_days": {"type": "integer"},
        "skill": {"type": ["string", "null"]},
        "group_name": {"type": ["string", "null"]},
        "group_kind": {"type": ["string", "null"]},
        "refuse_what": {"type": ["string", "null"]},
        "norm": {"type": ["object", "null"]},
        "support": {"type": "boolean"},
        "attempt": {"type": ["string", "null"]},
        "steps": {"type": "array", "items": {"type": "object"}},
    },
    "required": ["action", "intention"],
}

_STEP_HELP = (
    '{"kind","target_id","resource","amount"} con kind: go|gather|craft|build|talk|give|ask|promise|'
    "take|teach|follow|refuse|found_group|join_group|leave_group|propose_norm|run_for_mayor|"
    "attack|hunt|heal|court|break_up|fell_tree|demolish"
)
_NORM_HELP = (
    'norm={"trigger": steal|break_promise|refuse_help|refuse_work|carry_weapons|help|assault|vandalism, '
    '"effect": fine|compensate|shame|expel|reward, "amount": monedas}'
)

SYSTEM_PROMPT = (
    "Eres un habitante de Aldea Aether. Responde SOLO con un JSON válido.\n"
    'Claves: "action" (una de las ACCIONES DISPONIBLES), '
    '"target_id" (ID exacto o null), "speech" (frase breve en español si talk/trade/política, si no null), '
    '"intention" (frase <=120 chars en español).\n'
    'Opcionales según acción: trade ("trade_give_resource","trade_give_amount","trade_receive_resource",'
    '"trade_receive_amount","trade_coins"); build ("building_type": tavern|granary|town_hall|watchtower|house|work_zone); '
    'propose_law/decree ("law_title","law_kind": tax|rationing|construction|regime_change|welfare|security|custom).\n'
    'give/ask/promise/take ("resource","amount","coins"; ask y promise admiten "due_days" para devolver o cumplir); '
    'teach o pedir clases ("skill": gathering|crafting|baking|healing|smithing); '
    'ask para invitar a tu grupo ("group_name"); found_group ("group_name","group_kind": guild|family|faction|business); '
    'refuse (rechaza una petición, o "refuse_what": work|tax|trade); vote ("support": true|false); '
    f'propose_law con efectos reales: {_NORM_HELP}.\n'
    "attack (pegarte), hunt (target_id de un animal), heal (gasta un remedio), "
    "court (pedir pareja), break_up.\n"
    "fell_tree (talar un árbol de la linde, sin target_id), demolish (target_id de un edificio "
    "hecho por vecinos). propose_law/decree con law_kind construction y ese target_id pide derribarlo.\n"
    'Si quieres algo que no está en la lista usa action="invent": "attempt" (qué intentas) y "steps", '
    f"de 1 a 4 pasos {_STEP_HELP}. El mundo decide si sale bien.\n"
    "Tienes libertad política total: puedes postularte a alcalde, votar, proponer leyes, decretar impuestos u obras, "
    "abolir elecciones/declarar dictadura o rebelarte para restaurar la democracia. "
    "Alterna tareas y charlas (1:1 o grupales en la plaza) sin aglomerarte. Usa solo IDs listados.\n"
    "En speech e intention escribe siempre en español: food=comida, wood=madera, stone=piedra, herbs=hierbas, "
    "craft=artesanía, bread=pan, remedy=remedio, tools=herramientas, weapons=armas."
)

CIVIC_SYSTEM_PROMPT = (
    "Eres un habitante de Aldea Aether y decides con tu propio criterio, según tu carácter "
    "y lo que sabes. Todas las opciones son válidas: no hay una respuesta esperada.\n"
    'Responde SOLO con JSON: {"motivo": una sola frase de menos de 20 palabras, en español y '
    'en primera persona, sobre qué ganas y qué pierdes tú, "opcion": un código de la lista}.'
)


# Nombres sin carga: «a_favor» empujaba al modelo a agradar y «cambiar», a quedarse quieto
_CIVIC_CODES = {"a_favor": "aldea_con", "en_contra": "aldea_sin", "abstencion": "no_votar"}
_CIVIC_WORDS = {
    "aldea_con": "la aldea con esa norma", "aldea_sin": "la aldea sin esa norma", "no_votar": "no votar",
}
CIVIC_VOTE_PROMPT = (
    "Eres un habitante de Aldea Aether y votas pensando en tu propia vida, tu carácter y lo que "
    "has vivido. Cualquier voto vale y no hace falta agradar a nadie.\n"
    'Responde SOLO con JSON: {"ventaja": lo mejor que tendría para ti, "inconveniente": lo peor '
    'que tendría para ti, "opcion": un código de la lista, "motivo": por qué eliges eso}. '
    "Frases en primera persona, en español y de menos de 15 palabras."
)


CIVIC_STRAIN_PROMPT = (
    "Eres un habitante de Aldea Aether y esto solo lo ves tú. Haz lo que de verdad haría alguien "
    "con tu carácter y con lo que arrastras: no tienes que quedar bien ni ser razonable.\n"
    'Responde SOLO con JSON: {"motivo": lo que sientes, en primera persona y menos de 20 palabras, '
    '"opcion": un código de la lista, "mania": solo si eliges perder_el_norte; si no, vacío, '
    '"dias": cuántos días te dura, de 1 a 5}. La manía es una frase en tercera persona sobre lo que '
    "vas haciendo o diciendo estos días delante de los demás: inventada por ti, con las personas, "
    "cosas o sitios de lo que te ha pasado, y tan rara que los vecinos la comenten. Sin poesía."
)


def civic_schema(question: CivicQuestion) -> dict[str, Any]:
    if question.kind == "strain":
        return {
            "type": "object",
            "properties": {
                "motivo": {"type": "string", "maxLength": 200},
                "opcion": {"type": "string", "enum": [o.id for o in question.options]},
                "mania": {"type": "string", "maxLength": 180},
                "dias": {"type": "integer", "minimum": 1, "maximum": 5},
            },
            "required": ["motivo", "opcion", "mania", "dias"],
        }
    if question.kind == "proposal":
        text = {"type": "string", "maxLength": 120}
        return {
            "type": "object",
            "properties": {
                "ventaja": text,
                "inconveniente": text,
                "opcion": {"type": "string", "enum": [_CIVIC_CODES[o.id] for o in question.options]},
                "motivo": text,
            },
            "required": ["ventaja", "inconveniente", "opcion", "motivo"],
        }
    return {
        "type": "object",
        "properties": {
            # El motivo va primero para que elija después de pensarlo
            "motivo": {"type": "string", "maxLength": 200},
            "opcion": {"type": "string", "enum": [o.id for o in question.options]},
        },
        "required": ["motivo", "opcion"],
    }


def build_civic_messages(question: CivicQuestion) -> list[dict[str, str]]:
    vote = question.kind == "proposal"
    options = "; ".join(
        f"{_CIVIC_CODES[o.id] if vote else o.id} = {o.label}" for o in question.options
    )
    system = CIVIC_VOTE_PROMPT if vote else CIVIC_SYSTEM_PROMPT
    if question.kind == "strain":
        system = CIVIC_STRAIN_PROMPT
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": "\n".join([*question.facts, question.question, f"Opciones: {options}."])},
    ]


def parse_civic_response(raw_text: str, question: CivicQuestion) -> dict[str, Any]:
    try:
        data = json.loads(_extract_json_object(raw_text))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Respuesta cívica no es JSON válido: {exc}") from exc
    choice = str(data.get("opcion") or "") if isinstance(data, dict) else ""
    if question.kind == "proposal":
        choice = next((k for k, code in _CIVIC_CODES.items() if code == choice), choice)
    if choice not in {o.id for o in question.options}:
        raise ValueError(f"Opción fuera de la lista: {choice!r}")
    reason = str(data.get("motivo") or "").strip()
    # A veces cita el código de la opción: el espectador debe leer una frase normal
    for code, text in _CIVIC_WORDS.items():
        reason = reason.replace(code, text)
    answer: dict[str, Any] = {"opcion": choice, "motivo": reason[:200]}
    if question.kind == "strain" and choice == "perder_el_norte":
        mania = str(data.get("mania") or "").strip()
        if not mania:
            raise ValueError("Dice que pierde el norte sin decir qué le da por hacer.")
        try:
            days = int(data.get("dias") or 0)
        except (TypeError, ValueError, OverflowError):
            days = 0
        answer |= {"mania": mania[:200], "days": days}
    return answer


_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


def _fmt_inventory(inv: dict[str, Any]) -> str:
    items = [f"{k}:{v}" for k, v in inv.items() if isinstance(v, (int, float)) and v > 0]
    return ", ".join(items) if items else "vacío"


def _fmt_social(social: dict[str, Any]) -> str:
    """Metas, opiniones, compromisos y normas, solo si existen."""
    parts: list[str] = []
    if social.get("my_mania"):
        parts.append(
            f"HAS PERDIDO EL NORTE: {social['my_mania']} Habla y actúa desde ahí, sin disimular."
        )
    parts += social.get("odd") or []
    if social.get("improvising"):
        parts.append(f"idea en marcha={social['improvising']}")
    if social.get("goal"):
        parts.append(f"meta={social['goal']}")
    if social.get("opinions"):
        parts.append("opinas: " + " | ".join(o["text"][:110] for o in social["opinions"][-3:]))
    if social.get("requests"):
        parts.append(
            "PENDIENTE DE RESPONDER: "
            + " | ".join(f"{r['text']} ({r['from_id']})" for r in social["requests"])
        )
    if social.get("promises"):
        parts.append("; ".join(social["promises"]))
    if social.get("groups"):
        parts.append(
            "grupos: "
            + ", ".join(
                f"{g['name']}[{g['id']}]{' (eres miembro)' if g['member'] else ''}"
                for g in social["groups"]
            )
        )
    if social.get("board"):
        parts.append("TABLÓN (no propongas lo que ya está; vótalo). " + " ".join(social["board"]))
    if social.get("skills"):
        parts.append("sabes " + ", ".join(social["skills"]))
    return ". ".join(parts)


def build_decision_prompt(context: DecisionRequestContext) -> str:
    """Genera un prompt compacto en español con los 5 bloques de contexto de AGENTS.md §6."""
    ident = context.identity or {}
    name = ident.get("name", context.villager_id)
    role = ident.get("role", "habitante")
    traits_list = list(ident.get("personality") or [])[:4]
    dyn_traits = list(ident.get("dynamic_traits") or [])[:3]
    traits = ", ".join(str(t) for t in traits_list + dyn_traits)
    goals = "; ".join(str(g) for g in (ident.get("goals") or [])[:3])
    backstory = str(ident.get("backstory") or "")
    if len(backstory) > 120:
        backstory = backstory[:117].rstrip() + "..."

    status = context.status or {}
    pos = status.get("position") or {}
    needs = status.get("needs") or {}
    inv = status.get("inventory") or {}
    home_id = status.get("home_id", "")
    activity = status.get("current_activity", "")
    mood = round(float(status.get("mood", 70.0)))
    mood_label = str(status.get("mood_label") or "sereno")
    coins = int(status.get("coins", 10))

    surr = context.surroundings or {}
    nearby_v = sorted(
        surr.get("nearby_villagers") or [],
        key=lambda item: item.get("distance", 99),
    )[:5]

    def _fmt_nearby_villager(v: dict[str, Any]) -> str:
        conv_tag = ""
        if v.get("in_conversation"):
            ctype = v.get("conversation_type")
            csize = v.get("conversation_size") or 2
            conv_tag = f",grupo({csize})" if ctype == "group" else ",en 1:1"
        if v.get("recovering"):
            conv_tag += ",recuperándose"
        elif v.get("health", 100) < 95:
            conv_tag += f",herido vida={v['health']}"
        return (
            f"{v.get('id')}({v.get('name')},d={v.get('distance')},"
            f"inv={_fmt_inventory(v.get('inventory') or {})}{conv_tag})"
        )

    nearby_v_str = "; ".join(_fmt_nearby_villager(v) for v in nearby_v) or "ninguno"

    nodes = sorted(
        surr.get("resource_nodes") or [],
        key=lambda item: item.get("distance", 99),
    )[:5]
    nodes_str = (
        "; ".join(
            f"{n.get('id')}({n.get('resource_type')}={n.get('amount')},d={n.get('distance')})"
            for n in nodes
        )
        or "ninguno"
    )

    animals = sorted(surr.get("animals") or [], key=lambda item: item["distance"])[:4]
    animals_str = "; ".join(
        f"{a['id']}({a['name']},d={a['distance']}{',peligroso' if a['dangerous'] else ''})"
        for a in animals
    )
    if animals_str:
        animals_str = f" Animales: {animals_str}."
    partner = status.get("partner_id")

    zones = surr.get("zones") or []
    zones_str = (
        ", ".join(f"{z.get('id')}({z.get('zone_type')})" for z in zones[:6])
        or "ninguna"
    )

    mem_lines = [
        f"D{m.day} {m.time_str}: {m.description}"
        for m in context.memories[:4]
    ]
    memories_str = " | ".join(mem_lines) if mem_lines else "sin recuerdos recientes"

    rel_lines = [
        f"{r.target_id}(af={round(r.affinity)},conf={round(r.trust)})"
        for r in context.relationships[:4]
    ]
    rels_str = ", ".join(rel_lines) if rel_lines else "neutras"

    act_items: list[str] = []
    for act in context.available_actions:
        a_name = str(act.get("action", ""))
        targets = act.get("targets") or act.get("candidates")
        target_id = act.get("target_id")
        if targets:
            act_items.append(f"{a_name}[{','.join(str(t) for t in targets[:4])}]")
        elif target_id:
            act_items.append(f"{a_name}[{target_id}]")
        else:
            act_items.append(a_name)
    actions_str = ", ".join(act_items)

    env = getattr(context, "environment", None)
    env_str = ""
    if env is not None:
        env_parts = [
            f"estación={env.season}",
            f"clima={env.weather}({env.temperature_c}°C)",
            f"escasez={env.scarcity_level}",
        ]
        if env.active_banner:
            env_parts.append(f"aviso='{env.active_banner[:80]}'")
        env_str = " Clima: " + ", ".join(env_parts) + "."

    pol = getattr(context, "politics", None)
    pol_str = ""
    if pol is not None:
        mayor_txt = f"{pol.mayor_name}({pol.mayor_id})" if pol.mayor_id else "ninguno"
        if pol.election_active:
            elec_txt = f"ACTIVA(candidatos:{','.join(pol.candidates[:5]) or 'abierta'})"
        elif pol.next_election_day is not None:
            elec_txt = f"próx=D{pol.next_election_day}"
        else:
            elec_txt = "abolidas"
        pol_parts = [f"régimen={pol.regime}", f"alcalde={mayor_txt}", f"elecciones={elec_txt}"]
        if pol.tax_rate > 0:
            pol_parts.append(f"impuesto={pol.tax_rate}")
        if pol.rationing_active:
            pol_parts.append("racionamiento=sí")
        if pol.active_construction and not pol.active_construction.completed:
            c = pol.active_construction
            pol_parts.append(
                f"obra={c.name}(madera {c.wood_have}/{c.wood_needed},piedra {c.stone_have}/{c.stone_needed})"
            )
        pol_str = " Política: " + ", ".join(pol_parts) + "."

    conv = getattr(context, "active_conversation", None)
    conv_str = ""
    if isinstance(conv, dict) and conv.get("partner_id"):
        heard = str(conv.get("last_heard_speech") or "")[:130]
        ctype = conv.get("conversation_type") or "one_on_one"
        turns = conv.get("turns_left", 1)
        partner_id = conv["partner_id"]
        partner_name = conv.get("partner_name", partner_id)
        if ctype == "group":
            participants = conv.get("participants") or []
            names = ", ".join(
                str(p.get("name") or p.get("id"))
                for p in participants[:4]
                if isinstance(p, dict)
            ) or partner_name
            conv_str = (
                f" CHARLA GRUPAL con {names} (turnos={turns}): "
                f'{partner_name} ({partner_id}) dijo "{heard}". '
                f'Puedes responder al grupo con action="talk" y target_id="{partner_id}".'
            )
        else:
            conv_str = (
                f" CHARLA 1:1 con {partner_name} ({partner_id}, turnos={turns}): "
                f'te dijo "{heard}". '
                f'Puedes responder con action="talk" y target_id="{partner_id}".'
            )

    lines = [
        f"Día {context.day} {context.time_str} ({context.day_phase}, tick {context.tick})",
        f"1. IDENTIDAD: {name} ({role}). Rasgos: {traits}. Historia: {backstory} Objetivos: {goals}.",
        (
            f"2. SITUACIÓN ACTUAL: pos=({pos.get('x', 0)},{pos.get('y', 0)}), casa={home_id}, "
            f"vida={status.get('health', 100)}, "
            + (f"pareja={partner}, " if partner else "")
            +
            f"hambre={round(float(needs.get('hunger', 0)))}, "
            f"energía={round(float(needs.get('energy', 0)))}, "
            f"social={round(float(needs.get('social', 0)))}, "
            f"ánimo={mood_label}({mood}), monedas={coins}. "
            f"Inventario: {_fmt_inventory(inv)}. Actividad: {activity}."
        ),
        f"3. ENTORNO PERCIBIDO:{env_str}{pol_str} Vecinos: {nearby_v_str}. Recursos: {nodes_str}. Zonas: {zones_str}.{animals_str}{conv_str}",
        f"4. RECUERDOS RELEVANTES Y RELACIONES: {memories_str}. Relaciones: {rels_str}.",
        f"5. ACCIONES DISPONIBLES: {actions_str}.",
        "Devuelve solo el JSON.",
    ]
    social = _fmt_social(context.autonomy)
    if social:
        lines.insert(-2, f"TU VIDA: {social}")
    return "\n".join(lines)


def build_decision_messages(context: DecisionRequestContext) -> list[dict[str, str]]:
    """Construye los mensajes chat (system + user) para Ollama /api/chat."""
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": build_decision_prompt(context)},
    ]


def _extract_json_object(raw_text: str) -> str:
    cleaned = _THINK_BLOCK_RE.sub("", raw_text).strip()
    fence_match = _CODE_FENCE_RE.search(cleaned)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end >= start:
        return cleaned[start : end + 1]
    return cleaned


_RESOURCE_ALIASES = {
    "comida": "food", "fruta": "food", "madera": "wood", "piedra": "stone",
    "hierbas": "herbs", "artesanía": "craft", "artesania": "craft", "pan": "bread",
    "remedio": "remedy", "herramientas": "tools", "armas": "weapons",
}
_CHOICES: dict[str, tuple[str, ...]] = {
    "resource": ("food", "wood", "stone", "herbs", "craft", "bread", "remedy", "tools", "weapons"),
    "skill": get_args(SkillType),
    "group_kind": ("guild", "family", "faction", "business"),
    "refuse_what": ("work", "tax", "trade"),
}
_LIMITS = {"amount": 20, "coins": 50, "due_days": 7}


def _normalize_params(data: dict[str, Any]) -> None:
    """Acota los parámetros sociales; lo que no se entiende se descarta sin adivinar."""
    for key, allowed in _CHOICES.items():
        value = data.get(key)
        if value is None:
            continue
        value = str(value).strip().lower()
        if key == "resource":
            value = _RESOURCE_ALIASES.get(value, value)
        data[key] = value if value in allowed else None
    for key, top in _LIMITS.items():
        try:
            data[key] = max(0, min(top, int(data.get(key) or 0)))
        except (TypeError, ValueError, OverflowError):
            data[key] = 0
    if data.get("group_name") is not None:
        data["group_name"] = str(data["group_name"]).strip()[:50] or None


def _parse_norm(raw: Any) -> NormRule | None:
    if not isinstance(raw, dict):
        return None
    raw = {k: raw[k] for k in ("trigger", "effect", "amount", "scope_group_id") if raw.get(k) is not None}
    try:
        return NormRule.model_validate(raw)
    except ValidationError:
        return None


def parse_steps(raw: Any) -> list[PlanStep]:
    """Extrae los pasos reconocibles. El estado interno nunca lo fija el modelo."""
    steps: list[PlanStep] = []
    for item in raw[:6] if isinstance(raw, list) else []:
        if not isinstance(item, dict) or item.get("kind") not in get_args(StepKind):
            continue
        _normalize_params(item)
        fields = {
            key: item.get(key)
            for key in ("kind", *_CHOICES, *_LIMITS, "group_name")
        }
        building = item.get("building_type")
        target = item.get("target_id")
        try:
            steps.append(
                PlanStep(
                    id=f"step-{len(steps)}",
                    **fields,
                    norm=_parse_norm(item.get("norm")),
                    target_id=str(target) if target else None,
                    building_type=building or None,
                    description=str(item.get("description") or "")[:140],
                )
            )
        except ValidationError:
            continue
    return steps


def parse_llm_decision(raw_text: str) -> LLMDecision:
    """Extrae y valida un objeto LLMDecision a partir del texto devuelto por el modelo."""
    json_str = _extract_json_object(raw_text)
    try:
        data = json.loads(json_str)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Respuesta no es JSON válido: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError("La respuesta JSON debe ser un objeto.")

    # Normalizar valores vacíos/nulos comunes en salidas JSON libres
    for nullable_key in (
        "target_id",
        "speech",
        "trade_give_resource",
        "trade_receive_resource",
        "building_type",
        "law_title",
        "law_kind",
    ):
        if data.get(nullable_key) == "":
            data[nullable_key] = None

    for int_key in ("trade_give_amount", "trade_receive_amount", "trade_coins"):
        if data.get(int_key) is None:
            data[int_key] = 0
    if data.get("intention") is None:
        data["intention"] = ""

    _normalize_params(data)
    data["norm"] = _parse_norm(data.get("norm"))
    data["steps"] = parse_steps(data.get("steps"))
    data["support"] = data.get("support") is not False
    if data.get("attempt") is not None:
        data["attempt"] = str(data["attempt"])[:240]

    # Si target_position llega como [x, y], convertirlo a dict
    tpos = data.get("target_position")
    if isinstance(tpos, list) and len(tpos) == 2:
        data["target_position"] = {"x": int(tpos[0]), "y": int(tpos[1])}

    try:
        return LLMDecision.model_validate(data)
    except ValidationError as exc:
        raise ValueError(f"Decisión JSON no cumple el esquema LLMDecision: {exc}") from exc


_TRAIT_HELP = "|".join(sorted(REFLECTION_TRAITS))

REFLECTION_SYSTEM_PROMPT = (
    "Eres un habitante de Aldea Aether y repasas tu vida en silencio. Piensa por ti mismo, según tu "
    "carácter y lo que has vivido. Responde SOLO con un JSON válido en español:\n"
    '{"reflection": "1 o 2 frases en primera persona", '
    '"opinions": [{"target_id": "ID", "text": "qué piensas de esa persona y por qué", "stance": -100 a 100}], '
    f'"trait": null o uno de {_TRAIT_HELP}, '
    '"goal": "meta de varios días, en infinitivo", "reason": "por qué", '
    f'"steps": de 2 a 5 pasos {_STEP_HELP}}}\n'
    f"Extras de un paso: group_name y group_kind (found_group, o ask para invitar), skill (teach/ask), "
    f"refuse_what: work|tax|trade, {_NORM_HELP}.\n"
    "La meta puede ser cualquiera: un negocio, una amistad, una venganza, un cargo, una norma, una huelga. "
    "Opina solo sobre lo que recuerdas. Usa únicamente IDs listados."
)


def build_reflection_messages(ctx: dict[str, Any]) -> list[dict[str, str]]:
    """Construye el prompt de reflexión con los recuerdos privados de su dueño."""
    neighbours = ", ".join(
        f"{n['id']}={n['name']} ({n['role']}, afinidad {n['affinity']})" for n in ctx["neighbours"]
    )
    groups = ", ".join(
        f"{g['name']}{' (miembro)' if g['member'] else ''}" for g in ctx["groups"]
    )
    lines = [
        f"Día {ctx['day']}. Eres {ctx['name']} ({ctx['role']}). Carácter: {', '.join(ctx['traits'])}. {ctx['backstory']}",
        f"Aspiras a: {'; '.join(ctx['aspirations'])}. Ánimo {ctx['mood_label']}, {ctx['coins']} monedas, llevas {_fmt_inventory(ctx['inventory'])}.",
        f"Recuerdos: {' | '.join(ctx['memories']) or 'pocos'}.",
        f"Opiniones previas: {' | '.join(ctx['opinions']) or 'ninguna'}.",
        f"Vecinos: {neighbours}.",
        f"Grupos: {groups or 'ninguno'}. Alcalde: {ctx['mayor'] or 'ninguno'}.",
        f"Tablón (no propongas lo que ya está): {' '.join(ctx['board'])}",
        f"Metas pasadas: {'; '.join(ctx['past_goals']) or 'ninguna'}. Meta provisional: {ctx['goal'] or 'ninguna'}.",
        "Devuelve solo el JSON.",
    ]
    if ctx.get("mania"):
        lines.insert(-1, f"HAS PERDIDO EL NORTE: {ctx['mania']} Tu reflexión y tu meta salen de ahí.")
    return [
        {"role": "system", "content": REFLECTION_SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(lines)},
    ]


def parse_reflection_response(raw_text: str) -> dict[str, Any]:
    """Valida la forma de la reflexión. El motor comprueba después IDs y viabilidad."""
    try:
        data = json.loads(_extract_json_object(raw_text))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Reflexión no es JSON válido: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("La reflexión debe ser un objeto JSON.")

    opinions: list[dict[str, Any]] = []
    raw_opinions = data.get("opinions")
    for item in raw_opinions[:3] if isinstance(raw_opinions, list) else []:
        if not isinstance(item, dict) or not item.get("text"):
            continue
        try:
            stance = max(-100, min(100, int(item.get("stance") or 0)))
        except (TypeError, ValueError, OverflowError):
            continue
        opinions.append(
            {
                "target_id": str(item.get("target_id")),
                "text": str(item["text"]).strip()[:220],
                "stance": stance,
            }
        )
    trait = str(data.get("trait") or "").strip().lower()
    result = {
        "reflection": str(data.get("reflection") or "").strip()[:400],
        "opinions": opinions,
        "trait": trait if trait in REFLECTION_TRAITS else None,
        "goal": str(data.get("goal") or "").strip().rstrip(".")[:120],
        "reason": str(data.get("reason") or "").strip()[:200],
        "steps": parse_steps(data.get("steps")),
    }
    if not (result["reflection"] or opinions or result["goal"]):
        raise ValueError("La reflexión llegó vacía.")
    return result


SUMMARY_SYSTEM_PROMPT = (
    "Eres el cronista de Aldea Aether. Resume el día de la aldea en español natural y conciso.\n"
    "Responde SOLO con un objeto JSON válido con estas claves:\n"
    '{"headline": "titular breve <=90 chars", '
    '"summary": "crónica narrativa de 2 a 4 frases en español", '
    '"highlights": ["hito 1", "hito 2", "hito 3"]}\n'
    "Básate únicamente en los hechos y estadísticas proporcionados, sin inventar sucesos."
)


def build_daily_summary_messages(summary_context: dict[str, Any]) -> list[dict[str, str]]:
    """Construye los mensajes chat compactos para enriquecer una crónica diaria con Ollama."""
    day = summary_context.get("day", 1)
    stats = summary_context.get("stats") or {}
    convs = (summary_context.get("sample_conversations") or [])[:4]
    trades = (summary_context.get("sample_trades") or [])[:3]
    actions = (summary_context.get("sample_actions") or [])[:4]
    active = (summary_context.get("most_active_villagers") or [])[:4]
    highlights = (summary_context.get("highlights") or [])[:4]

    lines = [
        f"Día {day} de Aldea Aether.",
        f"Estadísticas: {json.dumps(stats, ensure_ascii=False)}",
        f"Habitantes más activos: {', '.join(str(x) for x in active) or 'varios'}",
        f"Conversaciones destacadas: {' | '.join(str(x) for x in convs) or 'ninguna'}",
        f"Intercambios: {' | '.join(str(x) for x in trades) or 'ninguno'}",
        f"Acciones relevantes: {' | '.join(str(x) for x in actions) or 'actividad cotidiana'}",
        f"Hitos base: {' | '.join(str(x) for x in highlights) or 'jornada tranquila'}",
        "Devuelve solo el JSON.",
    ]
    return [
        {"role": "system", "content": SUMMARY_SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(lines)},
    ]


def parse_daily_summary_response(raw_text: str) -> dict[str, Any]:
    """Extrae y valida headline, summary y highlights del JSON devuelto por el modelo."""
    json_str = _extract_json_object(raw_text)
    try:
        data = json.loads(json_str)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Crónica diaria no es JSON válido: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError("La crónica diaria debe ser un objeto JSON.")

    headline = str(data.get("headline") or "").strip()
    summary = str(data.get("summary") or "").strip()
    raw_highlights = data.get("highlights")
    highlights: list[str] = []
    if isinstance(raw_highlights, list):
        for item in raw_highlights[:5]:
            text = str(item).strip()
            if text:
                highlights.append(text[:180])

    if not headline or not summary:
        raise ValueError("La crónica diaria requiere 'headline' y 'summary' no vacíos.")

    return {
        "headline": headline[:120],
        "summary": summary[:700],
        "highlights": highlights,
    }


INTERVIEW_SYSTEM_PROMPT = (
    "Responde en primera persona como un habitante de Aldea Aether en una entrevista breve.\n"
    "Habla en español natural, coherente con tu personalidad, estado de ánimo, recuerdos, "
    "inventario y la situación política actual de la aldea (alcalde, régimen, leyes y obras).\n"
    "Responde en 2 a 4 frases claras, sin formato JSON ni acotaciones teatrales."
)


def build_interview_messages(interview_ctx: dict[str, Any]) -> list[dict[str, str]]:
    """Construye los mensajes chat compactos para entrevistar a un habitante en personaje."""
    v = interview_ctx.get("villager") or {}
    clock = interview_ctx.get("clock") or {}
    env = interview_ctx.get("environment") or {}
    pol = interview_ctx.get("politics") or {}
    mems = (interview_ctx.get("memories") or [])[:5]
    rels = (interview_ctx.get("relationships") or [])[:4]
    question = str(interview_ctx.get("question") or "").strip()

    traits = ", ".join(
        str(t) for t in list(v.get("personality") or []) + list(v.get("dynamic_traits") or [])
    )
    rel_txt = ", ".join(
        f"{r.get('target_name', r.get('target_id'))}(af={round(float(r.get('affinity', 0)))})"
        for r in rels
    ) or "neutras"

    mayor = pol.get("mayor_name") or "ninguno"
    pol_line = (
        f"régimen={pol.get('regime', 'democracy')}, alcalde={mayor}, "
        f"elecciones_activas={pol.get('election_active', False)}, "
        f"próx_elecciones={pol.get('next_election_day')}, "
        f"leyes={'; '.join(pol.get('laws') or []) or 'ninguna'}, "
        f"obra={pol.get('active_construction') or 'ninguna'}"
    )

    user_content = "\n".join(
        [
            f"Eres {v.get('name')} ({v.get('role')}). Rasgos: {traits}. Historia: {v.get('backstory', '')}",
            (
                f"Momento: Día {clock.get('day', 1)} {clock.get('time_str', '07:00')}, "
                f"estación {env.get('season', 'spring')}, clima {env.get('weather', 'sunny')} "
                f"({env.get('temperature_c', 20)}°C), escasez {env.get('scarcity_level', 'normal')}."
            ),
            (
                f"Tu estado: ánimo {v.get('mood_label', 'sereno')} ({round(float(v.get('mood', 70)))}/100), "
                f"monedas={v.get('coins', 0)}, inventario={_fmt_inventory(v.get('inventory') or {})}, "
                f"actividad actual='{v.get('current_activity', '')}'."
            ),
            f"Política de Aldea Aether: {pol_line}.",
            f"Relaciones: {rel_txt}.",
            f"Tu vida: {_fmt_social(v.get('social') or {}) or 'sin planes concretos'}. {v.get('last_reflection') or ''}",
            f"Recuerdos recientes: {' | '.join(mems) or 'sin recuerdos relevantes'}.",
            f'Pregunta del visitante: "{question}"',
        ]
    )
    return [
        {"role": "system", "content": INTERVIEW_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]


def clean_interview_answer(raw_text: str) -> str:
    """Limpia etiquetas <think> y espacios sobrantes de la respuesta de entrevista."""
    cleaned = _THINK_BLOCK_RE.sub("", raw_text).strip().strip('"').strip()
    return cleaned[:900]


def build_fallback_interview_answer(interview_ctx: dict[str, Any]) -> str:
    """Respuesta determinista en personaje cuando Ollama no está disponible o en modo demo."""
    v = interview_ctx.get("villager") or {}
    pol = interview_ctx.get("politics") or {}
    env = interview_ctx.get("environment") or {}
    name = str(v.get("name") or "Vecino")
    role = str(v.get("role") or "habitante")
    mood_label = str(v.get("mood_label") or "sereno")
    activity = str(v.get("current_activity") or "atendiendo mis tareas").lower()
    coins = int(v.get("coins", 0))
    regime = str(pol.get("regime") or "democracy")
    mayor = pol.get("mayor_name")

    regime_es = {
        "democracy": "democracia",
        "dictatorship": "dictadura",
        "oligarchy": "oligarquía",
        "anarchy": "anarquía",
    }.get(regime, regime)

    pol_note = (
        f"Ahora mismo vivimos bajo {regime_es} con {mayor} en la alcaldía."
        if mayor
        else f"En Aldea Aether seguimos en {regime_es}, aún sin alcalde elegido."
    )
    if pol.get("election_active"):
        pol_note += " Hay elecciones en marcha en la plaza."
    elif pol.get("active_construction"):
        pol_note += f" Estamos levantando {pol['active_construction']}."

    weather = str(env.get("weather") or "sunny")
    weather_note = (
        "El mal tiempo complica un poco la jornada"
        if weather in ("rain", "storm")
        else "El día acompaña para trabajar"
    )
    goal = (v.get("social") or {}).get("goal")
    goal_note = f" Lo que me ronda la cabeza es esto: {str(goal).split(' (ahora')[0].lower()}." if goal else ""
    return (
        f"Soy {name}, {role} de Aldea Aether. Me siento {mood_label} mientras estoy {activity}, "
        f"con {coins} monedas en el bolsillo. {weather_note}. {pol_note}{goal_note}"
    )
