"""Guía del pueblo: hechos, respuesta por reglas, doble del modelo y protección."""

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.inference.guide_answer import answer_guide
from app.inference.service import InferenceService
from app.main import create_app
from app.persistence.repository import WorldRepository
from app.schemas import Goal, PlanStep
from app.simulation import guide
from app.simulation.engine import SimulationEngine

AUTH = {"Authorization": "Bearer test-only"}


class GuideDouble:
    def __init__(self, answer: str | None = "Lucía está bien.", delay: float = 0.0) -> None:
        self.answer = answer
        self.delay = delay
        self.messages: list[list[dict[str, str]]] = []

    async def check_availability(self) -> bool:
        return True

    async def answer_guide(self, messages: list[dict[str, str]]) -> str | None:
        self.messages.append(messages)
        await asyncio.sleep(self.delay)
        if self.answer == "boom":
            raise RuntimeError("caído")
        return self.answer

    async def close(self) -> None:
        return None


def _settings(tmp_path: Path, mode: str = "demo", **extra: object) -> Settings:
    return Settings(
        database_path=str(tmp_path / "g.db"), inference_mode=mode,
        admin_token="test-only", **extra,
    )


def _engine(tmp_path: Path) -> SimulationEngine:
    settings = _settings(tmp_path)
    return SimulationEngine(settings=settings, repository=WorldRepository(tmp_path / "g.db"))


def _dump(engine: SimulationEngine) -> str:
    return repr((
        engine.state.model_dump(),
        [e.model_dump() for e in engine.events],
        {k: [m.model_dump() for m in v] for k, v in engine.memories.items()},
        {k: v.model_dump() for k, v in engine.relationships.items()},
        engine._rng.getstate(), engine._autonomy_rng.getstate(),
    ))


def test_named_villager_with_and_without_accents(tmp_path: Path) -> None:
    engine = _engine(tmp_path)
    for question in ("¿Cómo está Lucía?", "como esta lucia"):
        facts = guide.build_facts(engine, question)
        assert facts.rules_answer.startswith("Lucía Herrera,")
        assert "## Lucía Herrera" in facts.text
    mentions = guide.find_mentions(engine, "Lucia habla con Mateo en la Plaza del Sol.")
    assert [m["name"] for m in mentions[:2]] == ["Lucía Herrera", "Mateo Navarro"]
    assert any(m["kind"] == "zone" for m in mentions)


def test_general_question_glossary_and_unknown(tmp_path: Path) -> None:
    engine = _engine(tmp_path)
    assert "Día 1" in guide.build_facts(engine, "¿Cómo va el pueblo?").rules_answer
    assert "quien haga X" in guide.build_facts(engine, "¿Qué son las normas?").rules_answer
    assert "24 horas" in guide.build_facts(engine, "¿Qué pasa si alguien llega a 0?").rules_answer
    assert guide.build_facts(engine, "¿Cuál es la raíz de 49?").rules_answer == guide.UNKNOWN


def test_private_memories_and_theft_plans_stay_hidden(tmp_path: Path) -> None:
    engine = _engine(tmp_path)
    lucia = engine.state.villagers[0]
    engine._add_memory(lucia.id, [lucia.id], 10, "SECRETO-escondi el oro", is_private=True)
    lucia.current_goal = Goal(
        id="g1", title="SECRETO-quitar pan a Mateo",
        steps=[PlanStep(id="s1", kind="take", description="SECRETO-cogerlo")],
    )
    facts = guide.build_facts(engine, "¿Qué trama Lucía con el oro SECRETO?")
    assert "SECRETO-" not in facts.text
    assert "SECRETO-" not in facts.rules_answer


def test_asking_does_not_change_the_world_even_paused(tmp_path: Path) -> None:
    engine = _engine(tmp_path)
    for _ in range(30):
        engine.step()
    engine.state.clock.paused = True
    before = _dump(engine)
    for question in ("¿Cómo está Lucía?", "¿Qué ha pasado hoy?", "¿Hay animales?", "lugares plaza"):
        facts = guide.build_facts(engine, question)
        guide.build_messages(facts, question, [])
        guide.find_mentions(engine, facts.rules_answer)
    assert _dump(engine) == before


