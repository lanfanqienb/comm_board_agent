"""Durable invalid_source rejection and atomic recovery, without network I/O."""

from __future__ import annotations

import copy
import json
import re
import socket
import sqlite3
from contextlib import closing

import pytest

from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


PROJECT = "source-recovery"
BUSINESS_TABLES = ("requirement_inputs", "requirement_revisions", "requirement_input_processing", "requirement_events")
AUDIT_TABLES = ("requirement_analysis_failures", "requirement_analysis_recoveries")


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    def forbidden(*_args, **_kwargs):
        pytest.fail("Invalid-source recovery tests must remain offline")

    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "connect_ex", forbidden)


class ForbiddenEda:
    def __getattr__(self, name):
        pytest.fail(f"Source recovery must not call EDA: {name}")


def execute(store, proposal):
    registry = make_registry(ForbiddenEda(), RequirementsService(store, PROJECT), include_eda=False)
    return registry.execute("propose_requirement_analysis", json.dumps(proposal, ensure_ascii=False))


def read(store):
    return RequirementsService(ProjectStore(store.root), PROJECT).read_requirement_state(PROJECT)


def snapshot(store, tables=BUSINESS_TABLES):
    with closing(sqlite3.connect(store.database)) as connection:
        return {table: connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall() for table in tables}


def ingest(store, message_id, text, project_id=PROJECT):
    return RequirementsService(store, project_id).ingest_input(
        project_id=project_id, task_id="requirements", client_message_id=message_id, raw_text=text,
    )


def proposal_for(original, expected_revision, content):
    source = {"kind": "user_text", "input_id": original["input_id"], "start": 0,
              "end": len(original["raw_text"]), "quote": original["raw_text"]}
    return {"input_id": original["input_id"], "expected_revision": expected_revision,
            "goal": {"goal_text": "温度记录器", "goal_source": [copy.deepcopy(source)]},
            "item_patches": [{"operation": "add", "content": content, "category": "performance", "priority": "must",
                              "status": "user_stated", "sources": [source], "verification_method": "检查记录器相应功能"}]}


@pytest.fixture(params=[False, True], ids=["no-old-revision", "with-old-revision"])
def case(tmp_path, request):
    store = ProjectStore(tmp_path)
    previous = None
    if request.param:
        old = ingest(store, "old-goal", "做一个电池供电的温度记录器。")
        result = execute(store, proposal_for(old, None, "记录器使用电池供电。"))
        assert result["ok"] is True
        previous = result["current_revision"]
    original = ingest(store, "needs-fix", "温度记录器每秒记录一次。")
    good = proposal_for(original, previous["revision_id"] if previous else None, "每秒记录一次。")
    bad = copy.deepcopy(good)
    bad["item_patches"][0]["sources"][0]["quote"] = "forged source quote"
    return store, original, previous, good, bad


def fail_and_restart(case):
    store, original, previous, _good, bad = case
    result = execute(store, bad)
    assert result["ok"] is False and result["error"] == "invalid_source"
    state = read(store)
    assert state["stage_status"] == "ERROR_RECOVERABLE", state
    assert state["readiness"]["design_ready"] is False
    assert state["current_revision"] == previous
    assert original["input_id"] in state["unprocessed_input_ids"]
    assert state["recoverable_error_id"] == result["recoverable_error_id"]
    return result, state


def test_failure_survives_restart_with_minimal_audit_and_unchanged_business(case, monkeypatch):
    store, original, previous, _good, bad = case
    marker = "private-api-key-not-for-failure-audit"
    monkeypatch.setenv("OPENAI_API_KEY", marker)
    bad["item_patches"][0]["sources"][0]["quote"] = marker
    before = snapshot(store)
    result, state = fail_and_restart(case)
    assert snapshot(store) == before
    assert len(state["analysis_failures"]) == 1
    assert state["analysis_recoveries"] == []
    assert state["recoverable_errors"] == state["analysis_failures"]
    failure = state["analysis_failures"][0]
    assert set(failure) == {"error_id", "project_id", "input_id", "proposal_digest", "error_code",
                            "base_revision_id", "reason", "failed_at"}
    assert failure["error_id"] == result["recoverable_error_id"]
    assert failure["project_id"] == PROJECT and failure["input_id"] == original["input_id"]
    assert failure["error_code"] == "invalid_source" and failure["reason"]
    assert failure["base_revision_id"] == (previous["revision_id"] if previous else None)
    assert re.fullmatch(r"[0-9a-f]{64}", failure["proposal_digest"])
    assert marker.encode() not in store.database.read_bytes()


