"""Gestión atómica de partidas guardadas (save files) usando sqlite3.Connection.backup()."""

from __future__ import annotations

import re
import sqlite3
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.schemas import SaveSlot, WorldState

_SAVE_ID_RE = re.compile(r"^[a-z0-9_-]{1,80}$")


def _validate_save_id(save_id: str) -> str:
    if not _SAVE_ID_RE.match(save_id):
        raise ValueError(f"Identificador de partida inválido: {save_id!r}")
    return save_id


def _slugify(name: str) -> str:
    normalized = (
        unicodedata.normalize("NFKD", name)
        .encode("ascii", "ignore")
        .decode("ascii")
        .lower()
    )
    slug = re.sub(r"[^a-z0-9]+", "-", normalized).strip("-")
    return slug[:32] or "partida"


def _sqlite_backup(source_path: Path, target_path: Path) -> None:
    """Copia atómicamente una base SQLite respetando modo WAL."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect(str(source_path), timeout=10.0)
    try:
        dst_conn = sqlite3.connect(str(target_path), timeout=10.0)
        try:
            src_conn.backup(dst_conn)
            dst_conn.commit()
        finally:
            dst_conn.close()
    finally:
        src_conn.close()


class SaveManager:
    """Administra slots de partidas guardadas en data/saves/."""

    def __init__(
        self,
        db_path: str | Path,
        saves_dir: str | Path | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.saves_dir = (
            Path(saves_dir) if saves_dir is not None else self.db_path.parent / "saves"
        )
        self.saves_dir.mkdir(parents=True, exist_ok=True)

    def _slot_paths(self, save_id: str) -> tuple[Path, Path]:
        safe_id = _validate_save_id(save_id)
        return (
            self.saves_dir / f"{safe_id}.db",
            self.saves_dir / f"{safe_id}.json",
        )

    def list_saves(self) -> list[SaveSlot]:
        """Devuelve todas las partidas guardadas válidas ordenadas de más reciente a más antigua."""
        self.saves_dir.mkdir(parents=True, exist_ok=True)
        slots: list[SaveSlot] = []
        for meta_path in self.saves_dir.glob("*.json"):
            save_id = meta_path.stem
            if not _SAVE_ID_RE.match(save_id):
                continue
            db_file = self.saves_dir / f"{save_id}.db"
            if not db_file.exists():
                continue
            try:
                slot = SaveSlot.model_validate_json(meta_path.read_text(encoding="utf-8"))
                slot.size_bytes = db_file.stat().st_size
                slots.append(slot)
            except Exception:
                continue
        slots.sort(key=lambda s: s.saved_at, reverse=True)
        return slots

    def create_save(self, name: str, world_state: WorldState) -> SaveSlot:
        """Crea una copia atómica de la base SQLite activa con metadatos."""
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("El nombre de la partida no puede estar vacío.")

        now = datetime.now(timezone.utc)
        stamp = now.strftime("%Y%m%d-%H%M%S")
        save_id = f"{_slugify(clean_name)}_{stamp}_{uuid.uuid4().hex[:6]}"
        save_db, save_meta = self._slot_paths(save_id)

        _sqlite_backup(self.db_path, save_db)

        slot = SaveSlot(
            id=save_id,
            name=clean_name,
            world_name=world_state.name,
            seed=world_state.seed,
            day=world_state.clock.day,
            time_str=world_state.clock.time_str,
            tick=world_state.clock.tick,
            population=len(world_state.villagers),
            saved_at=now.isoformat(),
            size_bytes=save_db.stat().st_size,
        )
        tmp_meta = self.saves_dir / f"{save_id}.json.tmp"
        tmp_meta.write_text(slot.model_dump_json(indent=2), encoding="utf-8")
        tmp_meta.replace(save_meta)
        return slot

    def load_save(self, save_id: str) -> bool:
        """Restaura atómicamente data/world.db desde un slot guardado."""
        save_db, _ = self._slot_paths(save_id)
        if not save_db.exists():
            return False
        _sqlite_backup(save_db, self.db_path)
        return True

    def delete_save(self, save_id: str) -> bool:
        """Elimina los archivos .db y .json de una partida guardada."""
        save_db, save_meta = self._slot_paths(save_id)
        existed = False
        for path in (
            save_db,
            save_meta,
            Path(f"{save_db}-wal"),
            Path(f"{save_db}-shm"),
        ):
            if path.exists():
                path.unlink()
                existed = True
        return existed