def test_prompt_is_bounded_with_long_history(tmp_path: Path) -> None:
    engine = _engine(tmp_path)
    for i in range(300):
        for v in engine.state.villagers:
            engine._add_memory(v.id, [v.id], 7, f"Recuerdo {i} muy largo " + "x" * 200)
        engine._record_event("social", engine.state.villagers[0].id, None, f"Suceso {i} " + "y" * 300)
    names = " ".join(v.name for v in engine.state.villagers)
    question = f"{names} ¿qué ha pasado con las normas, los grupos y la comida?"[:300]
    history = [{"role": "user", "text": "z" * 1200}] * 8
    messages = guide.build_messages(guide.build_facts(engine, question), question, history)
    assert len(messages) == 2 + guide.MAX_HISTORY
    assert sum(len(m["content"]) for m in messages) < 8000
    assert len(guide.build_facts(engine, question).rules_answer) <= guide.MAX_ANSWER_CHARS


def test_model_answer_failure_timeout_and_one_at_a_time(tmp_path: Path) -> None:
    async def scenario() -> None:
        async def service(double: GuideDouble, **extra: object) -> InferenceService:
            return InferenceService(_settings(tmp_path, "ollama", **extra), provider=double)

        msgs = [{"role": "user", "content": "hola"}]
        ok = await service(GuideDouble("<think>x</think> Todo bien."))
        assert await answer_guide(ok, msgs) == "Todo bien."
        assert ok.pending_count == 0
        for answer in (None, "boom"):
            assert await answer_guide(await service(GuideDouble(answer)), msgs) is None
        slow = await service(GuideDouble(delay=5), ollama_timeout_seconds=0.05)
        assert await answer_guide(slow, msgs) is None
        assert slow.pending_count == 0

        double = GuideDouble(delay=0.05)
        busy = await service(double)
        first, second = await asyncio.gather(answer_guide(busy, msgs), answer_guide(busy, msgs))
        assert (first, second) == ("Lucía está bien.", None)
        assert len(double.messages) == 1

        reset = await service(GuideDouble(delay=5))
        pending = asyncio.create_task(answer_guide(reset, msgs))
        await asyncio.sleep(0.02)
        reset.notify_world_reset()
        assert await pending is None

    asyncio.run(scenario())


def test_endpoint_permissions_limits_and_sources(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))
    with TestClient(app) as client:
        body = {"question": "¿Cómo está Lucía?"}
        assert client.post("/api/guide", json=body).status_code == 401
        assert client.post(
            "/api/guide", json=body, headers={"Authorization": "Bearer mal"}
        ).status_code == 401

        data = client.post("/api/guide", json=body, headers=AUTH).json()
        assert data["source"] == "rules_demo"
        assert data["mentions"][0]["kind"] == "villager"

        def status(payload: dict) -> int:
            return client.post("/api/guide", json=payload, headers=AUTH).status_code

        turn = {"role": "user", "text": "a"}
        assert status({"question": "a" * 300, "history": [turn] * 8}) == 200
        assert status({"question": "a" * 301}) == 422
        assert status({"question": ""}) == 422
        assert status({"question": "   "}) == 400
        assert status({"question": "a", "history": [turn] * 9}) == 422
        assert status({"question": "a", "history": [{"role": "system", "text": "a"}]}) == 422

        double = GuideDouble("Mateo Navarro está en la plaza.")
        service = app.state.runtime.inference
        service.provider, service._mode, service._ollama_available = double, "ollama", True
        service._last_health_check = float("inf")
        data = client.post("/api/guide", json=body, headers=AUTH).json()
        assert data["source"] == "ollama"
        assert data["mentions"][0]["name"] == "Mateo Navarro"

        double.answer = None
        assert client.post("/api/guide", json=body, headers=AUTH).json()["source"] == "rules_demo"

    disabled = _settings(tmp_path)
    disabled.admin_token = None
    with TestClient(create_app(disabled)) as client:
        assert client.post("/api/guide", json=body).status_code == 403
