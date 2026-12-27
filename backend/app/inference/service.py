"""Cola de decisiones con concurrencia acotada, respeto a pausas y métricas."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

from app.config import Settings
from app.inference.ollama_client import (
    InferenceProvider,
    InferenceResult,
    OllamaInferenceProvider,
)
from app.inference.prompt import build_fallback_interview_answer
from app.schemas import (
    CivicQuestion,
    DailySummary,
    DecisionRequestContext,
    DecisionSource,
    InferenceMetrics,
    InferenceMode,
    InferenceStatus,
    LLMDecision,
)

logger = logging.getLogger(__name__)

ApplyDecisionCallback = Callable[[str, LLMDecision, DecisionSource, int], Any]
FallbackDecisionCallback = Callable[[str], Any]
ClearPendingCallback = Callable[[str], None]
IsPausedCallback = Callable[[], bool]
CurrentTickCallback = Callable[[], int]
OnDecisionAppliedCallback = Callable[[Any], None]


class InferenceService:
    """Gestiona la cola de decisiones LLM, el modo demo/reglas y las métricas."""

    def __init__(
        self,
        settings: Settings,
        provider: InferenceProvider | None = None,
        max_stale_ticks: int = 12,
        health_check_interval_seconds: float = 15.0,
    ) -> None:
        self.settings = settings
        self.provider: InferenceProvider = provider or OllamaInferenceProvider(settings)
        self.max_stale_ticks = max_stale_ticks
        self._decision_seconds = 2.0  # Media móvil de lo que tarda una decisión
        self.health_check_interval_seconds = health_check_interval_seconds

        self._mode: InferenceMode = settings.inference_mode
        self._semaphore = asyncio.Semaphore(max(1, settings.ollama_max_concurrent))
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._world_generation: int = 0
        self._pause_epoch: int = 0
        self._ollama_available: bool = False
        self._last_health_check: float = 0.0

        # Métricas acumuladas
        self._total_requests: int = 0
        self._successful_requests: int = 0
        self._failed_requests: int = 0
        self._timeouts: int = 0
        self._fallback_decisions: int = 0
        self._discarded_decisions: int = 0
        self._total_latency_ms: float = 0.0
        self._last_latency_ms: float = 0.0
        self._total_prompt_tokens: int = 0
        self._total_completion_tokens: int = 0
        self._last_error: str | None = None

    @property
    def mode(self) -> InferenceMode:
        return self._mode

    @property
    def ollama_available(self) -> bool:
        return self._ollama_available

    @property
    def timeouts(self) -> int:
        return self._timeouts

    @property
    def discarded_decisions(self) -> int:
        return self._discarded_decisions

    @property
    def active_mode(self) -> str:
        """Devuelve 'ollama' si Ollama está activo y disponible, si no 'demo_rules'."""
        if self._mode == "ollama" and self._ollama_available:
            return "ollama"
        return "demo_rules"

    @property
    def status(self) -> InferenceStatus:
        if self._mode == "demo":
            return "demo_mode"
        if self._ollama_available:
            return "connected"
        return "unavailable"

    @property
    def pending_count(self) -> int:
        return sum(1 for task in self._tasks.values() if not task.done())

    async def check_ollama_availability(self, force: bool = False) -> bool:
        """Comprueba la disponibilidad de Ollama con caché temporal."""
        now = time.monotonic()
        if not force and (now - self._last_health_check) < self.health_check_interval_seconds:
            return self._ollama_available

        self._last_health_check = now
        try:
            available = await self.provider.check_availability()
            if not available and self._ollama_available:
                # Un fallo suelto no significa que se haya ido
                available = await self.provider.check_availability()
        except Exception as exc:  # pragma: no cover - defensa ante errores inesperados
            available = False
            self._last_error = str(exc)

        self._ollama_available = available
        if available:
            if self._last_error and "no disponible" in self._last_error.lower():
                self._last_error = None
        else:
            if self._mode == "ollama" and not self._last_error:
                self._last_error = (
                    f"Ollama no responde en {self.settings.ollama_base_url}; "
                    "usando modo demo basado en reglas."
                )
        return self._ollama_available

    def set_mode(self, mode: InferenceMode) -> None:
        """Cambia entre modo 'ollama' y modo 'demo'."""
        self._mode = mode
        if mode == "demo":
            self._last_error = None

    def notify_paused(self) -> None:
        """Invalida decisiones en vuelo cuando el mundo entra en pausa."""
        self._pause_epoch += 1

    def notify_world_reset(self) -> None:
        """Cancela e invalida todas las decisiones pendientes tras reiniciar el mundo."""
        self._world_generation += 1
        self._pause_epoch += 1
        for task in list(self._tasks.values()):
            if not task.done():
                task.cancel()
        self._tasks.clear()

    def has_room(self, seconds_per_tick: float) -> bool:
        """Si una consulta más se respondería antes de caducar, a la velocidad actual."""
        decision = self._decision_seconds
        # Una reflexión escribe bastante más que una decisión
        queued = sum(
            decision * (3 if key.startswith("reflection-") else 1)
            for key, task in self._tasks.items()
            if not task.done()
        )
        window = self.max_stale_ticks * seconds_per_tick * 0.8
        slots = max(1, self.settings.ollama_max_concurrent)
        return queued == 0 or queued / slots + decision <= window

    def has_pending(self, villager_id: str) -> bool:
        task = self._tasks.get(villager_id)
        return task is not None and not task.done()

    def record_rules_decision(self) -> None:
        """Registra una decisión resuelta por el modo demo/reglas."""
        self._fallback_decisions += 1

    def submit_decision(
        self,
        context: DecisionRequestContext,
        apply_decision: ApplyDecisionCallback,
        fallback_decision: FallbackDecisionCallback,
        clear_pending: ClearPendingCallback,
        is_paused: IsPausedCallback,
        current_tick: CurrentTickCallback,
        on_decision_applied: OnDecisionAppliedCallback | None = None,
    ) -> bool:
        """Encola una decisión asíncrona para un habitante si no está pausado ni duplicado."""
        if is_paused():
            return False
        if self.has_pending(context.villager_id):
            return False

        generation = self._world_generation
        pause_epoch = self._pause_epoch
        task = asyncio.create_task(
            self._run_decision_task(
                context=context,
                generation=generation,
                pause_epoch=pause_epoch,
                apply_decision=apply_decision,
                fallback_decision=fallback_decision,
                clear_pending=clear_pending,
                is_paused=is_paused,
                current_tick=current_tick,
                on_decision_applied=on_decision_applied,
            ),
            name=f"decision-{context.villager_id}-{context.tick}",
        )
        self._tasks[context.villager_id] = task
        return True

    async def _run_decision_task(
        self,
        context: DecisionRequestContext,
        generation: int,
        pause_epoch: int,
        apply_decision: ApplyDecisionCallback,
        fallback_decision: FallbackDecisionCallback,
        clear_pending: ClearPendingCallback,
        is_paused: IsPausedCallback,
        current_tick: CurrentTickCallback,
        on_decision_applied: OnDecisionAppliedCallback | None = None,
    ) -> None:
        villager_id = context.villager_id
        try:
            async with self._semaphore:
                if self._should_discard(generation, pause_epoch, context.tick, is_paused, current_tick):
                    self._discarded_decisions += 1
                    if not is_paused():
                        clear_pending(villager_id)
                    return

                # Si estamos en modo demo o Ollama no está disponible, usar reglas inmediatamente
                if self._mode == "demo":
                    self._apply_fallback(
                        context=context,
                        generation=generation,
                        pause_epoch=pause_epoch,
                        fallback_decision=fallback_decision,
                        clear_pending=clear_pending,
                        is_paused=is_paused,
                        current_tick=current_tick,
                        on_decision_applied=on_decision_applied,
                    )
                    return

                if not self._ollama_available:
                    await self.check_ollama_availability(force=False)

                if not self._ollama_available:
                    self._apply_fallback(
                        context=context,
                        generation=generation,
                        pause_epoch=pause_epoch,
                        fallback_decision=fallback_decision,
                        clear_pending=clear_pending,
                        is_paused=is_paused,
                        current_tick=current_tick,
                        on_decision_applied=on_decision_applied,
                    )
                    return

                result = await self.provider.decide(context)
                self._record_provider_result(result)

                # Comprobar pausa, reinicio o caducidad ANTES de tocar el estado del mundo
                if self._should_discard(generation, pause_epoch, context.tick, is_paused, current_tick):
                    self._discarded_decisions += 1
                    if not is_paused():
                        clear_pending(villager_id)
                    return

                if result.decision is not None:
                    event = apply_decision(
                        villager_id,
                        result.decision,
                        result.source,
                        context.tick,
                    )
                    if event is not None:
                        metadata = getattr(event, "metadata", None) or {}
                        if metadata.get("source") == "engine_fallback":
                            self._fallback_decisions += 1
                        if on_decision_applied is not None:
                            on_decision_applied(event)
                        return

                self._apply_fallback(
                    context=context,
                    generation=generation,
                    pause_epoch=pause_epoch,
                    fallback_decision=fallback_decision,
                    clear_pending=clear_pending,
                    is_paused=is_paused,
                    current_tick=current_tick,
                    on_decision_applied=on_decision_applied,
                )
        except asyncio.CancelledError:
            self._discarded_decisions += 1
            if not is_paused():
                clear_pending(villager_id)
            raise
        finally:
            current_task = asyncio.current_task()
            if self._tasks.get(villager_id) is current_task:
                self._tasks.pop(villager_id, None)

    def _apply_fallback(
        self,
        context: DecisionRequestContext,
        generation: int,
        pause_epoch: int,
        fallback_decision: FallbackDecisionCallback,
        clear_pending: ClearPendingCallback,
        is_paused: IsPausedCallback,
        current_tick: CurrentTickCallback,
        on_decision_applied: OnDecisionAppliedCallback | None = None,
    ) -> None:
        if self._should_discard(generation, pause_epoch, context.tick, is_paused, current_tick):
            self._discarded_decisions += 1
            if not is_paused():
                clear_pending(context.villager_id)
            return

        self._fallback_decisions += 1
        event = fallback_decision(context.villager_id)
        if event is not None and on_decision_applied is not None:
            on_decision_applied(event)
        elif event is None and not is_paused():
            clear_pending(context.villager_id)

    def _should_discard(
        self,
        generation: int,
        pause_epoch: int,
        request_tick: int,
        is_paused: IsPausedCallback,
        current_tick: CurrentTickCallback,
    ) -> bool:
        if generation != self._world_generation:
            return True
        if pause_epoch != self._pause_epoch:
            return True
        if is_paused():
            return True
        if (current_tick() - request_tick) > self.max_stale_ticks:
            return True
        return False

    def _record_provider_result(self, result: InferenceResult) -> None:
        self._total_requests += 1
        self._last_latency_ms = round(result.latency_ms, 2)
        self._total_latency_ms += result.latency_ms
        if result.error:
            logger.warning("Consulta al modelo fallida: %s", result.error)
        if result.decision is not None:
            self._decision_seconds += (result.latency_ms / 1000 - self._decision_seconds) * 0.2
        self._total_prompt_tokens += result.prompt_tokens
        self._total_completion_tokens += result.completion_tokens

        # Una espera agotada no demuestra que el modelo siga ahí
        if result.ollama_available is not None and not result.timed_out:
            self._ollama_available = result.ollama_available

        if (result.decision or result.payload) is not None and result.error is None:
            self._successful_requests += 1
            self._last_error = None
        else:
            self._failed_requests += 1
            if result.timed_out:
                self._timeouts += 1
            if result.error:
                self._last_error = result.error

    def get_metrics(self) -> InferenceMetrics:
        """Devuelve el objeto InferenceMetrics compartido para el estado del mundo."""
        avg_latency = (
            round(self._total_latency_ms / self._total_requests, 2)
            if self._total_requests > 0
            else 0.0
        )
        error_rate = (
            round(self._failed_requests / self._total_requests, 4)
            if self._total_requests > 0
            else 0.0
        )
        return InferenceMetrics(
            status=self.status,
            model=self.settings.ollama_model,
            mode=self._mode,
            total_requests=self._total_requests,
            successful_requests=self._successful_requests,
            failed_requests=self._failed_requests,
            fallback_decisions=self._fallback_decisions,
            pending_decisions=self.pending_count,
            avg_latency_ms=avg_latency,
            last_latency_ms=self._last_latency_ms,
            total_prompt_tokens=self._total_prompt_tokens,
            total_completion_tokens=self._total_completion_tokens,
            error_rate=error_rate,
            last_error="No se pudo completar la inferencia local." if self._last_error else None,
        )

    def get_detailed_metrics(self) -> dict[str, Any]:
        """Devuelve métricas completas incluyendo campos operativos adicionales."""
        base = self.get_metrics().model_dump()
        base.update(
            {
                "ollama_available": self._ollama_available,
                "active_mode": self.active_mode,
                "timeouts": self._timeouts,
                "discarded_decisions": self._discarded_decisions,
                "max_concurrent": self.settings.ollama_max_concurrent,
            }
        )
        return base

    def submit_daily_summary(
        self,
        day: int,
        summary_context: dict[str, Any],
        apply_summary: Callable[[DailySummary], DailySummary],
        is_paused: IsPausedCallback,
        on_summary_applied: Callable[[DailySummary], None] | None = None,
    ) -> bool:
        """Encola el enriquecimiento asíncrono de una crónica diaria con Ollama."""
        if self.active_mode != "ollama":
            return False
        if not hasattr(self.provider, "summarize_day"):
            return False
        task_key = f"summary-day-{day}"
        if self.has_pending(task_key):
            return False

        generation = self._world_generation
        task = asyncio.create_task(
            self._run_daily_summary_task(
                task_key=task_key,
                day=day,
                summary_context=summary_context,
                generation=generation,
                apply_summary=apply_summary,
                is_paused=is_paused,
                on_summary_applied=on_summary_applied,
            ),
            name=task_key,
        )
        self._tasks[task_key] = task
        return True

    async def _run_daily_summary_task(
        self,
        task_key: str,
        day: int,
        summary_context: dict[str, Any],
        generation: int,
        apply_summary: Callable[[DailySummary], DailySummary],
        is_paused: IsPausedCallback,
        on_summary_applied: Callable[[DailySummary], None] | None = None,
    ) -> None:
        try:
            async with self._semaphore:
                if generation != self._world_generation or self.active_mode != "ollama":
                    return
                summarize_fn = getattr(self.provider, "summarize_day", None)
                if summarize_fn is None:
                    return
                parsed = await summarize_fn(summary_context)
                if not parsed or generation != self._world_generation or is_paused():
                    return

                enriched = DailySummary(
                    day=day,
                    tick=int(summary_context.get("tick") or 0),
                    headline=str(parsed["headline"]),
                    summary=str(parsed["summary"]),
                    highlights=list(parsed.get("highlights") or summary_context.get("highlights") or []),
                    stats={
                        str(k): int(v)
                        for k, v in (summary_context.get("stats") or {}).items()
                    },
                    source="ollama",
                )
                saved = apply_summary(enriched)
                if on_summary_applied is not None:
                    on_summary_applied(saved)
        except asyncio.CancelledError:
            raise
        except Exception:
            return
        finally:
            current_task = asyncio.current_task()
            if self._tasks.get(task_key) is current_task:
                self._tasks.pop(task_key, None)

    def submit_reflection(
        self,
        context: dict[str, Any],
        apply_reflection: Callable[[str, dict[str, Any], str | None], Any],
        is_paused: IsPausedCallback,
        on_applied: Callable[[Any], None] | None = None,
    ) -> bool:
        """Encola la reflexión de un habitante. La hecha por reglas ya está aplicada."""
        reflect_fn = getattr(self.provider, "reflect", None)
        task_key = f"reflection-{context['villager_id']}"
        if (
            self.active_mode != "ollama"
            or reflect_fn is None
            or is_paused()
            or self.has_pending(task_key)
        ):
            return False
        generation, pause_epoch = self._world_generation, self._pause_epoch

        def stale() -> bool:
            return (
                generation != self._world_generation
                or pause_epoch != self._pause_epoch
                or is_paused()
            )

        async def run() -> None:
            try:
                async with self._semaphore:
                    if stale() or self.active_mode != "ollama":
                        return
                    result = await reflect_fn(context)
                    self._record_provider_result(result)
                    if result.payload is None:
                        return
                    if stale():
                        self._discarded_decisions += 1
                        return
                    event = apply_reflection(
                        context["villager_id"], result.payload, context.get("goal_id")
                    )
                    if event is not None and on_applied is not None:
                        on_applied(event)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("No se pudo aplicar la reflexión de un habitante")
            finally:
                if self._tasks.get(task_key) is asyncio.current_task():
                    self._tasks.pop(task_key, None)

        self._tasks[task_key] = asyncio.create_task(run(), name=task_key)
        return True

    @property
    def can_ask_civic(self) -> bool:
        return self.active_mode == "ollama" and hasattr(self.provider, "civic")

    def submit_civic(
        self,
        question: CivicQuestion,
        apply_answer: Callable[[CivicQuestion, str, str], Any],
        on_failed: Callable[[CivicQuestion], None],
        clear_pending: ClearPendingCallback,
        is_paused: IsPausedCallback,
        current_tick: CurrentTickCallback,
        on_applied: OnDecisionAppliedCallback | None = None,
    ) -> bool:
        """Encola una pregunta cívica. Sin respuesta válida no decide nadie por él."""
        key = question.villager_id
        if not self.can_ask_civic or is_paused() or self.has_pending(key):
            return False
        generation, pause_epoch = self._world_generation, self._pause_epoch

        def stale() -> bool:
            return self._should_discard(generation, pause_epoch, question.tick, is_paused, current_tick)

        async def run() -> None:
            try:
                async with self._semaphore:
                    if not stale() and self.active_mode == "ollama":
                        result = await self.provider.civic(question)
                        self._record_provider_result(result)
                        if stale():
                            self._discarded_decisions += 1
                        elif result.payload is None:
                            on_failed(question)
                        else:
                            extra = {k: result.payload[k] for k in ("mania", "days") if k in result.payload}
                            event = apply_answer(
                                question, result.payload["opcion"], result.payload["motivo"], **extra
                            )
                            if event is not None and on_applied is not None:
                                on_applied(event)
            except Exception:
                logger.exception("No se pudo aplicar una decisión cívica")
            finally:
                if self._tasks.get(key) is asyncio.current_task():
                    self._tasks.pop(key, None)
                if not is_paused():
                    clear_pending(key)

        self._tasks[key] = asyncio.create_task(run(), name=f"civic-{key}-{question.tick}")
        return True

    async def answer_interview(
        self, interview_context: dict[str, Any]
    ) -> tuple[str, DecisionSource]:
        """Responde una entrevista en personaje usando Ollama o respaldo determinista."""
        if self.active_mode == "ollama" and hasattr(self.provider, "interview_villager"):
            interview_fn = getattr(self.provider, "interview_villager", None)
            if interview_fn is not None:
                try:
                    async with self._semaphore:
                        answer = await interview_fn(interview_context)
                    if answer:
                        return str(answer), "ollama"
                except Exception:
                    pass
        return build_fallback_interview_answer(interview_context), "rules_demo"

    async def shutdown(self) -> None:
        """Cancela tareas pendientes y cierra el proveedor HTTP."""
        for task in list(self._tasks.values()):
            if not task.done():
                task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks.values(), return_exceptions=True)
        self._tasks.clear()
        await self.provider.close()
