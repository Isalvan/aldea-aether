"""Cliente asíncrono encapsulado para Ollama e interfaz inyectable de proveedor."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

import httpx

from app.config import Settings
from app.inference.prompt import (
    build_civic_messages,
    build_daily_summary_messages,
    build_decision_messages,
    build_interview_messages,
    build_reflection_messages,
    civic_schema,
    clean_interview_answer,
    parse_civic_response,
    parse_daily_summary_response,
    parse_llm_decision,
    parse_reflection_response,
)
from app.schemas import CivicQuestion, DecisionRequestContext, DecisionSource, LLMDecision


@dataclass(slots=True)
class InferenceResult:
    """Resultado de una solicitud de inferencia o decisión alternativa."""

    decision: LLMDecision | None = None
    source: DecisionSource = "ollama"
    latency_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    error: str | None = None
    timed_out: bool = False
    ollama_available: bool | None = None
    # Contenido validado de respuestas que no son una decisión
    payload: dict[str, Any] | None = None


@runtime_checkable
class InferenceProvider(Protocol):
    """Interfaz inyectable para Ollama o dobles deterministas en pruebas."""

    async def check_availability(self) -> bool:
        """Comprueba si el proveedor está disponible."""
        ...

    async def decide(self, context: DecisionRequestContext) -> InferenceResult:
        """Solicita una decisión estructurada para el habitante."""
        ...

    async def summarize_day(self, summary_context: dict[str, object]) -> dict[str, object] | None:
        """Genera una crónica narrativa en español para un día cerrado usando Ollama."""
        payload = {
            "model": self.model,
            "messages": build_daily_summary_messages(summary_context),
            "stream": False,
            "think": False,
            "format": "json",
            "options": {
                "num_ctx": self.num_ctx,
                "num_predict": max(self.num_predict, 256),
                "temperature": 0.65,
            },
        }
        try:
            response = await self._client.post("/api/chat", json=payload)
            response.raise_for_status()
            body = response.json()
            message = body.get("message") or {}
            raw_content = str(message.get("content") or body.get("response") or "")
            return parse_daily_summary_response(raw_content)
        except Exception:
            return None

    async def interview_villager(self, interview_context: dict[str, object]) -> str | None:
        """Genera una respuesta en primera persona para una entrevista con un habitante."""
        payload = {
            "model": self.model,
            "messages": build_interview_messages(interview_context),
            "stream": False,
            "think": False,
            "options": {
                "num_ctx": self.num_ctx,
                "num_predict": max(self.num_predict, 220),
                "temperature": 0.7,
            },
        }
        try:
            response = await self._client.post("/api/chat", json=payload)
            response.raise_for_status()
            body = response.json()
            message = body.get("message") or {}
            raw_content = str(message.get("content") or body.get("response") or "")
            cleaned = clean_interview_answer(raw_content)
            return cleaned or None
        except Exception:
            return None

    async def close(self) -> None:
        """Libera recursos de red si corresponde."""
        ...


class OllamaInferenceProvider:
    """Cliente asíncrono encapsulado sobre la API HTTP local de Ollama."""

    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = settings.ollama_base_url.rstrip("/")
        self.model = settings.ollama_model
        self.num_ctx = settings.ollama_num_ctx
        self.num_predict = settings.ollama_num_predict
        self.timeout_seconds = settings.ollama_timeout_seconds
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            base_url=self.base_url,
            transport=(
                httpx.AsyncHTTPTransport(uds=settings.ollama_socket)
                if settings.ollama_socket
                else None
            ),
            timeout=httpx.Timeout(self.timeout_seconds, connect=3.0),
        )

    async def check_availability(self) -> bool:
        """Verifica si el servidor local de Ollama responde en /api/tags."""
        try:
            response = await self._client.get("/api/tags", timeout=2.0)
            return response.status_code == 200
        except (httpx.HTTPError, OSError):
            return False

    async def decide(self, context: DecisionRequestContext) -> InferenceResult:
        """Envía el contexto del habitante a /api/chat y valida el JSON resultante."""
        started = time.perf_counter()
        payload = {
            "model": self.model,
            "messages": build_decision_messages(context),
            "stream": False,
            "think": False,
            "format": "json",
            "options": {
                "num_ctx": self.num_ctx,
                # Una idea inventada trae sus pasos y no cabe en una respuesta corta
                "num_predict": max(self.num_predict, 320),
                "temperature": 0.6,
            },
        }

        try:
            response = await self._client.post("/api/chat", json=payload)
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            response.raise_for_status()
            body = response.json()
        except httpx.TimeoutException as exc:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            return InferenceResult(
                decision=None,
                source="ollama",
                latency_ms=elapsed_ms,
                error=f"Timeout esperando respuesta de Ollama: {exc}",
                timed_out=True,
                ollama_available=True,
            )
        except httpx.ConnectError as exc:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            return InferenceResult(
                decision=None,
                source="ollama",
                latency_ms=elapsed_ms,
                error=f"Ollama no disponible en {self.base_url}: {exc}",
                timed_out=False,
                ollama_available=False,
            )
        except (httpx.HTTPError, ValueError) as exc:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            return InferenceResult(
                decision=None,
                source="ollama",
                latency_ms=elapsed_ms,
                error=f"Error HTTP/JSON en Ollama: {exc}",
                timed_out=False,
                ollama_available=False,
            )

        prompt_tokens = int(body.get("prompt_eval_count") or 0)
        completion_tokens = int(body.get("eval_count") or 0)
        message = body.get("message") or {}
        raw_content = str(message.get("content") or body.get("response") or "")

        try:
            decision = parse_llm_decision(raw_content)
        except ValueError as exc:
            return InferenceResult(
                decision=None,
                source="ollama",
                latency_ms=elapsed_ms,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                error=str(exc),
                timed_out=False,
                ollama_available=True,
            )

        return InferenceResult(
            decision=decision,
            source="ollama",
            latency_ms=elapsed_ms,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            error=None,
            timed_out=False,
            ollama_available=True,
        )

    async def summarize_day(self, summary_context: dict[str, object]) -> dict[str, object] | None:
        """Genera una crónica narrativa en español para un día cerrado usando Ollama."""
        payload = {
            "model": self.model,
            "messages": build_daily_summary_messages(summary_context),
            "stream": False,
            "think": False,
            "format": "json",
            "options": {
                "num_ctx": self.num_ctx,
                "num_predict": max(self.num_predict, 256),
                "temperature": 0.65,
            },
        }
        try:
            response = await self._client.post("/api/chat", json=payload)
            response.raise_for_status()
            body = response.json()
            message = body.get("message") or {}
            raw_content = str(message.get("content") or body.get("response") or "")
            return parse_daily_summary_response(raw_content)
        except Exception:
            return None

    async def interview_villager(self, interview_context: dict[str, object]) -> str | None:
        """Genera una respuesta en primera persona para una entrevista con un habitante."""
        payload = {
            "model": self.model,
            "messages": build_interview_messages(interview_context),
            "stream": False,
            "think": False,
            "options": {
                "num_ctx": self.num_ctx,
                "num_predict": max(self.num_predict, 220),
                "temperature": 0.7,
            },
        }
        try:
            response = await self._client.post("/api/chat", json=payload)
            response.raise_for_status()
            body = response.json()
            message = body.get("message") or {}
            raw_content = str(message.get("content") or body.get("response") or "")
            cleaned = clean_interview_answer(raw_content)
            return cleaned or None
        except Exception:
            return None

    async def answer_guide(self, messages: list[dict[str, str]]) -> str | None:
        """Contesta una pregunta del chat de la guía con los hechos ya preparados."""
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "think": False,
            "options": {
                "num_ctx": self.num_ctx,
                "num_predict": max(self.num_predict, 260),
                "temperature": 0.3,
            },
        }
        try:
            response = await self._client.post("/api/chat", json=payload)
            response.raise_for_status()
            message = response.json().get("message") or {}
            return str(message.get("content") or "") or None
        except Exception:
            return None

    async def civic(self, question: CivicQuestion) -> InferenceResult:
        """Voto, candidatura o norma: una sola pregunta con respuesta cerrada y barata."""
        started = time.perf_counter()
        payload = {
            "model": self.model,
            "messages": build_civic_messages(question),
            "stream": False,
            "think": False,
            "format": civic_schema(question),
            # El mismo num_ctx que las demás: cambiarlo obliga a recargar el modelo
            "options": {
                "num_ctx": self.num_ctx,
                "num_predict": 260,
                # Para la manía se quiere que se salga de lo previsible
                "temperature": 1.0 if question.kind == "strain" else 0.7,
            },
        }
        result = InferenceResult()
        try:
            response = await self._client.post("/api/chat", json=payload)
            response.raise_for_status()
            body = response.json()
            result.ollama_available = True
            result.prompt_tokens = int(body.get("prompt_eval_count") or 0)
            result.completion_tokens = int(body.get("eval_count") or 0)
            message = body.get("message") or {}
            result.payload = parse_civic_response(str(message.get("content") or ""), question)
        except httpx.TimeoutException as exc:
            result.error, result.timed_out = f"Timeout en la consulta cívica: {exc}", True
        except httpx.ConnectError as exc:
            result.error, result.ollama_available = f"Ollama no disponible: {exc}", False
        except (httpx.HTTPError, ValueError) as exc:
            result.error = f"Consulta cívica no válida: {exc}"
        result.latency_ms = (time.perf_counter() - started) * 1000.0
        return result

    async def reflect(self, context: dict[str, Any]) -> InferenceResult:
        """Pide al modelo una reflexión: opiniones y una meta propia con sus pasos."""
        started = time.perf_counter()
        payload = {
            "model": self.model,
            "messages": build_reflection_messages(context),
            "stream": False,
            "think": False,
            "format": "json",
            "options": {
                "num_ctx": self.num_ctx,
                "num_predict": max(self.num_predict, 800),
                "temperature": 0.8,
            },
        }
        result = InferenceResult()
        try:
            response = await self._client.post("/api/chat", json=payload)
            response.raise_for_status()
            body = response.json()
            result.ollama_available = True
            result.prompt_tokens = int(body.get("prompt_eval_count") or 0)
            result.completion_tokens = int(body.get("eval_count") or 0)
            message = body.get("message") or {}
            result.payload = parse_reflection_response(str(message.get("content") or ""))
        except httpx.TimeoutException as exc:
            result.error, result.timed_out = f"Timeout en la reflexión: {exc}", True
        except (httpx.HTTPError, ValueError) as exc:
            result.error = f"Reflexión no válida: {exc}"
        result.latency_ms = (time.perf_counter() - started) * 1000.0
        return result

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()


class StaticFallbackProvider:
    """Proveedor auxiliar determinista que devuelve siempre una espera segura."""

    async def check_availability(self) -> bool:
        return True

    async def decide(self, context: DecisionRequestContext) -> InferenceResult:
        return InferenceResult(
            decision=LLMDecision(
                action="wait",
                intention="Observo la aldea con calma.",
            ),
            source="engine_fallback",
            latency_ms=0.0,
            ollama_available=True,
        )

    async def summarize_day(self, summary_context: dict[str, object]) -> dict[str, object] | None:
        """Genera una crónica narrativa en español para un día cerrado usando Ollama."""
        payload = {
            "model": self.model,
            "messages": build_daily_summary_messages(summary_context),
            "stream": False,
            "think": False,
            "format": "json",
            "options": {
                "num_ctx": self.num_ctx,
                "num_predict": max(self.num_predict, 256),
                "temperature": 0.65,
            },
        }
        try:
            response = await self._client.post("/api/chat", json=payload)
            response.raise_for_status()
            body = response.json()
            message = body.get("message") or {}
            raw_content = str(message.get("content") or body.get("response") or "")
            return parse_daily_summary_response(raw_content)
        except Exception:
            return None

    async def interview_villager(self, interview_context: dict[str, object]) -> str | None:
        """Genera una respuesta en primera persona para una entrevista con un habitante."""
        payload = {
            "model": self.model,
            "messages": build_interview_messages(interview_context),
            "stream": False,
            "think": False,
            "options": {
                "num_ctx": self.num_ctx,
                "num_predict": max(self.num_predict, 220),
                "temperature": 0.7,
            },
        }
        try:
            response = await self._client.post("/api/chat", json=payload)
            response.raise_for_status()
            body = response.json()
            message = body.get("message") or {}
            raw_content = str(message.get("content") or body.get("response") or "")
            cleaned = clean_interview_answer(raw_content)
            return cleaned or None
        except Exception:
            return None

    async def close(self) -> None:
        return None
