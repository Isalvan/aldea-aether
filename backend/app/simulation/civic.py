"""Lo serio lo decide el modelo: votos, candidaturas y normas, preguntados de uno en uno.

Cada respuesta queda como recuerdo privado de quien la dio. Así se sabe, también tras
reiniciar, qué se le ha preguntado ya, sin guardar nada fuera de los recuerdos.
"""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from app.schemas import (
    CivicOption,
    CivicQuestion,
    LLMDecision,
    NormRule,
    Proposal,
    Villager,
    WorldEvent,
)
from app.simulation import autonomy, combat, economy, planning, pressure, society

if TYPE_CHECKING:
    from app.simulation.engine import SimulationEngine

# Consultas normales entre dos cívicas, y ticks tras los que ya no se espera
DECISIONS_PER_CIVIC = 2
MAX_WAIT_TICKS = 12
# Veces que se pregunta, como mucho, por una misma propuesta
MAX_PROPOSAL_ASKS = 2
# Con tantas normas esperando votos no se piden más
MAX_OPEN_NORMS = 3

NORM_EFFECTS: dict[str, tuple[str, int]] = {
    "steal": ("compensate", 3),
    "break_promise": ("compensate", 2),
    "refuse_help": ("shame", 0),
    "refuse_work": ("fine", 1),
    "carry_weapons": ("fine", 1),
    "help": ("reward", 1),
    "assault": ("compensate", 3),
}

# Palabras con las que buscar en la memoria: nombran el asunto, no toman partido
_TOPIC_WORDS = {
    "steal": "robar robo quitar",
    "break_promise": "promesa palabra deuda",
    "refuse_help": "ayuda pedir negar",
    "refuse_work": "trabajo huelga negarse",
    "carry_weapons": "armas arma atacó pegar animal",
    "help": "ayudar regalar dio",
    "assault": "pegar pelea golpe",
}


class CivicDesk:
    """Turno de las consultas cívicas en la cola. Se olvida al reiniciar, y no importa."""

    def __init__(self) -> None:
        self.decisions_since = DECISIONS_PER_CIVIC
        self.last_tick = 0
        # Respuestas que no se entendieron: (habitante, asunto, día)
        self.failed: Counter[tuple[str, str, int]] = Counter()

    def has_turn(self, tick: int) -> bool:
        return (
            self.decisions_since >= DECISIONS_PER_CIVIC
            or tick - self.last_tick >= MAX_WAIT_TICKS
        )

    def asked(self, tick: int) -> None:
        self.decisions_since, self.last_tick = 0, tick


def _may_ask(engine: SimulationEngine, villager: Villager, subject: str, desk: CivicDesk) -> bool:
    day = engine.state.clock.day
    origin = f"civic:{subject}"
    days = [m.day for m in engine.memories.get(villager.id, []) if m.origin_id == origin]
    failures = {k[2]: n for k, n in desk.failed.items() if k[:2] == (villager.id, subject)}
    if day in days or day in failures:
        return False
    return not subject.startswith("proposal:") or len(days) + sum(failures.values()) < MAX_PROPOSAL_ASKS


def _election_open(engine: SimulationEngine) -> bool:
    pol = engine.state.politics
    return pol.election_active and bool(pol.candidates)


def _free_norms(engine: SimulationEngine, villager: Villager) -> list[str]:
    """Normas que este habitante podría publicar ahora, sean nuevas o reformas."""
    pol = engine.state.politics
    waiting = sum(p.status == "open" and p.norm is not None for p in pol.proposals)
    if pol.election_active or waiting >= MAX_OPEN_NORMS:
        return []
    return [
        trigger for trigger in NORM_EFFECTS
        if society.proposal_problem(
            engine, villager.id, planning.norm_title(_norm(trigger)), _norm(trigger)
        )[0] is None
    ]


def _norm_label(engine: SimulationEngine, trigger: str) -> str:
    norm = _norm(trigger)
    old = society.law_on(engine, norm)
    what = f"reformar «{old.title}»" if old is not None else "proponer"
    return f"{what}: «{society.describe_norm(norm)}»"


def _norm(trigger: str) -> NormRule:
    effect, amount = NORM_EFFECTS[trigger]
    return NormRule(trigger=trigger, effect=effect, amount=amount)


