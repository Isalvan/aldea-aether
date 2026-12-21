"""Construcción compacta de prompts en español, entrevistas y parseo estructurado."""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import ValidationError

from app.schemas import DecisionRequestContext, LLMDecision

DECISION_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "action": {
            "type": "string",
            "enum": [
                "walk",
                "eat",
                "sleep",
                "work",
                "gather",
                "talk",
                "trade",
                "wait",
                "build",
                "run_for_mayor",
                "vote",
                "propose_law",
                "decree",
            ],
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
    },
    "required": ["action", "intention"],
}

SYSTEM_PROMPT = (
    "Eres un habitante de Aldea Aether. Responde SOLO con un JSON válido.\n"
    'Claves: "action" (walk|eat|sleep|work|gather|talk|trade|wait|build|run_for_mayor|vote|propose_law|decree), '
    '"target_id" (ID exacto o null), "speech" (frase breve en español si talk/trade/política, si no null), '
    '"intention" (frase <=120 chars en español).\n'
    'Opcionales según acción: trade ("trade_give_resource","trade_give_amount","trade_receive_resource",'
    '"trade_receive_amount","trade_coins"); build ("building_type": tavern|granary|town_hall|watchtower|house|work_zone); '
    'propose_law/decree ("law_title","law_kind": tax|rationing|construction|regime_change|welfare|security|custom).\n'
    "Tienes libertad política total: puedes postularte a alcalde, votar, proponer leyes, decretar impuestos u obras, "
    "abolir elecciones/declarar dictadura o rebelarte para restaurar la democracia. "
    "Alterna tareas y charlas (1:1 o grupales en la plaza) sin aglomerarte. Usa solo IDs listados."
)

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


def _fmt_inventory(inv: dict[str, Any]) -> str:
    items = [f"{k}:{v}" for k, v in inv.items() if isinstance(v, (int, float)) and v > 0]
    return ", ".join(items) if items else "vacío"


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
        open_props = [p.title for p in pol.proposals if p.status == "open"][-2:]
        if open_props:
            pol_parts.append(f"propuestas={';'.join(open_props)}")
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
            f"hambre={round(float(needs.get('hunger', 0)))}, "
            f"energía={round(float(needs.get('energy', 0)))}, "
            f"social={round(float(needs.get('social', 0)))}, "
            f"ánimo={mood_label}({mood}), monedas={coins}. "
            f"Inventario: {_fmt_inventory(inv)}. Actividad: {activity}."
        ),
        f"3. ENTORNO PERCIBIDO:{env_str}{pol_str} Vecinos: {nearby_v_str}. Recursos: {nodes_str}. Zonas: {zones_str}.{conv_str}",
        f"4. RECUERDOS RELEVANTES Y RELACIONES: {memories_str}. Relaciones: {rels_str}.",
        f"5. ACCIONES DISPONIBLES: {actions_str}.",
        "Devuelve solo el JSON.",
    ]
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

    # Si target_position llega como [x, y], convertirlo a dict
    tpos = data.get("target_position")
    if isinstance(tpos, list) and len(tpos) == 2:
        data["target_position"] = {"x": int(tpos[0]), "y": int(tpos[1])}

    try:
        return LLMDecision.model_validate(data)
    except ValidationError as exc:
        raise ValueError(f"Decisión JSON no cumple el esquema LLMDecision: {exc}") from exc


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
    return (
        f"Soy {name}, {role} de Aldea Aether. Me siento {mood_label} mientras estoy {activity}, "
        f"con {coins} monedas en el bolsillo. {weather_note}. {pol_note}"
    )
