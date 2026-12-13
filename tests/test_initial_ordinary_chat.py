"""Null-revision ordinary-chat boundary; real SQLite, real tools, no network."""

from __future__ import annotations

import json
import socket
import sqlite3
from contextlib import closing

import pytest

from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


PROJECT = "initial-chat"


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    def forbidden(*_args, **_kwargs):
        pytest.fail("Initial ordinary-chat tests must remain offline")

    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "connect_ex", forbidden)


class ForbiddenEda:
    def __getattr__(self, name):
        pytest.fail(f"Ordinary chat must not call EDA: {name}")


def ingest(store, raw_text="你好", message_id="greeting", project_id=PROJECT):
    return RequirementsService(store, project_id).ingest_input(
        project_id=project_id, task_id="requirements", client_message_id=message_id, raw_text=raw_text,
    )


def source_of(original):
    return {"kind": "user_text", "input_id": original["input_id"], "start": 0,
            "end": len(original["raw_text"]), "quote": original["raw_text"]}


def greeting_proposal(original):
    return {"processing_type": "no_change", "input_id": original["input_id"], "expected_revision": None,
            "no_change_category": "ordinary_chat", "no_change_reason": "用户只发送纯问候，没有提出硬件设计条件。",
            "no_change_sources": [source_of(original)]}


def goal_proposal(original):
    return {"input_id": original["input_id"], "expected_revision": None,
            "goal": {"goal_text": "温度记录器", "goal_source": [source_of(original)]},
            "item_patches": [{"operation": "add", "content": "电池供电的温度记录器。", "category": "power",
                              "priority": "must", "status": "user_stated", "sources": [source_of(original)],
                              "verification_method": "检查供电来源和温度记录功能"}]}


def execute(store, proposal, project_id=PROJECT):
    registry = make_registry(ForbiddenEda(), RequirementsService(store, project_id), include_eda=False)
    return registry.execute("propose_requirement_analysis", json.dumps(proposal, ensure_ascii=False))


def read(store, project_id=PROJECT):
    return RequirementsService(ProjectStore(store.root), project_id).read_requirement_state(project_id)


def rows(store):
    with closing(sqlite3.connect(store.database)) as connection:
        return {table: connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
                for table in ("requirement_inputs", "requirement_revisions", "requirement_input_processing", "requirement_events")}


def assert_empty_processed_state(state, input_id):
    assert state["ok"] is True
    assert state["current_revision"] is None
    assert state["current_revision_id"] is None
    assert state["unprocessed_input_ids"] == []
    assert state["stage_status"] == "EMPTY"
    assert state["readiness"]["completeness_status"] == "not_assessed"
    assert state["readiness"]["design_ready"] is False
    original = next(item for item in state["inputs"] if item["input_id"] == input_id)
    assert original["processing_status"] == "processed"
    assert original["processed_revision_id"] is None
    assert original["processing_type"] == "no_change"
    assert original["processed_at"]


def test_initial_greeting_persists_processing_and_event_without_any_revision(tmp_path):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    proposal = greeting_proposal(original)
    result = execute(store, proposal)
    assert result["ok"] is True, result
    assert result["accepted_revision_id"] is None
    assert result["created_revision"] is False and result["replayed"] is False
    assert_empty_processed_state(result, original["input_id"])
    state = read(store)
    assert_empty_processed_state(state, original["input_id"])
    stored = rows(store)
    assert len(stored["requirement_inputs"]) == 1
    assert stored["requirement_revisions"] == []
    assert len(stored["requirement_input_processing"]) == 1
    assert len(stored["requirement_events"]) == 1
    event = store.requirement_events(PROJECT)[0]
    assert event["event_type"] == "input_no_change"
    assert event["payload"]["revision_id"] is None
    assert event["payload"]["created_revision"] is False
    assert event["payload"]["processing_details"]["reason"] == proposal["no_change_reason"]
    assert event["payload"]["processing_details"]["sources"] == proposal["no_change_sources"]
    assert event["payload"]["processing_details"]["reference_revision_id"] is None
    assert state["inputs"][0]["raw_text"] == "你好"


