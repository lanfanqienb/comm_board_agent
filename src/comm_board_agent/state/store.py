"""SQLite snapshot and append-only event history for one local Agent project."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from comm_board_agent.models import ProjectState
from comm_board_agent.requirements.analysis import (
    RequirementAnalysisError, build_revision, canonical_json, content_projection, no_change_details,
    proposal_digest, resolve_sources, verify_revision,
)
from comm_board_agent.requirements.models import RequirementAnalysisProposal, RequirementInput, UsbUartRequirements
from comm_board_agent.requirements.answers import build_answer_revision, question_digest
from comm_board_agent.requirements.criteria import criterion_provenance
from comm_board_agent.requirements.candidates import prepare_candidates, verify_candidate
from comm_board_agent.requirements.annotations import annotation_provenance
from comm_board_agent.requirements.precheck import evaluate as evaluate_precheck, sync_questions as sync_precheck_questions
from comm_board_agent.requirements.reviews import ManualReviewRequest


# Child rows must be removed before the revisions and inputs they refer to.
# Only these application-owned tables can participate in a whole-project delete.
PROJECT_TABLES = (
    "requirement_analysis_recoveries", "requirement_analysis_failures",
    "requirement_input_processing", "requirement_candidate_assumptions",
    "requirement_manual_reviews", "requirement_confirmations", "requirement_previews",
    "requirement_calculations", "requirement_revisions", "requirement_inputs",
    "requirement_events", "requirements", "events", "projects",
)


class ProjectStore:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.database = self.root / "agent.sqlite3"
        with self._connect(foreign_keys=False) as connection:
            # Schema changes, data copy and restored guards are one transaction;
            # concurrent constructors cannot race a partially migrated table.
            connection.execute("BEGIN IMMEDIATE")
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
            connection.execute(
                "CREATE TABLE IF NOT EXISTS requirement_inputs ("
                "input_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, task_id TEXT NOT NULL, "
                "client_message_id TEXT NOT NULL, raw_text TEXT NOT NULL, received_at TEXT NOT NULL, "
                "actor TEXT NOT NULL CHECK(actor='user'), content_hash TEXT NOT NULL, "
                "UNIQUE(project_id,client_message_id))"
            )
            connection.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS requirement_inputs_project_id "
                "ON requirement_inputs(project_id,input_id)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS requirement_revisions ("
                "revision_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, revision_no INTEGER NOT NULL CHECK(revision_no>=1), "
                "parent_revision_id TEXT REFERENCES requirement_revisions(revision_id), snapshot TEXT NOT NULL, "
                "UNIQUE(project_id,revision_no), UNIQUE(project_id,revision_id))"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS requirement_calculations ("
                "calculation_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, record_digest TEXT NOT NULL, "
                "snapshot TEXT NOT NULL, UNIQUE(project_id,record_digest), UNIQUE(project_id,calculation_id))"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS requirement_previews ("
                "preview_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, actor_id TEXT NOT NULL, "
                "revision_id TEXT NOT NULL, snapshot TEXT NOT NULL, "
                "FOREIGN KEY(project_id,revision_id) REFERENCES requirement_revisions(project_id,revision_id))"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS requirement_confirmations ("
                "confirmation_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, actor_id TEXT NOT NULL, "
                "action_id TEXT NOT NULL, revision_id TEXT NOT NULL, snapshot TEXT NOT NULL, "
                "UNIQUE(project_id,actor_id,action_id), "
                "FOREIGN KEY(project_id,revision_id) REFERENCES requirement_revisions(project_id,revision_id))"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS requirement_manual_reviews ("
                "review_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, reviewer_id TEXT NOT NULL, "
                "action_id TEXT NOT NULL, revision_id TEXT NOT NULL, snapshot TEXT NOT NULL, "
                "UNIQUE(project_id,reviewer_id,action_id), "
                "FOREIGN KEY(project_id,revision_id) REFERENCES requirement_revisions(project_id,revision_id))"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS requirement_candidate_assumptions ("
                "candidate_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, input_id TEXT NOT NULL, "
                "proposal_digest TEXT NOT NULL, candidate_digest TEXT NOT NULL, base_revision_id TEXT, "
                "accepted_revision_id TEXT NOT NULL, snapshot TEXT NOT NULL, "
                "UNIQUE(project_id,input_id,proposal_digest,candidate_digest), "
                "FOREIGN KEY(project_id,input_id) REFERENCES requirement_inputs(project_id,input_id), "
                "FOREIGN KEY(project_id,base_revision_id) REFERENCES requirement_revisions(project_id,revision_id), "
                "FOREIGN KEY(project_id,accepted_revision_id) REFERENCES requirement_revisions(project_id,revision_id))"
            )
            connection.execute(self._processing_table_sql("requirement_input_processing", if_not_exists=True))
            # Add metadata without rewriting immutable existing processing
            # records. Old rows are explicitly legacy, not asserted to have
            # passed the new current-input/content-change checks.
            processing_columns = {row[1] for row in connection.execute("PRAGMA table_info(requirement_input_processing)")}
            if "processing_type" not in processing_columns:
                connection.execute("ALTER TABLE requirement_input_processing ADD COLUMN processing_type TEXT NOT NULL DEFAULT 'legacy_analysis'")
            if "processing_details" not in processing_columns:
                connection.execute("ALTER TABLE requirement_input_processing ADD COLUMN processing_details TEXT")
            self._migrate_processing_revision(connection)
            connection.execute(
                "CREATE TABLE IF NOT EXISTS requirement_analysis_failures ("
                "error_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, input_id TEXT NOT NULL, "
                "proposal_digest TEXT NOT NULL, error_code TEXT NOT NULL, "
                "base_revision_id TEXT, reason TEXT NOT NULL, failed_at TEXT NOT NULL, "
                "UNIQUE(project_id,input_id,proposal_digest), UNIQUE(project_id,error_id,input_id), "
                "FOREIGN KEY(project_id,input_id) REFERENCES requirement_inputs(project_id,input_id), "
                "FOREIGN KEY(project_id,base_revision_id) REFERENCES requirement_revisions(project_id,revision_id))"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS requirement_analysis_recoveries ("
                "recovery_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, error_id TEXT NOT NULL UNIQUE, "
                "input_id TEXT NOT NULL, revision_id TEXT, successful_proposal_digest TEXT NOT NULL, recovered_at TEXT NOT NULL, "
                "FOREIGN KEY(project_id,error_id,input_id) REFERENCES requirement_analysis_failures(project_id,error_id,input_id), "
                "FOREIGN KEY(input_id) REFERENCES requirement_input_processing(input_id), "
                "FOREIGN KEY(project_id,revision_id) REFERENCES requirement_revisions(project_id,revision_id))"
            )
            self._migrate_analysis_failure_codes(connection)
            for table, name in (("requirement_inputs", "RequirementInput"),
                                ("requirement_revisions", "RequirementRevision"),
                                ("requirement_calculations", "CalculationRecord"),
                                ("requirement_previews", "RevisionPreview"),
                                ("requirement_confirmations", "Confirmation"),
                                ("requirement_manual_reviews", "ManualCompletenessReview"),
                                ("requirement_candidate_assumptions", "CandidateAssumption"),
                                ("requirement_input_processing", "InputProcessing"),
                                ("requirement_analysis_failures", "AnalysisFailure"),
                                ("requirement_analysis_recoveries", "AnalysisRecovery")):
                for operation in ("UPDATE", "DELETE"):
                    connection.execute(
                        f"CREATE TRIGGER IF NOT EXISTS {table}_no_{operation.lower()} "
                        f"BEFORE {operation} ON {table} BEGIN "
                        f"SELECT RAISE(ABORT, '{name} is append-only'); END"
                    )
            if connection.execute("PRAGMA foreign_key_check").fetchall():
                raise sqlite3.IntegrityError("Schema migration failed foreign-key validation")

    @staticmethod
    def _migrate_analysis_failure_codes(connection: sqlite3.Connection) -> None:
        saved = connection.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='requirement_analysis_failures'").fetchone()
        if not saved or "CHECK(error_code='invalid_source')" not in saved[0]:
            return
        # Rebuild both dependent append-only tables in the same schema
        # transaction. Legacy rows and rowids are preserved exactly.
        connection.execute(
            "CREATE TABLE requirement_analysis_failures_v2 ("
            "error_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, input_id TEXT NOT NULL, "
            "proposal_digest TEXT NOT NULL, error_code TEXT NOT NULL, base_revision_id TEXT, "
            "reason TEXT NOT NULL, failed_at TEXT NOT NULL, "
            "UNIQUE(project_id,input_id,proposal_digest), UNIQUE(project_id,error_id,input_id), "
            "FOREIGN KEY(project_id,input_id) REFERENCES requirement_inputs(project_id,input_id), "
            "FOREIGN KEY(project_id,base_revision_id) REFERENCES requirement_revisions(project_id,revision_id))")
        connection.execute(
            "CREATE TABLE requirement_analysis_recoveries_v2 ("
            "recovery_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, error_id TEXT NOT NULL UNIQUE, "
            "input_id TEXT NOT NULL, revision_id TEXT, successful_proposal_digest TEXT NOT NULL, recovered_at TEXT NOT NULL, "
            "FOREIGN KEY(project_id,error_id,input_id) REFERENCES requirement_analysis_failures_v2(project_id,error_id,input_id), "
            "FOREIGN KEY(input_id) REFERENCES requirement_input_processing(input_id), "
            "FOREIGN KEY(project_id,revision_id) REFERENCES requirement_revisions(project_id,revision_id))")
        connection.execute("INSERT INTO requirement_analysis_failures_v2 SELECT * FROM requirement_analysis_failures")
        connection.execute("INSERT INTO requirement_analysis_recoveries_v2 SELECT * FROM requirement_analysis_recoveries")
        connection.execute("DROP TABLE requirement_analysis_recoveries")
        connection.execute("DROP TABLE requirement_analysis_failures")
        connection.execute("ALTER TABLE requirement_analysis_failures_v2 RENAME TO requirement_analysis_failures")
        connection.execute("ALTER TABLE requirement_analysis_recoveries_v2 RENAME TO requirement_analysis_recoveries")

    @staticmethod
    def _processing_table_sql(table: str, *, if_not_exists: bool = False) -> str:
        # Identifiers are fixed internal names, never model/user arguments.
        return (
            f"CREATE TABLE {'IF NOT EXISTS ' if if_not_exists else ''}{table} ("
            "input_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, revision_id TEXT, "
            "proposal_digest TEXT NOT NULL, processed_at TEXT NOT NULL, "
            "processing_type TEXT NOT NULL DEFAULT 'legacy_analysis', processing_details TEXT, "
            "CHECK(revision_id IS NOT NULL OR processing_type='no_change'), "
            "FOREIGN KEY(project_id,input_id) REFERENCES requirement_inputs(project_id,input_id), "
            "FOREIGN KEY(project_id,revision_id) REFERENCES requirement_revisions(project_id,revision_id))"
        )

    @classmethod
    def _migrate_processing_revision(cls, connection: sqlite3.Connection) -> None:
        revision_column = next(row for row in connection.execute("PRAGMA table_info(requirement_input_processing)")
                               if row[1] == "revision_id")
        if not revision_column[3]:
            return
        # SQLite cannot drop NOT NULL in place. Copy all old values (including
        # rowids), retain existing indexes/triggers, then swap inside the schema
        # transaction. No original input, revision, audit or retry digest changes.
        guards = connection.execute(
            "SELECT sql FROM sqlite_master WHERE tbl_name='requirement_input_processing' "
            "AND type IN ('index','trigger') AND sql IS NOT NULL ORDER BY type,name"
        ).fetchall()
        connection.execute(cls._processing_table_sql("requirement_input_processing_nullable"))
        columns = "rowid,input_id,project_id,revision_id,proposal_digest,processed_at,processing_type,processing_details"
        connection.execute(f"INSERT INTO requirement_input_processing_nullable({columns}) "
                           f"SELECT {columns} FROM requirement_input_processing")
        connection.execute("DROP TABLE requirement_input_processing")
        connection.execute("ALTER TABLE requirement_input_processing_nullable RENAME TO requirement_input_processing")
        for (sql,) in guards:
            connection.execute(sql)
        if connection.execute("PRAGMA foreign_key_check(requirement_input_processing)").fetchall():
            raise sqlite3.IntegrityError("Processing migration failed foreign-key validation")

    @contextmanager
    def _connect(self, *, foreign_keys: bool = True) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.database)
        try:
            connection.execute("PRAGMA foreign_keys=" + ("ON" if foreign_keys else "OFF"))
            with connection:
                yield connection
        finally:
            connection.close()

    @staticmethod
    def _encode(value: Any) -> str:
        encoded = json.dumps(value, ensure_ascii=False, default=str)
        # The SDK key is never included in requests or tool arguments, but also
        # redact accidental copies of the configured value in user text.
        for key in ("OPENAI_API_KEY", "LCSC_AGENT_API_KEY"):
            secret = os.getenv(key)
            if secret:
                encoded = encoded.replace(secret, "[REDACTED_API_KEY]")
        return encoded

    def list_projects(self) -> list[tuple[str, str | None]]:
        """List IDs by recent activity, including historical and intake-only projects."""
        timestamps = {
            "events": "recorded_at", "requirement_events": "recorded_at",
            "requirement_inputs": "received_at", "requirement_input_processing": "processed_at",
            "requirement_analysis_failures": "failed_at", "requirement_analysis_recoveries": "recovered_at",
            "requirement_previews": "json_extract(snapshot, '$.presented_at')",
            "requirement_confirmations": "json_extract(snapshot, '$.confirmed_at')",
            "requirement_manual_reviews": "json_extract(snapshot, '$.reviewed_at')",
        }
        sources = " UNION ALL ".join(
            f"SELECT project_id, {timestamps.get(table, 'NULL')} AS activity FROM {table}"
            for table in PROJECT_TABLES
        )
        with self._connect() as connection:
            return connection.execute(
                f"SELECT project_id, MAX(activity) AS updated FROM ({sources}) "
                "GROUP BY project_id ORDER BY updated DESC, project_id"
            ).fetchall()

    def project_labels(self) -> dict[str, dict]:
        """Names and archive flags are independent of immutable project IDs."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT e.project_id,e.payload FROM events e JOIN "
                "(SELECT max(id) AS latest FROM events WHERE event_type='project_label' GROUP BY project_id) labels "
                "ON e.id=labels.latest").fetchall()
        return {key: json.loads(payload) for key, payload in rows}

    def revision_summaries(self, project_id: str) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT revision_id,revision_no,json_extract(snapshot,'$.created_at'),"
                "json_extract(snapshot,'$.goal_text'),json_array_length(snapshot,'$.changed_item_ids') "
                "FROM requirement_revisions WHERE project_id=? ORDER BY revision_no DESC", (project_id,))
            return [dict(id=uid, number=num, time=time, goal=goal, changes=changes)
                    for uid, num, time, goal, changes in rows]

    @contextmanager
    def project_lock(self, project_id: str) -> Iterator[None]:
        """Keep a running turn from writing a deleted project back after model I/O."""
        ProjectState(project_id=project_id)
        locks = self.root / ".locks"
        locks.mkdir(exist_ok=True)
        key = hashlib.sha256(project_id.encode()).hexdigest()
        # The OS releases the lock even on process termination. Never unlink
        # a lock file while another process could already have it open.
        with (locks / key).open("a+b") as handle:
            try:
                if os.name == "nt":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise ValueError(f"项目 {project_id} 正在运行或被占用，请稍后重试。") from exc
            yield

    @staticmethod
    def _project_stamp(connection: sqlite3.Connection, project_id: str) -> str:
        # Each project write appends a ledger row or an auto-increment event.
        # Include the input UUID for projects recreated before the first event.
        markers = []
        for table in PROJECT_TABLES:
            marker = "input_id" if table == "requirement_inputs" else "rowid"
            row = connection.execute(
                f"SELECT {marker} FROM {table} WHERE project_id=? ORDER BY rowid DESC LIMIT 1",
                (project_id,),
            ).fetchone()
            if row:
                markers.append((table, row[0]))
        if not markers:
            raise ValueError(f"找不到项目 {project_id}。")
        return hashlib.sha256(canonical_json([project_id, markers]).encode()).hexdigest()

    def project_stamp(self, project_id: str) -> str:
        ProjectState(project_id=project_id)
        with self._connect() as connection:
            connection.execute("BEGIN")
            return self._project_stamp(connection, project_id)

    def delete_project(self, project_id: str, *, expected_stamp: str) -> None:
        """Permanently remove just the project the local user inspected."""
        with self.project_lock(project_id), self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if self._project_stamp(connection, project_id) != expected_stamp:
                raise ValueError("项目内容已更新，请刷新后重新确认删除。")
            for table in PROJECT_TABLES:
                # SQLite DDL is transactional. Other writers never see a missing
                # guard, and any failure rolls back both rows and trigger changes.
                guard = f"{table}_no_delete"
                saved = connection.execute(
                    "SELECT sql FROM sqlite_master WHERE type='trigger' AND tbl_name=? AND name=?",
                    (table, guard),
                ).fetchone()
                if saved:
                    connection.execute(f"DROP TRIGGER {guard}")
                connection.execute(f"DELETE FROM {table} WHERE project_id=?", (project_id,))
                if saved:
                    connection.execute(saved[0])
                if connection.execute(f"SELECT 1 FROM {table} WHERE project_id=?", (project_id,)).fetchone():
                    raise sqlite3.IntegrityError(f"项目记录删除不完整，操作已取消 ({table})")

    def load(self, project_id: str) -> ProjectState:
        ProjectState(project_id=project_id)  # validate before using as a lookup key
        with self._connect() as connection:
            row = connection.execute("SELECT snapshot FROM projects WHERE project_id=?", (project_id,)).fetchone()
        return ProjectState.model_validate_json(row[0]) if row else ProjectState(project_id=project_id)

    def resolve_project_mode(self, project_id: str, requested: str | None = None) -> str:
        """Choose a stable mode without mutating legacy snapshots or ledgers."""
        ProjectState(project_id=project_id)
        if requested is not None and requested not in {"general", "requirements"}:
            raise ValueError("invalid_mode: choose general or requirements")
        with self._connect() as connection:
            row = connection.execute("SELECT snapshot FROM projects WHERE project_id=?", (project_id,)).fetchone()
            has_revision = connection.execute("SELECT 1 FROM requirement_revisions WHERE project_id=? LIMIT 1",
                                              (project_id,)).fetchone() is not None
            has_input = connection.execute("SELECT 1 FROM requirement_inputs WHERE project_id=? LIMIT 1",
                                           (project_id,)).fetchone() is not None
            has_legacy = connection.execute("SELECT 1 FROM requirements WHERE project_id=? LIMIT 1",
                                            (project_id,)).fetchone() is not None
        saved = ProjectState.model_validate_json(row[0]) if row else None
        calls = {entry.get("name") for entry in saved.conversation
                 if isinstance(entry, dict) and entry.get("type") == "function_call"} if saved else set()
        generic_calls = {"read_requirement_state", "propose_requirement_analysis", "precheck_requirements"}
        legacy_calls = {"propose_usb_uart_requirements", "read_usb_uart_requirements",
                        "calculate_uart_frame", "read_eda_environment", "read_eda_project_component",
                        "read_eda_connectivity", "search_lcsc_components", "read_lcsc_component",
                        "read_lcsc_datasheet"}
        if saved and saved.mode:
            inferred = saved.mode
            if has_revision and inferred != "requirements":
                raise ValueError("mode_conflict: a generic requirement revision exists in a general project")
        elif has_revision or saved and (saved.phase == "requirements_clarification" or calls & generic_calls):
            inferred = "requirements"
        elif has_legacy or saved and (saved.phase == "requirements_analysis" or calls & legacy_calls):
            inferred = "general"
        elif saved and saved.conversation and saved.status != "completed":
            # Old interrupted projects could contain only the first user prompt.
            # Neither tool family has run, so its mode is still undecided.
            inferred = requested or "requirements"
        elif saved:
            inferred = "general"  # Existing pre-mode project with no generic evidence.
        elif has_input:
            inferred = "requirements"  # Intake committed before the first runtime snapshot.
        else:
            inferred = "requirements"  # New project default.
        exists = bool(row or has_revision or has_input or has_legacy)
        if requested and exists and requested != inferred:
            raise ValueError(f"mode_conflict: project uses {inferred}; start a separate project for {requested}")
        return requested or inferred

    def save(self, state: ProjectState, event_type: str, payload: dict[str, Any]) -> None:
        event = self._encode(payload)
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT snapshot FROM projects WHERE project_id=?",
                                     (state.project_id,)).fetchone()
            prior = ProjectState.model_validate_json(row[0]) if row else None
            if prior and prior.mode and state.mode is None:
                state.mode = prior.mode
            if prior and prior.mode and state.mode and prior.mode != state.mode:
                raise ValueError(f"mode_conflict: saved project uses {prior.mode}")
            if state.mode == "general" and connection.execute(
                "SELECT 1 FROM requirement_revisions WHERE project_id=? LIMIT 1", (state.project_id,)
            ).fetchone():
                raise ValueError("mode_conflict: generic requirement revision already exists")
            if state.mode == "general" and connection.execute(
                "SELECT 1 FROM requirement_inputs WHERE project_id=? LIMIT 1", (state.project_id,)
            ).fetchone() and not prior:
                raise ValueError("mode_conflict: requirement intake already claimed this project")
            snapshot = self._encode(state.model_dump(mode="json"))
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

    def ingest_requirement_input(self, *, project_id: str, task_id: str,
                                 client_message_id: str, raw_text: str) -> dict[str, Any]:
        """Commit an original input once; reject a reused ID with other content."""
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            saved = self._insert_input(connection, project_id, task_id, client_message_id, raw_text)
        return next(item for item in self.requirement_inputs(project_id) if item["input_id"] == saved["input_id"])

    def _insert_input(self, connection, project_id, task_id, client_message_id, raw_text):
        if not raw_text.strip() or not task_id.strip() or not client_message_id.strip():
            raise ValueError("Input text, task ID and client message ID must not be blank")
        # Reject invalid Unicode rather than changing text and its source offsets.
        raw_bytes = raw_text.encode("utf-8", errors="strict")
        # The raw ledger must not silently use the redacting log encoder. Until
        # a credential quarantine policy exists, reject known credentials here.
        if any(os.getenv(key) and os.environ[key] in raw_text
               for key in ("OPENAI_API_KEY", "LCSC_AGENT_API_KEY")):
            raise ValueError("credential_in_input: remove the configured API key before intake")
        record = RequirementInput(
            input_id=uuid4().hex, project_id=project_id, task_id=task_id,
            client_message_id=client_message_id, raw_text=raw_text,
            received_at=datetime.now(timezone.utc).isoformat(),
            content_hash=hashlib.sha256(raw_bytes).hexdigest(),
        ).model_dump(mode="json")
        row = connection.execute("SELECT snapshot FROM projects WHERE project_id=?", (project_id,)).fetchone()
        saved_state = ProjectState.model_validate_json(row[0]) if row else None
        if saved_state and saved_state.mode == "general":
            raise ValueError("mode_conflict: general project cannot accept requirement input")
        if saved_state is None:
            # Claim the mode in the same write transaction as the first raw input.
            claimed = ProjectState(project_id=project_id, mode="requirements")
            connection.execute("INSERT INTO projects(project_id,snapshot) VALUES (?,?)",
                               (project_id, self._encode(claimed.model_dump(mode="json"))))
        elif saved_state.mode is None:
            # Retain the entire old snapshot while claiming an ambiguous legacy run.
            saved_state.mode = "requirements"
            connection.execute("UPDATE projects SET snapshot=? WHERE project_id=?",
                               (self._encode(saved_state.model_dump(mode="json")), project_id))
        connection.execute(
            "INSERT INTO requirement_inputs "
            "(input_id,project_id,task_id,client_message_id,raw_text,received_at,actor,content_hash) "
            "VALUES (:input_id,:project_id,:task_id,:client_message_id,:raw_text,:received_at,:actor,:content_hash) "
            "ON CONFLICT(project_id,client_message_id) DO NOTHING", record,
        )
        cursor = connection.execute(
            "SELECT * FROM requirement_inputs WHERE project_id=? AND client_message_id=?",
            (project_id, client_message_id),
        )
        saved = dict(zip((column[0] for column in cursor.description), cursor.fetchone()))
        if saved["task_id"] != task_id or saved["raw_text"] != raw_text:
            raise ValueError("idempotency_conflict: message ID already belongs to another payload")
        return saved

    def requirement_inputs(self, project_id: str) -> list[dict[str, Any]]:
        ProjectState(project_id=project_id)
        with self._connect() as connection:
            return self._requirement_inputs(connection, project_id)

    @staticmethod
    def _requirement_inputs(connection: sqlite3.Connection, project_id: str) -> list[dict[str, Any]]:
        cursor = connection.execute(
            "SELECT i.*,p.revision_id AS processed_revision_id,p.processed_at,p.processing_type,p.processing_details, "
            "CASE WHEN p.input_id IS NOT NULL THEN 'processed' ELSE 'unprocessed' END AS processing_status "
            "FROM requirement_inputs i LEFT JOIN requirement_input_processing p ON p.input_id=i.input_id "
            "WHERE i.project_id=? ORDER BY i.rowid", (project_id,),
        )
        columns = [column[0] for column in cursor.description]
        records = [dict(zip(columns, row)) for row in cursor.fetchall()]
        return [{**record, "processing_details": json.loads(record["processing_details"]) if record["processing_details"] else None}
                for record in records]

    @staticmethod
    def _current_revision(connection: sqlite3.Connection, project_id: str) -> dict[str, Any] | None:
        row = connection.execute(
            "SELECT snapshot FROM requirement_revisions WHERE project_id=? ORDER BY revision_no DESC LIMIT 1",
            (project_id,),
        ).fetchone()
        return json.loads(row[0]) if row else None

    @staticmethod
    def _calculation_payload(record: dict[str, Any], inputs: dict[str, dict[str, Any]]) -> dict[str, Any]:
        keys = [operand["key"] for operand in record["operands"]]
        if keys != sorted(set(keys)) or not keys:
            raise RequirementAnalysisError("invalid_calculation", "Calculation operands require unique sorted keys")
        return {"rule_id": record["rule_id"], "rule_version": record["rule_version"],
                "operands": [{**operand, "sources": resolve_sources(operand["sources"], inputs)}
                             for operand in record["operands"]],
                "result": record["result"], "result_unit": record["result_unit"]}

    @classmethod
    def _calculation_map(cls, connection: sqlite3.Connection, project_id: str,
                         inputs: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
        records = {}
        for snapshot, digest in connection.execute(
                "SELECT snapshot,record_digest FROM requirement_calculations WHERE project_id=?", (project_id,)):
            record = json.loads(snapshot)
            actual = hashlib.sha256(canonical_json(cls._calculation_payload(record, inputs)).encode("utf-8")).hexdigest()
            if record["project_id"] != project_id or actual != digest:
                raise RequirementAnalysisError("readback_mismatch", "Calculation record differs from its immutable digest")
            records[record["calculation_id"]] = {**record, "record_digest": digest}
        return records

    def read_requirement_calculation(self, project_id: str, calculation_id: str) -> dict[str, Any] | None:
        ProjectState(project_id=project_id)
        with self._connect() as connection:
            inputs = {item["input_id"]: item for item in self._requirement_inputs(connection, project_id)}
            return self._calculation_map(connection, project_id, inputs).get(calculation_id)

    def read_requirement_calculations(self, project_id: str) -> list[dict[str, Any]]:
        ProjectState(project_id=project_id)
        with self._connect() as connection:
            inputs = {item["input_id"]: item for item in self._requirement_inputs(connection, project_id)}
            return list(self._calculation_map(connection, project_id, inputs).values())

    def _attach_precheck(self, connection: sqlite3.Connection, revision: dict[str, Any],
                         current: dict[str, Any] | None, inputs: dict[str, dict[str, Any]],
                         input_id: str) -> None:
        validations, proposed, opens = evaluate_precheck(revision, inputs)
        sync_precheck_questions(revision, validations)
        calculations = self._calculation_map(connection, revision["project_id"], inputs)
        remap = {}
        for record in proposed:
            digest = hashlib.sha256(canonical_json(self._calculation_payload(record, inputs)).encode("utf-8")).hexdigest()
            existing = next((saved for saved in calculations.values() if saved["record_digest"] == digest), None)
            if existing is None:
                connection.execute("INSERT INTO requirement_calculations(calculation_id,project_id,record_digest,snapshot) VALUES (?,?,?,?)",
                                   (record["calculation_id"], record["project_id"], digest, canonical_json(record)))
                existing = {**record, "record_digest": digest}
                calculations[record["calculation_id"]] = existing
            remap[record["calculation_id"]] = existing["calculation_id"]
        for row in validations:
            for result in row["validation_results"]:
                if "calculation_id" in result:
                    result["calculation_id"] = remap[result["calculation_id"]]
        for conflict in opens:
            for source in conflict["evidence"]:
                if source["kind"] == "calculation":
                    source["calculation_id"] = remap[source["calculation_id"]]
        prior = current["conflicts"] if current else []
        def identity(conflict: dict[str, Any]) -> tuple[Any, ...]:
            return conflict["rule_id"], conflict["rule_version"], conflict["kind"], tuple(conflict["affected_item_ids"])
        active = {identity(c): c for c in opens}
        merged = []
        for old in prior:
            saved = {**old, "revision_id": revision["revision_id"]}
            if old["status"] == "open" and identity(old) in active:
                fresh = active.pop(identity(old))
                saved.update(evidence=fresh["evidence"], details=fresh["details"])
            elif old["status"] == "open":
                raw = inputs[input_id]["raw_text"]
                source = {"kind": "user_text", "input_id": input_id, "start": 0, "end": len(raw), "quote": raw}
                saved.update(status="resolved", resolution_sources=[source])
            merged.append(saved)
        merged.extend(active.values())
        revision["conflicts"] = sorted(merged, key=lambda c: c["conflict_id"])
        revision["precheck_validation_results"] = validations
        revision["precheck_calculation_ids"] = sorted(set(remap.values()))
        projection = content_projection(revision, inputs, calculations)
        revision["content_projection"] = projection
        revision["content_digest"] = hashlib.sha256(canonical_json(projection).encode("utf-8")).hexdigest()

    @classmethod
    def _verify_precheck_snapshot(cls, revision: dict[str, Any], inputs: dict[str, dict[str, Any]],
                                  calculations: dict[str, dict[str, Any]]) -> None:
        if "precheck_validation_results" not in revision:
            return  # Legacy revision written before deterministic prechecks.
        saved_rows = revision["precheck_validation_results"]
        current_ids = revision.get("precheck_calculation_ids")
        if not isinstance(saved_rows, list) or not isinstance(current_ids, list) or len(current_ids) != len(set(current_ids)):
            raise RequirementAnalysisError("readback_mismatch", "Current precheck metadata is malformed")
        expected_rows, expected_records, expected_conflicts = evaluate_precheck(revision, inputs)
        def without_ids(rows: list[dict[str, Any]]) -> str:
            return canonical_json([{**package, "validation_results": [
                {key: value for key, value in result.items() if key != "calculation_id"}
                for result in package["validation_results"]]} for package in rows])
        if without_ids(saved_rows) != without_ids(expected_rows):
            raise RequirementAnalysisError("readback_mismatch", "Stored precheck statuses differ from current evidence")
        expected_digests = {hashlib.sha256(canonical_json(cls._calculation_payload(record, inputs)).encode("utf-8")).hexdigest()
                            for record in expected_records}
        if any(calculation_id not in calculations for calculation_id in current_ids):
            raise RequirementAnalysisError("readback_mismatch", "Current calculation record is missing")
        if {calculations[calculation_id]["record_digest"] for calculation_id in current_ids} != expected_digests:
            raise RequirementAnalysisError("stale_calculation", "Calculation operands do not match this revision")
        linked = {result["calculation_id"] for package in saved_rows for result in package["validation_results"]
                  if "calculation_id" in result}
        if linked != set(current_ids):
            raise RequirementAnalysisError("readback_mismatch", "Precheck result/calculation links differ")
        expected_open = {(conflict["rule_id"], conflict["kind"], tuple(conflict["affected_item_ids"]))
                         for conflict in expected_conflicts}
        saved_open = {(conflict["rule_id"], conflict["kind"], tuple(conflict["affected_item_ids"]))
                      for conflict in revision["conflicts"] if conflict["status"] == "open"}
        if saved_open != expected_open:
            raise RequirementAnalysisError("readback_mismatch", "Current conflict findings differ from rule evidence")
        for conflict in revision["conflicts"]:
            if conflict["status"] == "open" and any(source["kind"] == "calculation" and source["calculation_id"] not in current_ids
                                                 for source in conflict["evidence"]):
                raise RequirementAnalysisError("stale_calculation", "Open conflict cites a historical calculation")

    def read_requirement_view(self, project_id: str) -> dict[str, Any]:
        ProjectState(project_id=project_id)
        # One read transaction prevents mixing a newer revision with an older
        # pending queue when another process commits in between the SELECTs.
        with self._connect() as connection:
            connection.execute("BEGIN")
            return self._requirement_view(connection, project_id)

    def _requirement_view(self, connection: sqlite3.Connection, project_id: str) -> dict[str, Any]:
        inputs = self._requirement_inputs(connection, project_id)
        revision = self._current_revision(connection, project_id)
        revision_ids = {row[0] for row in connection.execute(
            "SELECT revision_id FROM requirement_revisions WHERE project_id=?", (project_id,))}
        by_id = {item["input_id"]: item for item in inputs}
        calculations = self._calculation_map(connection, project_id, by_id)
        if revision:
            verify_revision(revision, by_id, calculations)
            self._verify_precheck_snapshot(revision, by_id, calculations)
        failures, recoveries = self._analysis_audits(connection, project_id)
        resolved = {record["error_id"] for record in recoveries}
        active = [record for record in failures if record["error_id"] not in resolved]
        confirmations = []
        for confirmation_id, actor_id, action_id, revision_id, snapshot in connection.execute(
                "SELECT confirmation_id,actor_id,action_id,revision_id,snapshot FROM requirement_confirmations WHERE project_id=? ORDER BY rowid",
                (project_id,)):
            record = json.loads(snapshot)
            if (record["confirmation_id"] != confirmation_id or record["actor_id"] != actor_id
                    or record["action_id"] != action_id
                    or record["revision_id"] != revision_id or record["project_id"] != project_id
                    or record["identity_source"] != "local_os" or record["channel"] not in ("cli", "local_web")
                    or record["scope"] != "recorded_requirements"):
                raise RequirementAnalysisError("readback_mismatch", "Confirmation row does not match its receipt")
            confirmations.append(record)
        reviews = []
        for review_id, reviewer_id, action_id, revision_id, snapshot in connection.execute(
                "SELECT review_id,reviewer_id,action_id,revision_id,snapshot FROM requirement_manual_reviews WHERE project_id=? ORDER BY rowid",
                (project_id,)):
            record = json.loads(snapshot)
            if (record["review_id"] != review_id or record["project_id"] != project_id
                    or record["reviewer_id"] != reviewer_id or record["action_id"] != action_id
                    or record["revision_id"] != revision_id or record["identity_source"] != "local_os"):
                raise RequirementAnalysisError("readback_mismatch", "Manual review row does not match its receipt")
            try:
                checked = ManualReviewRequest.model_validate({key: record[key] for key in ManualReviewRequest.model_fields}).model_dump(mode="json")
            except (ValidationError, KeyError) as exc:
                raise RequirementAnalysisError("readback_mismatch", "Manual review checklist is invalid") from exc
            resolved_checklist = [{**entry, "evidence": resolve_sources(entry["evidence"], by_id, calculations)
                                   if entry["evidence"] else []} for entry in checked["checklist"]]
            digest_payload = {"action_id": action_id, "revision_id": revision_id,
                              "content_digest": record["content_digest"], **checked,
                              "checklist": resolved_checklist}
            actual_digest = hashlib.sha256(canonical_json(digest_payload).encode("utf-8")).hexdigest()
            if actual_digest != record.get("review_digest"):
                raise RequirementAnalysisError("readback_mismatch", "Manual review evidence digest is invalid")
            reviews.append(record)
        candidates = []
        for candidate_id, input_id, proposal_digest_value, candidate_digest, base_revision_id, accepted_revision_id, snapshot in connection.execute(
                "SELECT candidate_id,input_id,proposal_digest,candidate_digest,base_revision_id,accepted_revision_id,snapshot "
                "FROM requirement_candidate_assumptions WHERE project_id=? ORDER BY rowid", (project_id,)):
            record = json.loads(snapshot)
            if (record["candidate_id"] != candidate_id or record["project_id"] != project_id
                    or record["input_id"] != input_id or record["proposal_digest"] != proposal_digest_value
                    or record["candidate_digest"] != candidate_digest or record["base_revision_id"] != base_revision_id
                    or record["accepted_revision_id"] != accepted_revision_id):
                raise RequirementAnalysisError("readback_mismatch", "Candidate row does not match its immutable receipt")
            accepted = connection.execute(
                "SELECT parent_revision_id FROM requirement_revisions WHERE project_id=? AND revision_id=?",
                (project_id, accepted_revision_id)).fetchone()
            processed = connection.execute(
                "SELECT proposal_digest,revision_id,processing_type FROM requirement_input_processing "
                "WHERE project_id=? AND input_id=?", (project_id, input_id)).fetchone()
            if (accepted is None or accepted[0] != base_revision_id
                    or processed != (proposal_digest_value, accepted_revision_id, "content_change")):
                raise RequirementAnalysisError("readback_mismatch", "Candidate is not bound to its processed input and revision")
            verify_candidate(record, by_id)
            candidates.append(record)
        preferences = {}
        if revision:
            for payload, in connection.execute(
                    "SELECT payload FROM events WHERE project_id=? AND event_type='question_decision' ORDER BY id",
                    (project_id,)):
                record = json.loads(payload)
                preferences[record["question"]] = record
        return {"inputs": inputs, "current_revision": revision, "revision_ids": revision_ids,
                "question_preferences": preferences,
                "calculation_records": list(calculations.values()),
                "analysis_failures": failures,
                "analysis_recoveries": recoveries, "recoverable_errors": active,
                "confirmations": confirmations, "manual_reviews": reviews,
                "candidate_assumptions": candidates}

    def create_requirement_preview(self, project_id: str, actor_id: str, state_builder: Any, *,
                                   channel: str = "cli") -> dict[str, Any]:
        if channel not in ("cli", "local_web"):
            raise ValueError("Invalid confirmation channel")
        ProjectState(project_id=project_id)
        if not actor_id:
            raise RequirementAnalysisError("unauthenticated", "Local OS identity is unavailable")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            view = self._requirement_view(connection, project_id)
            revision = view["current_revision"]
            if revision is None:
                raise RequirementAnalysisError("no_current_revision", "There is no revision to preview")
            state = state_builder(view)
            readiness = state["readiness"]
            limitations = []
            if readiness["completeness_status"] not in {"verified_by_rules", "verified_by_human"}:
                limitations.append("需求完整性尚未核验。确认仅针对本版记录，正式设计仍需核对。")
            if any(a["status"] in ("pending", "verify") for a in state["answer_states"]):
                limitations.append("仍有补充回答待整理或核实。确认范围以当前需求明细为准。")
            if readiness["unverifiable_must_requirements"]:
                limitations.append("部分必须要求尚不能验收。")
            if readiness["uncovered_domains"]:
                limitations.append("部分目标或范围未被本地规则包覆盖。")
            if readiness["confirmation_blockers"]:
                limitations.append("当前记录存在确认阻断项，需先处理。")
            preview = {"preview_id": uuid4().hex, "project_id": project_id, "actor_id": actor_id,
                       "identity_source": "local_os", "channel": channel,
                       "revision_id": revision["revision_id"], "revision_no": revision["revision_no"],
                       "digest_algorithm": revision["digest_algorithm"], "content_digest": revision["content_digest"],
                       "scope": "recorded_requirements", "displayed_completeness_status": readiness["completeness_status"],
                       "displayed_limitations": limitations, "presented_at": datetime.now(timezone.utc).isoformat()}
            encoded = canonical_json(preview)
            connection.execute("INSERT INTO requirement_previews(preview_id,project_id,actor_id,revision_id,snapshot) VALUES (?,?,?,?,?)",
                               (preview["preview_id"], project_id, actor_id, revision["revision_id"], encoded))
            row = connection.execute("SELECT project_id,actor_id,revision_id,snapshot FROM requirement_previews WHERE preview_id=? AND project_id=?",
                                     (preview["preview_id"], project_id)).fetchone()
            if row != (project_id, actor_id, revision["revision_id"], encoded):
                raise RequirementAnalysisError("readback_mismatch", "Preview receipt readback failed")
            display = {"goal_text": revision["goal_text"], "goal_source": revision["goal_source"],
                       "items": revision["items"], "questions": revision["questions"],
                       "assumptions": revision["assumptions"], "conflicts": revision["conflicts"],
                       "acceptance_criteria": revision["acceptance_criteria"],
                       "noncritical_unknowns": revision["noncritical_unknowns"], "risk_notes": revision["risk_notes"],
                       "domain_context": revision["domain_context"], "applied_rule_packages": revision["applied_rule_packages"],
                       "revision_id": revision["revision_id"], "revision_no": revision["revision_no"],
                       "digest_algorithm": revision["digest_algorithm"], "content_digest": revision["content_digest"],
                       "readiness": readiness, "planning": state["planning"],
                       "completeness_assessment": state["completeness_assessment"],
                       "displayed_completeness_status": preview["displayed_completeness_status"],
                       "displayed_limitations": list(limitations)}
            display["candidate_assumptions"] = [candidate for candidate in state["candidate_assumptions"]
                                                 if candidate["current_revision"]]
            return {"ok": True, **preview, "display": display, "readiness": readiness}

    def commit_revision_confirmation(self, project_id: str, actor_id: str, *, action_id: str,
                                     preview_id: str, revision_id: str, revision_no: int,
                                     digest_algorithm: str, content_digest: str,
                                     state_builder: Any, channel: str = "cli", major: bool = False) -> dict[str, Any]:
        if channel not in ("cli", "local_web"):
            raise ValueError("Invalid confirmation channel")
        ProjectState(project_id=project_id)
        if not actor_id:
            raise RequirementAnalysisError("unauthenticated", "Local OS identity is unavailable")
        if not action_id or not preview_id or type(revision_no) is not int:
            raise RequirementAnalysisError("invalid_arguments", "Confirmation fields are required")
        submitted = {"action_id": action_id, "preview_id": preview_id, "revision_id": revision_id,
                     "revision_no": revision_no, "digest_algorithm": digest_algorithm,
                     "content_digest": content_digest}
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute("SELECT snapshot FROM requirement_confirmations WHERE project_id=? AND actor_id=? AND action_id=?",
                                          (project_id, actor_id, action_id)).fetchone()
            if existing:
                record = json.loads(existing[0])
                if (record["project_id"] != project_id or record["actor_id"] != actor_id
                        or record["scope"] != "recorded_requirements" or record["channel"] != channel):
                    raise RequirementAnalysisError("readback_mismatch", "Saved action receipt has inconsistent identity or scope")
                if record.get("major", False) != major or any(record[key] != value for key, value in submitted.items()):
                    raise RequirementAnalysisError("idempotency_conflict", "Action ID was used with different confirmation data")
                return {"ok": True, "confirmation_id": record["confirmation_id"], "replayed": True,
                        "confirmation": record, "readiness": state_builder(self._requirement_view(connection, project_id))["readiness"]}
            view = self._requirement_view(connection, project_id)
            current = view["current_revision"]
            if current is None or current["revision_id"] != revision_id or current["revision_no"] != revision_no:
                raise RequirementAnalysisError("stale_revision", "Confirmation targets a noncurrent revision")
            row = connection.execute("SELECT project_id,actor_id,revision_id,snapshot FROM requirement_previews WHERE preview_id=?",
                                     (preview_id,)).fetchone()
            if row is None or row[0] != project_id:
                raise RequirementAnalysisError("preview_mismatch", "Preview does not belong to this project")
            preview = json.loads(row[3])
            if row[1] != actor_id or preview["actor_id"] != actor_id:
                raise RequirementAnalysisError("forbidden", "Preview belongs to a different OS identity")
            if (preview["preview_id"] != preview_id or preview["project_id"] != project_id
                    or preview["identity_source"] != "local_os" or preview["channel"] != channel
                    or row[2] != revision_id or preview["revision_id"] != revision_id
                    or preview["revision_no"] != revision_no or preview["digest_algorithm"] != digest_algorithm
                    or preview["content_digest"] != content_digest or preview["scope"] != "recorded_requirements"
                    or current["digest_algorithm"] != digest_algorithm or current["content_digest"] != content_digest):
                raise RequirementAnalysisError("preview_mismatch", "Displayed revision or digest does not match")
            state = state_builder(view)
            if not state["readiness"]["record_confirmation_eligible"]:
                raise RequirementAnalysisError("not_eligible_for_record_confirmation", "Current requirements have confirmation blockers")
            confirmation = {"confirmation_id": uuid4().hex, "project_id": project_id,
                            "action_id": action_id, "actor_type": "user", "actor_id": actor_id,
                            "identity_source": "local_os", "channel": channel, "preview_id": preview_id,
                            "revision_id": revision_id, "revision_no": revision_no,
                            "digest_algorithm": digest_algorithm, "content_digest": content_digest,
                            "confirmed_at": datetime.now(timezone.utc).isoformat(),
                            "scope": "recorded_requirements", "related_input_id": None}
            if major:
                confirmation["major"] = True
            encoded = canonical_json(confirmation)
            connection.execute("INSERT INTO requirement_confirmations(confirmation_id,project_id,actor_id,action_id,revision_id,snapshot) VALUES (?,?,?,?,?,?)",
                               (confirmation["confirmation_id"], project_id, actor_id, action_id, revision_id, encoded))
            saved = connection.execute("SELECT project_id,actor_id,action_id,revision_id,snapshot FROM requirement_confirmations WHERE confirmation_id=?",
                                       (confirmation["confirmation_id"],)).fetchone()
            if saved != (project_id, actor_id, action_id, revision_id, encoded):
                raise RequirementAnalysisError("readback_mismatch", "Confirmation receipt readback failed")
            refreshed = self._requirement_view(connection, project_id)
            readiness = state_builder(refreshed)["readiness"]
            if not readiness["record_confirmed"] or refreshed["current_revision"]["content_digest"] != content_digest:
                raise RequirementAnalysisError("readback_mismatch", "Current confirmed revision could not be verified")
            return {"ok": True, "confirmation_id": confirmation["confirmation_id"], "replayed": False,
                    "confirmation": confirmation, "readiness": readiness}

    def requirement_changes_since(self, project_id: str, revision_id: str) -> list[dict[str, Any]]:
        """Read bounded field-level differences without copying quoted raw text."""
        ProjectState(project_id=project_id)
        with self._connect() as connection:
            base = connection.execute(
                "SELECT revision_no,snapshot FROM requirement_revisions WHERE project_id=? AND revision_id=?",
                (project_id, revision_id)).fetchone()
            if base is None:
                return []
            rows = connection.execute(
                "SELECT snapshot FROM requirement_revisions WHERE project_id=? AND revision_no>? ORDER BY revision_no DESC LIMIT 20",
                (project_id, base[0])).fetchall()
            predecessor = (connection.execute(
                "SELECT snapshot FROM requirement_revisions WHERE project_id=? AND revision_no=?",
                (project_id, json.loads(rows[-1][0])["revision_no"] - 1)).fetchone()
                if rows else None)
        previous = json.loads(predecessor[0] if predecessor else base[1])
        changes = []
        def brief(value: Any) -> Any:
            if value is None or isinstance(value, bool) or isinstance(value, int):
                return value
            if isinstance(value, str) and len(value) <= 64 and value in {
                    "must", "should", "may", "user_stated", "proposed", "withdrawn",
                    "power", "performance", "interface", "mechanical", "environment", "safety", "other",
                    "V", "mV", "A", "mA", "s", "ms", "bps"}:
                return value
            if isinstance(value, str) and len(value) <= 64 and re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", value):
                return value
            encoded = canonical_json(value).encode("utf-8")
            return {"sha256": hashlib.sha256(encoded).hexdigest(), "bytes": len(encoded)}
        for (snapshot,) in reversed(rows):
            saved = json.loads(snapshot)
            before = previous["content_projection"]
            after = saved["content_projection"]
            old_items = {item["item_id"]: item for item in before["items"]}
            new_items = {item["item_id"]: item for item in after["items"]}
            item_changes = []
            for item_id in sorted(set(old_items) | set(new_items)):
                old, new = old_items.get(item_id), new_items.get(item_id)
                if old == new:
                    continue
                fields = sorted(set(old or {}) | set(new or {}))
                item_changes.append({"item_id": item_id,
                    "change": "added" if old is None else "removed" if new is None else "updated",
                    "fields": {field: {"before": brief(old.get(field) if old else None),
                                      "after": brief(new.get(field) if new else None)}
                               for field in fields if (old.get(field) if old else None) != (new.get(field) if new else None)}})
            changes.append({"revision_id": saved["revision_id"], "revision_no": saved["revision_no"],
                            "content_digest": saved["content_digest"],
                            "changed_item_ids": saved["changed_item_ids"][:50],
                            "item_changes": item_changes[:50],
                            "omitted_item_changes": max(0, len(item_changes) - 50),
                            "changed_categories": sorted(key for key in set(before) | set(after)
                                                         if key != "items" and before.get(key) != after.get(key))})
            previous = saved
        return changes

    def commit_manual_completeness_review(self, project_id: str, reviewer_id: str, *, action_id: str,
                                          revision_id: str, content_digest: str, request: dict[str, Any],
                                          state_builder: Any) -> dict[str, Any]:
        ProjectState(project_id=project_id)
        if not reviewer_id:
            raise RequirementAnalysisError("unauthenticated", "Local OS reviewer identity is unavailable")
        if not action_id:
            raise RequirementAnalysisError("invalid_review", "Review action ID is required")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT snapshot FROM requirement_manual_reviews WHERE project_id=? AND reviewer_id=? AND action_id=?",
                (project_id, reviewer_id, action_id)).fetchone()
            if existing:
                record = json.loads(existing[0])
                raw_submitted = {"action_id": action_id, "revision_id": revision_id,
                                 "content_digest": content_digest, **request}
                if (set(request) != set(ManualReviewRequest.model_fields)
                        or any(record.get(key) != value for key, value in raw_submitted.items())):
                    raise RequirementAnalysisError("idempotency_conflict", "Review action ID was used with different content")
                return {"ok": True, "review_id": record["review_id"], "replayed": True,
                        "review": record, "readiness": state_builder(self._requirement_view(connection, project_id))["readiness"]}
            try:
                checked = ManualReviewRequest.model_validate(request).model_dump(mode="json")
            except ValidationError as exc:
                raise RequirementAnalysisError("invalid_review", "Review checklist or evidence shape is invalid") from exc
            submitted = {"action_id": action_id, "revision_id": revision_id,
                         "content_digest": content_digest, **checked}
            view = self._requirement_view(connection, project_id)
            revision = view["current_revision"]
            if revision is None or revision["revision_id"] != revision_id or revision["content_digest"] != content_digest:
                raise RequirementAnalysisError("stale_revision", "Review targets a noncurrent revision or digest")
            if view["recoverable_errors"] or any(item["processing_status"] == "unprocessed" for item in view["inputs"]):
                raise RequirementAnalysisError("review_pending_input", "Process current inputs and errors before reviewing")
            required_domains = {"all_project", *(domain["domain_key"] for domain in revision["domain_context"]["domains"])}
            if not required_domains <= set(checked["reviewed_domains"]):
                raise RequirementAnalysisError("incomplete_review", "Review must cover the whole project and every current domain")
            calculations = {record["calculation_id"]: record for record in view["calculation_records"]}
            current_calculations = set(revision.get("precheck_calculation_ids", []))
            active_sources = [*revision["goal_source"]]
            active_sources += [source for item in revision["items"] if item["status"] != "withdrawn"
                               for source in item["sources"]]
            active_sources += [answer["source"] for answer in revision["answers"]]
            active_sources += [source for assumption in revision["assumptions"] if assumption["status"] == "active"
                               for source in assumption["sources"]]
            active_user_sources = {canonical_json(source) for source in active_sources if source["kind"] == "user_text"}
            for entry in checked["checklist"]:
                for source in entry["evidence"]:
                    if source["kind"] == "user_text" and canonical_json(source) not in active_user_sources:
                        raise RequirementAnalysisError("invalid_review_evidence", "Review cites user text outside active revision evidence")
                    if source["kind"] == "calculation" and source["calculation_id"] not in current_calculations:
                        raise RequirementAnalysisError("stale_calculation", "Review cites a historical calculation")
                if entry["evidence"]:
                    resolve_sources(entry["evidence"], {item["input_id"]: item for item in view["inputs"]}, calculations)
            readiness = state_builder(view)["readiness"]
            if checked["decision"] == "approved":
                if checked["scope_limits"]:
                    raise RequirementAnalysisError("incomplete_review", "Approved review cannot narrow the current project scope")
                if any(finding["blocking"] for finding in checked["unresolved_findings"]):
                    raise RequirementAnalysisError("incomplete_review", "Approved review cannot leave blocking findings")
                hard_blockers = ("blocking_conflicts", "blocking_questions", "missing_required_fields", "validation_errors",
                                 "unverifiable_must_requirements", "assumptions_requiring_acknowledgement", "unprocessed_inputs")
                if any(readiness[key] for key in hard_blockers):
                    raise RequirementAnalysisError("known_requirement_blockers", "Approved review cannot override known requirement problems")
                rows = revision.get("precheck_validation_results", [])
                if any(result["status"] == "failed" for package in rows for result in package["validation_results"]):
                    raise RequirementAnalysisError("known_requirement_blockers", "Approved review cannot override a failed local rule")
                unknown_keys = {item["key"] for item in revision["noncritical_unknowns"]}
                unknown_review = next(entry for entry in checked["checklist"] if entry["topic"] == "unknowns")
                if any(not any(key in finding for finding in unknown_review["findings"]) for key in unknown_keys):
                    raise RequirementAnalysisError("incomplete_review", "Review must address every saved noncritical unknown")
            resolved_checklist = [{**entry, "evidence": resolve_sources(entry["evidence"],
                {item["input_id"]: item for item in view["inputs"]}, calculations) if entry["evidence"] else []}
                for entry in checked["checklist"]]
            review_digest = hashlib.sha256(canonical_json({**submitted, "checklist": resolved_checklist}).encode("utf-8")).hexdigest()
            review = {"review_id": uuid4().hex, "project_id": project_id, "reviewer_id": reviewer_id,
                      "identity_source": "local_os", "channel": "cli", **submitted,
                      "review_digest": review_digest, "reviewed_at": datetime.now(timezone.utc).isoformat()}
            encoded = canonical_json(review)
            connection.execute("INSERT INTO requirement_manual_reviews(review_id,project_id,reviewer_id,action_id,revision_id,snapshot) VALUES (?,?,?,?,?,?)",
                               (review["review_id"], project_id, reviewer_id, action_id, revision_id, encoded))
            actual = connection.execute("SELECT project_id,reviewer_id,action_id,revision_id,snapshot FROM requirement_manual_reviews WHERE review_id=?",
                                        (review["review_id"],)).fetchone()
            if actual != (project_id, reviewer_id, action_id, revision_id, encoded):
                raise RequirementAnalysisError("readback_mismatch", "Review receipt readback failed")
            refreshed = self._requirement_view(connection, project_id)
            fresh_readiness = state_builder(refreshed)["readiness"]
            saved_latest = refreshed["manual_reviews"][-1] if refreshed["manual_reviews"] else None
            if saved_latest != review:
                raise RequirementAnalysisError("readback_mismatch", "Submitted review did not survive readback")
            if (checked["decision"] == "approved"
                    and fresh_readiness["completeness_status"] not in {"verified_by_human", "verified_by_rules"}):
                raise RequirementAnalysisError("readback_mismatch", "Approved review did not survive completeness recomputation")
            return {"ok": True, "review_id": review["review_id"], "replayed": False,
                    "review": review, "readiness": fresh_readiness}

    @staticmethod
    def _analysis_audits(connection: sqlite3.Connection, project_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        history = []
        for table in ("requirement_analysis_failures", "requirement_analysis_recoveries"):
            cursor = connection.execute(f"SELECT * FROM {table} WHERE project_id=? ORDER BY rowid", (project_id,))
            columns = [column[0] for column in cursor.description]
            history.append([dict(zip(columns, row)) for row in cursor.fetchall()])
        return history[0], history[1]

    def record_analysis_failure(self, project_id: str, proposal: RequirementAnalysisProposal,
                                rejection: RequirementAnalysisError) -> dict[str, Any] | None:
        """Called only AFTER the business transaction has exited and rolled back."""
        context = rejection.rejected_proposal
        digest = proposal_digest(proposal)
        if (context is None or context["project_id"] != project_id
                or context["input_id"] != proposal.input_id or context["proposal_digest"] != digest):
            return None
        # Whitelisted program messages only. Do not persist the proposal, quote,
        # raw exception details or any other model/user-supplied text here.
        reasons = {
            "Source input does not exist in this project": "The proposed source input is missing or belongs to another project.",
            "Source span/quote does not match the original text exactly": "The proposed source span or quote does not match the saved original.",
        }
        reason = (reasons.get(str(rejection), "The proposed user source could not be verified.")
                  if rejection.code == "invalid_source" else "The proposed analysis failed deterministic validation; revise and retry.")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            pending = connection.execute(
                "SELECT i.input_id FROM requirement_inputs i WHERE i.project_id=? AND i.input_id=? "
                "AND NOT EXISTS (SELECT 1 FROM requirement_input_processing p WHERE p.input_id=i.input_id)",
                (project_id, proposal.input_id),
            ).fetchone()
            if pending is None:
                # A concurrent successful correction may have completed between
                # rollback and this independent audit transaction. Never reopen it.
                return None
            connection.execute(
                "INSERT INTO requirement_analysis_failures(error_id,project_id,input_id,proposal_digest,error_code,base_revision_id,reason,failed_at) "
                "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(project_id,input_id,proposal_digest) DO NOTHING",
                (uuid4().hex, project_id, proposal.input_id, digest, rejection.code, context["base_revision_id"],
                 reason, datetime.now(timezone.utc).isoformat()),
            )
            cursor = connection.execute(
                "SELECT * FROM requirement_analysis_failures WHERE project_id=? AND input_id=? AND proposal_digest=?",
                (project_id, proposal.input_id, digest),
            )
            return dict(zip((column[0] for column in cursor.description), cursor.fetchone()))

    def record_analysis_schema_failure(self, project_id: str, parsed: dict[str, Any]) -> dict[str, Any] | None:
        """Attribute a schema rejection only to an exact current pending input.

        Store a one-way digest and a fixed reason, never invalid model fields.
        """
        input_id = parsed.get("input_id")
        expected = parsed.get("expected_revision")
        if not isinstance(input_id, str) or not input_id or not (expected is None or isinstance(expected, str)):
            return None
        digest = hashlib.sha256(canonical_json(parsed).encode("utf-8")).hexdigest()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            pending = connection.execute(
                "SELECT i.input_id FROM requirement_inputs i WHERE i.project_id=? AND i.input_id=? "
                "AND NOT EXISTS (SELECT 1 FROM requirement_input_processing p WHERE p.input_id=i.input_id)",
                (project_id, input_id)).fetchone()
            if pending is None:
                return None
            current = self._current_revision(connection, project_id)
            current_id = current["revision_id"] if current else None
            if expected != current_id:
                return None
            connection.execute(
                "INSERT INTO requirement_analysis_failures(error_id,project_id,input_id,proposal_digest,error_code,base_revision_id,reason,failed_at) "
                "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(project_id,input_id,proposal_digest) DO NOTHING",
                (uuid4().hex, project_id, input_id, digest, "invalid_arguments", current_id,
                 "The proposed analysis arguments did not match the required schema.",
                 datetime.now(timezone.utc).isoformat()))
            cursor = connection.execute(
                "SELECT * FROM requirement_analysis_failures WHERE project_id=? AND input_id=? AND proposal_digest=?",
                (project_id, input_id, digest))
            return dict(zip((column[0] for column in cursor.description), cursor.fetchone()))

    def commit_requirement_analysis(self, project_id: str, proposal: RequirementAnalysisProposal) -> dict[str, Any]:
        ProjectState(project_id=project_id)
        digest = proposal_digest(proposal)
        with self._connect() as connection:
            # Acquire the writer lock BEFORE reading expected_revision, so two
            # writers based on the same old version cannot both commit.
            connection.execute("BEGIN IMMEDIATE")
            inputs = {item["input_id"]: item for item in self._requirement_inputs(connection, project_id)}
            if proposal.input_id not in inputs:
                raise RequirementAnalysisError("input_not_found", "Input does not exist in the current project")
            processed = connection.execute(
                "SELECT proposal_digest,revision_id,processing_type FROM requirement_input_processing WHERE input_id=?",
                (proposal.input_id,),
            ).fetchone()
            if processed:
                if processed[0] != digest:
                    raise RequirementAnalysisError("input_already_processed", "Input was already processed by another proposal")
                saved = self._saved_revision(connection, project_id, processed[1], inputs)
                return {"revision": saved, "created_revision": False, "replayed": True, "processing_type": processed[2]}
            current = self._current_revision(connection, project_id)
            current_id = current["revision_id"] if current else None
            if proposal.expected_revision != current_id:
                raise RequirementAnalysisError("stale_revision", "Expected revision does not match the current revision")
            if current:
                verify_revision(current, inputs, self._calculation_map(connection, project_id, inputs))
                self._verify_precheck_snapshot(current, inputs, self._calculation_map(connection, project_id, inputs))
            now = datetime.now(timezone.utc).isoformat()
            details = None
            try:
                if proposal.processing_type == "no_change":
                    details = no_change_details(proposal, current, inputs)
                    revision = current
                else:
                    # Keep the incoming proposal digest for idempotent replay. Derive
                    # direct test updates under the same writer lock as the edit.
                    from comm_board_agent.requirements.edits import complete_edit
                    proposal = complete_edit(proposal, current, inputs)
                    revision = build_revision(proposal, current, inputs, project_id, now,
                                              self._calculation_map(connection, project_id, inputs))
                    if revision["answers"]:
                        from comm_board_agent.requirements.followup import answer_states
                        from comm_board_agent.requirements.domains import assess_domains
                        previous = {a["input_id"] for a in revision["answers"]}
                        if any(s.get("input_id") in previous for item in revision["items"]
                               if item["item_id"] in revision["changed_item_ids"] for s in item["sources"]):
                            errors = assess_domains(revision, inputs)["validation_errors"]
                            integrated = [a["id"] for a in answer_states(revision, errors) if a["status"] == "integrated"]
                            if integrated:
                                details = {"integrated_answers": integrated}
                candidates = prepare_candidates(proposal, inputs, project_id, digest, current_id,
                                                revision["revision_id"], now) if proposal.candidate_assumptions else []
            except RequirementAnalysisError as exc:
                exc.rejected_proposal = {"project_id": project_id, "input_id": proposal.input_id,
                                         "proposal_digest": digest, "base_revision_id": current_id}
                # Roll back the business transaction before the separate
                # failure audit; input stays pending for a corrected proposal.
                raise
            return self._commit_requirement_decision(
                connection, project_id, proposal.input_id, inputs, current, revision, digest, now,
                proposal.processing_type, details, "input_no_change" if proposal.processing_type == "no_change" else "analysis_committed",
                {**({"criterion_provenance": criterion_provenance(proposal, revision)} if proposal.criterion_patches else {}),
                 **({"annotation_provenance": annotation_provenance(proposal)} if proposal.noncritical_unknown_patches or proposal.risk_note_patches else {}),
                 **({"candidate_assumption_ids": [candidate["candidate_id"] for candidate in candidates]} if candidates else {})} or None,
                candidate_records=candidates)

    def _commit_requirement_decision(self, connection: sqlite3.Connection, project_id: str, input_id: str,
                                     inputs: dict[str, dict[str, Any]], current: dict[str, Any] | None,
                                     revision: dict[str, Any] | None, digest: str, now: str, processing_type: str,
                                     details: dict[str, Any] | None, event_type: str,
                                     extra: dict[str, Any] | None = None,
                                     candidate_records: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """Atomic shared writer; the caller already holds BEGIN IMMEDIATE."""
        current_id = current["revision_id"] if current else None
        revision_id = revision["revision_id"] if revision else None
        created = current_id != revision_id
        if created:
            self._attach_precheck(connection, revision, current, inputs, input_id)
        encoded = canonical_json(revision)
        if any(os.getenv(key) and os.environ[key] in encoded + canonical_json(details)
               for key in ("OPENAI_API_KEY", "LCSC_AGENT_API_KEY")):
            raise RequirementAnalysisError("credential_in_proposal", "Proposal contains a configured API key")
        if created:
            connection.execute(
                "INSERT INTO requirement_revisions(revision_id,project_id,revision_no,parent_revision_id,snapshot) "
                "VALUES (?,?,?,?,?)", (revision_id, project_id, revision["revision_no"], revision["parent_revision_id"], encoded))
        for candidate in candidate_records or []:
            candidate_json = canonical_json(candidate)
            if any(os.getenv(key) and os.environ[key] in candidate_json for key in ("OPENAI_API_KEY", "LCSC_AGENT_API_KEY")):
                raise RequirementAnalysisError("credential_in_proposal", "Candidate contains a configured API key")
            connection.execute(
                "INSERT INTO requirement_candidate_assumptions(candidate_id,project_id,input_id,proposal_digest,candidate_digest,base_revision_id,accepted_revision_id,snapshot) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (candidate["candidate_id"], project_id, input_id, digest, candidate["candidate_digest"],
                 current_id, revision_id, candidate_json))
            saved_candidate = connection.execute(
                "SELECT candidate_id,project_id,input_id,proposal_digest,candidate_digest,base_revision_id,accepted_revision_id,snapshot "
                "FROM requirement_candidate_assumptions WHERE candidate_id=?", (candidate["candidate_id"],)).fetchone()
            if saved_candidate != (candidate["candidate_id"], project_id, input_id, digest,
                                   candidate["candidate_digest"], current_id, revision_id, candidate_json):
                raise RequirementAnalysisError("readback_mismatch", "Candidate receipt readback failed")
            verify_candidate(candidate, inputs)
        encoded_details = canonical_json(details) if details is not None else None
        connection.execute(
            "INSERT INTO requirement_input_processing(input_id,project_id,revision_id,proposal_digest,processed_at,processing_type,processing_details) "
            "VALUES (?,?,?,?,?,?,?)", (input_id, project_id, revision_id, digest, now, processing_type, encoded_details))
        event_payload = canonical_json({
            "input_id": input_id, "revision_id": revision_id, "parent_revision_id": current_id, "proposal_digest": digest,
            "created_revision": created, "changed_item_ids": revision["changed_item_ids"] if created else [],
            "processing_type": processing_type, "processing_details": details, **(extra or {})})
        event_cursor = connection.execute(
            "INSERT INTO requirement_events(project_id,recorded_at,event_type,payload) VALUES (?,?,?,?)",
            (project_id, now, event_type, event_payload))
        saved = self._saved_revision(connection, project_id, revision_id, inputs)
        if saved != revision:
            raise RequirementAnalysisError("readback_mismatch", "Stored revision differs from the submitted snapshot")
        actual = connection.execute(
            "SELECT revision_id,processing_type,processing_details FROM requirement_input_processing WHERE input_id=?",
            (input_id,)).fetchone()
        if actual != (revision_id, processing_type, encoded_details):
            raise RequirementAnalysisError("readback_mismatch", "Stored processing record differs from the submitted decision")
        saved_event = connection.execute(
            "SELECT project_id,recorded_at,event_type,payload FROM requirement_events WHERE id=?", (event_cursor.lastrowid,)).fetchone()
        if saved_event != (project_id, now, event_type, event_payload):
            raise RequirementAnalysisError("readback_mismatch", "Stored audit event differs from the submitted decision")
        self._append_analysis_recoveries(connection, project_id, input_id, revision_id, digest)
        return {"revision": saved, "created_revision": created, "replayed": False, "processing_type": processing_type}

    def commit_clarification_answer(self, project_id: str, input_id: str, question_id: str,
                                    expected_revision: str, expected_question_digest: str,
                                    answer_kind: str = "free_text", expected_assumption_digest: str | None = None) -> dict[str, Any]:
        """Trusted local entry point only; accepts no model answer fields or source."""
        identity = {"operation": "record_clarification_answer", "input_id": input_id,
                                               "question_id": question_id, "expected_revision": expected_revision,
                                               "expected_question_digest": expected_question_digest}
        if answer_kind not in {"free_text", "adopt_recommendation"} or answer_kind == "free_text" and expected_assumption_digest is not None:
            raise RequirementAnalysisError("invalid_answer_kind", "Only an explicit adoption operation may bind an assumption")
        if answer_kind == "adopt_recommendation":
            identity.update(answer_kind=answer_kind, expected_assumption_digest=expected_assumption_digest)
        digest = hashlib.sha256(canonical_json(identity).encode("utf-8")).hexdigest()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            inputs = {i["input_id"]: i for i in self._requirement_inputs(connection, project_id)}
            if input_id not in inputs:
                raise RequirementAnalysisError("input_not_found", "Answer input does not belong to this project")
            processed = connection.execute(
                "SELECT proposal_digest,revision_id,processing_type,processing_details FROM requirement_input_processing WHERE input_id=?",
                (input_id,)).fetchone()
            if processed:
                if processed[0] != digest:
                    raise RequirementAnalysisError("input_already_processed", "This input was handled by a different operation")
                saved = self._saved_revision(connection, project_id, processed[1], inputs)
                details = json.loads(processed[3])
                if not any(a["answer_id"] == details["answer_id"] for a in saved["answers"]):
                    raise RequirementAnalysisError("readback_mismatch", "Saved answer is missing")
                return {"revision": saved, "answer_id": details["answer_id"], "created_revision": False,
                        "replayed": True, "processing_type": processed[2]}
            current = self._current_revision(connection, project_id)
            if current is None or expected_revision != current["revision_id"]:
                raise RequirementAnalysisError("stale_revision", "Answer must bind the current displayed revision")
            calculation_map = self._calculation_map(connection, project_id, inputs)
            verify_revision(current, inputs, calculation_map)
            self._verify_precheck_snapshot(current, inputs, calculation_map)
            question = next((q for q in current["questions"] if q["question_id"] == question_id), None)
            if question is None:
                raise RequirementAnalysisError("question_not_found", "Question does not belong to the current project revision")
            fingerprint = question_digest(current, question_id, inputs)
            if expected_question_digest != fingerprint:
                raise RequirementAnalysisError("stale_question", "Question digest does not match the displayed question")
            if question.get("requirement_key"):
                from comm_board_agent.requirements.domains import validate_current_domain_question
                validate_current_domain_question(current, question)
            adopted = None
            if answer_kind == "adopt_recommendation":
                from comm_board_agent.requirements.assumptions import validate_adoption
                adopted = validate_adoption(current, question, inputs[input_id]["raw_text"], inputs, expected_assumption_digest)
            previous_answer = None
            for (payload,) in connection.execute(
                    "SELECT payload FROM requirement_events WHERE project_id=? AND event_type='clarification_answer_recorded' ORDER BY id DESC",
                    (project_id,)):
                event = json.loads(payload)
                if event["question_id"] == question_id:
                    # A restore may branch before the latest answer. Only use
                    # answers that actually belong to this branch.
                    if not any(a["answer_id"] == event["answer_id"] for a in current["answers"]):
                        continue
                    if event["question_digest"] != fingerprint:
                        raise RequirementAnalysisError("stale_question", "Question meaning changed; the old answer cannot be reused")
                    previous_answer = next((a for a in current["answers"] if a["answer_id"] == event["answer_id"]), None)
                    if previous_answer is None:
                        raise RequirementAnalysisError("readback_mismatch", "Latest answer is missing from the current snapshot")
                    break
            details = {"question_id": question_id, "question_digest": fingerprint}
            if adopted:
                details.update(answer_kind=answer_kind, adopted_assumption_id=adopted["assumption_id"],
                               acknowledged_statement_digest=expected_assumption_digest)
            now = datetime.now(timezone.utc).isoformat()
            if previous_answer and previous_answer["answer_kind"] == answer_kind and inputs[previous_answer["input_id"]]["raw_text"] == inputs[input_id]["raw_text"]:
                details.update(answer_id=previous_answer["answer_id"], category="duplicate_answer",
                               reason="The same unchanged question already has this exact original answer.")
                result = self._commit_requirement_decision(connection, project_id, input_id, inputs, current, current,
                                                           digest, now, "no_change", details, "input_no_change")
            else:
                revision, answer = build_answer_revision(current, inputs[input_id], question_id, inputs, now,
                                                         answer_kind, expected_assumption_digest)
                details["answer_id"] = answer["answer_id"]
                result = self._commit_requirement_decision(
                    connection, project_id, input_id, inputs, current, revision, digest, now,
                    "clarification_answer", details, "clarification_answer_recorded", details)
            return {**result, "answer_id": details["answer_id"]}

    @staticmethod
    def _append_analysis_recoveries(connection: sqlite3.Connection, project_id: str, input_id: str,
                                    revision_id: str | None, successful_digest: str) -> None:
        # Called only after checking the actual stored revision/processing row,
        # inside that SAME business transaction. Any recovery failure rolls all
        # new business writes back, leaving the independent failure audit intact.
        errors = connection.execute(
            "SELECT f.error_id FROM requirement_analysis_failures f WHERE f.project_id=? AND f.input_id=? "
            "AND NOT EXISTS (SELECT 1 FROM requirement_analysis_recoveries r WHERE r.error_id=f.error_id) ORDER BY f.rowid",
            (project_id, input_id),
        ).fetchall()
        for (error_id,) in errors:
            recovery_id = uuid4().hex
            now = datetime.now(timezone.utc).isoformat()
            expected = (recovery_id, project_id, error_id, input_id, revision_id, successful_digest, now)
            connection.execute(
                "INSERT INTO requirement_analysis_recoveries(recovery_id,project_id,error_id,input_id,revision_id,successful_proposal_digest,recovered_at) "
                "VALUES (?,?,?,?,?,?,?)", expected,
            )
            actual = connection.execute(
                "SELECT recovery_id,project_id,error_id,input_id,revision_id,successful_proposal_digest,recovered_at "
                "FROM requirement_analysis_recoveries WHERE recovery_id=?", (recovery_id,),
            ).fetchone()
            if actual != expected:
                raise RequirementAnalysisError("readback_mismatch", "Stored recovery audit differs from the verified commit")

    @staticmethod
    def _saved_revision(connection: sqlite3.Connection, project_id: str, revision_id: str | None,
                        inputs: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
        if revision_id is None:
            return None
        row = connection.execute("SELECT snapshot FROM requirement_revisions WHERE project_id=? AND revision_id=?",
                                 (project_id, revision_id)).fetchone()
        if row is None:
            raise RequirementAnalysisError("readback_mismatch", "Referenced revision is missing")
        saved = json.loads(row[0])
        calculations = ProjectStore._calculation_map(connection, project_id, inputs)
        verify_revision(saved, inputs, calculations)
        ProjectStore._verify_precheck_snapshot(saved, inputs, calculations)
        return saved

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