def test_identical_failed_retry_has_one_immutable_effect(case):
    store, _original, _previous, _good, bad = case
    first, state = fail_and_restart(case)
    before = snapshot(store, BUSINESS_TABLES + AUDIT_TABLES)
    repeated = execute(ProjectStore(store.root), bad)
    assert repeated["ok"] is False and repeated["error"] == "invalid_source"
    assert repeated["recoverable_error_id"] == first["recoverable_error_id"]
    assert snapshot(store, BUSINESS_TABLES + AUDIT_TABLES) == before
    assert read(store)["analysis_failures"] == state["analysis_failures"]


def test_corrected_proposal_recovers_after_commit_and_replay_is_idempotent(case):
    store, original, previous, good, _bad = case
    failed, state = fail_and_restart(case)
    accepted = execute(ProjectStore(store.root), good)
    assert accepted["ok"] is True, accepted
    after = read(store)
    assert after["stage_status"] == "READY_FOR_CONFIRMATION"
    assert after["recoverable_errors"] == [] and after["recoverable_error_id"] is None
    assert after["analysis_failures"] == state["analysis_failures"]
    assert after["unprocessed_input_ids"] == []
    assert after["current_revision"]["revision_no"] == (2 if previous else 1)
    assert len(after["analysis_recoveries"]) == 1
    recovery = after["analysis_recoveries"][0]
    assert recovery["error_id"] == failed["recoverable_error_id"]
    assert recovery["input_id"] == original["input_id"]
    assert recovery["revision_id"] == accepted["accepted_revision_id"]
    assert recovery["recovered_at"] and recovery["successful_proposal_digest"]
    before_retry = snapshot(store, BUSINESS_TABLES + AUDIT_TABLES)
    replay = execute(ProjectStore(store.root), good)
    assert replay["ok"] is True and replay["replayed"] is True
    assert snapshot(store, BUSINESS_TABLES + AUDIT_TABLES) == before_retry


def test_other_input_success_does_not_clear_error_and_correction_requires_latest_version(case):
    store, original, previous, good, _bad = case
    failed, state = fail_and_restart(case)
    other = ingest(store, "other-input", "温度记录器需要低电量告警。")
    other_proposal = proposal_for(other, previous["revision_id"] if previous else None, "低电量时告警。")
    accepted = execute(store, other_proposal)
    assert accepted["ok"] is True
    after_other = read(store)
    assert after_other["stage_status"] == "ERROR_RECOVERABLE"
    assert after_other["recoverable_error_id"] == failed["recoverable_error_id"]
    assert after_other["analysis_recoveries"] == []
    assert after_other["analysis_failures"] == state["analysis_failures"]
    assert after_other["unprocessed_input_ids"] == [original["input_id"]]
    before_stale = snapshot(store, BUSINESS_TABLES + AUDIT_TABLES)
    stale = execute(store, good)
    assert stale["ok"] is False and stale["error"] == "stale_revision"
    assert snapshot(store, BUSINESS_TABLES + AUDIT_TABLES) == before_stale
    corrected = {**good, "expected_revision": accepted["current_revision_id"]}
    assert execute(store, corrected)["ok"] is True
    assert read(store)["recoverable_errors"] == []


def test_recovery_insert_failure_rolls_back_business_and_preserves_original_failure(case):
    store, original, previous, good, _bad = case
    failed, state = fail_and_restart(case)
    before = snapshot(store, BUSINESS_TABLES + AUDIT_TABLES)
    with closing(sqlite3.connect(store.database)) as connection:
        connection.execute("CREATE TRIGGER fail_recovery BEFORE INSERT ON requirement_analysis_recoveries "
                           "BEGIN SELECT RAISE(ABORT, 'simulated recovery failure'); END")
    rejected = execute(store, good)
    assert rejected["ok"] is False and rejected["error"] == "tool_error"
    assert "simulated recovery failure" in rejected["message"]
    assert snapshot(store, BUSINESS_TABLES + AUDIT_TABLES) == before
    after = read(store)
    assert after["stage_status"] == "ERROR_RECOVERABLE"
    assert after["current_revision"] == previous
    assert after["recoverable_error_id"] == failed["recoverable_error_id"]
    assert after["analysis_failures"] == state["analysis_failures"]
    assert after["unprocessed_input_ids"] == [original["input_id"]]
    with closing(sqlite3.connect(store.database)) as connection:
        connection.execute("DROP TRIGGER fail_recovery")
    assert execute(ProjectStore(store.root), good)["ok"] is True
    assert len(read(store)["analysis_recoveries"]) == 1


