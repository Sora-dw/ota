from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from .models import AgentRunRecord


class SQLiteAgentRepository:
    """Small durable repository for interview-demo agent runs and traces."""

    def __init__(self, database: str | Path = "ota_agent.db") -> None:
        self.database = str(database)
        if self.database != ":memory:":
            Path(self.database).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(self.database, check_same_thread=False)
        self._connection.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_runs (
                id TEXT PRIMARY KEY,
                payload TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        self._connection.commit()

    def save(self, run: AgentRunRecord) -> AgentRunRecord:
        payload = run.model_dump_json()
        with self._lock:
            self._connection.execute(
                """
                INSERT INTO agent_runs (id, payload, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    payload = excluded.payload,
                    updated_at = excluded.updated_at
                """,
                (run.id, payload, run.updated_at.isoformat()),
            )
            self._connection.commit()
        return run

    def get(self, run_id: str) -> AgentRunRecord | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT payload FROM agent_runs WHERE id = ?", (run_id,)
            ).fetchone()
        if row is None:
            return None
        return AgentRunRecord.model_validate_json(row[0])

    def list(self, limit: int = 50) -> list[AgentRunRecord]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT payload FROM agent_runs ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [AgentRunRecord.model_validate_json(row[0]) for row in rows]

    def close(self) -> None:
        with self._lock:
            try:
                self._connection.close()
            except sqlite3.ProgrammingError:
                pass

    def __del__(self) -> None:
        self.close()