def next_question(
    engine: SimulationEngine, villager: Villager, desk: CivicDesk
) -> CivicQuestion | None:
    """Lo que toca preguntarle a este habitante, si está despierto, libre y hay algo."""
    needs = villager.needs
    if (
        villager.current_action is not None
        or villager.pending_decision
        or villager.active_conversation_with
        or combat.is_unavailable(engine, villager)
        or needs.energy < 35
        or (engine.state.clock.day_phase == "night" and needs.energy < 75)
    ):
        return None
    pol = engine.state.politics
    names = {v.id: v.name for v in engine.state.villagers}

    if (
        villager.mania is None
        and villager.pressure >= pressure.LOADED
        and _may_ask(engine, villager, "strain", desk)
    ):
        causes = "; ".join(villager.strain) or "todo un poco"
        return _question(
            engine, villager, "strain", "strain",
            f"Llevas una temporada muy cargada ({causes}). Nadie te obliga a nada. "
            "¿Qué haces, siendo como eres?",
            [("aguantarme", "tragártelo y seguir como si nada"),
             ("desahogarme", "soltarlo: decir en voz alta lo que llevas dentro"),
             ("perder_el_norte", "dejar de contenerte: te da por algo raro durante unos días")],
            causes, [],
        )

    if pol.election_active and villager.id not in pol.candidates and _may_ask(engine, villager, "candidacy", desk):
        running = ", ".join(names.get(c, c) for c in pol.candidates) or "nadie todavía"
        return _question(
            engine, villager, "candidacy", "candidacy",
            f"Hay elecciones a la alcaldía. Candidatos: {running}. ¿Te presentas tú?",
            [("presentarme", "presentarte a la alcaldía"), ("no_presentarme", "no presentarte")],
            "alcalde alcaldía elecciones", pol.candidates,
        )

    if _election_open(engine):
        if villager.id in pol.votes or not _may_ask(engine, villager, "election", desk):
            return None
        return _question(
            engine, villager, "election", "election",
            "Hay elecciones a la alcaldía. ¿A quién votas?",
            [*((c, f"votar a {names.get(c, c)}") for c in pol.candidates), ("abstencion", "abstenerte")],
            "alcalde alcaldía elecciones " + " ".join(names.get(c, "") for c in pol.candidates),
            pol.candidates,
        )

    wanted = {m.origin_id for m in engine.memories.get(villager.id, [])}
    # Primero lo que él mismo quiso proponer y ya estaba en el tablón
    for proposal in sorted(
        autonomy.votable_proposals(engine, villager), key=lambda p: f"wanted:{p.id}" not in wanted
    ):
        subject = f"proposal:{proposal.id}"
        if _may_ask(engine, villager, subject, desk):
            words = _TOPIC_WORDS[proposal.norm.trigger] if proposal.norm else ""
            return _question(
                engine, villager, "proposal", subject,
                # Con «¿a favor o en contra?» el modelo decía que sí a todo; así compara dos futuros
                f"En el tablón se vota «{proposal.title}», de {proposal.author_name}: "
                f"{proposal.description} ¿En qué aldea prefieres vivir?",
                [("a_favor", "en una donde eso se cumple, para los demás y para ti"),
                 ("en_contra", "en una donde eso no existe"),
                 ("abstencion", "no votar")],
                f"{proposal.title} {proposal.description} {words}", [proposal.author_id],
                target_id=proposal.id,
            )

    triggers = _free_norms(engine, villager)
    if triggers and _may_ask(engine, villager, "norm", desk):
        return _question(
            engine, villager, "norm", "norm",
            "Cualquier vecino puede proponer una norma en el tablón. ¿Quieres proponer alguna hoy?",
            [("nada", "no proponer nada"), *((t, _norm_label(engine, t)) for t in triggers)],
            " ".join(_TOPIC_WORDS[t] for t in triggers), [],
        )
    return None


def _question(
    engine: SimulationEngine,
    villager: Villager,
    kind: str,
    subject: str,
    question: str,
    options: list[tuple[str, str]],
    query: str,
    people: list[str],
    target_id: str | None = None,
) -> CivicQuestion:
    # El modelo tira hacia la primera opción: cada habitante las ve en un orden distinto
    turn = engine.state.villagers.index(villager) % len(options)
    return CivicQuestion(
        villager_id=villager.id,
        name=villager.name,
        tick=engine.state.clock.tick,
        kind=kind,
        subject=subject,
        target_id=target_id,
        facts=_facts(engine, villager, query, people),
        question=question,
        options=[CivicOption(id=i, label=text) for i, text in options[turn:] + options[:turn]],
    )