def test_failure_on_second_recovery_rolls_back_first_recovery_and_business(case):
    store, _original, _previous, good, bad = case
    fail_and_restart(case)
    another_bad = copy.deepcopy(bad)
    another_bad["item_patches"][0]["sources"][0]["quote"] = "another invalid quote"
    assert execute(store, another_bad)["error"] == "invalid_source"
    assert len(read(store)["recoverable_errors"]) == 2
    before = snapshot(store, BUSINESS_TABLES + AUDIT_TABLES)
    with closing(sqlite3.connect(store.database)) as connection:
        connection.execute("CREATE TRIGGER fail_second_recovery BEFORE INSERT ON requirement_analysis_recoveries "
                           "WHEN (SELECT COUNT(*) FROM requirement_analysis_recoveries)>=1 "
                           "BEGIN SELECT RAISE(ABORT, 'second recovery failed'); END")
    result = execute(store, good)
    assert result["ok"] is False and result["error"] == "tool_error"
    assert "second recovery failed" in result["message"]
    assert snapshot(store, BUSINESS_TABLES + AUDIT_TABLES) == before
    assert read(store)["stage_status"] == "ERROR_RECOVERABLE"
    with closing(sqlite3.connect(store.database)) as connection:
        connection.execute("DROP TRIGGER fail_second_recovery")
    assert execute(store, good)["ok"] is True
    state = read(store)
    assert state["recoverable_errors"] == []
    assert len(state["analysis_failures"]) == len(state["analysis_recoveries"]) == 2
    after = snapshot(store, BUSINESS_TABLES + AUDIT_TABLES)
    assert execute(ProjectStore(store.root), good)["replayed"] is True
    assert snapshot(store, BUSINESS_TABLES + AUDIT_TABLES) == after


@pytest.mark.parametrize("out_of_scope", ["missing-input", "foreign-input", "invalid-arguments", "stale-revision", "already-processed"])
def test_unattributable_inputs_and_other_error_codes_do_not_create_failure_audits(case, out_of_scope):
    store, _original, _previous, good, bad = case
    rejected = copy.deepcopy(bad)
    expected = "input_not_found"
    if out_of_scope == "missing-input":
        rejected["input_id"] = "missing"
    elif out_of_scope == "foreign-input":
        rejected["input_id"] = ingest(store, "foreign", "other project", project_id="another-project")["input_id"]
    elif out_of_scope == "invalid-arguments":
        rejected["item_patches"][0]["sources"][0]["start"] = False
        expected = "invalid_arguments"
    elif out_of_scope == "stale-revision":
        rejected["expected_revision"] = "stale-base"
        expected = "stale_revision"
    else:
        assert execute(store, good)["ok"] is True
        expected = "input_already_processed"
    before = snapshot(store)
    result = execute(store, rejected)
    assert result["ok"] is False and result["error"] == expected
    assert snapshot(store) == before
    if out_of_scope == "invalid-arguments":
        failures = read(store)["analysis_failures"]
        assert len(failures) == 1 and failures[0]["error_code"] == "invalid_arguments"
        assert read(store)["stage_status"] == "ERROR_RECOVERABLE"
    else:
        assert read(store)["analysis_failures"] == []
        assert read(store)["stage_status"] == ("READY_FOR_CONFIRMATION" if out_of_scope == "already-processed" else "ANALYZING")
    assert read(store)["analysis_recoveries"] == []


@pytest.mark.parametrize("table", AUDIT_TABLES)
@pytest.mark.parametrize("operation", ["UPDATE", "DELETE"])
def test_failure_and_recovery_records_are_append_only(case, table, operation):
    store, _original, _previous, good, _bad = case
    fail_and_restart(case)
    if table == "requirement_analysis_recoveries":
        assert execute(store, good)["ok"] is True
    before = snapshot(store, BUSINESS_TABLES + AUDIT_TABLES)
    column = "reason" if table == "requirement_analysis_failures" else "recovered_at"
    statement = f"UPDATE {table} SET {column}='changed'" if operation == "UPDATE" else f"DELETE FROM {table}"
    with closing(sqlite3.connect(store.database)) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(statement)
    assert snapshot(store, BUSINESS_TABLES + AUDIT_TABLES) == before


def test_null_revision_ordinary_chat_recovers_only_after_verified_no_change_commit(tmp_path):
    store = ProjectStore(tmp_path)
    original = ingest(store, "greeting", "你好")
    source = {"kind": "user_text", "input_id": original["input_id"], "start": 0, "end": 2, "quote": "你好"}
    good = {"processing_type": "no_change", "input_id": original["input_id"], "expected_revision": None,
            "no_change_category": "ordinary_chat", "no_change_reason": "用户仅发送普通问候，没有新增硬件条件。",
            "no_change_sources": [source]}
    bad = copy.deepcopy(good)
    bad["no_change_sources"][0]["quote"] = "伪造"
    assert execute(store, bad)["error"] == "invalid_source"
    assert read(store)["stage_status"] == "ERROR_RECOVERABLE"
    result = execute(store, good)
    assert result["ok"] is True and result["accepted_revision_id"] is None
    state = read(store)
    assert state["stage_status"] == "EMPTY" and state["current_revision"] is None
    assert state["readiness"]["completeness_status"] == "not_assessed"
    assert state["recoverable_errors"] == []
    assert len(state["analysis_recoveries"]) == 1 and state["analysis_recoveries"][0]["revision_id"] is None
