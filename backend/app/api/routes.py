"""Endpoints REST y WebSocket de Aldea Aether."""

from __future__ import annotations

import asyncio
import json
import logging
from secrets import compare_digest
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from app.api.guide_routes import router as guide_router
from app.api.runtime import AppRuntime
from app.api.ws import Client
from app.schemas import (
    AdminInterventionRequest,
    CreateSaveRequest,
    DailySummary,
    InferenceMode,
    SaveSlot,
    VillagerDetail,
    WSMessage,
    WorldEvent,
    WorldState,
)

logger = logging.getLogger(__name__)


async def require_admin(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False)),
) -> None:
    token = request.app.state.runtime.settings.admin_token
    secret = token.get_secret_value().strip() if token else ""
    if not secret:
        raise HTTPException(403, "Administración desactivada. Configura ADMIN_TOKEN en el backend.")
    if credentials is None or not compare_digest(credentials.credentials.encode(), secret.encode()):
        raise HTTPException(401, "Clave de administración incorrecta.", headers={"WWW-Authenticate": "Bearer"})


router = APIRouter()
admin = APIRouter(dependencies=[Depends(require_admin)])


@admin.get("/api/admin/session")
async def check_access() -> dict[str, bool]:
    return {"authorized": True}



class InterviewRequest(BaseModel):
    """Pregunta para entrevistar en personaje a un habitante."""

    question: str = Field(min_length=1, max_length=300)


class ControlRequest(BaseModel):
    """Solicitud de control del simulador (compatible con ControlCommand + alias)."""

    action: Literal[
        "pause",
        "resume",
        "set_speed",
        "speed",
        "reset_world",
        "reset",
        "set_inference_mode",
        "mode",
        "save",
    ]
    speed: float | None = Field(default=None, ge=0.25, le=8.0)
    seed: int | None = None
    inference_mode: InferenceMode | None = None
    mode: InferenceMode | None = None


def _get_runtime(request: Request) -> AppRuntime:
    return request.app.state.runtime


@router.get("/api/health")
async def get_health(request: Request) -> dict[str, Any]:
    runtime = _get_runtime(request)
    metrics = runtime.inference.get_detailed_metrics()
    state = runtime.build_world_snapshot()
    return {
        "status": "ok",
        "world_id": state.world_id,
        "world_name": state.name,
        "tick": state.clock.tick,
        "day": state.clock.day,
        "paused": state.clock.paused,
        "waiting_for_ai": state.clock.waiting_for_ai,
        "speed": state.clock.speed,
        "population": len(state.villagers),
        "connected_clients": runtime.ws_manager.connection_count,
        "ollama_available": metrics["ollama_available"],
        "inference_status": metrics["status"],
        "inference_mode": metrics["mode"],
        "active_mode": metrics["active_mode"],
        "model": metrics["model"],
    }


@router.get("/api/world", response_model=WorldState)
async def get_world(request: Request) -> WorldState:
    runtime = _get_runtime(request)
    return runtime.build_world_snapshot()


@router.get("/api/villagers/{villager_id}", response_model=VillagerDetail)
async def get_villager(villager_id: str, request: Request) -> VillagerDetail:
    runtime = _get_runtime(request)
    detail = runtime.engine.get_villager_detail(villager_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Habitante no encontrado: {villager_id}")
    return detail


@admin.post("/api/villagers/{villager_id}/interview")
async def interview_villager(
    villager_id: str,
    body: InterviewRequest,
    request: Request,
) -> dict[str, Any]:
    question = body.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="La pregunta no puede estar vacía.")
    runtime = _get_runtime(request)
    try:
        return await runtime.interview_villager(villager_id, question)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/events", response_model=list[WorldEvent])
async def get_events(
    request: Request,
    limit: int = Query(default=50, ge=1, le=500),
    since_tick: int | None = Query(default=None, ge=0),
) -> list[WorldEvent]:
    runtime = _get_runtime(request)
    events = runtime.engine.events
    if since_tick is not None:
        events = [ev for ev in events if ev.tick >= since_tick]
    return events[-limit:]


