"""Repositorio SQLite con transacciones para guardar y recuperar el mundo."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.schemas import (
    ActiveAction,
    Animal,
    DailySummary,
    EnvironmentState,
    InferenceMetrics,
    Memory,
    PoliticsState,
    Relationship,
    ResourceType,
    SocietyState,
    Villager,
    WorldClock,
    WorldEvent,
    WorldMap,
    WorldState,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


_MEMORY_EXTRA = {"kind", "about_id", "valence", "source_id", "origin_id"}


def _memory_extra(mem: Memory) -> str:
    return mem.model_dump_json(include=_MEMORY_EXTRA)


class WorldRepository:
    """Gestiona la persistencia en SQLite del estado completo del mundo."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def initialize(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS world_meta (
                    world_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    seed INTEGER NOT NULL,
                    clock_json TEXT NOT NULL,
                    world_map_json TEXT NOT NULL,
                    global_resources_json TEXT NOT NULL,
                    inference_metrics_json TEXT NOT NULL,
                    environment_json TEXT,
                    politics_json TEXT,
                    market_prices_json TEXT,
                    society_json TEXT,
                    animals_json TEXT,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS villagers (
                    id TEXT PRIMARY KEY,
                    data_json TEXT NOT NULL,
                    inventory_json TEXT NOT NULL,
                    current_action_json TEXT,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS relationships (
                    villager_id TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    affinity REAL NOT NULL,
                    trust REAL NOT NULL,
                    interactions_count INTEGER NOT NULL,
                    last_interaction_tick INTEGER NOT NULL,
                    summary TEXT NOT NULL,
                    PRIMARY KEY (villager_id, target_id)
                );

                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    tick INTEGER NOT NULL,
                    day INTEGER NOT NULL,
                    time_str TEXT NOT NULL,
                    participants_json TEXT NOT NULL,
                    importance INTEGER NOT NULL,
                    description TEXT NOT NULL,
                    is_private INTEGER NOT NULL DEFAULT 0,
                    extra_json TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_memories_owner_tick
                    ON memories (owner_id, tick DESC);

                CREATE TABLE IF NOT EXISTS world_events (
                    id TEXT PRIMARY KEY,
                    tick INTEGER NOT NULL,
                    day INTEGER NOT NULL,
                    time_str TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    actor_id TEXT,
                    target_id TEXT,
                    description TEXT NOT NULL,
                    speech TEXT,
                    metadata_json TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_world_events_tick
                    ON world_events (tick DESC);

                CREATE TABLE IF NOT EXISTS daily_summaries (
                    day INTEGER PRIMARY KEY,
                    tick INTEGER NOT NULL,
                    headline TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    highlights_json TEXT NOT NULL,
                    stats_json TEXT NOT NULL,
                    source TEXT NOT NULL
                );
                """
            )
            # Migración segura para bases de datos anteriores sin columnas de Fase 2/3
            cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(world_meta)").fetchall()
            }
            if "environment_json" not in cols:
                conn.execute("ALTER TABLE world_meta ADD COLUMN environment_json TEXT")
            if "politics_json" not in cols:
                conn.execute("ALTER TABLE world_meta ADD COLUMN politics_json TEXT")
            if "market_prices_json" not in cols:
                conn.execute("ALTER TABLE world_meta ADD COLUMN market_prices_json TEXT")
            if "society_json" not in cols:
                conn.execute("ALTER TABLE world_meta ADD COLUMN society_json TEXT")
            if "animals_json" not in cols:
                conn.execute("ALTER TABLE world_meta ADD COLUMN animals_json TEXT")
            mem_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(memories)").fetchall()
            }
            if "extra_json" not in mem_cols:
                conn.execute("ALTER TABLE memories ADD COLUMN extra_json TEXT")

    def has_saved_world(self) -> bool:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM world_meta").fetchone()
            return bool(row and row["cnt"] > 0)

    def clear_world(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM world_meta")
            conn.execute("DELETE FROM villagers")
            conn.execute("DELETE FROM relationships")
            conn.execute("DELETE FROM memories")
            conn.execute("DELETE FROM world_events")
            conn.execute("DELETE FROM daily_summaries")

    def save_world(
        self,
        state: WorldState,
        relationships: dict[tuple[str, str], Relationship],
        memories: dict[str, list[Memory]],
        events: list[WorldEvent],
    ) -> None:
        """Guarda el estado completo del mundo en una única transacción atómica."""
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO world_meta (
                    world_id, name, seed, clock_json, world_map_json,
                    global_resources_json, inference_metrics_json, environment_json,
                    politics_json, market_prices_json, society_json, animals_json, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(world_id) DO UPDATE SET
                    name = excluded.name,
                    seed = excluded.seed,
                    clock_json = excluded.clock_json,
                    world_map_json = excluded.world_map_json,
                    global_resources_json = excluded.global_resources_json,
                    inference_metrics_json = excluded.inference_metrics_json,
                    environment_json = excluded.environment_json,
                    politics_json = excluded.politics_json,
                    market_prices_json = excluded.market_prices_json,
                    society_json = excluded.society_json,
                    animals_json = excluded.animals_json,
                    updated_at = excluded.updated_at
                """,
                (
                    state.world_id,
                    state.name,
                    state.seed,
                    state.clock.model_dump_json(),
                    state.world_map.model_dump_json(),
                    json.dumps(state.global_resources),
                    state.inference_metrics.model_dump_json(),
                    state.environment.model_dump_json(),
                    state.politics.model_dump_json(),
                    json.dumps(state.market_prices),
                    state.society.model_dump_json(),
                    json.dumps([a.model_dump() for a in state.animals]),
                    now,
                ),
            )

            for v in state.villagers:
                conn.execute(
                    """
                    INSERT INTO villagers (id, data_json, inventory_json, current_action_json, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        data_json = excluded.data_json,
                        inventory_json = excluded.inventory_json,
                        current_action_json = excluded.current_action_json,
                        updated_at = excluded.updated_at
                    """,
                    (
                        v.id,
                        v.model_dump_json(),
                        json.dumps(v.inventory),
                        v.current_action.model_dump_json() if v.current_action else None,
                        now,
                    ),
                )

            for rel in relationships.values():
                conn.execute(
                    """
                    INSERT INTO relationships (
                        villager_id, target_id, affinity, trust,
                        interactions_count, last_interaction_tick, summary
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(villager_id, target_id) DO UPDATE SET
                        affinity = excluded.affinity,
                        trust = excluded.trust,
                        interactions_count = excluded.interactions_count,
                        last_interaction_tick = excluded.last_interaction_tick,
                        summary = excluded.summary
                    """,
                    (
                        rel.villager_id,
                        rel.target_id,
                        rel.affinity,
                        rel.trust,
                        rel.interactions_count,
                        rel.last_interaction_tick,
                        rel.summary,
                    ),
                )

            for owner_memories in memories.values():
                for mem in owner_memories:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO memories (
                            id, owner_id, tick, day, time_str,
                            participants_json, importance, description, is_private, extra_json
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            mem.id,
                            mem.owner_id,
                            mem.tick,
                            mem.day,
                            mem.time_str,
                            json.dumps(mem.participants),
                            mem.importance,
                            mem.description,
                            1 if mem.is_private else 0,
                            _memory_extra(mem),
                        ),
                    )

            for ev in events:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO world_events (
                        id, tick, day, time_str, event_type,
                        actor_id, target_id, description, speech, metadata_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ev.id,
                        ev.tick,
                        ev.day,
                        ev.time_str,
                        ev.event_type,
                        ev.actor_id,
                        ev.target_id,
                        ev.description,
                        ev.speech,
                        json.dumps(ev.metadata),
                    ),
                )

            for ds in state.daily_summaries:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO daily_summaries (
                        day, tick, headline, summary, highlights_json, stats_json, source
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ds.day,
                        ds.tick,
                        ds.headline,
                        ds.summary,
                        json.dumps(ds.highlights),
                        json.dumps(ds.stats),
                        ds.source,
                    ),
                )

    def save_daily_summary(self, summary: DailySummary) -> None:
        """Inserta o actualiza el resumen de un día concreto en SQLite."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO daily_summaries (
                    day, tick, headline, summary, highlights_json, stats_json, source
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    summary.day,
                    summary.tick,
                    summary.headline,
                    summary.summary,
                    json.dumps(summary.highlights),
                    json.dumps(summary.stats),
                    summary.source,
                ),
            )

    def forget_before(self, day: int, keep_memories: list[str]) -> None:
        """Borra sucesos, crónicas y recuerdos anteriores a un día, menos los indicados."""
        with self._connect() as conn:
            conn.execute("DELETE FROM world_events WHERE day < ?", (day,))
            conn.execute("DELETE FROM daily_summaries WHERE day < ?", (day,))
            conn.execute(
                "DELETE FROM memories WHERE day < ? "
                "AND id NOT IN (SELECT value FROM json_each(?))",
                (day, json.dumps(keep_memories)),
            )

    def load_events_for_day(self, day: int) -> list[WorldEvent]:
        """Recupera los eventos almacenados para un día específico."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM world_events WHERE day = ? ORDER BY tick ASC, rowid ASC",
                (day,),
            ).fetchall()
            return [
                WorldEvent(
                    id=row["id"],
                    tick=row["tick"],
                    day=row["day"],
                    time_str=row["time_str"],
                    event_type=row["event_type"],
                    actor_id=row["actor_id"],
                    target_id=row["target_id"],
                    description=row["description"],
                    speech=row["speech"],
                    metadata=json.loads(row["metadata_json"]),
                )
                for row in rows
            ]

    def record_trade_transaction(
        self,
        villager_a: Villager,
        villager_b: Villager,
        rel_ab: Relationship,
        rel_ba: Relationship,
        mem_a: Memory,
        mem_b: Memory,
        event: WorldEvent,
    ) -> None:
        """Persiste un intercambio entre dos habitantes en una única transacción SQLite."""
        now = _utc_now_iso()
        with self._connect() as conn:
            for v in (villager_a, villager_b):
                conn.execute(
                    """
                    INSERT INTO villagers (id, data_json, inventory_json, current_action_json, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        data_json = excluded.data_json,
                        inventory_json = excluded.inventory_json,
                        current_action_json = excluded.current_action_json,
                        updated_at = excluded.updated_at
                    """,
                    (
                        v.id,
                        v.model_dump_json(),
                        json.dumps(v.inventory),
                        v.current_action.model_dump_json() if v.current_action else None,
                        now,
                    ),
                )

            for rel in (rel_ab, rel_ba):
                conn.execute(
                    """
                    INSERT INTO relationships (
                        villager_id, target_id, affinity, trust,
                        interactions_count, last_interaction_tick, summary
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(villager_id, target_id) DO UPDATE SET
                        affinity = excluded.affinity,
                        trust = excluded.trust,
                        interactions_count = excluded.interactions_count,
                        last_interaction_tick = excluded.last_interaction_tick,
                        summary = excluded.summary
                    """,
                    (
                        rel.villager_id,
                        rel.target_id,
                        rel.affinity,
                        rel.trust,
                        rel.interactions_count,
                        rel.last_interaction_tick,
                        rel.summary,
                    ),
                )

            for mem in (mem_a, mem_b):
                conn.execute(
                    """
                    INSERT OR IGNORE INTO memories (
                        id, owner_id, tick, day, time_str,
                        participants_json, importance, description, is_private, extra_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        mem.id,
                        mem.owner_id,
                        mem.tick,
                        mem.day,
                        mem.time_str,
                        json.dumps(mem.participants),
                        mem.importance,
                        mem.description,
                        1 if mem.is_private else 0,
                        _memory_extra(mem),
                    ),
                )

            conn.execute(
                """
                INSERT OR IGNORE INTO world_events (
                    id, tick, day, time_str, event_type,
                    actor_id, target_id, description, speech, metadata_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.id,
                    event.tick,
                    event.day,
                    event.time_str,
                    event.event_type,
                    event.actor_id,
                    event.target_id,
                    event.description,
                    event.speech,
                    json.dumps(event.metadata),
                ),
            )

    def load_world(
        self,
        max_recent_events: int = 100,
    ) -> tuple[
        WorldState,
        dict[tuple[str, str], Relationship],
        dict[str, list[Memory]],
        list[WorldEvent],
    ] | None:
        """Recupera el estado completo del mundo desde SQLite."""
        with self._connect() as conn:
            meta = conn.execute("SELECT * FROM world_meta LIMIT 1").fetchone()
            if meta is None:
                return None

            clock = WorldClock.model_validate_json(meta["clock_json"])
            world_map = WorldMap.model_validate_json(meta["world_map_json"])
            raw_global = json.loads(meta["global_resources_json"])
            global_resources: dict[ResourceType, int] = {
                k: int(v) for k, v in raw_global.items()
            }
            metrics = InferenceMetrics.model_validate_json(
                meta["inference_metrics_json"]
            )
            metrics.pending_decisions = 0
            raw_env = meta["environment_json"] if "environment_json" in meta.keys() else None
            environment = (
                EnvironmentState.model_validate_json(raw_env)
                if raw_env
                else EnvironmentState()
            )
            raw_pol = meta["politics_json"] if "politics_json" in meta.keys() else None
            politics = (
                PoliticsState.model_validate_json(raw_pol)
                if raw_pol
                else PoliticsState()
            )
            raw_prices = (
                meta["market_prices_json"] if "market_prices_json" in meta.keys() else None
            )
            market_prices = (
                {k: int(v) for k, v in json.loads(raw_prices).items()}
                if raw_prices
                else {
                    "food": 3,
                    "wood": 2,
                    "stone": 3,
                    "herbs": 3,
                    "craft": 5,
                    "bread": 5,
                    "remedy": 6,
                    "tools": 8,
                    "weapons": 10,
                }
            )

            villager_rows = conn.execute(
                "SELECT * FROM villagers ORDER BY id ASC"
            ).fetchall()
            villagers: list[Villager] = []
            for row in villager_rows:
                v = Villager.model_validate_json(row["data_json"])
                v.inventory = {k: int(val) for k, val in json.loads(row["inventory_json"]).items()}
                if row["current_action_json"]:
                    v.current_action = ActiveAction.model_validate_json(
                        row["current_action_json"]
                    )
                else:
                    v.current_action = None
                # Al reiniciar el servidor, ninguna decisión de inferencia sigue en vuelo
                v.pending_decision = False
                villagers.append(v)

            rel_rows = conn.execute("SELECT * FROM relationships").fetchall()
            relationships: dict[tuple[str, str], Relationship] = {}
            for row in rel_rows:
                rel = Relationship(
                    villager_id=row["villager_id"],
                    target_id=row["target_id"],
                    affinity=row["affinity"],
                    trust=row["trust"],
                    interactions_count=row["interactions_count"],
                    last_interaction_tick=row["last_interaction_tick"],
                    summary=row["summary"],
                )
                relationships[(rel.villager_id, rel.target_id)] = rel

            mem_rows = conn.execute(
                "SELECT * FROM memories ORDER BY tick ASC, rowid ASC"
            ).fetchall()
            memories: dict[str, list[Memory]] = {v.id: [] for v in villagers}
            for row in mem_rows:
                mem = Memory(
                    id=row["id"],
                    owner_id=row["owner_id"],
                    tick=row["tick"],
                    day=row["day"],
                    time_str=row["time_str"],
                    participants=json.loads(row["participants_json"]),
                    importance=row["importance"],
                    description=row["description"],
                    is_private=bool(row["is_private"]),
                    **(json.loads(row["extra_json"]) if row["extra_json"] else {}),
                )
                memories.setdefault(mem.owner_id, []).append(mem)

            ev_rows = conn.execute(
                "SELECT * FROM world_events ORDER BY tick DESC, rowid DESC LIMIT ?",
                (max_recent_events,),
            ).fetchall()
            events = [
                WorldEvent(
                    id=row["id"],
                    tick=row["tick"],
                    day=row["day"],
                    time_str=row["time_str"],
                    event_type=row["event_type"],
                    actor_id=row["actor_id"],
                    target_id=row["target_id"],
                    description=row["description"],
                    speech=row["speech"],
                    metadata=json.loads(row["metadata_json"]),
                )
                for row in reversed(ev_rows)
            ]

            ds_rows = conn.execute(
                "SELECT * FROM daily_summaries ORDER BY day DESC"
            ).fetchall()
            daily_summaries = [
                DailySummary(
                    day=row["day"],
                    tick=row["tick"],
                    headline=row["headline"],
                    summary=row["summary"],
                    highlights=json.loads(row["highlights_json"]),
                    stats=json.loads(row["stats_json"]),
                    source=row["source"],
                )
                for row in ds_rows
            ]

            state = WorldState(
                world_id=meta["world_id"],
                # El nombre es fijo: las partidas antiguas traían otro
                name="Aldea Aether",
                seed=meta["seed"],
                clock=clock,
                world_map=world_map,
                villagers=villagers,
                # Las partidas anteriores no tenían fauna
                animals=[
                    Animal.model_validate(a)
                    for a in json.loads(meta["animals_json"] or "[]")
                ],
                global_resources=global_resources,
                market_prices=market_prices,
                environment=environment,
                politics=politics,
                society=(
                    SocietyState.model_validate_json(meta["society_json"])
                    if meta["society_json"]
                    else SocietyState()
                ),
                recent_events=events,
                daily_summaries=daily_summaries,
                inference_metrics=metrics,
            )
            return state, relationships, memories, events
