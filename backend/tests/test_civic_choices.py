"""Con el modelo al mando, votar, presentarse y proponer lo decide él; y el tablón no se repite."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path

import pytest

from app.api.runtime import AppRuntime
from app.config import Settings
from app.inference.ollama_client import InferenceResult
from app.inference.prompt import (
    build_civic_messages,
    build_decision_prompt,
    build_reflection_messages,
    parse_civic_response,
)
from app.schemas import CivicOption, CivicQuestion, Law, LLMDecision, NormRule, Proposal, Villager
from app.simulation import autonomy, civic, planning, society
from app.simulation.engine import SimulationEngine


class Model:
    """Doble del modelo: contesta las preguntas cívicas con lo que diga `choose`."""

    def __init__(self, choose: Callable[[CivicQuestion], str] = lambda q: "a_favor") -> None:
        self.choose = choose
        self.available = True
        self.questions: list[CivicQuestion] = []
        self.gate: asyncio.Event | None = None

    async def check_availability(self) -> bool:
        return self.available

    async def civic(self, question: CivicQuestion) -> InferenceResult:
        self.questions.append(question)
        if self.gate is not None:
            await self.gate.wait()
        payload = {"opcion": self.choose(question), "motivo": "Lo veo así."}
        return InferenceResult(payload=payload, ollama_available=True)

    async def decide(self, context: object) -> InferenceResult:
        return InferenceResult(
            decision=LLMDecision(action="wait", intention="Espero."), ollama_available=True
        )

    async def close(self) -> None:
        return None


@pytest.fixture
async def aldea(tmp_path: Path):
    runtimes: list[AppRuntime] = []

    async def make(model: Model, mode: str = "ollama", name: str = "w.db") -> AppRuntime:
        settings = Settings(database_path=str(tmp_path / name), inference_mode=mode, world_seed=42)
        runtime = AppRuntime(settings, provider=model, start_background_loop=False)
        await runtime.startup()
        runtimes.append(runtime)
        return runtime

    yield make
    for runtime in runtimes:
        await runtime.shutdown()


def _proposal(engine: SimulationEngine, trigger: str = "carry_weapons") -> Proposal:
    prop = Proposal(
        id=f"prop-{len(engine.state.politics.proposals) + 1}", title="Aldea sin armas",
        description="Quien lleve armas pagará 1 moneda.", kind="norm", author_id="villager-02",
        author_name="Autora", created_day=1, votes_for=["villager-02"],
        norm=NormRule(trigger=trigger, effect="fine", amount=1),
    )
    engine.state.politics.proposals.append(prop)
    return prop


def _law(engine: SimulationEngine, title: str, **norm: object) -> Law:
    rule = NormRule(**norm)
    law = Law(
        id=f"law-{len(engine.state.politics.laws)}", title=title,
        description=society.describe_norm(rule), kind="norm", enacted_day=1, norm=rule,
    )
    engine.state.politics.laws.append(law)
    return law


def _ready(villager: Villager) -> Villager:
    villager.needs.hunger = villager.needs.energy = 90
    villager.current_action = None
    return villager


async def _drain(runtime: AppRuntime) -> None:
    tasks = list(runtime.inference._tasks.values())
    if tasks:
        await asyncio.gather(*tasks)


async def _ask(runtime: AppRuntime, voter: Villager) -> bool:
    asked = runtime._ask_civic(voter, 2.0)
    await _drain(runtime)
    return asked


def _finish(engine: SimulationEngine, villager: Villager) -> None:
    for _ in range(30):
        if villager.current_action is None:
            return
        engine.step(auto_decide_with_rules=False)


def _propose(engine: SimulationEngine, index: int, source: str = "ollama", **decision: object) -> str:
    """Intenta publicar y dice cómo quedó: «ok» o el motivo del rechazo."""
    villager = _ready(engine.state.villagers[index])
    engine.apply_decision(villager.id, LLMDecision(action="propose_law", **decision), source=source)
    act = villager.current_action
    assert act is not None
    if act.source == "engine_fallback":
        return act.intention or ""
    _finish(engine, villager)
    return "ok"


@pytest.mark.parametrize("choice", ["a_favor", "en_contra", "abstencion"])
async def test_model_vote_is_applied_and_remembered(aldea, choice: str) -> None:
    runtime = await aldea(Model(lambda q: choice))
    engine = runtime.engine
    prop, voter = _proposal(engine), _ready(engine.state.villagers[0])
    assert await _ask(runtime, voter)
    _finish(engine, voter)
    assert (voter.id in prop.votes_for) == (choice == "a_favor")
    assert (voter.id in prop.votes_against) == (choice == "en_contra")
    assert voter.decision_source == "ollama" and voter.last_intention == "Lo veo así."
    assert not voter.pending_decision
    assert any(m.origin_id == "civic:proposal:prop-1" and m.is_private for m in engine.memories[voter.id])


async def test_abstention_is_not_asked_again_today_nor_more_than_twice(aldea) -> None:
    runtime = await aldea(Model(lambda q: "abstencion"))
    engine = runtime.engine
    _proposal(engine)
    voter = _ready(engine.state.villagers[0])
    for day, expected in ((1, True), (1, False), (2, True), (3, False)):
        engine.state.clock.day = day
        runtime.civic_desk = civic.CivicDesk()  # como tras reiniciar el servidor
        question = civic.next_question(engine, voter, runtime.civic_desk)
        assert (question is not None and question.kind == "proposal") == expected
        if expected:
            assert await _ask(runtime, voter)

    # Lo ya preguntado sobrevive a un reinicio de verdad
    engine.save()
    again = await aldea(Model())
    question = civic.next_question(again.engine, _ready(again.engine.state.villagers[0]), again.civic_desk)
    assert question is None or question.kind != "proposal"


@pytest.mark.parametrize("what", ["closed", "paused"])
async def test_closed_while_thinking_or_paused_changes_nothing(aldea, what: str) -> None:
    model = Model()
    model.gate = asyncio.Event()
    runtime = await aldea(model)
    engine = runtime.engine
    prop, voter = _proposal(engine), _ready(engine.state.villagers[0])
    assert runtime._ask_civic(voter, 2.0)
    assert not runtime._ask_civic(voter, 2.0), "no se duplica"
    await asyncio.sleep(0)
    if what == "closed":
        prop.status = "rejected"
    else:
        await runtime.handle_control("pause")
    model.gate.set()
    await _drain(runtime)
    if what == "paused":
        await runtime.handle_control("resume")
    assert voter.current_action is None and not voter.pending_decision
    assert voter.id not in prop.votes_for + prop.votes_against
    assert not any(m.origin_id == "civic:proposal:prop-1" for m in engine.memories[voter.id])


@pytest.mark.parametrize("election", [False, True])
async def test_rules_never_vote_while_the_model_is_on(aldea, election: bool) -> None:
    model = Model()
    runtime = await aldea(model)
    engine = runtime.engine
    prop = _proposal(engine)
    if election:
        engine.state.politics.election_active = True
        engine.state.politics.candidates = ["villager-02"]
    runtime.inference.has_room = lambda seconds: False  # cola llena
    for _ in range(40):
        for villager in engine.state.villagers:
            villager.needs.hunger = villager.needs.energy = 90
        await runtime.run_tick()
    assert prop.votes_for == ["villager-02"] and not prop.votes_against
    assert not engine.state.politics.votes
    assert not model.questions


@pytest.mark.parametrize("fall", ["demo", "caida"])
async def test_rules_decide_again_without_the_model(aldea, fall: str) -> None:
    model = Model()
    runtime = await aldea(model, mode="demo" if fall == "demo" else "ollama")
    if fall == "caida":
        model.available = False
        await runtime.inference.check_ollama_availability(force=True)
    engine = runtime.engine
    _proposal(engine)
    for villager in engine.state.villagers:
        _ready(villager)
        engine.decide_with_rules(villager.id)
    assert any(v.current_action and v.current_action.action == "vote" for v in engine.state.villagers)


async def test_election_and_candidacy_are_asked_to_the_model(aldea) -> None:
    runtime = await aldea(Model(lambda q: "presentarme"))
    engine = runtime.engine
    engine.state.politics.election_active = True
    voter = _ready(engine.state.villagers[0])
    assert await _ask(runtime, voter)
    _finish(engine, voter)
    assert engine.state.politics.candidates == [voter.id]
    other = _ready(engine.state.villagers[1])
    question = civic.next_question(engine, other, runtime.civic_desk)
    assert question and question.kind == "candidacy"
    civic.apply_answer(engine, question, "no_presentarme", "No es lo mío.")
    question = civic.next_question(engine, other, runtime.civic_desk)
    assert question and question.kind == "election"
    civic.apply_answer(engine, question, voter.id, "Me fío.")
    _finish(engine, other)
    assert engine.state.politics.votes == {other.id: voter.id}


async def test_model_can_propose_or_say_nothing(aldea) -> None:
    runtime = await aldea(Model())
    engine = runtime.engine
    voter = _ready(engine.state.villagers[0])
    question = civic.next_question(engine, voter, runtime.civic_desk)
    assert question and question.kind == "norm" and "nada" in {o.id for o in question.options}
    civic.apply_answer(engine, question, "carry_weapons", "Quiero calma.")
    _finish(engine, voter)
    assert [p.title for p in engine.state.politics.proposals] == ["Aldea sin armas"]
    assert civic.next_question(engine, _ready(voter), runtime.civic_desk) is None

    quiet = _ready(engine.state.villagers[2])
    engine.state.politics.proposals[0].votes_for.append(quiet.id)
    question = civic.next_question(engine, quiet, runtime.civic_desk)
    assert question and "carry_weapons" not in {o.id for o in question.options}
    assert civic.apply_answer(engine, question, "nada", "Está bien así.") is None
    assert quiet.current_action is None
    assert civic.next_question(engine, quiet, runtime.civic_desk) is None


async def test_board_takes_one_open_proposal_per_matter(aldea) -> None:
    runtime = await aldea(Model())
    engine = runtime.engine
    _proposal(engine, "steal")
    for source in ("ollama", "plan", "rules_demo"):
        result = _propose(engine, 3, source, norm=NormRule(trigger="steal", effect="shame"))
        assert "tablón" in result
    assert len(engine.state.politics.proposals) == 1
    # La cuadrilla tiene su propio ámbito; y sin regla se compara el título
    assert _propose(engine, 3, law_title="Más fiestas en la plaza") == "ok"
    assert "tablón" in _propose(engine, 4, law_title="  MAS fiestas, en la plaza! ")


async def test_board_refuses_the_same_law_and_admits_a_reform(aldea) -> None:
    runtime = await aldea(Model())
    engine = runtime.engine
    old = _law(engine, "Aquí nos ayudamos", trigger="refuse_help", effect="shame", amount=2)
    # Señalar ante los vecinos no depende de la cifra: es la misma regla
    assert "ya es ley" in _propose(engine, 0, norm=NormRule(trigger="refuse_help", effect="shame", amount=5))
    assert _propose(engine, 0, law_title="Cumplir ayudando",
                    norm=NormRule(trigger="refuse_help", effect="fine", amount=2)) == "ok"
    prop = engine.state.politics.proposals[-1]
    assert "Reforma: sustituye a la ley «Aquí nos ayudamos»" in prop.description
    for villager in engine.state.villagers[1:5]:
        _ready(villager)
        engine.apply_decision(
            villager.id, LLMDecision(action="vote", target_id=prop.id, support=True), source="ollama"
        )
        _finish(engine, villager)
    assert prop.status == "passed" and not old.active
    assert [law.norm.effect for law in engine.state.politics.laws if law.active] == ["fine"]


async def test_own_rejected_proposal_waits_three_days(aldea) -> None:
    runtime = await aldea(Model())
    engine = runtime.engine
    prop = _proposal(engine, "assault")
    prop.status, prop.closed_day = "rejected", 1
    norm = NormRule(trigger="assault", effect="fine")
    for day, mine in ((1, False), (3, False), (4, True)):
        engine.state.clock.day = day
        assert (society.proposal_problem(engine, "villager-02", "x", norm)[0] is None) == mine
    engine.state.clock.day = 2
    assert society.proposal_problem(engine, "villager-03", "x", norm)[0] is None


async def test_publication_is_checked_again(aldea) -> None:
    """Dos que escriben lo mismo a la vez: solo llega el primero."""
    runtime = await aldea(Model())
    engine = runtime.engine
    for villager in engine.state.villagers[:2]:
        engine.apply_decision(
            _ready(villager).id,
            LLMDecision(action="propose_law", norm=NormRule(trigger="assault")), source="ollama",
        )
        assert villager.current_action and villager.current_action.source == "ollama"
    for _ in range(30):
        engine.step(auto_decide_with_rules=False)
    assert len([p for p in engine.state.politics.proposals if p.norm]) == 1


async def test_wanting_what_is_open_leads_to_voting_it_first(aldea) -> None:
    runtime = await aldea(Model())
    engine = runtime.engine
    _proposal(engine, "assault")
    wanted = _proposal(engine, "steal")
    _propose(engine, 3, norm=NormRule(trigger="steal", effect="shame"))
    voter = _ready(engine.state.villagers[3])
    question = civic.next_question(engine, voter, runtime.civic_desk)
    assert question and question.target_id == wanted.id


async def test_whoever_may_propose_reads_the_board(aldea) -> None:
    runtime = await aldea(Model())
    engine = runtime.engine
    _proposal(engine, "assault")
    _law(engine, "Lo ajeno se respeta", trigger="steal", effect="compensate", amount=3)
    old = _proposal(engine, "help")
    old.status, old.title, old.closed_day = "rejected", "Premio rechazado", 1
    voter = _ready(engine.state.villagers[0])
    texts = [
        build_decision_prompt(engine.build_decision_context(voter.id)),
        build_reflection_messages(planning.build_reflection_context(engine, voter))[1]["content"],
    ]
    question = civic.next_question(engine, voter, runtime.civic_desk)
    assert question
    texts.append(build_civic_messages(question)[1]["content"])
    for text in texts:
        assert "Aldea sin armas" in text and "1 a favor, 0 en contra" in text
        assert "Lo ajeno se respeta" in text and "Premio rechazado" in text


async def test_contradictory_title_takes_the_rule_title(aldea) -> None:
    runtime = await aldea(Model())
    engine = runtime.engine
    assert _propose(engine, 0, law_title="Norma sobre la fidelidad en promesas",
                    norm=NormRule(trigger="refuse_help")) == "ok"
    assert _propose(engine, 1, law_title="Pegar sale caro", norm=NormRule(trigger="assault")) == "ok"
    assert [p.title for p in engine.state.politics.proposals] == ["Aquí nos ayudamos", "Pegar sale caro"]


async def test_question_only_holds_what_that_villager_knows(aldea) -> None:
    runtime = await aldea(Model())
    engine = runtime.engine
    _proposal(engine)
    voter, other = _ready(engine.state.villagers[0]), engine.state.villagers[3]
    engine._add_memory(other.id, [other.id], 10, "SECRETO ajeno sobre armas", is_private=True)
    engine._add_memory(voter.id, [voter.id], 10, "MÍO: me asustan las armas", is_private=True)
    engine._record_event("world", None, None, "Un jabalí ha llegado.", metadata={"animal_event": "arrive"})
    engine._record_event("system", None, other.id, "Susurro privado.", metadata={"private": True})
    question = civic.next_question(engine, voter, runtime.civic_desk)
    assert question
    text = build_civic_messages(question)[1]["content"]
    assert "MÍO" in text and "jabalí" in text
    assert "SECRETO" not in text and "Susurro" not in text
    firsts = {
        civic.next_question(engine, _ready(v), runtime.civic_desk).options[0].id
        for v in engine.state.villagers[:5:2]
    }
    assert firsts == {"a_favor", "en_contra", "abstencion"}
    with pytest.raises(ValueError):
        parse_civic_response('{"opcion": "quizas", "motivo": "x"}', question)


async def test_civic_questions_take_one_of_three_turns(aldea) -> None:
    runtime = await aldea(Model())
    desk = runtime.civic_desk
    assert desk.has_turn(100)
    desk.asked(100)
    assert not desk.has_turn(101)
    desk.decisions_since = 2
    assert desk.has_turn(101)
    desk.decisions_since = 0
    assert desk.has_turn(112), "sin más consultas no se queda sin turno"


async def test_rules_goals_are_never_political_with_the_model_on(aldea) -> None:
    runtime = await aldea(Model())
    engine = runtime.engine
    for villager in engine.state.villagers:
        for _ in range(30):
            goal = planning._choose_goal(engine, villager)
            assert not {s.kind for s in goal.steps} & planning.SERIOUS_STEPS
    # Una meta política que ya estaba guardada no publica nada
    voter = _ready(engine.state.villagers[0])
    step = planning.new_step("propose_norm", norm=NormRule(trigger="carry_weapons"))
    voter.current_goal = planning.Goal(id="g", title="Una aldea sin armas", steps=[step])
    assert planning.advance_plan(engine, voter) is None
    assert voter.current_goal is None and voter.current_action is None
    # La del modelo sí
    voter.current_goal = planning.Goal(id="h", title="Calma", origin="ollama", steps=[step])
    voter.decision_source = "ollama"
    assert planning.advance_plan(engine, voter) is not None
    assert voter.current_action and voter.current_action.action == "propose_law"


async def test_no_stealing_or_quarrelling_by_rule_with_the_model_on(aldea) -> None:
    runtime = await aldea(Model())
    engine = runtime.engine
    hungry, owner = engine.state.villagers[:2]
    hungry.inventory.clear()
    hungry.coins, hungry.needs.hunger, owner.inventory["food"] = 0, 1, 9
    owner.position = hungry.position.model_copy()
    for _ in range(200):
        decision = autonomy.decide(engine, hungry)
        assert decision is None or decision.action not in ("take", "attack", "court", "vote")


def test_vote_codes_are_translated_and_hidden_from_the_reason() -> None:
    options = [CivicOption(id=i, label=i) for i in ("a_favor", "en_contra", "abstencion")]
    question = CivicQuestion(
        villager_id="v", name="V", tick=1, kind="proposal", subject="proposal:p",
        target_id="p", facts=[], question="?", options=options,
    )
    raw = '{"ventaja": "a", "inconveniente": "b", "opcion": "aldea_sin", "motivo": "Elijo aldea_sin."}'
    answer = parse_civic_response(raw, question)
    assert answer == {"opcion": "en_contra", "motivo": "Elijo la aldea sin esa norma."}
    with pytest.raises(ValueError):
        parse_civic_response('{"opcion": "otra", "motivo": ""}', question)
