"""POST /api/guide: preguntas sobre el pueblo. Se monta en el router de administración."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.inference.guide_answer import answer_guide
from app.simulation import guide

router = APIRouter()


class GuideTurn(BaseModel):
    role: Literal["user", "guide"]
    text: str = Field(min_length=1, max_length=1200)


class GuideRequest(BaseModel):
    question: str = Field(min_length=1, max_length=300)
    history: list[GuideTurn] = Field(default_factory=list, max_length=8)


class GuideMention(BaseModel):
    kind: Literal["villager", "zone"]
    id: str
    name: str


class GuideResponse(BaseModel):
    answer: str
    source: Literal["ollama", "rules_demo"]
    mentions: list[GuideMention]


@router.post("/api/guide", response_model=GuideResponse)
async def ask_guide(body: GuideRequest, request: Request) -> GuideResponse:
    question = body.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="La pregunta no puede estar vacía.")
    runtime = request.app.state.runtime
    engine = runtime.engine
    history = [turn.model_dump() for turn in body.history]
    facts = guide.build_facts(engine, question, history)
    answer = await answer_guide(
        runtime.inference, guide.build_messages(facts, question, history)
    )
    source = "ollama" if answer else "rules_demo"
    answer = answer or facts.rules_answer
    return GuideResponse(answer=answer, source=source, mentions=guide.find_mentions(engine, answer))
