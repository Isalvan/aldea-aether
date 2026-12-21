"""Configuración del servidor, simulación, persistencia e inferencia Ollama."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Servidor HTTP / WebSocket
    admin_token: SecretStr | None = None
    host: str = "127.0.0.1"
    port: int = 8000
    # Navegadores mirando a la vez; 0 = sin límite
    max_spectators: int = Field(default=0, ge=0)
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:4173",
            "http://127.0.0.1:4173",
        ]
    )

    # Simulación
    world_seed: int = 42
    tick_interval_seconds: float = 0.5
    minutes_per_tick: int = 5
    autosave_interval_ticks: int = 10
    decision_cooldown_ticks: int = 7
    max_recent_events: int = 100

    # Persistencia
    database_path: str = "data/world.db"
    # Días de historia que se conservan; 0 lo guarda todo
    history_days: int = 0

    # Inferencia local con Ollama
    ollama_base_url: str = "http://127.0.0.1:11434"
    # Si se indica, se habla con Ollama por este socket Unix (el túnel del VPS)
    ollama_socket: str | None = None
    ollama_model: str = "qwen3:4b-instruct"
    ollama_num_ctx: int = 4096
    ollama_num_predict: int = 192
    ollama_max_concurrent: int = 1
    ollama_timeout_seconds: float = 30.0
    inference_mode: Literal["ollama", "demo"] = "ollama"
    # Con el modo ollama, parar el mundo mientras el modelo no responda, en vez de usar reglas
    pause_without_ai: bool = False

    def resolve_database_path(self) -> Path:
        path = Path(self.database_path)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        path.parent.mkdir(parents=True, exist_ok=True)
        return path


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
