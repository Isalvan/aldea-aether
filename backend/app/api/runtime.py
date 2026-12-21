"""Orquestador en vivo de simulación, inferencia, persistencia y WebSockets."""

from __future__ import annotations

import asyncio
from functools import partial
import logging
from typing import Any

from app.api.ws import ConnectionManager
from app.config import Settings
from app.inference.ollama_client import InferenceProvider
from app.inference.service import InferenceService
from app.persistence.repository import WorldRepository
from app.persistence.saves import SaveManager
from app.schemas import (
    AdminInterventionRequest,
    DailySummary,
    InferenceMode,
    SaveSlot,
    Villager,
    WSMessage,
    WorldEvent,
    WorldState,
)
from app.simulation import civic, planning
from app.simulation.engine import SimulationEngine

logger = logging.getLogger(__name__)


class AppRuntime:
    """Mantiene el ciclo de vida del motor, la inferencia y los clientes WebSocket."""

    def __init__(
        self,
        settings: Settings,
        provider: InferenceProvider | None = None,
        start_background_loop: bool = True,
    ) -> None:
        self.settings = settings
        self.start_background_loop = start_background_loop
        db_path = settings.resolve_database_path()
        self.repository = WorldRepository(db_path)
        self.save_manager = SaveManager(db_path=db_path)
        self.engine = SimulationEngine(settings=settings, repository=self.repository)
        self.inference = InferenceService(settings=settings, provider=provider)
        self.ws_manager = ConnectionManager()
        self.civic_desk = civic.CivicDesk()
        # Con el modelo al mando, las reglas dejan lo serio en sus manos
        self.engine.llm_active = lambda: self.inference.active_mode == "ollama"

        # Sincronizar modo inicial si el mundo cargado tenía otro modo configurado
        loaded_mode = self.engine.state.inference_metrics.mode
        if loaded_mode in ("ollama", "demo"):
            self.inference.set_mode(loaded_mode)

        self._loop_task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._broadcast_tasks: set[asyncio.Task[None]] = set()
        self._last_map_revision: int = self.engine.state.world_map.revision

    async def startup(self) -> None:
        """Comprueba Ollama, sincroniza métricas y arranca el bucle de simulación."""
        await self.inference.check_ollama_availability(force=True)
        self.engine.update_inference_metrics(self.inference.get_metrics())
        self._stop_event.clear()

        if self.start_background_loop and (self._loop_task is None or self._loop_task.done()):
            self._loop_task = asyncio.create_task(
                self._simulation_loop(),
                name="aldea-aether-simulation-loop",
            )

    async def shutdown(self) -> None:
        """Detiene el bucle, cancela inferencias pendientes, guarda en SQLite y cierra WS."""
        self._stop_event.set()
        if self._loop_task is not None and not self._loop_task.done():
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass
        self._loop_task = None

        await self.inference.shutdown()

        # Limpiar cualquier flag pendiente residual antes de guardar
        for villager in self.engine.state.villagers:
            villager.pending_decision = False
        self.engine.update_inference_metrics(self.inference.get_metrics())
        self.engine.save()

        if self._broadcast_tasks:
            for task in list(self._broadcast_tasks):
                task.cancel()
            await asyncio.gather(*self._broadcast_tasks, return_exceptions=True)
            self._broadcast_tasks.clear()

        await self.ws_manager.close_all()

    async def _simulation_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                if self.engine.state.clock.paused:
                    await asyncio.sleep(0.25)
                    continue

                speed = max(0.25, self.engine.state.clock.speed)
                interval = max(0.05, self.settings.tick_interval_seconds / speed)
                await asyncio.sleep(interval)

                if self._stop_event.is_set() or self.engine.state.clock.paused:
                    continue

                await self.run_tick()
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Error inesperado en el bucle de simulación")
                await asyncio.sleep(0.5)

    async def run_tick(self) -> list[WorldEvent]:
        """Avanza un tick, despacha decisiones y difunde la actualización por WebSocket."""
        if self.engine.state.clock.paused:
            return []

        # Recheck periódico no intrusivo si estamos en modo ollama y estaba caído
        if self.inference.mode == "ollama" and not self.inference.ollama_available:
            await self.inference.check_ollama_availability(force=False)

        tick_events = self.engine.step(auto_decide_with_rules=False)
        closed_days = self.engine.pop_pending_summary_days()
        if closed_days:
            summaries_by_day = {s.day: s for s in self.engine.get_daily_summaries()}
            for day in closed_days:
                base_summary = summaries_by_day.get(day)
                if base_summary is not None:
                    await self.ws_manager.broadcast(
                        WSMessage(
                            type="daily_summary",
                            payload={"summary": base_summary.model_dump()},
                        )
                    )
                if self.inference.active_mode == "ollama":
                    summary_ctx = self.engine.build_daily_summary_context(day)
                    self.inference.submit_daily_summary(
                        day=day,
                        summary_context=summary_ctx,
                        apply_summary=self.engine.apply_daily_summary,
                        is_paused=lambda: self.engine.state.clock.paused,
                        on_summary_applied=self._on_daily_summary_applied,
                    )

        for villager_id in self.engine.pop_pending_reflections():
            villager = self.engine.get_villager(villager_id)
            if villager is not None and self.inference.active_mode == "ollama":
                self.inference.submit_reflection(
                    context=planning.build_reflection_context(self.engine, villager),
                    apply_reflection=partial(planning.apply_reflection, self.engine),
                    is_paused=lambda: self.engine.state.clock.paused,
                    on_applied=self._on_async_decision_applied,
                )

        needing = self.engine.get_villagers_needing_decision()

        # Primero quien lleva más sin que el modelo decida por él: la cola es corta
        needing.sort(key=lambda v: v.decision_source == "ollama")
        clock = self.engine.state.clock
        seconds_per_tick = self.settings.tick_interval_seconds / max(clock.speed, 0.1)

        for villager in needing:
            if self.inference.active_mode == "demo_rules":
                self.inference.record_rules_decision()
                self.engine.decide_with_rules(villager.id)
            elif self.engine.attend_body(villager):
                continue  # Comer y dormir es rutina: el modelo se reserva para decidir
            elif self._ask_civic(villager, seconds_per_tick):
                continue
            elif planning.advance_plan(self.engine, villager) is not None:
                continue  # El plan ya decía qué tocaba: no hace falta consultar al modelo
            elif villager.current_action is None and not self.inference.has_room(
                seconds_per_tick
            ):
                self.engine.decide_with_rules(villager.id)
            elif villager.current_action is None:
                context = self.engine.build_decision_context(villager.id)
                self.engine.mark_pending_decision(villager.id, True)
                submitted = self.inference.submit_decision(
                    context=context,
                    apply_decision=self.engine.apply_decision,
                    fallback_decision=self.engine.decide_with_rules,
                    clear_pending=lambda vid: self.engine.mark_pending_decision(vid, False),
                    is_paused=lambda: self.engine.state.clock.paused,
                    current_tick=lambda: self.engine.state.clock.tick,
                    on_decision_applied=self._on_async_decision_applied,
                )
                if submitted:
                    self.civic_desk.decisions_since += 1
                else:
                    self.engine.mark_pending_decision(villager.id, False)

        tick_events += self.engine.take_fresh_events()
        self.engine.update_inference_metrics(self.inference.get_metrics())
        await self.broadcast_tick_update(tick_events)
        return tick_events

    def _ask_civic(self, villager: Villager, seconds_per_tick: float) -> bool:
        """Pregunta por un voto, una candidatura o una norma si le toca turno en la cola."""
        desk, clock = self.civic_desk, self.engine.state.clock
        if not (
            self.inference.can_ask_civic
            and desk.has_turn(clock.tick)
            and self.inference.has_room(seconds_per_tick)
        ):
            return False
        question = civic.next_question(self.engine, villager, desk)
        if question is None:
            return False
        self.engine.mark_pending_decision(villager.id, True)
        submitted = self.inference.submit_civic(
            question=question,
            apply_answer=partial(civic.apply_answer, self.engine),
            on_failed=lambda q: desk.failed.update([(q.villager_id, q.subject, self.engine.state.clock.day)]),
            clear_pending=lambda vid: self.engine.mark_pending_decision(vid, False),
            is_paused=lambda: self.engine.state.clock.paused,
            current_tick=lambda: self.engine.state.clock.tick,
            on_applied=self._on_async_decision_applied,
        )
        if submitted:
            desk.asked(clock.tick)
        else:
            self.engine.mark_pending_decision(villager.id, False)
        return submitted

    def _on_async_decision_applied(self, event: WorldEvent) -> None:
        self.engine.update_inference_metrics(self.inference.get_metrics())
        self._schedule_broadcast(
            WSMessage(
                type="event",
                payload={"event": event.model_dump()},
            )
        )
        self._schedule_broadcast(
            WSMessage(
                type="metrics",
                payload=self.inference.get_detailed_metrics(),
            )
        )

    def _on_daily_summary_applied(self, summary: DailySummary) -> None:
        self._schedule_broadcast(
            WSMessage(
                type="daily_summary",
                payload={"summary": summary.model_dump()},
            )
        )

    def _schedule_broadcast(self, message: WSMessage) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(self.ws_manager.broadcast(message))
        self._broadcast_tasks.add(task)
        task.add_done_callback(self._broadcast_tasks.discard)

    def build_world_snapshot(self) -> WorldState:
        self.engine.update_inference_metrics(self.inference.get_metrics())
        return self.engine.get_world_state()

    async def broadcast_tick_update(self, new_events: list[WorldEvent]) -> None:
        state = self.build_world_snapshot()
        payload: dict[str, Any] = {
            "clock": state.clock.model_dump(),
            "environment": state.environment.model_dump(),
            "politics": state.politics.model_dump(),
            "society": state.society.model_dump(),
            "market_prices": state.market_prices,
            "villagers": [v.model_dump() for v in state.villagers],
            "global_resources": state.global_resources,
            "animals": [a.model_dump() for a in state.animals],
            "resource_nodes": [n.model_dump() for n in state.world_map.resource_nodes],
            "new_events": [e.model_dump() for e in new_events],
            "inference_metrics": state.inference_metrics.model_dump(),
        }
        if state.world_map.revision != self._last_map_revision:
            self._last_map_revision = state.world_map.revision
            map_dump = state.world_map.model_dump()
            payload["world_map"] = map_dump
            payload["map"] = map_dump
        message = WSMessage(type="tick_update", payload=payload)
        await self.ws_manager.broadcast(message)

    async def broadcast_world_snapshot(self) -> None:
        state = self.build_world_snapshot()
        await self.ws_manager.broadcast(
            WSMessage(type="world_snapshot", payload=state.model_dump())
        )

    # ------------------------------------------------------------------
    # Comandos de control del administrador
    # ------------------------------------------------------------------

    async def handle_control(
        self,
        action: str,
        speed: float | None = None,
        seed: int | None = None,
        inference_mode: InferenceMode | None = None,
    ) -> dict[str, Any]:
        normalized = {
            "speed": "set_speed",
            "mode": "set_inference_mode",
            "reset": "reset_world",
        }.get(action, action)

        if normalized == "pause":
            self.inference.notify_paused()
            clock = self.engine.pause()
            result: dict[str, Any] = {"action": "pause", "clock": clock.model_dump()}
        elif normalized == "resume":
            # Limpiar flags de decisiones pendientes descartadas durante la pausa
            for villager in self.engine.state.villagers:
                if villager.pending_decision and not self.inference.has_pending(villager.id):
                    self.engine.mark_pending_decision(villager.id, False)
            clock = self.engine.resume()
            result = {"action": "resume", "clock": clock.model_dump()}
        elif normalized == "set_speed":
            if speed is None:
                raise ValueError("El parámetro 'speed' es obligatorio para 'set_speed'.")
            clock = self.engine.set_speed(speed)
            result = {"action": "set_speed", "clock": clock.model_dump()}
        elif normalized == "set_inference_mode":
            if inference_mode is None:
                raise ValueError(
                    "El parámetro 'inference_mode' es obligatorio para 'set_inference_mode'."
                )
            self.inference.set_mode(inference_mode)
            if inference_mode == "ollama":
                await self.inference.check_ollama_availability(force=True)
            self.engine.set_inference_mode(inference_mode)
            self.engine.update_inference_metrics(self.inference.get_metrics())
            self.engine.save()
            result = {
                "action": "set_inference_mode",
                "inference_metrics": self.inference.get_detailed_metrics(),
            }
        elif normalized == "save":
            self.engine.update_inference_metrics(self.inference.get_metrics())
            self.engine.save()
            result = {
                "action": "save",
                "tick": self.engine.state.clock.tick,
                "saved": True,
            }
        elif normalized == "reset_world":
            self.inference.notify_world_reset()
            self.civic_desk = civic.CivicDesk()
            state = self.engine.reset_world(seed=seed)
            self._last_map_revision = state.world_map.revision
            self.engine.update_inference_metrics(self.inference.get_metrics())
            result = {
                "action": "reset_world",
                "seed": state.seed,
                "clock": state.clock.model_dump(),
            }
            await self.broadcast_world_snapshot()
        else:
            raise ValueError(f"Acción de control no soportada: {action}")

        self.engine.update_inference_metrics(self.inference.get_metrics())
        await self.ws_manager.broadcast(
            WSMessage(type="control_ack", payload=result)
        )
        return result

    # ------------------------------------------------------------------
    # Partidas guardadas (save files)
    # ------------------------------------------------------------------

    def list_saves(self) -> list[SaveSlot]:
        return self.save_manager.list_saves()

    def create_save(self, name: str) -> SaveSlot:
        state = self.build_world_snapshot()
        self.engine.save()
        return self.save_manager.create_save(name=name, world_state=state)

    async def load_save(self, save_id: str) -> WorldState | None:
        self.inference.notify_world_reset()
        self.civic_desk = civic.CivicDesk()
        loaded = self.save_manager.load_save(save_id)
        if not loaded:
            return None

        state = self.engine.reload_from_repository()
        self._last_map_revision = state.world_map.revision
        loaded_mode = state.inference_metrics.mode
        if loaded_mode in ("ollama", "demo"):
            self.inference.set_mode(loaded_mode)
        self.engine.update_inference_metrics(self.inference.get_metrics())

        await self.broadcast_world_snapshot()
        await self.ws_manager.broadcast(
            WSMessage(
                type="control_ack",
                payload={
                    "action": "load_save",
                    "save_id": save_id,
                    "clock": state.clock.model_dump(),
                },
            )
        )
        return self.build_world_snapshot()

    def delete_save(self, save_id: str) -> bool:
        return self.save_manager.delete_save(save_id)

    # ------------------------------------------------------------------
    # Intervenciones de administrador ("Modo Dios")
    # ------------------------------------------------------------------

    async def apply_admin_intervention(
        self, request: AdminInterventionRequest
    ) -> dict[str, Any]:
        event = self.engine.apply_admin_intervention(request)
        state = self.build_world_snapshot()
        await self.broadcast_tick_update([event])
        return {
            "applied": True,
            "kind": request.kind,
            "event": event.model_dump(),
            "environment": state.environment.model_dump(),
            "politics": state.politics.model_dump(),
        }

    # ------------------------------------------------------------------
    # Entrevistas en personaje
    # ------------------------------------------------------------------

    async def interview_villager(self, villager_id: str, question: str) -> dict[str, Any]:
        context = self.engine.build_interview_context(villager_id, question)
        answer, source = await self.inference.answer_interview(context)
        v = context["villager"]
        return {
            "villager_id": v["id"],
            "villager_name": v["name"],
            "question": question,
            "answer": answer,
            "mood": float(v["mood"]),
            "mood_label": str(v["mood_label"]),
            "source": "ollama" if source == "ollama" else "rules_demo",
        }
