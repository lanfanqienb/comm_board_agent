"""SQLite snapshot and append-only event history for one local Agent project."""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from comm_board_agent.models import ProjectState
from comm_board_agent.requirements.models import UsbUartRequirements


class ProjectStore:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.database = self.root / "agent.sqlite3"
        with self._connect() as connection:
            connection.execute("CREATE TABLE IF NOT EXISTS projects (project_id TEXT PRIMARY KEY, snapshot TEXT NOT NULL)")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "project_id TEXT NOT NULL, recorded_at TEXT NOT NULL, event_type TEXT NOT NULL, payload TEXT NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS requirements (project_id TEXT PRIMARY KEY, snapshot TEXT NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS requirement_events (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "project_id TEXT NOT NULL, recorded_at TEXT NOT NULL, event_type TEXT NOT NULL, payload TEXT NOT NULL)"
            )

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.database)

    @staticmethod
    def _encode(value: Any) -> str:
        encoded = json.dumps(value, ensure_ascii=False, default=str)
        # The SDK key is never included in requests or tool arguments, but also
        # redact accidental copies of the configured value in user text.
        secret = os.getenv("OPENAI_API_KEY")
        return encoded.replace(secret, "[REDACTED_API_KEY]") if secret else encoded

    def load(self, project_id: str) -> ProjectState:
        ProjectState(project_id=project_id)  # validate before using as a lookup key
        with self._connect() as connection:
            row = connection.execute("SELECT snapshot FROM projects WHERE project_id=?", (project_id,)).fetchone()
        return ProjectState.model_validate_json(row[0]) if row else ProjectState(project_id=project_id)

    def save(self, state: ProjectState, event_type: str, payload: dict[str, Any]) -> None:
        snapshot = self._encode(state.model_dump(mode="json"))
        event = self._encode(payload)
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO projects(project_id,snapshot) VALUES (?,?) "
                "ON CONFLICT(project_id) DO UPDATE SET snapshot=excluded.snapshot",
                (state.project_id, snapshot),
            )
            connection.execute(
                "INSERT INTO events(project_id,recorded_at,event_type,payload) VALUES (?,?,?,?)",
                (state.project_id, datetime.now(timezone.utc).isoformat(), event_type, event),
            )

    def events(self, project_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id,recorded_at,event_type,payload FROM events WHERE project_id=? ORDER BY id", (project_id,)
            ).fetchall()
        return [dict(id=row[0], recorded_at=row[1], event_type=row[2], payload=json.loads(row[3])) for row in rows]

    def load_requirements(self, project_id: str) -> UsbUartRequirements:
        UsbUartRequirements(project_id=project_id)
        with self._connect() as connection:
            row = connection.execute("SELECT snapshot FROM requirements WHERE project_id=?", (project_id,)).fetchone()
        return UsbUartRequirements.model_validate_json(row[0]) if row else UsbUartRequirements(project_id=project_id)

    def save_requirements(self, snapshot: UsbUartRequirements, event_type: str, payload: dict[str, Any]) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO requirements(project_id,snapshot) VALUES (?,?) "
                "ON CONFLICT(project_id) DO UPDATE SET snapshot=excluded.snapshot",
                (snapshot.project_id, self._encode(snapshot.model_dump(mode="json"))),
            )
            connection.execute(
                "INSERT INTO requirement_events(project_id,recorded_at,event_type,payload) VALUES (?,?,?,?)",
                (snapshot.project_id, datetime.now(timezone.utc).isoformat(), event_type, self._encode(payload)),
            )

    def requirement_events(self, project_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id,recorded_at,event_type,payload FROM requirement_events WHERE project_id=? ORDER BY id", (project_id,)
            ).fetchall()
        return [dict(id=row[0], recorded_at=row[1], event_type=row[2], payload=json.loads(row[3])) for row in rows]