def test_initial_greeting_retry_and_changed_reason_preserve_original_records(tmp_path):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    proposal = greeting_proposal(original)
    assert execute(store, proposal)["ok"] is True
    before = rows(store)
    replay = execute(ProjectStore(tmp_path), proposal)
    assert replay["ok"] is True and replay["replayed"] is True
    assert replay["accepted_revision_id"] is None
    assert_empty_processed_state(replay, original["input_id"])
    assert rows(store) == before
    changed = {**proposal, "no_change_reason": "这条消息仅向助手致意，未增加需求。"}
    rejected = execute(store, changed)
    assert rejected["ok"] is False and rejected["error"] == "input_already_processed"
    assert rows(store) == before


def test_hardware_goal_after_greeting_starts_at_revision_one_and_old_replay_accepts_null(tmp_path):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    greeting = greeting_proposal(original)
    assert execute(store, greeting)["ok"] is True
    target = ingest(store, "做一个电池供电的温度记录器。", "hardware-goal")
    result = execute(store, goal_proposal(target))
    assert result["ok"] is True, result
    revision = result["current_revision"]
    assert revision["revision_no"] == 1
    assert revision["parent_revision_id"] is None
    assert revision["goal_text"] == "温度记录器"
    assert result["unprocessed_input_ids"] == []
    assert result["inputs"][0]["processing_status"] == "processed"
    assert result["inputs"][0]["processed_revision_id"] is None
    assert result["inputs"][1]["processed_revision_id"] == revision["revision_id"]
    before = rows(store)
    replay = execute(ProjectStore(tmp_path), greeting)
    assert replay["ok"] is True and replay["replayed"] is True
    assert replay["accepted_revision_id"] is None
    assert replay["current_revision"] == revision
    assert rows(store) == before


@pytest.mark.parametrize("with_metadata", [False, True], ids=["legacy-five-columns", "previous-seven-columns"])
def test_real_not_null_database_migration_preserves_records_and_accepts_null_processing(tmp_path, with_metadata):
    store = ProjectStore(tmp_path)
    original = ingest(store, "做一个电池供电的温度记录器。", "existing-goal")
    proposal = goal_proposal(original)
    first = execute(store, proposal)
    assert first["ok"] is True
    common = "input_id,project_id,revision_id,proposal_digest,processed_at"
    columns = common + (",processing_type,processing_details" if with_metadata else "")
    # Build the real historical NOT NULL table around existing saved records;
    # then let the production constructor migrate it. No fake store is used.
    with closing(sqlite3.connect(store.database)) as connection:
        with connection:
            metadata = ",processing_type TEXT NOT NULL DEFAULT 'legacy_analysis',processing_details TEXT" if with_metadata else ""
            connection.execute("CREATE TABLE old_processing (input_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, "
                               "revision_id TEXT NOT NULL, proposal_digest TEXT NOT NULL, processed_at TEXT NOT NULL" + metadata +
                               ",FOREIGN KEY(project_id,input_id) REFERENCES requirement_inputs(project_id,input_id),"
                               "FOREIGN KEY(project_id,revision_id) REFERENCES requirement_revisions(project_id,revision_id))")
            connection.execute(f"INSERT INTO old_processing ({columns}) SELECT {columns} FROM requirement_input_processing")
            connection.execute("DROP TABLE requirement_input_processing")
            connection.execute("ALTER TABLE old_processing RENAME TO requirement_input_processing")
            for operation in ("UPDATE", "DELETE"):
                connection.execute(f"CREATE TRIGGER requirement_input_processing_no_{operation.lower()} "
                                   f"BEFORE {operation} ON requirement_input_processing BEGIN "
                                   "SELECT RAISE(ABORT, 'InputProcessing is append-only'); END")
            connection.execute("CREATE INDEX previous_processing_time_idx ON requirement_input_processing(processed_at)")
        assert next(row for row in connection.execute("PRAGMA table_info(requirement_input_processing)") if row[1] == "revision_id")[3] == 1
        before_processing = connection.execute(f"SELECT {columns} FROM requirement_input_processing").fetchall()
    before = rows(store)
    migrated = ProjectStore(tmp_path)
    with closing(sqlite3.connect(migrated.database)) as connection:
        assert next(row for row in connection.execute("PRAGMA table_info(requirement_input_processing)") if row[1] == "revision_id")[3] == 0
        assert connection.execute(f"SELECT {columns} FROM requirement_input_processing").fetchall() == before_processing
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert connection.execute("SELECT name FROM sqlite_master WHERE type='index' AND name='previous_processing_time_idx'").fetchone()
    after = rows(migrated)
    for table in ("requirement_inputs", "requirement_revisions", "requirement_events"):
        assert after[table] == before[table]
    # The pre-existing retry digest must remain usable and cause no new effects.
    before_retry = rows(migrated)
    replay = execute(migrated, proposal)
    assert replay["ok"] is True and replay["replayed"] is True
    assert replay["accepted_revision_id"] == first["accepted_revision_id"]
    assert rows(migrated) == before_retry
    greeting = ingest(migrated, project_id="new-project")
    result = execute(migrated, greeting_proposal(greeting), project_id="new-project")
    assert result["ok"] is True, result
    assert result["accepted_revision_id"] is None
    assert_empty_processed_state(read(migrated, "new-project"), greeting["input_id"])
    with closing(sqlite3.connect(migrated.database)) as connection:
        assert connection.execute(f"SELECT {columns} FROM requirement_input_processing WHERE input_id=?", (original["input_id"],)).fetchall() == before_processing
        assert connection.execute("SELECT revision_id FROM requirement_input_processing WHERE input_id=?", (greeting["input_id"],)).fetchone() == (None,)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        for statement in ("UPDATE requirement_input_processing SET processed_at='changed'",
                          "DELETE FROM requirement_input_processing"):
            with pytest.raises(sqlite3.IntegrityError, match="append-only"):
                connection.execute(statement)


