"""Pruebas deterministas del servicio de inferencia, doble LLM, concurrencia y pausa."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app.api.runtime import AppRuntime
from app.config import Settings
from app.inference.ollama_client import InferenceResult
from app.inference.prompt import build_decision_prompt, parse_llm_decision
from app.inference.service import InferenceService
from app.persistence.repository import WorldRepository
from app.schemas import DecisionRequestContext, LLMDecision
from app.simulation.engine import SimulationEngine


class FakeInferenceProvider:
    """Doble determinista de InferenceProvider para pruebas sin Ollama."""

    def __init__(
        self,
        *,
        available: bool = True,
        decision: LLMDecision | None = None,
        gate: asyncio.Event | None = None,
        started_event: asyncio.Event | None = None,
        delay_seconds: float = 0.0,
    ) -> None:
        self.available = available
        self.decision = decision or LLMDecision(
            action="walk",
            target_id="plaza-central",
            intention="Ir a la plaza a saludar a los vecinos.",
        )
        self.gate = gate
        self.started_event = started_event
        self.delay_seconds = delay_seconds
        self.calls: list[str] = []
        self.active_calls = 0
        self.max_observed_concurrency = 0

    async def check_availability(self) -> bool:
        return self.available

    async def decide(self, context: DecisionRequestContext) -> InferenceResult:
        self.calls.append(context.villager_id)
        self.active_calls += 1
        self.max_observed_concurrency = max(
            self.max_observed_concurrency, self.active_calls
        )
        try:
            if self.started_event is not None:
                self.started_event.set()
            if self.gate is not None:
                await self.gate.wait()
            if self.delay_seconds > 0:
                await asyncio.sleep(self.delay_seconds)
            return InferenceResult(
                decision=self.decision,
                source="ollama",
                latency_ms=12.5,
                prompt_tokens=180,
                completion_tokens=42,
                error=None,
                timed_out=False,
                ollama_available=self.available,
            )
        finally:
            self.active_calls -= 1

    async def close(self) -> None:
        return None


def test_prompt_has_five_context_blocks_and_parser_validates_json(tmp_path: Path) -> None:
    settings = Settings(database_path=str(tmp_path / "p.db"), inference_mode="ollama")
    engine = SimulationEngine(settings=settings, repository=WorldRepository(tmp_path / "p.db"))
    ctx = engine.build_decision_context(engine.state.villagers[0].id)

    prompt = build_decision_prompt(ctx)
    assert "1. IDENTIDAD" in prompt
    assert "2. SITUACIÓN ACTUAL" in prompt
    assert "3. ENTORNO PERCIBIDO" in prompt
    assert "4. RECUERDOS RELEVANTES" in prompt
    assert "5. ACCIONES DISPONIBLES" in prompt

    parsed = parse_llm_decision(
        '```json\n{"action": "talk", "target_id": "villager-02", "speech": "Hola", "intention": "Saludar"}\n```'
    )
    assert parsed.action == "talk"
    assert parsed.target_id == "villager-02"
    assert parsed.speech == "Hola"

    with pytest.raises(ValueError):
        parse_llm_decision("no es json valido")

    with pytest.raises(ValueError):
        parse_llm_decision('{"action": "rm_rf_system", "intention": "Hack"}')


async def test_pause_discards_inflight_inference_without_mutating_world(tmp_path: Path) -> None:
    started = asyncio.Event()
    release = asyncio.Event()
    provider = FakeInferenceProvider(
        available=True,
        decision=LLMDecision(
            action="walk",
            target_id="plaza-central",
            intention="Caminar a la plaza",
        ),
        gate=release,
        started_event=started,
    )
    settings = Settings(
        database_path=str(tmp_path / "pause.db"),
        inference_mode="ollama",
        ollama_max_concurrent=1,
    )
    runtime = AppRuntime(settings=settings, provider=provider, start_background_loop=False)
    await runtime.startup()
    try:
        # Ejecutar un tick para encolar decisiones hacia el proveedor fake
        await runtime.run_tick()
        await asyncio.wait_for(started.wait(), timeout=2.0)

        assert runtime.inference.pending_count >= 1

        # Pausar el mundo mientras la llamada al modelo está en vuelo
        await runtime.handle_control("pause")
        tick_when_paused = runtime.engine.state.clock.tick
        events_when_paused = len(runtime.engine.events)
        actions_when_paused = {
            v.id: v.current_action for v in runtime.engine.state.villagers
        }

        # Liberar la respuesta en vuelo del proveedor
        release.set()
        await asyncio.sleep(0.05)

        # El mundo pausado NO debe haberse mutado por la respuesta en vuelo
        assert runtime.engine.state.clock.paused is True
        assert runtime.engine.state.clock.tick == tick_when_paused
        assert len(runtime.engine.events) == events_when_paused
        for v in runtime.engine.state.villagers:
            assert v.current_action == actions_when_paused[v.id]
        assert runtime.inference.discarded_decisions >= 1

        # Al reanudar, los flags pendientes se limpian y la simulación vuelve a operar
        await runtime.handle_control("resume")
        assert all(not v.pending_decision for v in runtime.engine.state.villagers)
    finally:
        await runtime.shutdown()


async def test_inference_service_bounded_concurrency_and_metrics(tmp_path: Path) -> None:
    provider = FakeInferenceProvider(available=True, delay_seconds=0.02)
    settings = Settings(
        database_path=str(tmp_path / "conc.db"),
        inference_mode="ollama",
        ollama_max_concurrent=1,
    )
    engine = SimulationEngine(settings=settings, repository=WorldRepository(tmp_path / "conc.db"))
    service = InferenceService(settings=settings, provider=provider)
    await service.check_ollama_availability(force=True)

    applied: list[str] = []
    for villager in engine.state.villagers[:3]:
        ctx = engine.build_decision_context(villager.id)
        engine.mark_pending_decision(villager.id, True)
        ok = service.submit_decision(
            context=ctx,
            apply_decision=engine.apply_decision,
            fallback_decision=engine.decide_with_rules,
            clear_pending=lambda vid: engine.mark_pending_decision(vid, False),
            is_paused=lambda: engine.state.clock.paused,
            current_tick=lambda: engine.state.clock.tick,
            on_decision_applied=lambda ev: applied.append(ev.id),
        )
        assert ok is True

    # Esperar a que las 3 tareas terminen
    for _ in range(50):
        if service.pending_count == 0:
            break
        await asyncio.sleep(0.02)

    assert service.pending_count == 0
    assert provider.max_observed_concurrency == 1
    assert len(applied) == 3

    metrics = service.get_detailed_metrics()
    assert metrics["ollama_available"] is True
    assert metrics["active_mode"] == "ollama"
    assert metrics["total_requests"] == 3
    assert metrics["successful_requests"] == 3
    assert metrics["failed_requests"] == 0
    assert metrics["total_prompt_tokens"] == 540
    assert metrics["total_completion_tokens"] == 126
    await service.shutdown()


async def test_unavailable_ollama_falls_back_to_demo_rules_mode(tmp_path: Path) -> None:
    provider = FakeInferenceProvider(available=False)
    settings = Settings(
        database_path=str(tmp_path / "fallback.db"),
        inference_mode="ollama",
    )
    runtime = AppRuntime(settings=settings, provider=provider, start_background_loop=False)
    await runtime.startup()
    try:
        metrics = runtime.inference.get_detailed_metrics()
        assert metrics["ollama_available"] is False
        assert metrics["status"] == "unavailable"
        assert metrics["active_mode"] == "demo_rules"

        events = await runtime.run_tick()
        assert len(events) > 0
        assert provider.calls == []
        assert runtime.inference.get_metrics().fallback_decisions > 0
    finally:
        await runtime.shutdown()
