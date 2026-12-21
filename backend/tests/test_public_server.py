"""Lo que necesita una aldea que no se apaga nunca y presta la IA por un socket."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from app.config import Settings
from app.inference.ollama_client import OllamaInferenceProvider
from app.persistence.repository import WorldRepository
from app.simulation.engine import SimulationEngine


def _engine(tmp_path: Path, days: int) -> SimulationEngine:
    path = tmp_path / "w.db"
    settings = Settings(inference_mode="demo", database_path=str(path), history_days=days)
    return SimulationEngine(settings=settings, repository=WorldRepository(path), seed=42)


def _oldest(engine: SimulationEngine, table: str) -> int:
    with engine.repository._connect() as conn:
        return conn.execute(f"SELECT MIN(day) FROM {table}").fetchone()[0]


@pytest.mark.parametrize("days", [0, 3])
def test_history_is_trimmed_only_when_asked(tmp_path: Path, days: int) -> None:
    engine = _engine(tmp_path, days)
    while engine.state.clock.day < 8:
        engine.step()
    oldest = 5 if days else 1
    assert min(engine.daily_summaries) == oldest
    assert _oldest(engine, "daily_summaries") == oldest
    assert _oldest(engine, "world_events") == oldest


def test_memories_in_use_survive_the_trim_and_a_restart(tmp_path: Path) -> None:
    engine = _engine(tmp_path, 3)
    owner = engine.state.villagers[0].id
    memory = engine._add_memory(owner, [owner], 10, "El día en que llegué a la aldea.")
    while engine.state.clock.day < 8:
        engine.step()
    engine.save()
    again = _engine(tmp_path, 3)
    assert memory.id in {m.id for m in again.memories[owner]}
    assert min(again.daily_summaries) == 5


def test_ollama_can_be_reached_through_a_unix_socket(tmp_path: Path) -> None:
    async def scenario() -> None:
        async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            await reader.readuntil(b"\r\n\r\n")
            body = json.dumps({"models": []}).encode()
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(body) + body)
            await writer.drain()
            writer.close()

        path = str(tmp_path / "o.sock")
        provider = OllamaInferenceProvider(Settings(ollama_socket=path))
        assert await provider.check_availability() is False  # túnel cerrado
        server = await asyncio.start_unix_server(answer, path)
        assert await provider.check_availability() is True
        server.close()
        await provider.close()

    asyncio.run(scenario())
