"""Pruebas deterministas de metas, piezas sociales, inventos, normas y memoria."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.inference.prompt import parse_llm_decision, parse_reflection_response
from app.inference.service import InferenceService
from app.persistence.repository import WorldRepository
from app.schemas import Goal, Law, LLMDecision, Memory, NormRule, Position, Refusal, Villager
from app.simulation import autonomy, gossip, improvise, planning, society
from app.simulation.engine import SimulationEngine
from app.simulation.memory_search import search_memories


def _engine(tmp_path: Path) -> SimulationEngine:
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "world.db"
    settings = Settings(database_path=str(path), world_seed=42, inference_mode="demo")
    return SimulationEngine(settings=settings, repository=WorldRepository(path), seed=42)


@pytest.fixture
def engine(tmp_path: Path) -> SimulationEngine:
    return _engine(tmp_path)


def _pair(engine: SimulationEngine) -> tuple[Villager, Villager]:
    """Dos habitantes juntos y despiertos, con el resto lejos."""
    a, b, *others = engine.state.villagers
    b.position = a.position.model_copy()
    world = engine.state.world_map
    corners = [Position(x=x, y=y) for x in (0, world.width - 1) for y in (0, world.height - 1)]
    for other in others:
        other.position = max(corners, key=a.position.distance_to).model_copy()
    return a, b


def _do(engine: SimulationEngine, villager: Villager, **decision: object) -> None:
    villager.current_action = None
    engine.apply_decision(villager.id, LLMDecision(**decision), source="ollama")
    assert villager.current_action is not None
    assert villager.current_action.source == "ollama", villager.current_action.intention
    for _ in range(30):
        if villager.current_action is None:
            return
        engine.step(auto_decide_with_rules=False)
    pytest.fail("La acción no terminó")


def _law(engine: SimulationEngine, **norm: object) -> Law:
    law = Law(
        id=f"law-{len(engine.state.politics.laws)}", title="Norma", description="",
        kind="norm", enacted_day=1, norm=NormRule(**norm),
    )
    engine.state.politics.laws.append(law)
    return law


def _coins(engine: SimulationEngine) -> int:
    return (
        sum(v.coins for v in engine.state.villagers)
        + engine.state.society.treasury
        + sum(g.treasury for g in engine.state.society.groups)
    )


def _memory(index: int, text: str, tick: int = 0, importance: int = 5) -> Memory:
    return Memory(
        id=f"m{index}", owner_id="villager-01", tick=tick, day=1, time_str="08:00",
        participants=["villager-01"], importance=importance, description=text,
    )


# --- Buscador -----------------------------------------------------------


def test_search_finds_old_relevant_memory_over_recent_noise() -> None:
    noise = [_memory(i, f"Dio un paseo tranquilo número {i}.", tick=500 + i) for i in range(40)]
    debt = _memory(99, "Diego prometió devolver tres hogazas de pan.", tick=5)
    found = search_memories([*noise, debt], 600, 3, "¿Quién me prometió pan?")
    assert found[0].id == "m99"


def test_search_does_not_repeat_the_same_memory() -> None:
    same = [_memory(i, "Comió en la plaza.", tick=i) for i in range(5)]
    assert len(search_memories(same, 10, 4, "plaza")) == 1


def test_memories_stay_with_their_owner(engine: SimulationEngine) -> None:
    a, b = _pair(engine)
    engine._add_memory(a.id, [a.id], 10, "Escondí un tesoro bajo el molino.", is_private=True)
    assert "tesoro" not in engine.build_decision_context(b.id).model_dump_json()
    assert "tesoro" in engine.build_decision_context(a.id).model_dump_json()


# --- Piezas -------------------------------------------------------------


def test_loan_creates_promise_and_repaying_keeps_it(engine: SimulationEngine) -> None:
    a, b = _pair(engine)
    a.inventory["food"], b.inventory["food"] = 0, 4
    _do(engine, a, action="ask", target_id=b.id, resource="food", amount=2, due_days=2)
    _do(engine, b, action="give", target_id=a.id, resource="food", amount=2)
    promise = engine.state.society.promises[-1]
    assert (promise.from_id, promise.to_id, promise.amount) == (a.id, b.id, 2)
    assert (a.inventory["food"], b.inventory["food"]) == (2, 2)

    _do(engine, a, action="give", target_id=b.id, resource="food", amount=2)
    assert promise.status == "kept"
    assert (a.inventory["food"], b.inventory["food"]) == (0, 4)


def test_broken_promise_costs_trust_and_is_remembered(engine: SimulationEngine) -> None:
    a, b = _pair(engine)
    promise = society.add_promise(engine, a, b, "food", 2, 0, 1)
    engine.state.clock.day = promise.due_day
    society.advance_society_for_new_day(engine)
    assert promise.status == "open"
    engine.state.clock.day += 1
    society.advance_society_for_new_day(engine)
    assert promise.status == "broken"
    assert engine.relationships[(b.id, a.id)].trust < 0
    assert any(m.about_id == a.id and m.valence < 0 for m in engine.memories[b.id])


def test_theft_with_witnesses_applies_norm_and_conserves_goods(engine: SimulationEngine) -> None:
    a, b = _pair(engine)
    a.inventory["food"], b.inventory["food"], a.coins = 0, 3, 5
    _law(engine, trigger="steal", effect="compensate", amount=3)
    coins, victim_coins = _coins(engine), b.coins
    _do(engine, a, action="take", target_id=b.id, resource="food", amount=2)
    assert (a.inventory["food"], b.inventory["food"]) == (0, 3)
    assert (a.coins, b.coins) == (2, victim_coins + 3)
    assert _coins(engine) == coins


def test_unseen_theft_has_no_consequence_nor_accuses_anyone(engine: SimulationEngine) -> None:
    a, b = _pair(engine)
    a.inventory["food"], b.inventory["food"], a.coins = 0, 3, 5
    _law(engine, trigger="steal", effect="fine", amount=3)
    b.needs.energy = 20.0
    a.position = b.home_position.model_copy()
    b.position = b.home_position.model_copy()
    engine.apply_decision(b.id, LLMDecision(action="sleep"), source="ollama")
    _do(engine, a, action="take", target_id=b.id, resource="food", amount=1)
    assert a.coins == 5
    assert engine.state.society.incidents[-1].outcome == "nadie lo vio"
    assert not any(m.about_id == a.id for m in engine.memories[b.id])


def test_impossible_primitives_fall_back_safely(engine: SimulationEngine) -> None:
    a, b = _pair(engine)
    a.inventory["wood"] = 0
    for decision in (
        {"action": "give", "target_id": b.id, "resource": "wood", "amount": 2},
        {"action": "take", "target_id": a.id, "resource": "food", "amount": 1},
        {"action": "give", "target_id": "nadie", "coins": 1},
        {"action": "join_group", "target_id": "no-existe"},
    ):
        a.current_action = None
        engine.apply_decision(a.id, LLMDecision(**decision), source="ollama")
        assert a.current_action.source == "engine_fallback", decision


def test_teaching_transfers_skill(engine: SimulationEngine) -> None:
    a, b = _pair(engine)
    a.skills, b.skills = {"baking": 3}, {}
    _do(engine, a, action="teach", target_id=b.id, skill="baking")
    assert b.skills["baking"] == 1 and a.skills["baking"] == 3


def test_refusing_trade_blocks_it_until_it_expires(engine: SimulationEngine) -> None:
    a, b = _pair(engine)
    b.refusals = [Refusal(what="trade", target_id=a.id, until_day=2, reason="")]
    a.inventory["wood"], b.inventory["food"] = 3, 3
    engine.apply_decision(
        a.id,
        LLMDecision(
            action="trade", target_id=b.id, trade_give_resource="wood", trade_give_amount=1,
            trade_receive_resource="food", trade_receive_amount=1,
        ),
        source="ollama",
    )
    assert a.current_action.source == "engine_fallback"
    engine.state.clock.day = 3
    society.advance_society_for_new_day(engine)
    assert b.refusals == []


# --- Grupos y normas ----------------------------------------------------


def test_group_costs_coins_and_conserves_them_when_dissolved(engine: SimulationEngine) -> None:
    a, _ = _pair(engine)
    a.coins = 10
    total = _coins(engine)
    _do(engine, a, action="found_group", group_name="Los Molinos", group_kind="guild")
    group = engine.state.society.groups[-1]
    assert group.treasury > 0 and _coins(engine) == total
    _do(engine, a, action="leave_group", target_id=group.id)
    assert not group.active and _coins(engine) == total


def test_group_norm_only_binds_its_members(engine: SimulationEngine) -> None:
    a, b = _pair(engine)
    a.coins = b.coins = 10
    _do(engine, a, action="found_group", group_name="Los Molinos", group_kind="guild")
    group = engine.state.society.groups[-1]
    _law(engine, trigger="refuse_help", effect="fine", amount=2, scope_group_id=group.id)
    society.judge(engine, "refuse_help", b, a, [a])
    assert b.coins == 10
    before = a.coins
    society.judge(engine, "refuse_help", a, b, [b])
    assert a.coins == before - 2


def test_norm_needs_votes_and_a_new_one_replaces_the_old(engine: SimulationEngine) -> None:
    old = _law(engine, trigger="steal", effect="shame")
    author = engine.state.villagers[0]
    _do(
        engine, author, action="propose_law", law_title="Robar se paga", law_kind="norm",
        norm=NormRule(trigger="steal", effect="fine", amount=2),
    )
    proposal = engine.state.politics.proposals[-1]
    for villager in engine.state.villagers[1:]:
        if proposal.status != "open":
            break
        assert old.active
        _do(engine, villager, action="vote", target_id=proposal.id, support=True)
    assert proposal.status == "passed" and len(proposal.votes_for) == 5
    assert not old.active
    assert [law.title for law in engine.state.politics.laws if law.active and law.norm] == [
        "Robar se paga"
    ]


# --- Metas e inventos ---------------------------------------------------


def _goal(*steps: object) -> Goal:
    return Goal(id="g1", title="Probar", created_day=1, steps=list(steps))


def test_failed_step_tries_another_way_then_gives_up(engine: SimulationEngine) -> None:
    a, b = _pair(engine)
    b.inventory["wood"] = 5
    goal = _goal(improvise.new_step("gather", "Reunir madera", resource="wood", amount=2))
    a.current_goal = goal
    planning._fail_step(engine, a, goal, goal.steps[0], "no quedaba")
    assert goal.status == "active" and goal.steps[1].is_alternative
    planning._fail_step(engine, a, goal, goal.steps[1], "se negó")
    assert goal.status == "abandoned" and a.current_goal is None and a.needs_reflection


def test_goals_advance_without_asking_the_model(engine: SimulationEngine) -> None:
    done = 0
    for _ in range(900):
        done += sum(
            e.metadata.get("primitive") == "goal" and e.metadata["status"] == "completed"
            for e in engine.step()
        )
    assert done >= 5
    assert any(v.opinions for v in engine.state.villagers)


def test_free_idea_becomes_steps_or_a_remembered_failure(engine: SimulationEngine) -> None:
    a, b = _pair(engine)
    first = b.name.split()[0]
    _do(engine, a, action="invent", attempt=f"Recoger hierbas y regalar hierbas a {first}")
    assert [s.kind for s in a.side_plan.steps] == ["gather", "give"]
    a.side_plan = None
    inventory = dict(a.inventory)
    _do(engine, a, action="invent", attempt="Volar sobre el bosque")
    assert a.side_plan is None and a.inventory == inventory
    assert "no había manera" in engine.memories[a.id][-1].description


def test_model_output_is_sanitised(engine: SimulationEngine) -> None:
    decision = parse_llm_decision(json.dumps({
        "action": "invent", "attempt": "Hacerme rico",
        "steps": [
            {"kind": "borrar_mundo", "target_id": "x"},
            {"kind": "gather", "resource": "oro", "amount": 9999},
            {"kind": "gather", "resource": "wood", "amount": 9999},
        ],
    }))
    steps = improvise.clean_steps(engine, engine.state.villagers[0], decision.steps)
    assert all(s.kind == "gather" and s.resource == "wood" and s.amount <= 8 for s in steps)
    payload = parse_reflection_response(json.dumps({"reflection": "Mando yo.", "trait": "autoritario"}))
    assert not payload.get("trait")


def test_speech_reaches_the_neighbour_it_names(engine: SimulationEngine) -> None:
    a, b = _pair(engine)
    c = engine.state.villagers[2]
    c.position = a.position.model_copy()
    names = [v.name.split()[0] for v in (a, b, c)]
    speech = f"{names[2]}, ¿vienes a por leña?"
    engine.apply_decision(
        a.id, LLMDecision(action="talk", target_id=b.id, speech=speech), source="ollama"
    )
    assert a.current_action.target_id == c.id

    # Si el nombrado está lejos, la frase se dirige a quien la va a oír
    a.current_action = None
    c.position = engine.state.villagers[3].position.model_copy()
    speech = f"{names[2]}, mañana habrá tormenta."
    engine.apply_decision(
        a.id, LLMDecision(action="talk", target_id=b.id, speech=speech), source="ollama"
    )
    assert a.current_action.target_id == b.id
    assert a.current_action.speech == f"{names[1]}, mañana habrá tormenta."


def test_model_repeating_itself_goes_on_with_its_life(engine: SimulationEngine) -> None:
    a, b = _pair(engine)
    for text, source in (("¿Me das pan para el remedio?", "ollama"), ("¿Me das pan para un remedio?", "rules_demo")):
        a.current_action = None
        engine.apply_decision(
            a.id, LLMDecision(action="talk", target_id=b.id, speech=text), source="ollama"
        )
        assert a.current_action.source in (source, "plan")


def test_hunger_and_sleep_do_not_wait_for_the_model(engine: SimulationEngine) -> None:
    a, b = _pair(engine)
    a.needs.hunger, a.needs.energy = 90.0, 90.0
    assert not engine.attend_body(a)
    a.needs.hunger, a.inventory["food"] = 5.0, 2
    a.active_conversation_with, a.conversation_turns_left = b.id, 3
    assert engine.attend_body(a)
    assert a.current_action.action == "eat" and a.active_conversation_with is None


def test_queue_only_accepts_what_can_be_answered_in_time(engine: SimulationEngine) -> None:
    service = InferenceService(engine.settings)
    service._tasks = {str(i): SimpleNamespace(done=lambda: False) for i in range(1)}
    assert service.has_room(0.5)
    assert not service.has_room(0.1)
    service._tasks = {"reflection-villager-01": SimpleNamespace(done=lambda: False)}
    assert not service.has_room(0.5)


def test_hoarders_can_still_reflect(engine: SimulationEngine) -> None:
    for villager in engine.state.villagers:
        villager.inventory = {r: 60 for r in ("food", "wood", "stone", "herbs", "craft", "bread")}
        planning._goal_options(engine, villager)


# --- Rumores ------------------------------------------------------------


def test_rumours_travel_only_by_telling_and_never_leak_secrets(engine: SimulationEngine) -> None:
    a, b = _pair(engine)
    c = engine.state.villagers[2]
    engine._add_memory(
        a.id, [a.id, c.id], 9, "Secreto.", is_private=True, about_id=c.id, valence=-3, origin_id="e1"
    )
    assert gossip.share(engine, a, b) is None
    engine._add_memory(
        a.id, [a.id, c.id], 9, f"{c.name} robó 1 de comida.", about_id=c.id, valence=-3, origin_id="e2"
    )
    assert not any(m.origin_id == "e2" for m in engine.memories[b.id])
    assert gossip.share(engine, a, c) is None
    assert gossip.share(engine, a, b) is not None
    heard = engine.memories[b.id][-1]
    assert heard.kind == "rumor" and heard.source_id == a.id
    assert gossip.share(engine, a, b) is None


# --- Reflexión del modelo y guardado ------------------------------------


@pytest.mark.parametrize("pause", [False, True])
def test_model_reflection_is_discarded_if_the_world_pauses(
    engine: SimulationEngine, pause: bool
) -> None:
    a, _ = _pair(engine)
    planning.reflect(engine, a)
    release = asyncio.Event()

    class Provider:
        async def reflect(self, context: dict) -> SimpleNamespace:
            await release.wait()
            return SimpleNamespace(payload={"reflection": "Hoy lo veo claro."})

    async def run() -> None:
        service = InferenceService(engine.settings)
        service.provider = Provider()
        service._record_provider_result = lambda result: None
        type(service).active_mode = property(lambda self: "ollama")
        assert service.submit_reflection(
            planning.build_reflection_context(engine, a),
            lambda *args: planning.apply_reflection(engine, *args),
            lambda: engine.state.clock.paused,
        )
        await asyncio.sleep(0)
        if pause:
            engine.state.clock.paused = True
            service.notify_paused()
        release.set()
        await asyncio.gather(*service._tasks.values(), return_exceptions=True)

    original = InferenceService.active_mode
    try:
        asyncio.run(run())
    finally:
        InferenceService.active_mode = original
    assert (a.last_reflection == "Hoy lo veo claro.") is not pause


def test_everything_survives_a_restart(tmp_path: Path) -> None:
    engine = _engine(tmp_path)
    for _ in range(500):
        engine.step()
    engine.save()
    again = _engine(tmp_path)
    assert again.state.society == engine.state.society
    for before, after in zip(engine.state.villagers, again.state.villagers, strict=True):
        assert after.current_goal == before.current_goal
        assert after.opinions == before.opinions and after.skills == before.skills
    kinds = {(m.id, m.kind, m.about_id, m.valence) for ms in engine.memories.values() for m in ms}
    assert {(m.id, m.kind, m.about_id, m.valence) for ms in again.memories.values() for m in ms} <= kinds
    assert any(kind != "fact" for _, kind, _, _ in kinds)


def test_old_saves_are_migrated_and_renamed(tmp_path: Path) -> None:
    _engine(tmp_path).save()
    with sqlite3.connect(tmp_path / "world.db") as db:
        db.execute("ALTER TABLE world_meta DROP COLUMN society_json")
        db.execute("ALTER TABLE memories DROP COLUMN extra_json")
        db.execute("UPDATE world_meta SET name = 'Aldea Solaris'")
    state = _engine(tmp_path).state
    assert state.name == "Aldea Aether"
    assert state.society.groups == [] and len(state.villagers) == 10


def test_pantry_is_refilled_before_hunger(tmp_path: Path) -> None:
    engine = _engine(tmp_path)
    villager = engine.state.villagers[0]
    villager.needs.hunger = villager.needs.energy = 90.0
    villager.inventory.update(food=1, bread=0, tools=0)
    engine.state.clock.day_phase = "morning"

    assert engine.attend_body(villager)
    act = villager.current_action
    assert act is not None and act.action == "gather"
    node = next(n for n in engine.state.world_map.resource_nodes if n.id == act.target_id)
    assert node.resource_type == "food"

    before = node.amount + villager.inventory["food"]
    engine._complete_action(villager, act)
    assert villager.inventory["food"] >= 5
    assert node.amount + villager.inventory["food"] == before

    # Con la despensa llena, de noche o charlando, decide él
    villager.current_action = None
    assert autonomy.restock(engine, villager) is None
    villager.inventory["food"] = 0
    engine.state.clock.day_phase = "night"
    assert autonomy.restock(engine, villager) is None
