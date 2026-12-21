"""Difusión por deltas: coherencia del estado reconstruido y clientes que no estorban."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
import pytest

from app.api import ws as ws_module
from app.api.runtime import AppRuntime
from app.config import Settings
from app.main import create_app


class Spectator:
    """WebSocket falso que reconstruye el mundo igual que el navegador."""

    def __init__(self, reading: bool = True) -> None:
        self.gate = asyncio.Event()
        if reading:
            self.gate.set()
        self.messages: list[dict] = []
        self.world: dict | None = None
        self.closed: int | None = None

    async def accept(self) -> None: ...

    async def close(self, code: int = 1000) -> None:
        self.closed = code

    async def send_text(self, text: str) -> None:
        await self.gate.wait()
        message = json.loads(text)
        self.messages.append(message)
        _apply(self, message["type"], message["payload"])

    @property
    def types(self) -> list[str]:
        return [m["type"] for m in self.messages]


def _apply(spectator: Spectator, kind: str, payload: dict) -> None:
    if kind == "world_snapshot":
        spectator.world = payload
        return
    world = spectator.world
    assert world is not None, f"{kind} antes del snapshot"
    if kind == "daily_summary":
        day = payload["summary"]["day"]
        world["daily_summaries"] = [s for s in world["daily_summaries"] if s["day"] != day]
        world["daily_summaries"].append(payload["summary"])
    elif kind == "tick_update":
        rest = dict(payload)
        villagers = rest.pop("villagers", [])
        if rest.pop("villagers_full", False):
            world["villagers"] = villagers
        else:
            patches = {p["id"]: p for p in villagers}
            world["villagers"] = [{**v, **patches.get(v["id"], {})} for v in world["villagers"]]
        nodes = rest.pop("resource_nodes", None)
        world["world_map"] = rest.pop("world_map", world["world_map"])
        if nodes is not None:
            world["world_map"] = {**world["world_map"], "resource_nodes": nodes}
        world["recent_events"] = world["recent_events"] + rest.pop("new_events")
        world.update(rest)


def _runtime(tmp_path: Path, **extra) -> AppRuntime:
    settings = Settings(database_path=str(tmp_path / "live.db"), inference_mode="demo", **extra)
    return AppRuntime(settings, start_background_loop=False)


async def _drain() -> None:
    for _ in range(20):
        await asyncio.sleep(0)


def _drawn(world_map: dict) -> dict:
    zones = [
        {k: v for k, v in z.items() if not k.startswith("demolition_")} for z in world_map["zones"]
    ]
    skipped = {"felled_day", "felled_today"}
    return {**{k: v for k, v in world_map.items() if k not in skipped}, "zones": zones}


def _assert_in_sync(runtime: AppRuntime, spectator: Spectator) -> None:
    truth = runtime.build_world_snapshot().model_dump(mode="json")
    world = spectator.world
    assert world is not None
    seen = {e["id"] for e in world["recent_events"]}
    assert {e["id"] for e in truth["recent_events"]} <= seen
    for key in truth.keys() - {"recent_events", "daily_summaries", "world_map"}:
        assert world[key] == truth[key], key
    # El mapa solo viaja al cambiar su revisión: los contadores de obra pueden ir detrás
    assert _drawn(world["world_map"]) == _drawn(truth["world_map"])
    assert sorted(s["day"] for s in world["daily_summaries"]) == sorted(
        s["day"] for s in truth["daily_summaries"]
    )


def test_deltas_rebuild_the_exact_state(tmp_path: Path) -> None:
    async def scenario() -> None:
        runtime = _runtime(tmp_path)
        spectator = Spectator()
        await runtime.ws_manager.connect(spectator)
        await _drain()
        for _ in range(320):
            await runtime.run_tick()
            await _drain()
            _assert_in_sync(runtime, spectator)
        updates = [m["payload"] for m in spectator.messages if m["type"] == "tick_update"]
        assert len(updates) == 320
        assert not any("society" in u for u in updates[:1])
        assert sum("society" in u for u in updates) < 320
        assert not any("villagers_full" in u for u in updates)
        await runtime.ws_manager.close_all()

    asyncio.run(scenario())


def test_changed_villager_set_and_nulls_are_sent(tmp_path: Path) -> None:
    async def scenario() -> None:
        runtime = _runtime(tmp_path)
        spectator = Spectator()
        await runtime.ws_manager.connect(spectator)
        await _drain()
        villagers = runtime.engine.state.villagers
        villagers[0].partner_id = villagers[1].id
        await runtime.broadcast_tick_update([])
        villagers[0].partner_id = None
        await runtime.broadcast_tick_update([])
        await _drain()
        assert spectator.messages[-1]["payload"]["villagers"] == [
            {"id": villagers[0].id, "partner_id": None}
        ]
        villagers.reverse()
        await runtime.broadcast_tick_update([])
        await _drain()
        assert spectator.messages[-1]["payload"]["villagers_full"] is True
        _assert_in_sync(runtime, spectator)
        await runtime.ws_manager.close_all()

    asyncio.run(scenario())


def test_a_value_that_returns_after_someone_joins_reaches_them(tmp_path: Path) -> None:
    """A→B→A: la base difundida es A, el snapshot sale en B y el mundo vuelve a A."""

    async def scenario() -> None:
        runtime = _runtime(tmp_path)
        first, late = Spectator(), Spectator()
        await runtime.ws_manager.connect(first)
        await _drain()
        environment = runtime.engine.state.environment
        environment.active_banner = "A"
        await runtime.broadcast_tick_update([])
        environment.active_banner = "B"
        await runtime.ws_manager.connect(late)
        await _drain()
        assert late.world["environment"]["active_banner"] == "B"
        environment.active_banner = "A"
        await runtime.broadcast_tick_update([])
        await _drain()
        for spectator in (first, late):
            _assert_in_sync(runtime, spectator)
        await runtime.ws_manager.close_all()

    asyncio.run(scenario())


def test_metrics_seen_outside_the_deltas_are_sent_again(tmp_path: Path) -> None:
    async def scenario() -> None:
        runtime = _runtime(tmp_path)
        spectator = Spectator()
        await runtime.ws_manager.connect(spectator)
        await _drain()
        await runtime.broadcast_tick_update([])
        await runtime.handle_control("set_speed", speed=2.0)
        await runtime.broadcast_tick_update([])
        await _drain()
        assert "inference_metrics" in spectator.messages[-1]["payload"]
        await runtime.ws_manager.close_all()

    asyncio.run(scenario())


def test_no_delta_before_the_snapshot_and_pause_or_load_stay_coherent(tmp_path: Path) -> None:
    async def scenario() -> None:
        runtime = _runtime(tmp_path)
        early = Spectator()
        await runtime.ws_manager.connect(early)
        await runtime.run_tick()  # antes de que su emisor haya llegado a arrancar
        await _drain()
        assert early.types[0] == "world_snapshot"
        slot = runtime.create_save("antes")

        for _ in range(5):
            await runtime.run_tick()
        await runtime.handle_control("pause")
        paused = Spectator()
        await runtime.ws_manager.connect(paused)
        await _drain()
        assert paused.world["clock"]["paused"] is True
        _assert_in_sync(runtime, early)

        await runtime.load_save(slot.id)
        await _drain()
        await runtime.handle_control("resume")
        await runtime.run_tick()
        await _drain()
        for spectator in (early, paused):
            assert spectator.types.count("world_snapshot") == 2
            _assert_in_sync(runtime, spectator)
        await runtime.ws_manager.close_all()

    asyncio.run(scenario())


def test_a_client_that_does_not_read_delays_nobody_and_resyncs(tmp_path: Path) -> None:
    async def scenario() -> None:
        runtime = _runtime(tmp_path)
        fast, stuck = Spectator(), Spectator(reading=False)
        await runtime.ws_manager.connect(fast)
        slow_client = await runtime.ws_manager.connect(stuck)
        await _drain()
        for _ in range(40):
            await asyncio.wait_for(runtime.run_tick(), 1.0)
            await _drain()
            assert len(slow_client.queue) <= ws_module.QUEUE_LIMIT
        assert fast.types.count("tick_update") >= 40
        _assert_in_sync(runtime, fast)
        assert not stuck.messages

        stuck.gate.set()
        await _drain()
        # Lo que estaba en vuelo y, detrás, un mundo nuevo en lugar de los deltas perdidos
        assert stuck.types[0] == "world_snapshot"
        assert stuck.types.count("world_snapshot") == 2
        assert len(stuck.messages) <= ws_module.QUEUE_LIMIT + 2
        await runtime.run_tick()
        await _drain()
        _assert_in_sync(runtime, stuck)
        await runtime.ws_manager.close_all()

    asyncio.run(scenario())


def test_a_send_that_hangs_closes_the_client(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ws_module, "SEND_TIMEOUT_SECONDS", 0.05)

    async def scenario() -> None:
        runtime = _runtime(tmp_path)
        stuck = Spectator(reading=False)
        client = await runtime.ws_manager.connect(stuck)
        await asyncio.wait_for(client.sender, 1.0)
        assert stuck.closed is not None
        assert runtime.ws_manager.connection_count == 0
        assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(scenario())


def test_nothing_is_serialised_without_spectators(tmp_path: Path, monkeypatch) -> None:
    async def scenario() -> None:
        runtime = _runtime(tmp_path)
        with monkeypatch.context() as patch:
            patch.setattr(runtime, "_delta", lambda *args: pytest.fail("no hay nadie mirando"))
            for _ in range(5):
                await runtime.run_tick()
        spectator = Spectator()
        await runtime.ws_manager.connect(spectator)
        await _drain()
        _assert_in_sync(runtime, spectator)
        await runtime.run_tick()
        await _drain()
        _assert_in_sync(runtime, spectator)
        await runtime.ws_manager.close_all()
        assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(scenario())


def test_snapshot_requests_are_rate_limited(tmp_path: Path) -> None:
    async def scenario() -> None:
        runtime = _runtime(tmp_path)
        spectator = Spectator()
        client = await runtime.ws_manager.connect(spectator)
        await _drain()
        for _ in range(20):
            runtime.ws_manager.request_snapshot(client)
            await _drain()
        assert spectator.types == ["world_snapshot"] * 2
        client.last_snapshot_request -= ws_module.SNAPSHOT_REQUEST_INTERVAL_SECONDS
        runtime.ws_manager.request_snapshot(client)
        await _drain()
        assert spectator.types == ["world_snapshot"] * 3
        await runtime.ws_manager.close_all()

    asyncio.run(scenario())


def test_spectator_limit_malformed_messages_and_no_orphan_tasks(tmp_path: Path) -> None:
    settings = Settings(
        database_path=str(tmp_path / "limit.db"), inference_mode="demo", max_spectators=1
    )
    app = create_app(settings, start_background_loop=False)

    async def socket_tasks() -> list[str]:
        await asyncio.sleep(0.05)
        return [t.get_name() for t in asyncio.all_tasks() if t.get_name().startswith("aldea-ws")]

    with TestClient(app) as client:
        with client.websocket_connect("/ws") as first:
            assert first.receive_json()["type"] == "world_snapshot"
            with client.websocket_connect("/ws") as second:
                with pytest.raises(WebSocketDisconnect) as refused:
                    second.receive_json()
                assert refused.value.code == 1013
            for garbage in ("{roto", "[1]", '"x"', "[" * 100_000, '{"type": []}'):
                first.send_text(garbage)
            first.send_bytes(b"\x00")
            first.send_json({"type": "ping"})
            assert first.receive_json()["payload"] == {"action": "pong"}
        assert client.portal.call(socket_tasks) == []
        assert app.state.runtime.ws_manager.connection_count == 0
        with client.websocket_connect("/ws") as again:
            assert again.receive_json()["type"] == "world_snapshot"