@pytest.mark.parametrize("text", ["你好，但要改成 USB 供电", "你好，做一个温度记录器", "hello, change the power supply"])
def test_initial_mixed_hardware_input_is_not_ordinary_chat(tmp_path, text):
    store = ProjectStore(tmp_path)
    original = ingest(store, text)
    before = rows(store)
    result = execute(store, greeting_proposal(original))
    assert result["ok"] is False and result["error"] == "no_change_not_supported"
    state = read(store)
    assert state["unprocessed_input_ids"] == [original["input_id"]]
    assert state["current_revision"] is None
    assert rows(store) == before


@pytest.mark.parametrize("operation", ["UPDATE", "DELETE"])
def test_null_revision_processing_record_remains_append_only(tmp_path, operation):
    store = ProjectStore(tmp_path)
    assert execute(store, greeting_proposal(ingest(store)))["ok"] is True
    before = rows(store)
    statement = "UPDATE requirement_input_processing SET processed_at='changed'" if operation == "UPDATE" else "DELETE FROM requirement_input_processing"
    with closing(sqlite3.connect(store.database)) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(statement)
    assert rows(store) == before


def test_initial_greeting_processing_failure_rolls_back_without_any_revision(tmp_path):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    before = rows(store)
    with closing(sqlite3.connect(store.database)) as connection:
        connection.execute("CREATE TRIGGER fail_initial_greeting BEFORE INSERT ON requirement_input_processing "
                           "BEGIN SELECT RAISE(ABORT, 'initial greeting storage failure'); END")
    result = execute(store, greeting_proposal(original))
    assert result["ok"] is False and result["error"] == "tool_error"
    assert "initial greeting storage failure" in result["message"]
    assert rows(store) == before
    assert read(store)["unprocessed_input_ids"] == [original["input_id"]]


def test_null_revision_cannot_be_used_for_content_change_processing(tmp_path):
    store = ProjectStore(tmp_path)
    original = ingest(store, "做温度记录器。")
    with closing(sqlite3.connect(store.database)) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            connection.execute("INSERT INTO requirement_input_processing "
                               "(input_id,project_id,revision_id,proposal_digest,processed_at,processing_type) "
                               "VALUES (?,?,NULL,'digest','time','content_change')", (original["input_id"], PROJECT))
    assert read(store)["unprocessed_input_ids"] == [original["input_id"]]
