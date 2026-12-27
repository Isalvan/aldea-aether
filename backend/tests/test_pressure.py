"""La presión sube por lo que pasa; qué hacer con ella lo decide solo el modelo."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.api.runtime import AppRuntime
from app.config import Settings
from app.inference.prompt import build_civic_messages, build_decision_prompt, parse_civic_response
from app.schemas import Villager
from app.simulation import civic, pressure
from app.simulation.engine import SimulationEngine


@pytest.fixture
async def engine(tmp_path: Path):
    settings = Settings(database_path=str(tmp_path / "w.db"), inference_mode="demo", world_seed=42)
    runtime = AppRuntime(settings, start_background_loop=False)
    await runtime.startup()
    yield runtime.engine
    await runtime.shutdown()


def _loaded(engine: SimulationEngine) -> Villager:
    villager = engine.state.villagers[0]
    pressure.add(engine, villager, 75, "Lucía te falló una promesa")
    villager.current_action = None
    villager.needs.energy = 80
    return villager


def _ask(engine: SimulationEngine, villager: Villager):
    return civic.next_question(engine, villager, civic.CivicDesk())


def test_only_the_loaded_are_asked_and_nothing_is_forced(engine: SimulationEngine) -> None:
    calm = engine.state.villagers[1]
    question = _ask(engine, calm)
    assert question is None or question.kind != "strain"

    villager = _loaded(engine)
    question = _ask(engine, villager)
    assert question.kind == "strain"
    assert {o.id for o in question.options} == {"aguantarme", "desahogarme", "perder_el_norte"}
    assert "Lucía te falló una promesa" in question.question
    assert "mania" in build_civic_messages(question)[0]["content"]

    civic.apply_answer(engine, question, "aguantarme", "Ya se pasará.")
    assert villager.mania is None and villager.pressure == 75
    again = _ask(engine, villager)  # Hasta mañana no se le insiste
    assert again is None or again.kind != "strain"


def test_venting_relieves_and_others_remember(engine: SimulationEngine) -> None:
    villager = _loaded(engine)
    near = engine.state.villagers[1]
    near.position = villager.position.model_copy()
    event = civic.apply_answer(engine, _ask(engine, villager), "desahogarme", "Estoy harto.")
    assert event.speech == "Estoy harto." and villager.pressure == 40
    assert any("se desahogó" in m.description for m in engine.memories[near.id])


def test_mania_shows_to_everyone_and_passes(engine: SimulationEngine) -> None:
    villager = _loaded(engine)
    near = engine.state.villagers[1]
    near.position = villager.position.model_copy()
    text = "Cuenta las tejas y acusa a quien las mira."
    civic.apply_answer(engine, _ask(engine, villager), "perder_el_norte", "No puedo más.", text, 2)

    assert villager.mania.text == text
    assert villager.mania.until_day == engine.state.clock.day + 1
    assert "HAS PERDIDO EL NORTE" in build_decision_prompt(engine.build_decision_context(villager.id))
    assert "lleva unos días raro" in build_decision_prompt(engine.build_decision_context(near.id))
    assert any("ha perdido el norte" in m.description for m in engine.memories[near.id])

    engine.state.clock.day += 2
    pressure.new_day(engine)
    assert villager.mania is None and villager.pressure == pressure.AFTER_MANIA


def test_mania_has_to_be_invented_by_the_model(engine: SimulationEngine) -> None:
    question = _ask(engine, _loaded(engine))
    with pytest.raises(ValueError):
        parse_civic_response('{"motivo":"x","opcion":"perder_el_norte","mania":""}', question)
    answer = parse_civic_response(
        '{"motivo":"x","opcion":"perder_el_norte","mania":"Ladra al pozo.","dias":9}', question
    )
    assert answer["mania"] == "Ladra al pozo." and answer["days"] == 9
    assert "mania" not in parse_civic_response('{"motivo":"x","opcion":"desahogarme","mania":"y"}', question)


def test_hard_times_add_up_and_calm_days_relieve(engine: SimulationEngine) -> None:
    villager = engine.state.villagers[0]
    villager.needs.hunger = 5
    for _ in range(100):
        pressure.body_tick(engine, villager)
    assert villager.pressure == pytest.approx(10) and len(villager.strain) == 1
    villager.mood = 80
    pressure.new_day(engine)
    assert villager.pressure == pytest.approx(6)
    pressure.new_day(engine)
    pressure.new_day(engine)
    assert villager.pressure == 0 and villager.strain == []
