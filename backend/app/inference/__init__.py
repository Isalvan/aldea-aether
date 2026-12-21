"""Servicio de inferencia local con Ollama, prompts y cola de decisiones."""

from app.inference.ollama_client import (
    InferenceProvider,
    InferenceResult,
    OllamaInferenceProvider,
    StaticFallbackProvider,
)
from app.inference.prompt import (
    DECISION_JSON_SCHEMA,
    SYSTEM_PROMPT,
    build_decision_messages,
    build_decision_prompt,
    parse_llm_decision,
)
from app.inference.service import InferenceService

__all__ = [
    "DECISION_JSON_SCHEMA",
    "SYSTEM_PROMPT",
    "InferenceProvider",
    "InferenceResult",
    "InferenceService",
    "OllamaInferenceProvider",
    "StaticFallbackProvider",
    "build_decision_messages",
    "build_decision_prompt",
    "parse_llm_decision",
]
