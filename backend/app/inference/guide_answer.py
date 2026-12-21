"""Consulta del chat de la guía al modelo, sin colapsar la cola de decisiones."""

from __future__ import annotations

import asyncio
import logging

from app.inference.prompt import clean_interview_answer
from app.inference.service import InferenceService

logger = logging.getLogger(__name__)

_TASK_KEY = "guide-question"


async def answer_guide(service: InferenceService, messages: list[dict[str, str]]) -> str | None:
    """Respuesta del modelo, o None si toca contestar por reglas.

    Se atiende una pregunta a la vez y se apunta como tarea pendiente para que
    `has_room` la tenga en cuenta antes de encolar más decisiones.
    """
    await service.check_ollama_availability()
    ask = getattr(service.provider, "answer_guide", None)
    if service.active_mode != "ollama" or ask is None or service.has_pending(_TASK_KEY):
        return None

    async def run() -> str | None:
        async with service._semaphore:
            return await ask(messages)

    task = asyncio.create_task(run(), name=_TASK_KEY)
    service._tasks[_TASK_KEY] = task
    try:
        done, _ = await asyncio.wait({task}, timeout=service.settings.ollama_timeout_seconds)
        # Sin terminar (tarde) o cancelada (reinicio del mundo): reglas
        if not done or task.cancelled():
            return None
        return clean_interview_answer(task.result() or "") or None
    except Exception:
        logger.warning("La guía no obtuvo respuesta del modelo", exc_info=True)
        return None
    finally:
        task.cancel()
        if service._tasks.get(_TASK_KEY) is task:
            service._tasks.pop(_TASK_KEY, None)
