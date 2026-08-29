from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class MoveDatabase:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        with self._connection:
            self._connection.execute("PRAGMA journal_mode=WAL")
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS moved_files (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_path TEXT NOT NULL,
                    destination_path TEXT NOT NULL,
                    file_name TEXT NOT NULL,
                    size INTEGER NOT NULL,
                    moved_at TEXT NOT NULL
                )
                """
            )

    def record_move(self, source: Path, destination: Path, size: int) -> None:
        moved_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO moved_files
                    (source_path, destination_path, file_name, size, moved_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (str(source), str(destination), destination.name, size, moved_at),
            )

    def summary(self) -> dict[str, int]:
        with self._lock:
            row = self._connection.execute(
                "SELECT COUNT(*) AS count, COALESCE(SUM(size), 0) AS bytes FROM moved_files"
            ).fetchone()
        return {"moved_count": int(row["count"]), "moved_bytes": int(row["bytes"])}

    def recent(self, limit: int = 30) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT id, source_path, destination_path, file_name, size, moved_at
                FROM moved_files ORDER BY id DESC LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def close(self) -> None:
        with self._lock:
            self._connection.close()
