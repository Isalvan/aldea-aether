"""La aldea espera al modelo en vez de seguir con reglas, si así se pide."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app.api import runtime as runtime_module
from app.api.runtime import AppRuntime
from app.config import Settings
from app.inference.ollama_client import InferenceResult, StaticFallbackProvider



class Switch(StaticFallbackProvider):
    """Un modelo que se enciende y se apaga."""

    on = True
    checks = 0

    async def check_availability(self) -> bool:
        self.checks += 1
        return self.on


def _runtime(tmp_path: Path, pause: bool = True, loop: bool = False) -> tuple[AppRuntime, Switch]:
    provider = Switch()
    settings = Settings(
        database_path=str(tmp_path / "w.db"), inference_mode="ollama",
        pause_without_ai=pause, tick_interval_seconds=0.01,
    )
    return AppRuntime(settings, provider=provider, start_background_loop=loop), provider


async def _check(runtime: AppRuntime) -> None:
    await runtime.inference.check_ollama_availability(force=True)
    await runtime.sync_ai_pause()


def test_the_world_waits_for_the_model_and_goes_on_alone(tmp_path: Path) -> None:
    async def scenario() -> None:
        runtime, ai = _runtime(tmp_path)
        clock = runtime.engine.state.clock
        await _check(runtime)
        assert not clock.paused

        ai.on = False
        await _check(runtime)
        assert clock.paused and clock.waiting_for_ai
        assert await runtime.run_tick() == []

        ai.on = True
        await _check(runtime)
        assert not clock.paused and not clock.waiting_for_ai

    asyncio.run(scenario())


def test_a_pause_from_the_admin_is_never_lifted(tmp_path: Path) -> None:
    async def scenario() -> None:
        runtime, ai = _runtime(tmp_path)
        clock = runtime.engine.state.clock
        await _check(runtime)
        ai.on = False
        await _check(runtime)
        await runtime.handle_control("pause")
        ai.on = True
        await _check(runtime)
        assert clock.paused and not clock.waiting_for_ai

    asyncio.run(scenario())


def test_switching_to_rules_ends_the_wait(tmp_path: Path) -> None:
    async def scenario() -> None:
        runtime, ai = _runtime(tmp_path)
        ai.on = False
        await _check(runtime)
        await runtime.handle_control("set_inference_mode", inference_mode="demo")
        await runtime.sync_ai_pause()
        assert not runtime.engine.state.clock.paused

    asyncio.run(scenario())


def test_without_the_setting_the_rules_take_over(tmp_path: Path) -> None:
    async def scenario() -> None:
        runtime, ai = _runtime(tmp_path, pause=False)
        ai.on = False
        await _check(runtime)
        assert not runtime.engine.state.clock.paused

    asyncio.run(scenario())


def test_one_failed_check_or_a_late_timeout_change_nothing(tmp_path: Path) -> None:
    async def scenario() -> None:
        runtime, ai = _runtime(tmp_path)
        await _check(runtime)
        answers = iter([False, True])

        async def flaky() -> bool:
            return next(answers)

        ai.check_availability = flaky  # type: ignore[method-assign]
        await _check(runtime)
        assert not runtime.engine.state.clock.paused

        runtime.inference._ollama_available = False
        await runtime.sync_ai_pause()
        # La consulta que estaba en marcha al apagarse el PC caduca después
        runtime.inference._record_provider_result(InferenceResult(
            decision=None, source="ollama", latency_ms=1, timed_out=True, ollama_available=True,
        ))
        await runtime.sync_ai_pause()
        assert runtime.engine.state.clock.waiting_for_ai

    asyncio.run(scenario())


def test_the_loop_notices_by_itself(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runtime_module, "AI_CHECK_SECONDS", 0.02)

    async def until(condition) -> None:
        async with asyncio.timeout(5):
            while not condition():
                await asyncio.sleep(0.01)

    async def scenario() -> None:
        runtime, ai = _runtime(tmp_path, loop=True)
        await runtime.startup()
        await until(lambda: runtime.engine.state.clock.tick > 2)
        ai.on = False
        await until(lambda: runtime.engine.state.clock.waiting_for_ai)
        stopped = runtime.engine.state.clock.tick
        await asyncio.sleep(0.1)
        assert runtime.engine.state.clock.tick == stopped
        ai.on = True
        await until(lambda: runtime.engine.state.clock.tick > stopped)
        await runtime.shutdown()

    asyncio.run(scenario())