def _facts(
    engine: SimulationEngine, villager: Villager, query: str, people: list[str]
) -> list[str]:
    """Solo lo que este habitante sabe: lo suyo, lo que recuerda y los avisos públicos."""
    state = engine.state
    pol = state.politics
    goods = ", ".join(
        f"{n} de {economy.RESOURCE_NAMES[r]}" for r, n in villager.inventory.items() if n > 0
    )
    facts = [
        f"Eres {villager.name} ({villager.role}). Carácter: "
        f"{', '.join([*villager.personality, *villager.dynamic_traits])}. {villager.backstory[:200]}",
        f"Día {state.clock.day}. Salud {round(villager.health)}/100, saciedad "
        f"{round(villager.needs.hunger)}/100 (0 es mucha hambre). Tienes {villager.coins} monedas "
        f"y llevas: {goods or 'nada'}.",
    ]
    for other_id in people:
        other = engine.get_villager(other_id)
        if other is None or other.id == villager.id:
            continue
        rel = engine.relationships.get((villager.id, other.id))
        opinion = next((o.text for o in villager.opinions if o.target_id == other.id), "")
        facts.append(
            f"Tu trato con {other.name}: afinidad {round(rel.affinity) if rel else 0} y confianza "
            f"{round(rel.trust) if rel else 0} (de -100 a 100). {opinion}".strip()
        )
    facts += society.board_lines(engine)
    facts.append(f"Alcaldía: {pol.mayor_name or 'vacante'}.")
    memories = engine.get_memories(
        villager.id, limit=6, include_private=True, participants=set(people) or None, query=query
    )
    facts.append(
        "Lo que recuerdas: " + (" | ".join(f"D{m.day}: {m.description}" for m in memories) or "nada del asunto")
    )
    notices = Counter(
        e.description for e in state.recent_events
        if state.clock.day - e.day <= 1
        and not e.metadata.get("private")
        and (e.metadata.get("animal_event") in ("arrive", "attack") or e.event_type == "system")
    )
    facts.append(
        "Avisos recientes en la aldea: "
        + (" ".join(f"{d} (x{n})" if n > 1 else d for d, n in list(notices.items())[-5:]) or "ninguno.")
    )
    return facts


def apply_answer(
    engine: SimulationEngine,
    question: CivicQuestion,
    choice: str,
    reason: str,
    mania: str = "",
    days: int = 0,
) -> WorldEvent | None:
    """Comprueba que lo preguntado sigue en pie y lo lleva al mundo por el camino normal."""
    engine.mark_pending_decision(question.villager_id, False)
    villager = engine.get_villager(question.villager_id)
    if (
        villager is None
        or engine.state.clock.paused
        or villager.current_action is not None
        or combat.is_unavailable(engine, villager)
    ):
        return None
    pol = engine.state.politics
    proposal: Proposal | None = None
    decision: LLMDecision | None = None

    if question.kind == "strain":
        if villager.mania is not None:
            return None
        villager.decision_source = "ollama"
        villager.last_decision_tick = engine.state.clock.tick
        villager.last_intention = reason or villager.last_intention
        engine._add_memory(
            villager.id, [villager.id], 4, f"Iba muy cargado y decidí {choice.replace('_', ' ')}. {reason}".strip(),
            is_private=True, origin_id=f"civic:{question.subject}",
        )
        return pressure.resolve(engine, villager, choice, reason, mania, days)
    if question.kind == "proposal":
        proposal = next(
            (p for p in autonomy.votable_proposals(engine, villager) if p.id == question.target_id), None
        )
        if proposal is None or _election_open(engine):
            return None
        matter = f"la propuesta «{proposal.title}»"
        done = {"a_favor": f"votar a favor de {matter}", "en_contra": f"votar en contra de {matter}"}.get(
            choice, f"abstenerme en {matter}"
        )
        if choice != "abstencion":
            decision = LLMDecision(action="vote", target_id=proposal.id, support=choice == "a_favor")
    elif question.kind == "election":
        if not _election_open(engine) or villager.id in pol.votes:
            return None
        if choice == "abstencion":
            done = "abstenerme en las elecciones"
        else:
            candidate = engine.get_villager(choice)
            if candidate is None or choice not in pol.candidates:
                return None
            done = f"votar a {candidate.name} para la alcaldía"
            decision = LLMDecision(action="vote", target_id=choice)
    elif question.kind == "candidacy":
        if not pol.election_active or villager.id in pol.candidates:
            return None
        done = "no presentarme a la alcaldía"
        if choice == "presentarme":
            done = "presentarme a la alcaldía"
            decision = LLMDecision(action="run_for_mayor", speech=reason or None)
    else:
        done = "no proponer ninguna norma"
        if choice != "nada":
            if choice not in _free_norms(engine, villager):
                return None
            norm = _norm(choice)
            done = f"proponer la norma «{planning.norm_title(norm)}»"
            decision = LLMDecision(
                action="propose_law", law_kind="norm", norm=norm,
                law_title=planning.norm_title(norm), speech=society.describe_norm(norm),
            )

    event: WorldEvent | None = None
    if decision is not None:
        decision.intention = reason or f"Decido {done}."
        event = engine.apply_decision(
            villager.id, decision, source="ollama", requested_tick=question.tick
        )
        if event is None or event.metadata.get("source") != "ollama":
            return event
    else:
        villager.decision_source = "ollama"
        villager.last_decision_tick = engine.state.clock.tick
        # Callarse en el tablón o en las urnas se ve; no presentarse o no proponer, no
        if question.kind in ("proposal", "election"):
            villager.last_intention = reason or f"Decido {done}."
            event = engine._record_event(
                "decision", villager.id, None, f"{villager.name} decide {done.replace('abstenerme', 'abstenerse')}.",
                metadata={"action": "vote", "abstain": True, "source": "ollama", "intention": villager.last_intention},
            )
    engine._add_memory(
        villager.id, [villager.id], 4, f"Decidí {done}. {reason}".strip(),
        is_private=True, origin_id=f"civic:{question.subject}",
    )
    return event
