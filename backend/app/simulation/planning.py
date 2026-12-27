"""Metas propias, ejecución de planes y reflexión.

Pensar es caro y ocurre pocas veces: al empezar el día o tras algo importante. Entre
medias el motor ejecuta los pasos, comprueba cada resultado y busca otra salida
cuando algo falla.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, Any
import uuid

from app.schemas import (
    ActiveAction,
    Goal,
    LLMDecision,
    NormRule,
    Opinion,
    PlanStep,
    ResourceType,
    Villager,
    WorldEvent,
)
from app.simulation import (
    combat,
    construction,
    economy,
    forestry,
    improvise,
    relationships,
    society,
    wildlife,
)
from app.simulation.improvise import new_step
from app.simulation.world_map import find_buildable_plot
from app.simulation.limits import _clamp

if TYPE_CHECKING:
    from app.simulation.engine import SimulationEngine

MAX_ATTEMPTS = 3
MAX_SPENT = 14
GOAL_DAYS = 5
REFLECTION_GAP_TICKS = 36
MAX_PERSONALITY = 5
# A partir de aquí las metas dejan de pedir casas y talleres nuevos
MAX_NEW_BUILDINGS = 10
# Pasos que, con el modelo al mando, nunca decide una meta escrita por las reglas
SERIOUS_STEPS = frozenset(
    {"propose_norm", "run_for_mayor", "attack", "take", "court", "break_up",
     "found_group", "join_group", "leave_group"}
)

# Únicos rasgos que puede despertar una reflexión. Otros («armado», «autoritario»)
# dan poderes en el motor y solo se ganan con hechos.
REFLECTION_TRAITS = frozenset(
    {"confiado", "desconfiado", "generoso", "rencoroso", "solidario", "prudente",
     "rebelde", "emprendedor"}
)

_RAW = {"food", "wood", "stone", "herbs"}
RECIPES: dict[str, tuple[str, dict[ResourceType, int], str]] = {
    "bread": ("work-market", {"food": 2}, "Hornear pan"),
    "remedy": ("work-market", {"herbs": 2}, "Preparar un remedio"),
    "tools": ("work-smithy", {"stone": 1, "wood": 1}, "Forjar herramientas"),
    "weapons": ("work-smithy", {"stone": 1, "wood": 1}, "Forjar un arma"),
    "craft": ("work-carpentry", {"wood": 1}, "Elaborar una artesanía"),
}


# ----------------------------------------------------------------------
# Ejecución de planes
# ----------------------------------------------------------------------


def _plans(villager: Villager) -> list[Goal]:
    return [p for p in (villager.side_plan, villager.current_goal) if p is not None]


def current_step(plan: Goal | None) -> PlanStep | None:
    if plan is None or plan.status != "active":
        return None
    return next((s for s in plan.steps if s.status == "pending"), None)


def _new_buildings(engine: SimulationEngine) -> int:
    return sum(z.id.startswith("built-") for z in engine.state.world_map.zones)


def _needs_clearing(engine: SimulationEngine, villager: Villager, step: PlanStep) -> bool:
    """La obra del paso no tiene dónde levantarse sin talar antes."""
    if step.kind != "build" or engine.state.politics.active_construction is not None:
        return False
    spec = construction.BUILDING_SPECS[step.building_type or "tavern"]
    return find_buildable_plot(
        engine.state.world_map, spec["width"], spec["height"], villager.position
    ) is None


def _already_done(engine: SimulationEngine, villager: Villager, step: PlanStep) -> bool:
    if step.kind in ("gather", "craft") and step.resource is not None:
        return villager.inventory.get(step.resource, 0) >= step.amount
    if step.kind == "fell_tree":
        return step.progress >= max(1, step.amount)
    if step.kind == "demolish":
        return forestry.find_site(engine, step.target_id) is None
    if step.kind == "build":
        project = engine.state.politics.active_construction
        # Casas y talleres se repiten: solo sobran cuando el pueblo ya ha crecido bastante
        if step.building_type in ("house", "work_zone"):
            return project is None and _new_buildings(engine) >= MAX_NEW_BUILDINGS
        return any(
            z.zone_type == step.building_type for z in engine.state.world_map.zones
        ) and (project is None or project.building_type != step.building_type)
    if step.kind == "found_group":
        group = society.find_group(engine, step.group_name)
        return group is not None and villager.id in group.members
    if step.kind == "join_group":
        group = society.find_group(engine, step.target_id)
        return group is not None and villager.id in group.members
    if step.kind == "court":
        return step.target_id is not None and villager.partner_id == step.target_id
    if step.kind == "break_up":
        return villager.partner_id is None
    if step.kind == "heal":
        patient = engine.get_villager(step.target_id) if step.target_id else villager
        return patient is not None and patient.health >= 95
    return False


def _must_wait(engine: SimulationEngine, villager: Villager, step: PlanStep) -> bool:
    """Lo que ahora no se puede pero se podrá luego: no cuenta como intento."""
    target = engine.get_villager(step.target_id) if step.target_id else None
    if target is not None and combat.is_recovering(target) and step.kind not in ("give", "heal"):
        return True
    # Ensanchar el pueblo puede esperar a tener el estómago lleno
    if step.kind in ("fell_tree", "build", "demolish") and villager.needs.hunger < 55:
        return True
    if step.kind == "fell_tree" or _needs_clearing(engine, villager, step):
        # El cupo del día se renueva mañana; el mínimo del bosque no
        if forestry.forest_left(engine) and forestry.fell_block(engine, villager.id):
            return True
    if step.kind in ("attack", "hunt") and villager.health < combat.WEAK_HEALTH:
        return True
    return step.kind == "hunt" and combat.huntable(engine, villager, step.target_id) is None


def _obtain(
    engine: SimulationEngine, villager: Villager, resource: ResourceType, why: str
) -> LLMDecision | str:
    """Acción que acerca a tener un recurso: recolectarlo o elaborarlo."""
    if resource in _RAW:
        node = engine._rules_decider._find_best_resource_node(
            engine.state.world_map, villager, {resource}
        )
        if node is None:
            return f"no queda {economy.RESOURCE_NAMES[resource]} en la aldea"
        return LLMDecision(
            action="gather", target_id=node.id, target_position=node.position, intention=why
        )
    if society.is_refusing(villager, "work"):
        return "se negó a trabajar"
    workshop, inputs, intention = RECIPES[resource]
    for needed, qty in inputs.items():
        if villager.inventory.get(needed, 0) < qty:
            return _obtain(engine, villager, needed, why)
    return LLMDecision(
        action="work", target_id=workshop, resource=resource, intention=f"{intention}. {why}"[:160]
    )


def step_decision(
    engine: SimulationEngine, villager: Villager, plan: Goal, step: PlanStep
) -> LLMDecision | str:
    """Traduce un paso a una acción del catálogo, o explica por qué no se puede."""
    why = f"{step.description or plan.title} ({plan.title})"[:160]
    kind = step.kind
    if kind in ("gather", "craft") and step.resource is not None:
        return _obtain(engine, villager, step.resource, why)
    if kind == "give" and step.resource is not None:
        if villager.inventory.get(step.resource, 0) < step.amount:
            return _obtain(engine, villager, step.resource, why)
    if kind == "heal" and villager.inventory.get("remedy", 0) < 1:
        return _obtain(engine, villager, "remedy", why)
    if kind == "break_up":
        if villager.partner_id is None:
            return "ya no tenía pareja"
        return LLMDecision(action="break_up", target_id=villager.partner_id, intention=why)
    if _needs_clearing(engine, villager, step):
        if not forestry.forest_left(engine):
            return "no quedaba sitio para construir"
        return LLMDecision(action="fell_tree", intention=why)
    if kind == "build":
        project = engine.state.politics.active_construction
        wood = project.wood_needed - project.wood_have if project else 1
        if wood > 0 and villager.inventory.get("wood", 0) < 1:
            return _obtain(engine, villager, "wood", why)
        if wood <= 0 and villager.inventory.get("stone", 0) < 1:
            return _obtain(engine, villager, "stone", why)
        return LLMDecision(action="build", building_type=step.building_type, intention=why)
    if kind == "talk":
        target = engine.get_villager(step.target_id) if step.target_id else None
        if target is None:
            free = [
                v for v in engine.state.villagers
                if v.id != villager.id and not v.active_conversation_with
            ]
            if not free:
                return "no había nadie con quien hablar"
            target = min(free, key=lambda v: villager.position.distance_to(v.position))
        return LLMDecision(
            action="talk", target_id=target.id, intention=why,
            speech=f"{target.name.split()[0]}, quería hablarte de algo: {_lower(plan.title)}.",
        )
    if kind == "go":
        return LLMDecision(action="walk", target_id=step.target_id, intention=why)
    if kind == "propose_norm":
        assert step.norm is not None
        if any(
            p.status == "open" and p.norm is not None and p.norm.trigger == step.norm.trigger
            and p.norm.scope_group_id == step.norm.scope_group_id
            for p in engine.state.politics.proposals
        ):
            return "ya había una propuesta parecida en el tablón"
        return LLMDecision(
            action="propose_law", law_kind="norm", norm=step.norm, intention=why,
            law_title=norm_title(step.norm), speech=society.describe_norm(step.norm),
        )
    if kind == "run_for_mayor":
        return LLMDecision(action="run_for_mayor", intention=why, speech=plan.title)
    params = step.model_dump(
        include={
            "resource", "amount", "coins", "due_days", "skill", "group_name", "group_kind",
            "refuse_what", "norm", "target_id",
        }
    )
    return LLMDecision(action=kind, intention=why, speech=_speech(engine, step, plan), **params)


def _lower(text: str) -> str:
    return text[:1].lower() + text[1:]


def norm_title(norm: NormRule) -> str:
    return {
        "steal": "Lo ajeno se respeta",
        "break_promise": "La palabra se cumple",
        "refuse_help": "Aquí nos ayudamos",
        "refuse_work": "Todos arriman el hombro",
        "carry_weapons": "Aldea sin armas",
        "help": "Quien ayuda, gana",
        "assault": "Nadie pega a nadie",
        "vandalism": "Lo construido se respeta",
    }[norm.trigger]


# Cada título debe nombrar lo que su regla castiga o premia
_TITLE_WORDS = {
    "steal": ("rob", "hurt", "ladr", "ajeno", "quit"),
    "break_promise": ("promesa", "palabra", "cumpl", "deuda"),
    "refuse_help": ("ayud", "solidar"),
    "refuse_work": ("trabaj", "hombro", "huelga"),
    "carry_weapons": ("arma",),
    "help": ("ayud", "premi", "recompens"),
    "assault": ("pega", "golpe", "agres", "violen", "pelea"),
}


def coherent_title(title: str, norm: NormRule) -> str:
    """El título propuesto, o el de la regla si habla de otra cosa o la contradice."""
    text = title.lower()
    contradicts = norm.trigger == "carry_weapons" and ("libertad" in text or "permit" in text)
    if contradicts or not any(word in text for word in _TITLE_WORDS[norm.trigger]):
        return norm_title(norm)
    return title


def _speech(engine: SimulationEngine, step: PlanStep, plan: Goal) -> str | None:
    target = engine.get_villager(step.target_id) if step.target_id else None
    name = target.name.split()[0] if target else ""
    goods = society.goods_text(step.resource, step.amount, step.coins)
    if step.kind == "ask" and step.group_name:
        return f"{name}, ¿te unes a nosotros?"
    if step.kind == "ask" and step.skill:
        return f"{name}, ¿me enseñas a {society.SKILL_NAMES[step.skill]}?"
    if step.kind == "ask":
        suffix = " Te lo devuelvo." if step.due_days else ""
        return f"{name}, ¿me das {goods}?{suffix}"
    return {
        "give": f"Toma, {name}: {goods}.",
        "promise": f"{name}, te doy mi palabra: {goods}.",
        "teach": f"Mira, {name}, se hace así.",
        "refuse": "Hasta aquí hemos llegado.",
        "found_group": f"{plan.title}. ¿Quién se apunta?",
    }.get(step.kind)


def advance_plan(engine: SimulationEngine, villager: Villager) -> WorldEvent | None:
    """Si toca, pone en marcha el siguiente paso del plan sin consultar al modelo."""
    if (
        villager.current_action is not None
        or villager.pending_decision
        or villager.active_conversation_with
        or combat.is_unavailable(engine, villager)
        or engine.state.politics.election_active
        or villager.needs.hunger < 42
        or villager.needs.energy < 35
        or (engine.state.clock.day_phase == "night" and villager.needs.energy < 75)
        or society.open_requests_for(engine, villager.id)
    ):
        return None
    plan = villager.side_plan
    if current_step(plan) is None:
        # Alternar con decisiones libres: una meta no debe ocupar toda la vida
        plan = villager.current_goal if villager.decision_source != "plan" else None
    # Acotado: cada vuelta cierra un paso o termina
    for _ in range(improvise.MAX_STEPS + 2):
        step = current_step(plan)
        if plan is None or step is None:
            return None
        if _already_done(engine, villager, step):
            _finish_step(engine, villager, plan, step)
            continue
        if engine.llm_active() and plan.origin == "rules" and step.kind in SERIOUS_STEPS:
            # Meta anterior a encender el modelo: se deja sin más y él dirá si la retoma
            plan.status = "abandoned"
            villager.current_goal = None
            villager.needs_reflection = True
            return None
        if step.spent >= MAX_SPENT:
            _fail_step(engine, villager, plan, step, "se alargó demasiado")
            continue
        if _must_wait(engine, villager, step):
            return None
        decision = step_decision(engine, villager, plan, step)
        if isinstance(decision, str):
            _fail_step(engine, villager, plan, step, decision)
            continue
        step.spent += 1
        event = engine.apply_decision(villager.id, decision, source="plan")
        act = villager.current_action
        if event is None or act is None:
            return event
        if act.source == "engine_fallback":
            step.attempts += 1
            if step.attempts >= MAX_ATTEMPTS:
                _fail_step(engine, villager, plan, step, act.intention or "no fue posible")
        else:
            act.plan_id, act.step_id = plan.id, step.id
        return event
    return None


_STEP_ACTIONS = {
    "go": "walk", "craft": "work", "propose_norm": "propose_law",
}


def on_action_finished(
    engine: SimulationEngine, villager: Villager, act: ActiveAction, event: WorldEvent | None
) -> None:
    """Contrasta lo ocurrido con lo que pretendía el paso del plan."""
    plan = next((p for p in _plans(villager) if p.id == act.plan_id), None)
    step = next((s for s in plan.steps if s.id == act.step_id), None) if plan else None
    if plan is None or step is None or step.status != "pending":
        return
    if step.kind in ("gather", "craft"):
        if _already_done(engine, villager, step):
            _finish_step(engine, villager, plan, step)
        return
    if act.action != _STEP_ACTIONS.get(step.kind, step.kind):
        return  # Era un preparativo, como ir a por madera antes de construir
    if act.action == "talk":
        success = event is not None and event.event_type == "conversation"
    elif act.action == "build":
        success = event is not None
        step.progress += success
        if success and step.progress < step.amount and event.event_type != "world":
            return
    else:
        success = event is not None and event.metadata.get("ok", True)
        if act.action == "fell_tree" and success:
            step.progress += 1
            if step.progress < step.amount:
                return
    if success and act.action == "court" and not event.metadata.get("accepted"):
        _fail_step(engine, villager, plan, step, "me dijo que no")
        return
    if success:
        _finish_step(engine, villager, plan, step)
        return
    step.attempts += 1
    if step.attempts >= MAX_ATTEMPTS:
        _fail_step(engine, villager, plan, step, "no salió después de varios intentos")


def _finish_step(
    engine: SimulationEngine, villager: Villager, plan: Goal, step: PlanStep
) -> None:
    step.status = "done"
    if current_step(plan) is not None:
        return
    if any(s.status == "done" for s in plan.steps):
        _close_plan(engine, villager, plan, "completed", f"{villager.name} logró lo que se proponía: {_lower(plan.title)}.")


def _alternative(engine: SimulationEngine, villager: Villager, step: PlanStep) -> PlanStep | None:
    """Otra forma de llegar al mismo sitio: si no lo encuentro, lo pido; y al revés."""
    if step.is_alternative:
        return None
    if step.kind in ("gather", "craft") and step.resource is not None:
        owner = _best_owner(engine, villager, step.resource)
        if owner is None:
            return None
        alt = new_step(
            "ask", target_id=owner.id, resource=step.resource, amount=1, due_days=2,
        )
    elif step.kind == "ask" and step.resource is not None:
        alt = new_step(
            "craft" if step.resource in RECIPES else "gather",
            resource=step.resource, amount=max(1, step.amount),
        )
    elif step.kind in ("talk", "take", "follow"):
        alt = new_step("talk")
    else:
        return None
    alt.description = improvise.describe_step(engine, alt)
    alt.is_alternative = True
    return alt


def _fail_step(
    engine: SimulationEngine, villager: Villager, plan: Goal, step: PlanStep, reason: str
) -> None:
    step.status = "failed"
    plan.setbacks = [*plan.setbacks, f"{step.description}: {reason}"[:200]][-4:]
    alternative = _alternative(engine, villager, step)
    if alternative is not None:
        plan.steps.insert(plan.steps.index(step) + 1, alternative)
        engine._add_memory(
            villager.id, [villager.id], 6,
            f"El plan de {villager.name} se torció ({reason}) y decidió probar otra cosa: {_lower(alternative.description)}.",
        )
        return
    _close_plan(
        engine, villager, plan, "abandoned",
        f"{villager.name} renunció a su plan de {_lower(plan.title)}: {reason}.",
    )


def _close_plan(
    engine: SimulationEngine, villager: Villager, plan: Goal, status: str, desc: str
) -> None:
    plan.status = status
    plan.closed_day = engine.state.clock.day
    villager.past_goals = [*villager.past_goals, plan][-6:]
    if villager.side_plan is plan:
        villager.side_plan = None
    else:
        villager.current_goal = None
        villager.needs_reflection = True
    delta = 12.0 if status == "completed" else -8.0
    villager.mood = round(_clamp(villager.mood + delta), 2)
    engine._add_memory(villager.id, [villager.id], 8, desc)
    engine._record_event(
        "social", villager.id, None, desc,
        metadata={"primitive": "goal", "goal_id": plan.id, "status": status},
    )


def start_invention(
    engine: SimulationEngine, villager: Villager, act: ActiveAction
) -> WorldEvent:
    """Convierte una idea libre en pasos reales, o la deja en un intento fallido."""
    idea = (act.attempt or "").strip().rstrip(".")[:200]
    steps = improvise.clean_steps(engine, villager, act.invented_steps)
    if not steps:
        steps = improvise.interpret(engine, villager, idea)
    if not steps:
        desc = f"{villager.name} quiso {_lower(idea)}, pero no había manera de hacerlo."
        villager.current_activity = "Se quedó con las ganas"
        villager.mood = round(_clamp(villager.mood - 4.0), 2)
        engine._add_memory(villager.id, [villager.id], 7, desc)
        return engine._record_event(
            "social", villager.id, None, desc,
            metadata={"primitive": "invent", "ok": False, "idea": idea},
        )
    villager.side_plan = Goal(
        id=f"goal-{engine.state.clock.tick}-{uuid.uuid4().hex[:5]}",
        title=idea[:1].upper() + idea[1:],
        reason=act.intention or "",
        origin="invented",
        created_day=engine.state.clock.day,
        steps=steps,
    )
    villager.current_activity = "Tuvo una idea"
    desc = f"A {villager.name} se le ocurrió {_lower(idea)}."
    engine._add_memory(villager.id, [villager.id], 6, desc)
    return engine._record_event(
        "social", villager.id, None, desc,
        metadata={
            "primitive": "invent", "ok": True, "idea": idea,
            "steps": [s.description for s in steps],
        },
    )


# ----------------------------------------------------------------------
# Reflexión
# ----------------------------------------------------------------------


def due_for_reflection(engine: SimulationEngine) -> list[Villager]:
    clock = engine.state.clock
    due = []
    for villager in engine.state.villagers:
        if villager.current_action is not None or villager.active_conversation_with:
            continue
        if combat.is_unavailable(engine, villager):
            continue
        # El primer día se deja asentar el mundo; después, al despertar
        morning = clock.hour >= (8 if clock.day == 1 else 6)
        daily = morning and villager.last_reflection_day < clock.day
        shaken = (
            villager.needs_reflection
            and clock.tick - villager.last_reflection_tick >= REFLECTION_GAP_TICKS
        )
        if daily or shaken:
            due.append(villager)
    return due


def reflect(engine: SimulationEngine, villager: Villager) -> WorldEvent | None:
    """Reflexión por reglas: opiniones, carácter y metas a partir de lo vivido."""
    clock = engine.state.clock
    villager.needs_reflection = False
    villager.last_reflection_day = clock.day
    villager.last_reflection_tick = clock.tick

    new_opinions = _form_opinions(engine, villager)
    trait_note = _drift_character(engine, villager)

    goal = villager.current_goal
    if goal is not None and clock.day - goal.created_day >= GOAL_DAYS:
        _close_plan(
            engine, villager, goal, "abandoned",
            f"{villager.name} dejó de lado su plan de {_lower(goal.title)}: pasaban los días y no avanzaba.",
        )
        villager.needs_reflection = False
        goal = None
    chosen = None
    if goal is None:
        chosen = _choose_goal(engine, villager)
        _set_goal(engine, villager, chosen)

    if chosen is None and not new_opinions and not trait_note:
        return None
    parts = []
    if new_opinions:
        parts.append(new_opinions[0].text)
    if trait_note:
        parts.append(trait_note)
    if chosen is not None:
        parts.append(f"Ahora quiero {_lower(chosen.title)}. {chosen.reason}")
    villager.last_reflection = " ".join(parts)[:400]
    engine._add_memory(
        villager.id, [villager.id], 7, villager.last_reflection, kind="reflection"
    )
    if chosen is None:
        return None
    return engine._record_event(
        "social", villager.id, None,
        f"{villager.name} se propone {_lower(chosen.title)}.",
        metadata={"primitive": "goal", "goal_id": chosen.id, "status": "active"},
    )


def _set_goal(engine: SimulationEngine, villager: Villager, goal: Goal) -> None:
    for step in goal.steps:
        step.description = step.description or improvise.describe_step(engine, step)
    villager.current_goal = goal


def _put_opinion(villager: Villager, opinion: Opinion) -> None:
    kept = [o for o in villager.opinions if o.target_id != opinion.target_id]
    villager.opinions = [*kept, opinion][-9:]


def _form_opinions(engine: SimulationEngine, villager: Villager) -> list[Opinion]:
    day = engine.state.clock.day
    weight: dict[str, float] = defaultdict(float)
    evidence: dict[str, list[Any]] = defaultdict(list)
    for mem in engine.memories.get(villager.id, []):
        if mem.about_id is None or mem.about_id == villager.id or day - mem.day > 7:
            continue
        # De oídas pesa menos que lo vivido
        value = mem.valence * mem.importance * (0.5 if mem.kind == "rumor" else 1.0)
        weight[mem.about_id] += value
        evidence[mem.about_id].append(mem)

    changed: list[Opinion] = []
    for target_id, total in sorted(weight.items(), key=lambda kv: -abs(kv[1])):
        target = engine.get_villager(target_id)
        if target is None or abs(total) < 7:
            continue
        stance = int(_clamp(total * 2.5, -100, 100))
        name = target.name.split()[0]
        # El motivo es lo más marcado que apunta en la misma dirección
        cause = max(
            (m for m in evidence[target_id] if m.valence * stance > 0),
            key=lambda m: (abs(m.valence) * m.importance, m.tick),
        ).description.rstrip(".")
        previous = next((o for o in villager.opinions if o.target_id == target_id), None)
        if previous is not None and (previous.stance > 0) == (stance > 0):
            # Se afianza, pero no es una conclusión nueva
            previous.stance = stance
            continue
        text = (
            f"{name} es de fiar. {cause}." if stance > 0 else f"{name} no es de fiar. {cause}."
        )
        opinion = Opinion(target_id=target_id, text=text[:220], stance=stance, day=day)
        _put_opinion(villager, opinion)
        _remember_opinion(engine, villager, opinion)
        changed.append(opinion)
    return changed[:3]


def _remember_opinion(engine: SimulationEngine, villager: Villager, opinion: Opinion) -> None:
    push = 4.0 if opinion.stance > 0 else -4.0
    relationships.adjust(engine, villager.id, opinion.target_id, push, push * 1.5)
    engine._add_memory(
        villager.id, [villager.id, opinion.target_id], 8, opinion.text, kind="opinion"
    )


def _drift_character(engine: SimulationEngine, villager: Villager) -> str:
    """Lo vivido acaba cambiando a la persona, despacio y con causa."""
    recent = [
        m for m in engine.memories.get(villager.id, [])
        if engine.state.clock.day - m.day <= 6 and m.kind == "fact" and m.valence
    ]
    bad = sum(m.valence <= -2 for m in recent)
    good = sum(m.valence >= 2 for m in recent)
    given = sum(
        " dio " in m.description and m.description.startswith(villager.name)
        for m in engine.memories.get(villager.id, [])[-60:]
    )
    known = set(villager.personality) | set(villager.dynamic_traits)
    trait = None
    if bad >= 3 and bad > good and "rencoroso" not in known:
        trait = "rencoroso"
    elif bad >= 2 and bad > good and "desconfiado" not in known:
        trait = "desconfiado"
    elif good >= 4 and good > bad * 2 and "confiado" not in known:
        trait = "confiado"
    elif given >= 5 and not known & {"generoso", "generosa"}:
        trait = "generoso"
    return _gain_trait(engine, villager, trait) if trait else ""


def _gain_trait(engine: SimulationEngine, villager: Villager, trait: str) -> str:
    if trait not in REFLECTION_TRAITS or trait in villager.personality:
        return ""
    opposite = {"confiado": "desconfiado", "desconfiado": "confiado"}.get(trait)
    if opposite in villager.dynamic_traits:
        villager.dynamic_traits.remove(opposite)
    if trait not in villager.dynamic_traits:
        engine._grant_trait(villager, trait)
        return f"Noto que me estoy volviendo {trait}."
    # Si el rasgo ya venía de antes y se confirma, pasa a ser parte de su carácter
    if len(villager.personality) < MAX_PERSONALITY:
        villager.personality.append(trait)
        villager.dynamic_traits.remove(trait)
    return ""


# ----------------------------------------------------------------------
# Elección de metas por reglas
# ----------------------------------------------------------------------


def _best_owner(
    engine: SimulationEngine, villager: Villager, resource: ResourceType, amount: int = 1
) -> Villager | None:
    """Vecino con existencias a quien más confianza tiene."""
    owners = [
        v for v in engine.state.villagers
        if v.id != villager.id and v.inventory.get(resource, 0) >= amount
    ]

    def fondness(other: Villager) -> float:
        rel = engine.relationships.get((villager.id, other.id))
        return rel.affinity if rel else 0.0

    return max(owners, key=fondness, default=None)


def _choose_goal(engine: SimulationEngine, villager: Villager) -> Goal:
    rng = engine._autonomy_rng
    options = _goal_options(engine, villager)
    if engine.llm_active():
        options = [o for o in options if not any(s.kind in SERIOUS_STEPS for s in o[3])]
    recent = {g.title for g in villager.past_goals[-3:]}
    # Dos vecinos no persiguen a la vez el mismo proyecto
    taken = {v.current_goal.title for v in engine.state.villagers if v.current_goal}
    weights = [
        w * (0.15 if title in recent else 1.0) * (0.3 if title in taken else 1.0)
        for w, title, _, _ in options
    ]
    _, title, reason, steps = rng.choices(options, weights=weights, k=1)[0]
    return Goal(
        id=f"goal-{engine.state.clock.tick}-{uuid.uuid4().hex[:5]}",
        title=title,
        reason=reason,
        created_day=engine.state.clock.day,
        steps=steps,
    )


def _goal_options(
    engine: SimulationEngine, villager: Villager
) -> list[tuple[float, str, str, list[PlanStep]]]:
    """Metas razonables según carácter, necesidades, opiniones y lo que pasa fuera."""
    pol = engine.state.politics
    soc = engine.state.society
    traits = set(villager.personality) | set(villager.dynamic_traits)
    have = villager.inventory
    first = villager.name.split()[0]
    others = [v for v in engine.state.villagers if v.id != villager.id]
    bonds = {r.target_id: r for r in engine.get_relationships(villager.id)}
    by_fondness = sorted(
        others, key=lambda v: bonds[v.id].affinity if v.id in bonds else 0.0, reverse=True
    )
    friend, second = by_fondness[0], by_fondness[1]
    foe_opinion = min(villager.opinions, key=lambda o: o.stance, default=None)
    foe = (
        engine.get_villager(foe_opinion.target_id)
        if foe_opinion is not None and foe_opinion.stance < 0
        else None
    )
    my_groups = society.groups_of(engine, villager.id)
    active_norms = {
        law.norm.trigger for law in pol.laws
        if law.active and law.norm is not None and law.norm.scope_group_id is None
    } | {p.norm.trigger for p in pol.proposals if p.status == "open" and p.norm is not None}
    options: list[tuple[float, str, str, list[PlanStep]]] = []

    def add(weight: float, title: str, reason: str, *steps: PlanStep) -> None:
        options.append((weight, title, reason, list(steps)))

    food = have.get("food", 0) + have.get("bread", 0)
    scarce = engine.state.environment.scarcity_level != "normal"
    add(
        3.0 if food < 3 or scarce else 0.8,
        "Llenar la despensa", "No quiero depender de nadie para comer.",
        new_step("gather", resource="food", amount=have.get("food", 0) + 4),
    )

    # Un oficio puede convertirse en negocio
    trade = {
        "Panadera": ("bread", "Panadería"), "Herbolaria": ("remedy", "Botica"),
        "Herrero": ("tools", "Forja"), "Carpintero": ("craft", "Carpintería"),
        "Comerciante": ("craft", "Bazar"),
    }.get(villager.role)
    if trade and villager.coins >= 2 and not any(g.kind == "business" for g in my_groups):
        product, shop = trade
        name = f"{shop} de {first}"
        add(
            3.5 if traits & {"trabajadora", "ambiciosa", "emprendedor", "astuta"} else 2.0,
            f"Abrir la {name}" if shop not in ("Bazar",) else f"Abrir el {name}",
            "Lo que sé hacer puede darme de vivir.",
            new_step("craft", resource=product, amount=have.get(product, 0) + 2),
            new_step("found_group", group_name=name, group_kind="business", resource=product),
            new_step("ask", target_id=friend.id, group_name=name),
        )

    if not any(g.kind == "guild" for g in my_groups) and villager.coins >= 2:
        name = {
            "Agricultora": "Hermandad del Huerto", "Leñador": "Gremio del Bosque",
            "Cantero": "Gremio de la Piedra", "Cronista": "Círculo de la Plaza",
            "Explorador": "Compañía de los Caminos",
        }.get(villager.role, f"Círculo de {first}")
        if society.find_group(engine, name) is None:
            add(
                1.6, f"Fundar {name}", "Juntos llegaremos más lejos.",
                new_step("talk", target_id=friend.id),
                new_step("found_group", group_name=name, group_kind="guild"),
                new_step("ask", target_id=friend.id, group_name=name),
                new_step("ask", target_id=second.id, group_name=name),
            )

    rival_mayor = engine.get_villager(pol.mayor_id) if pol.mayor_id else None
    if rival_mayor is not None and rival_mayor.id != villager.id and pol.regime == "democracy":
        dislikes = foe is not None and foe.id == rival_mayor.id
        if dislikes or traits & {"ambiciosa", "orgulloso", "rebelde"}:
            name = f"Vecinos con {first}"
            add(
                4.0 if dislikes else 1.2,
                f"Echar a {rival_mayor.name.split()[0]} de la alcaldía",
                "La aldea merece otra cosa.",
                new_step("talk", target_id=friend.id),
                new_step("found_group", group_name=name, group_kind="faction"),
                new_step("ask", target_id=friend.id, group_name=name),
                new_step("run_for_mayor"),
            )

    robbed = any(
        "robó" in m.description or "no sabe quién se lo llevó" in m.description
        for m in engine.memories.get(villager.id, []) if m.kind != "reflection"
    )
    if "steal" not in active_norms:
        add(
            5.0 if robbed else 0.4, "Que robar tenga consecuencias",
            "Si nadie pone límites, mañana le toca a otro.",
            new_step("talk", target_id=friend.id),
            new_step("propose_norm", norm=NormRule(trigger="steal", effect="compensate", amount=3)),
        )
    betrayed = any("no cumplió su promesa" in m.description for m in engine.memories.get(villager.id, []))
    if betrayed and "break_promise" not in active_norms:
        add(
            4.0, "Que la palabra dada valga algo", "Me fallaron y no quiero que se repita.",
            new_step("propose_norm", norm=NormRule(trigger="break_promise", effect="compensate", amount=2)),
        )
    if "carry_weapons" not in active_norms and not have.get("weapons") and any(
        v.inventory.get("weapons", 0) for v in others
    ):
        add(
            1.5 if traits & {"empática", "serena", "prudente", "reflexivo"} else 0.4,
            "Una aldea sin armas", "Veo armas por la calle y no me gusta.",
            new_step("talk", target_id=friend.id),
            new_step("propose_norm", norm=NormRule(trigger="carry_weapons", effect="fine", amount=1)),
        )
    if "help" not in active_norms and soc.treasury >= 3:
        add(
            2.0, "Premiar a quien ayuda", "El fondo común debería volver a la gente.",
            new_step("propose_norm", norm=NormRule(trigger="help", effect="reward", amount=1)),
        )

    if foe is not None and not society.is_refusing(villager, "trade", foe.id):
        add(
            2.5, f"No volver a tratar con {foe.name.split()[0]}", foe_opinion.text,
            new_step("refuse", refuse_what="trade", target_id=foe.id, due_days=4),
            new_step("talk", target_id=friend.id),
        )
        if "rencoroso" in traits:
            loot = max(foe.inventory, key=lambda r: foe.inventory[r], default="food")
            add(
                2.0, f"Cobrarme lo que me debe {foe.name.split()[0]}", foe_opinion.text,
                new_step("follow", target_id=foe.id),
                new_step("take", target_id=foe.id, resource=loot, amount=2),
            )
    if pol.tax_rate > 0 and pol.mayor_id != villager.id:
        add(
            2.5 if traits & {"independiente", "orgulloso", "rebelde"} else 0.5,
            "Plantarme ante los impuestos", "Pago y no veo nada a cambio.",
            new_step("refuse", refuse_what="tax", due_days=5),
            new_step("talk", target_id=friend.id),
        )
    if villager.mood < 35 and pol.regime != "democracy":
        add(
            3.0, "Ir a la huelga", "Así no se puede seguir.",
            new_step("refuse", refuse_what="work", due_days=2),
            new_step("talk", target_id=friend.id),
        )

    best_skill = max(villager.skills, key=lambda s: villager.skills[s], default=None)
    if best_skill is not None and villager.skills[best_skill] >= 2:
        pupil = next(
            (v for v in by_fondness if v.skills.get(best_skill, 0) < villager.skills[best_skill]), None
        )
        if pupil is not None:
            add(
                1.8 if traits & {"paciente", "generosa", "generoso", "cálida"} else 0.8,
                f"Enseñar mi oficio a {pupil.name.split()[0]}",
                "Lo que sé no debería perderse conmigo.",
                new_step("teach", target_id=pupil.id, skill=best_skill),
            )
    master = next(
        (
            (v, s) for v in by_fondness for s, level in v.skills.items()
            if level > villager.skills.get(s, 0) + 1
        ),
        None,
    )
    if master is not None:
        teacher, skill = master
        add(
            1.6 if traits & {"curiosa", "ingenioso", "inquieto"} else 0.8,
            f"Aprender de {teacher.name.split()[0]} a {society.SKILL_NAMES[skill]}",
            "Siempre me ha llamado la atención cómo lo hace.",
            new_step("follow", target_id=teacher.id),
            new_step("ask", target_id=teacher.id, skill=skill),
        )

    neediest = min(others, key=lambda v: v.needs.hunger + 8 * v.inventory.get("food", 0))
    add(
        2.4 if traits & {"generosa", "generoso", "empática", "solidario", "amigable", "cálida"} else 0.7,
        f"Echar una mano a {neediest.name.split()[0]}", "Le veo pasar apuros.",
        new_step("give", target_id=neediest.id, resource="food", amount=2),
        new_step("talk", target_id=neediest.id),
    )

    prey = min(
        engine.state.animals,
        key=lambda a: villager.position.distance_to(a.position),
        default=None,
    )
    if prey is not None and (combat.is_armed(villager) or wildlife.SPECIES[prey.species].damage <= 4):
        name = wildlife.name_of(prey)
        add(
            2.5 if food < 3 or scarce else 0.9, f"Cazar un {name}", "Carne para varios días.",
            new_step("hunt", target_id=prey.species),
        )

    if villager.partner_id is None:
        beloved = next(
            (
                v for v in by_fondness
                if v.partner_id is None and v.id in bonds and bonds[v.id].affinity >= 50
                and relationships.court_problem(engine, villager, v) is None
            ),
            None,
        )
        if beloved is not None:
            add(
                0.3, f"Conquistar a {beloved.name.split()[0]}", "Pienso en esa persona a todas horas.",
                new_step("talk", target_id=beloved.id),
                new_step("give", target_id=beloved.id, resource="food", amount=1),
                new_step("court", target_id=beloved.id),
            )

    if foe is not None and traits & {"rencoroso", "rebelde", "orgulloso"}:
        add(
            0.8, f"Ajustar cuentas con {foe.name.split()[0]}", foe_opinion.text,
            new_step("attack", target_id=foe.id),
        )
    fought = any(
        "se lanzó a pegar" in m.description for m in engine.memories.get(villager.id, [])
    )
    if fought and "assault" not in active_norms:
        add(
            2.5 if traits & {"empática", "serena", "prudente", "reflexivo", "protector"} else 0.9,
            "Que nadie pegue a nadie", "A golpes no se arregla nada.",
            new_step("talk", target_id=friend.id),
            new_step("propose_norm", norm=NormRule(trigger="assault", effect="compensate", amount=3)),
        )

    built = {z.zone_type for z in engine.state.world_map.zones}
    wanted = next((b for b in ("granary", "tavern", "watchtower", "town_hall") if b not in built), None)
    if wanted is not None:
        label = {"granary": "un granero", "tavern": "una taberna", "watchtower": "una atalaya", "town_hall": "un ayuntamiento"}[wanted]
        add(
            2.2 if traits & {"tenaz", "metódico", "trabajadora", "líder"} else 0.9,
            f"Levantar {label}", "A la aldea le hace falta y nadie se pone.",
            new_step("gather", resource="wood", amount=have.get("wood", 0) + 2),
            new_step("build", building_type=wanted, amount=2),
            new_step("talk", target_id=friend.id),
        )
    _town_options(engine, villager, add, traits, foe, friend)
    return options


def _town_options(engine, villager, add, traits, foe, friend) -> None:
    """Ensanchar el pueblo y, muy de vez en cuando, derribar algo con motivo."""
    zones = engine.state.world_map.zones
    built = [z for z in zones if z.id.startswith("built-")]
    food = villager.inventory.get("food", 0) + villager.inventory.get("bread", 0)
    # Se ensancha con la despensa cubierta y sin otra obra a medias
    # Una sola persona tira del proyecto; los demás arriman el hombro en la obra
    widening = any(
        v.current_goal and v.current_goal.title in ("Ampliar el pueblo", "Abrir un claro")
        for v in engine.state.villagers
    )
    if (
        food >= 2
        and not widening
        and engine.state.politics.active_construction is None
        and forestry.forest_left(engine)
        and len(built) < MAX_NEW_BUILDINGS
    ):
        extra = "work_zone" if sum(z.zone_type == "house" for z in built) > 2 * sum(
            z.zone_type == "work_zone" for z in built
        ) else "house"
        build = new_step("build", building_type=extra, amount=4)
        keen = bool(traits & {"tenaz", "metódico", "trabajadora", "líder", "aventurero", "enérgica"})
        if find_buildable_plot(engine.state.world_map) is None:
            add(5.0, "Abrir un claro", "No queda sitio donde levantar nada.",
                new_step("fell_tree", amount=4), build)
        else:
            add(3.0 if keen else 1.25, "Ampliar el pueblo", "El bosque nos queda encima y hace falta sitio.",
                new_step("fell_tree", amount=3), build, new_step("talk", target_id=friend.id))

    types = [z.zone_type for z in built if z.zone_type != "house"]
    twin = next((z for z in reversed(built) if types.count(z.zone_type) > 1), None)
    if twin is not None:
        add(0.8, f"Derribar {twin.name} repetido", "Con uno nos sobra y ocupa sitio.",
            new_step("talk", target_id=friend.id), new_step("demolish", target_id=twin.id))
    mayor = engine.state.politics.mayor_id
    if (
        foe is not None and foe.id == mayor and built
        and traits & {"rencoroso", "rebelde", "orgulloso"}
    ):
        target = built[-1]
        add(0.6, f"Echar abajo {target.name}", f"Es la obra de la que presume {foe.name.split()[0]}.",
            new_step("demolish", target_id=target.id))


# ----------------------------------------------------------------------
# Reflexión con el modelo
# ----------------------------------------------------------------------


def build_reflection_context(engine: SimulationEngine, villager: Villager) -> dict[str, Any]:
    """Contexto privado y acotado para que el modelo reflexione como este habitante."""
    names = {v.id: v.name for v in engine.state.villagers}
    query = " ".join([*villager.goals, *(o.text for o in villager.opinions[-3:])])
    memories = engine.get_memories(villager.id, limit=10, include_private=True, query=query)
    return {
        "villager_id": villager.id,
        "tick": engine.state.clock.tick,
        "day": engine.state.clock.day,
        "name": villager.name,
        "role": villager.role,
        "traits": [*villager.personality, *villager.dynamic_traits],
        "backstory": villager.backstory,
        "aspirations": villager.goals,
        "mood_label": villager.mood_label,
        "mania": villager.mania.text if villager.mania else None,
        "coins": villager.coins,
        "inventory": villager.inventory,
        "memories": [f"D{m.day}: {m.description}" for m in memories],
        "opinions": [f"{names.get(o.target_id)}: {o.text}" for o in villager.opinions[-5:]],
        "neighbours": [
            {
                "id": v.id, "name": v.name, "role": v.role,
                "affinity": round(rel.affinity) if (rel := engine.relationships.get((villager.id, v.id))) else 0,
            }
            for v in engine.state.villagers if v.id != villager.id
        ],
        "groups": [
            {"id": g.id, "name": g.name, "member": villager.id in g.members}
            for g in engine.state.society.groups if g.active
        ],
        "norms": [
            society.describe_norm(law.norm)
            for law in engine.state.politics.laws if law.active and law.norm is not None
        ],
        "board": society.board_lines(engine),
        "mayor": engine.state.politics.mayor_name,
        "goal": villager.current_goal.title if villager.current_goal else None,
        "goal_id": villager.current_goal.id if villager.current_goal else None,
        "past_goals": [f"{g.title} ({'lograda' if g.status == 'completed' else 'abandonada'})" for g in villager.past_goals[-3:]],
    }


def apply_reflection(
    engine: SimulationEngine, villager_id: str, payload: dict[str, Any], goal_id: str | None
) -> WorldEvent | None:
    """Incorpora la reflexión del modelo tras validarla contra el mundo actual."""
    villager = engine.get_villager(villager_id)
    if villager is None or engine.state.clock.paused:
        return None
    people = {v.id for v in engine.state.villagers if v.id != villager_id}
    for raw in payload.get("opinions") or []:
        if raw["target_id"] in people:
            opinion = Opinion(**raw, day=engine.state.clock.day)
            _put_opinion(villager, opinion)
            _remember_opinion(engine, villager, opinion)
    if payload.get("trait"):
        _gain_trait(engine, villager, payload["trait"])
    if payload.get("reflection"):
        villager.last_reflection = payload["reflection"]
        engine._add_memory(
            villager.id, [villager.id], 7, payload["reflection"], kind="reflection"
        )

    goal = villager.current_goal
    # Solo sustituye la meta provisional si aún no la ha empezado
    untouched = goal is None or (
        goal.id == goal_id
        and all(s.status == "pending" and s.spent == 0 for s in goal.steps)
        and goal.origin == "rules"
    )
    steps = improvise.clean_steps(engine, villager, payload.get("steps") or [])
    if not (untouched and payload.get("goal") and steps):
        return None
    new_goal = Goal(
        id=f"goal-{engine.state.clock.tick}-{uuid.uuid4().hex[:5]}",
        title=payload["goal"],
        reason=payload.get("reason") or "",
        origin="ollama",
        created_day=engine.state.clock.day,
        steps=steps,
    )
    _set_goal(engine, villager, new_goal)
    return engine._record_event(
        "social", villager.id, None, f"{villager.name} se propone {_lower(new_goal.title)}.",
        metadata={"primitive": "goal", "goal_id": new_goal.id, "status": "active"},
    )