@router.get("/api/metrics")
async def get_metrics(request: Request) -> dict[str, Any]:
    runtime = _get_runtime(request)
    runtime.mark_stale("inference_metrics")
    return runtime.inference.get_detailed_metrics()


@router.get("/api/summaries", response_model=list[DailySummary])
async def get_summaries(
    request: Request,
    limit: int = Query(default=30, ge=1, le=200),
) -> list[DailySummary]:
    runtime = _get_runtime(request)
    return runtime.engine.get_daily_summaries()[:limit]


@router.get("/api/summaries/{day}", response_model=DailySummary)
async def get_summary_by_day(day: int, request: Request) -> DailySummary:
    runtime = _get_runtime(request)
    for item in runtime.engine.get_daily_summaries():
        if item.day == day:
            return item
    raise HTTPException(status_code=404, detail=f"No existe crónica para el día {day}")


@admin.post("/api/control")
async def post_control(command: ControlRequest, request: Request) -> dict[str, Any]:
    runtime = _get_runtime(request)
    mode = command.inference_mode or command.mode
    try:
        return await runtime.handle_control(
            action=command.action,
            speed=command.speed,
            seed=command.seed,
            inference_mode=mode,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@admin.get("/api/saves", response_model=list[SaveSlot])
async def get_saves(request: Request) -> list[SaveSlot]:
    runtime = _get_runtime(request)
    return runtime.list_saves()


@admin.post("/api/saves", response_model=SaveSlot, status_code=201)
async def create_save(body: CreateSaveRequest, request: Request) -> SaveSlot:
    runtime = _get_runtime(request)
    try:
        return runtime.create_save(body.name.strip())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@admin.post("/api/saves/{save_id}/load")
async def load_save(save_id: str, request: Request) -> dict[str, Any]:
    runtime = _get_runtime(request)
    try:
        state = await runtime.load_save(save_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if state is None:
        raise HTTPException(status_code=404, detail=f"Partida guardada no encontrada: {save_id}")
    return {
        "loaded": True,
        "save_id": save_id,
        "world": state.model_dump(),
    }


@admin.delete("/api/saves/{save_id}")
async def delete_save(save_id: str, request: Request) -> dict[str, Any]:
    runtime = _get_runtime(request)
    try:
        deleted = runtime.delete_save(save_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Partida guardada no encontrada: {save_id}")
    return {"deleted": True, "save_id": save_id}


@admin.post("/api/admin/intervene")
async def post_admin_intervention(
    body: AdminInterventionRequest,
    request: Request,
) -> dict[str, Any]:
    runtime = _get_runtime(request)
    try:
        return await runtime.apply_admin_intervention(body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


async def _read_commands(websocket: WebSocket, runtime: AppRuntime, client: Client) -> None:
    """Atiende lo poco que puede pedir un espectador; lo que no se entiende se ignora."""
    while True:
        frame = await websocket.receive()
        if frame["type"] == "websocket.disconnect":
            return
        try:
            message = json.loads(frame.get("text") or "")
        except (ValueError, RecursionError):
            continue
        if not isinstance(message, dict):
            continue

        msg_type = message.get("type")
        if msg_type == "ping":
            runtime.ws_manager.reply(
                client, WSMessage(type="control_ack", payload={"action": "pong"})
            )
        elif msg_type == "request_snapshot":
            runtime.ws_manager.request_snapshot(client)
        elif msg_type == "control":
            runtime.ws_manager.reply(
                client,
                WSMessage(type="error", payload={"detail": "Usa POST /api/control con autorización."}),
            )


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    runtime: AppRuntime = websocket.app.state.runtime
    client = await runtime.ws_manager.connect(websocket)
    if client is None:
        return
    reader = asyncio.create_task(
        _read_commands(websocket, runtime, client), name="aldea-ws-lector"
    )
    try:
        # Si el emisor abandona a un cliente atascado, tampoco se le sigue leyendo
        await asyncio.wait({reader, client.sender}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        reader.cancel()
        await runtime.ws_manager.disconnect(client)
        await asyncio.wait({reader})
        if not reader.cancelled() and (error := reader.exception()):
            logger.info("Lectura WebSocket interrumpida", exc_info=error)


admin.include_router(guide_router)
router.include_router(admin)
