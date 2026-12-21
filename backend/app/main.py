"""Punto de entrada FastAPI de Aldea Aether."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.api.runtime import AppRuntime
from app.config import Settings, get_settings
from app.inference.ollama_client import InferenceProvider


def create_app(
    settings: Settings | None = None,
    provider: InferenceProvider | None = None,
    start_background_loop: bool = True,
) -> FastAPI:
    """Fábrica de la aplicación FastAPI con inyección opcional para pruebas."""
    effective_settings = settings or get_settings()
    runtime = AppRuntime(
        settings=effective_settings,
        provider=provider,
        start_background_loop=start_background_loop,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await runtime.startup()
        try:
            yield
        finally:
            await runtime.shutdown()

    app = FastAPI(
        title="Aldea Aether — API de Simulación",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.runtime = runtime

    app.add_middleware(
        CORSMiddleware,
        allow_origins=effective_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(router)
    return app


app = create_app()
