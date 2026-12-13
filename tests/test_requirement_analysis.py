"""Offline generic-analysis contracts against real temporary SQLite storage."""

from __future__ import annotations

import copy
import hashlib
import json
import socket
import sqlite3
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest

from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


PROJECT = "logger"
RAW = "  做温度记录器。\r\n每分钟记录一次，连续保存30天。🌡️ e\u0301  "


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    def forbidden(*_args, **_kwargs):
        pytest.fail("Generic requirement analysis must remain offline")

    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "connect_ex", forbidden)


class ForbiddenEda:
    def __getattr__(self, name):
        pytest.fail(f"Generic analysis must not call EDA: {name}")


def registry_for(store):
    return make_registry(ForbiddenEda(), RequirementsService(store, PROJECT), include_eda=False)


def ingest(store, message_id="m1", *, project_id=PROJECT, raw_text=RAW):
    return RequirementsService(store, project_id).ingest_input(
        project_id=project_id, task_id="requirements", client_message_id=message_id, raw_text=raw_text,
    )


def proposal_for(original, expected_revision=None):
    source = {"kind": "user_text", "input_id": original["input_id"],
              "start": 0, "end": len(original["raw_text"]), "quote": original["raw_text"]}
    return {
        "input_id": original["input_id"], "expected_revision": expected_revision,
        "goal": {"goal_text": "温度记录器", "goal_source": [copy.deepcopy(source)]},
        "domain_suggestions": [{"domain_key": "temperature_logger", "sources": [copy.deepcopy(source)]}],
        "item_patches": [{"operation": "add", "content": "每分钟记录一次，连续保存30天。",
                          "category": "performance", "priority": "must", "status": "user_stated",
                          "sources": [copy.deepcopy(source)], "verification_method": "检查数据记录时间戳和保存期限"}],
        "question_suggestions": [], "assumption_suggestions": [],
    }


def no_change_for(original, expected_revision, *, category="continuation"):
    return {
        "processing_type": "no_change", "input_id": original["input_id"],
        "expected_revision": expected_revision, "no_change_category": category,
        "no_change_reason": "用户仅请求继续已有分析，没有补充或修改硬件条件。",
        "no_change_sources": [{"kind": "user_text", "input_id": original["input_id"],
                               "start": 0, "end": len(original["raw_text"]), "quote": original["raw_text"]}],
    }


def execute(store, proposal):
    return registry_for(store).execute("propose_requirement_analysis", json.dumps(proposal, ensure_ascii=False))


def read(store):
    # Fresh production objects ensure assertions concern committed data.
    return RequirementsService(ProjectStore(store.root), PROJECT).read_requirement_state(PROJECT)


def counts(store):
    with closing(sqlite3.connect(store.database)) as connection:
        return {table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in ("requirement_inputs", "requirement_revisions", "requirement_input_processing", "requirement_events")}


def assert_pending(store, input_id, previous_revision=None):
    state = read(store)
    assert state["current_revision"] == previous_revision
    assert input_id in state["unprocessed_input_ids"]
    saved = next(item for item in state["inputs"] if item["input_id"] == input_id)
    assert saved["processing_status"] == "unprocessed"
    assert saved["processed_revision_id"] is None
    assert saved["processed_at"] is None
    assert state["readiness"]["design_ready"] is False


@pytest.mark.parametrize("changed", [{"raw_text": "different original"}, {"task_id": "different-task"}],
                         ids=["different-text", "different-task"])
def test_same_message_id_with_different_payload_is_rejected(tmp_path, changed):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    service = RequirementsService(ProjectStore(tmp_path), PROJECT)
    message = {"project_id": PROJECT, "task_id": "requirements", "client_message_id": "m1", "raw_text": RAW}
    with pytest.raises(ValueError, match="idempotency_conflict"):
        service.ingest_input(**{**message, **changed})
    assert read(store)["inputs"] == [original]
    assert counts(store)["requirement_inputs"] == 1


@pytest.mark.parametrize("statement", ["UPDATE requirement_inputs SET raw_text='changed'", "DELETE FROM requirement_inputs"],
                         ids=["update", "delete"])
def test_raw_input_is_append_only_at_sql_boundary(tmp_path, statement):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    with closing(sqlite3.connect(store.database)) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(statement)
    assert read(store)["inputs"] == [original]


@pytest.mark.parametrize("location", ["goal", "domain", "item"])
@pytest.mark.parametrize("invalid", ["forged-quote", "normalized-quote", "end-outside", "empty-span",
                                     "negative-start", "boolean-start", "missing-input", "foreign-input"])
def test_invalid_source_rejected_without_processing_input(tmp_path, location, invalid):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    proposal = proposal_for(original)
    source = {"goal": proposal["goal"]["goal_source"][0],
              "domain": proposal["domain_suggestions"][0]["sources"][0],
              "item": proposal["item_patches"][0]["sources"][0]}[location]
    if invalid == "forged-quote":
        source["quote"] = "not the user's words"
    elif invalid == "normalized-quote":
        source["quote"] = unicodedata.normalize("NFC", RAW)
        assert source["quote"] != RAW  # Raw quotes must not be normalized.
    elif invalid == "end-outside":
        source["end"] = len(RAW) + 1
    elif invalid == "empty-span":
        source["start"] = source["end"]
    elif invalid == "negative-start":
        source["start"] = -1
    elif invalid == "boolean-start":
        source["start"] = False
    elif invalid == "missing-input":
        source["input_id"] = "nonexistent-input"
    else:
        source["input_id"] = ingest(store, project_id="another-project")["input_id"]
    before = counts(store)
    result = execute(store, proposal)
    assert result["ok"] is False
    assert result["error"] == ("invalid_arguments" if invalid in {"negative-start", "boolean-start"} else "invalid_source")
    assert_pending(store, original["input_id"])
    assert read(store)["inputs"] == [original]
    # Business rows/counts remain protected. Attributable validation failures
    # may add only a separate immutable failure audit, never a recovery.
    assert counts(store) == before
    state = read(store)
    assert len(state["analysis_failures"]) == 1
    assert state["analysis_failures"][0]["error_code"] == result["error"]
    assert state["analysis_recoveries"] == []
    assert state["stage_status"] == "ERROR_RECOVERABLE"


@pytest.mark.parametrize("invalid", ["missing", "foreign"])
def test_trigger_input_must_belong_to_current_project(tmp_path, invalid):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    proposal = proposal_for(original)
    proposal["input_id"] = "missing" if invalid == "missing" else ingest(store, project_id="other")["input_id"]
    before = counts(store)
    result = execute(store, proposal)
    assert result["ok"] is False
    assert result["error"] == "input_not_found"
    assert_pending(store, original["input_id"])
    assert counts(store) == before


@pytest.mark.parametrize("expected", [None, "old-or-invented-revision"])
def test_stale_expected_revision_rejected_without_changing_current(tmp_path, expected):
    store = ProjectStore(tmp_path)
    first = execute(store, proposal_for(ingest(store)))
    assert first["ok"] is True
    current = first["current_revision"]
    original = ingest(store, "m2")
    before = counts(store)
    result = execute(store, proposal_for(original, expected))
    assert result["ok"] is False
    assert result["error"] == "stale_revision"
    assert_pending(store, original["input_id"], current)
    assert counts(store) == before


@pytest.mark.parametrize("has_previous", [False, True], ids=["first-revision", "later-revision"])
def test_processing_insert_failure_rolls_back_revision_and_audit(tmp_path, has_previous):
    store = ProjectStore(tmp_path)
    previous = execute(store, proposal_for(ingest(store)))["current_revision"] if has_previous else None
    original = ingest(store, "to-fail")
    proposal = proposal_for(original, previous["revision_id"] if previous else None)
    if has_previous:
        proposal["item_patches"][0]["content"] = "增加温度数据记录功能。"
    before = counts(store)
    # A real SQLite failure AFTER the revision INSERT proves atomic rollback;
    # no fake production handler or fabricated successful tool result is used.
    with closing(sqlite3.connect(store.database)) as connection:
        connection.execute("CREATE TRIGGER fail_processing BEFORE INSERT ON requirement_input_processing "
                           "BEGIN SELECT RAISE(ABORT, 'simulated storage failure'); END")
    result = execute(store, proposal)
    assert result["ok"] is False
    assert result["error"] == "tool_error"
    assert "simulated storage failure" in result["message"]
    assert counts(store) == before
    assert_pending(store, original["input_id"], previous)
    with closing(sqlite3.connect(store.database)) as connection:
        connection.execute("DROP TRIGGER fail_processing")
    result = execute(ProjectStore(tmp_path), proposal)
    assert result["ok"] is True
    assert result["current_revision"]["revision_no"] == (2 if has_previous else 1)


@pytest.mark.parametrize("table", ["requirement_revisions", "requirement_input_processing"])
@pytest.mark.parametrize("operation", ["UPDATE", "DELETE"])
def test_revision_and_processing_records_are_append_only(tmp_path, table, operation):
    store = ProjectStore(tmp_path)
    saved = execute(store, proposal_for(ingest(store)))
    assert saved["ok"] is True
    before = counts(store)
    statement = f"DELETE FROM {table}" if operation == "DELETE" else f"UPDATE {table} SET project_id='tampered'"
    with closing(sqlite3.connect(store.database)) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(statement)
    assert read(store)["current_revision"] == saved["current_revision"]
    assert counts(store) == before


def test_success_creates_sourced_revision_and_separate_processing_record(tmp_path):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    result = execute(store, proposal_for(original))
    assert result["ok"] is True
    state = read(store)
    revision = state["current_revision"]
    assert revision == result["current_revision"]
    assert revision["revision_no"] == 1 and revision["parent_revision_id"] is None
    assert revision["goal_text"] == "温度记录器"
    assert revision["domain_context"]["domains"][0]["domain_key"] == "temperature_logger"
    item = revision["items"][0]
    assert item["item_id"] and item["revision_id"] == revision["revision_id"]
    assert item["category"] == "performance" and item["priority"] == "must"
    assert item["status"] == "user_stated" and item["verification_method"]
    for source in [revision["goal_source"][0], revision["domain_context"]["domains"][0]["sources"][0], item["sources"][0]]:
        assert source["input_id"] == original["input_id"]
        assert source["quote"] == RAW[source["start"]:source["end"]]
    assert revision["applied_rule_packages"] == []
    assert state["readiness"]["completeness_status"] in {"unverified", "incomplete"}
    assert state["readiness"]["design_ready"] is False
    assert state["readiness"]["record_confirmed"] is False
    assert state["readiness"]["missing_required_fields"] == []
    assert state["unprocessed_input_ids"] == []
    assert state["inputs"][0]["processing_status"] == "processed"
    assert state["inputs"][0]["processed_revision_id"] == revision["revision_id"]
    assert state["inputs"][0]["processed_at"]
    with closing(sqlite3.connect(store.database)) as connection:
        assert "processing_status" not in {row[1] for row in connection.execute("PRAGMA table_info(requirement_inputs)")}
        assert connection.execute("SELECT raw_text FROM requirement_inputs").fetchone()[0] == RAW
    assert counts(store) == {"requirement_inputs": 1, "requirement_revisions": 1,
                            "requirement_input_processing": 1, "requirement_events": 1}


def test_later_revision_retains_stable_item_ids_and_original_snapshot(tmp_path):
    store = ProjectStore(tmp_path)
    first = execute(store, proposal_for(ingest(store)))["current_revision"]
    proposal = proposal_for(ingest(store, "m2"), first["revision_id"])
    proposal["item_patches"][0]["content"] = "增加温度数据记录功能。"
    proposal.pop("goal")
    proposal["domain_suggestions"] = []
    second = execute(store, proposal)["current_revision"]
    assert second["revision_no"] == 2
    assert second["parent_revision_id"] == first["revision_id"]
    assert second["goal_source"] == first["goal_source"]
    assert second["domain_context"] == first["domain_context"]
    assert len(second["items"]) == 2
    retained = next(item for item in second["items"] if item["item_id"] == first["items"][0]["item_id"])
    assert retained == {**first["items"][0], "revision_id": second["revision_id"]}
    with closing(sqlite3.connect(store.database)) as connection:
        history = json.loads(connection.execute("SELECT snapshot FROM requirement_revisions WHERE revision_id=?",
                                                (first["revision_id"],)).fetchone()[0])
    assert history == first
    assert read(store)["inputs"][0]["processed_revision_id"] == first["revision_id"]


def test_replayed_proposal_returns_original_acceptance_even_after_later_revision(tmp_path):
    store = ProjectStore(tmp_path)
    proposal = proposal_for(ingest(store))
    first = execute(store, proposal)
    second_proposal = proposal_for(ingest(store, "m2"), first["accepted_revision_id"])
    second_proposal["item_patches"][0]["content"] = "增加温度数据记录功能。"
    second = execute(store, second_proposal)
    before = counts(store)
    replay = execute(ProjectStore(tmp_path), proposal)
    assert replay["ok"] is True and replay["replayed"] is True
    assert replay["created_revision"] is False
    assert replay["accepted_revision_id"] == first["accepted_revision_id"]
    assert replay["current_revision_id"] == second["accepted_revision_id"]
    assert counts(store) == before
    changed = copy.deepcopy(proposal)
    changed["item_patches"].append(copy.deepcopy(changed["item_patches"][0]))
    rejected = execute(store, changed)
    assert rejected["ok"] is False and rejected["error"] == "input_already_processed"
    assert counts(store) == before


def test_explicit_no_change_saves_reason_and_current_source_without_new_revision(tmp_path):
    store = ProjectStore(tmp_path)
    first = execute(store, proposal_for(ingest(store)))
    original = ingest(store, "m2", raw_text="继续")
    proposal = no_change_for(original, first["current_revision_id"])
    result = execute(store, proposal)
    assert result["ok"] is True and result["created_revision"] is False
    assert result["current_revision"] == first["current_revision"]
    assert result["unprocessed_input_ids"] == []
    assert counts(store)["requirement_revisions"] == 1
    assert counts(store)["requirement_input_processing"] == 2
    assert result["processing_type"] == "no_change"
    record = read(store)["inputs"][-1]
    assert record["processing_type"] == "no_change"
    assert record["processing_details"]["reason"] == proposal["no_change_reason"]
    assert record["processing_details"]["sources"] == proposal["no_change_sources"]
    assert record["processing_details"]["reference_revision_id"] == first["current_revision_id"]
    assert store.requirement_events(PROJECT)[-1]["event_type"] == "input_no_change"


def test_real_requirement_change_cannot_be_consumed_by_empty_analysis(tmp_path):
    store = ProjectStore(tmp_path)
    first = execute(store, proposal_for(ingest(store)))["current_revision"]
    original = ingest(store, "changed", raw_text="记录周期改为每秒一次，并改成USB供电。")
    before = counts(store)
    result = execute(store, {"input_id": original["input_id"], "expected_revision": first["revision_id"]})
    assert result["ok"] is False
    assert result["error"] == "content_change_required"
    assert_pending(store, original["input_id"], first)
    assert counts(store) == before
    # A corrected sourced proposal can process this same, still-pending input.
    corrected = proposal_for(original, first["revision_id"])
    corrected["item_patches"][0]["content"] = "记录周期每秒一次，USB供电。"
    assert execute(store, corrected)["ok"] is True


def test_changed_proposal_cannot_ignore_current_input_and_reuse_only_old_sources(tmp_path):
    store = ProjectStore(tmp_path)
    prior = ingest(store)
    first = execute(store, proposal_for(prior))["current_revision"]
    original = ingest(store, "changed", raw_text="增加低电量告警。")
    proposal = proposal_for(prior, first["revision_id"])
    proposal["input_id"] = original["input_id"]
    proposal["item_patches"][0]["content"] = "增加低电量告警。"
    before = counts(store)
    result = execute(store, proposal)
    assert result["ok"] is False and result["error"] == "missing_current_input_source"
    assert_pending(store, original["input_id"], first)
    assert counts(store) == before


def test_current_input_citation_on_unchanged_goal_cannot_launder_old_sourced_item(tmp_path):
    store = ProjectStore(tmp_path)
    prior = ingest(store)
    first = execute(store, proposal_for(prior))["current_revision"]
    original = ingest(store, "changed", raw_text="增加低电量告警。")
    proposal = proposal_for(original, first["revision_id"])
    proposal["domain_suggestions"] = []
    proposal["item_patches"][0]["content"] = "增加低电量告警。"
    proposal["item_patches"][0]["sources"] = proposal_for(prior)["item_patches"][0]["sources"]
    before = counts(store)
    result = execute(store, proposal)
    assert result["ok"] is False and result["error"] == "missing_current_input_source"
    assert_pending(store, original["input_id"], first)
    assert counts(store) == before


@pytest.mark.parametrize("provenance_only", ["goal", "domain", "duplicate-item"])
def test_ordinary_analysis_must_change_business_content_not_only_sources(tmp_path, provenance_only):
    store = ProjectStore(tmp_path)
    first = execute(store, proposal_for(ingest(store)))["current_revision"]
    original = ingest(store, "repeat")
    full = proposal_for(original, first["revision_id"])
    proposal = {"input_id": original["input_id"], "expected_revision": first["revision_id"]}
    if provenance_only == "goal":
        proposal["goal"] = full["goal"]
    elif provenance_only == "domain":
        proposal["domain_suggestions"] = full["domain_suggestions"]
    else:
        proposal["item_patches"] = full["item_patches"]
    before = counts(store)
    result = execute(store, proposal)
    assert result["ok"] is False
    assert result["error"] in {"content_change_required", "duplicate_requirement_item"}
    assert_pending(store, original["input_id"], first)
    assert counts(store) == before


@pytest.mark.parametrize("category", ["continuation", "ordinary_chat", "duplicate_input"])
def test_real_change_cannot_be_disguised_as_no_change(tmp_path, category):
    store = ProjectStore(tmp_path)
    first = execute(store, proposal_for(ingest(store)))["current_revision"]
    original = ingest(store, "changed", raw_text="继续，但记录周期必须改为每秒一次。")
    before = counts(store)
    result = execute(store, no_change_for(original, first["revision_id"], category=category))
    assert result["ok"] is False and result["error"] == "no_change_not_supported"
    assert_pending(store, original["input_id"], first)
    assert counts(store) == before


@pytest.mark.parametrize("invalid", ["missing-reason", "blank-reason", "generic-reason", "missing-source",
                                     "old-source", "partial-source", "forged-quote", "mixed-content"])
def test_no_change_requires_specific_reason_and_full_current_input_source(tmp_path, invalid):
    store = ProjectStore(tmp_path)
    prior = ingest(store)
    first = execute(store, proposal_for(prior))["current_revision"]
    original = ingest(store, "continue", raw_text="请继续")
    proposal = no_change_for(original, first["revision_id"])
    if invalid == "missing-reason":
        proposal.pop("no_change_reason")
    elif invalid == "blank-reason":
        proposal["no_change_reason"] = "   "
    elif invalid == "generic-reason":
        proposal["no_change_reason"] = "无变化"
    elif invalid == "missing-source":
        proposal.pop("no_change_sources")
    elif invalid == "old-source":
        proposal["no_change_sources"] = proposal_for(prior)["goal"]["goal_source"]
    elif invalid == "partial-source":
        proposal["no_change_sources"][0].update(start=1, quote="继续")
    elif invalid == "forged-quote":
        proposal["no_change_sources"][0]["quote"] = "invented"
    else:
        proposal["item_patches"] = proposal_for(original)["item_patches"]
    before = counts(store)
    result = execute(store, proposal)
    assert result["ok"] is False
    assert_pending(store, original["input_id"], first)
    assert counts(store) == before
    state = read(store)
    assert len(state["analysis_failures"]) == 1
    assert state["analysis_failures"][0]["error_code"] == result["error"]
    assert state["analysis_recoveries"] == []


@pytest.mark.parametrize("category", ["ordinary_chat", "duplicate_input"])
def test_supported_no_change_kinds_have_auditable_evidence(tmp_path, category):
    store = ProjectStore(tmp_path)
    first = execute(store, proposal_for(ingest(store)))["current_revision"]
    original = ingest(store, "unchanged", raw_text="谢谢" if category == "ordinary_chat" else RAW)
    proposal = no_change_for(original, first["revision_id"], category=category)
    proposal["no_change_reason"] = "用户仅表达感谢，没有新增条件。" if category == "ordinary_chat" else "本次原文与当前版本已处理输入逐字相同。"
    result = execute(store, proposal)
    assert result["ok"] is True and result["created_revision"] is False
    details = read(store)["inputs"][-1]["processing_details"]
    assert details["category"] == category and details["sources"] == proposal["no_change_sources"]
    assert details["reason"] == proposal["no_change_reason"]
    if category == "duplicate_input":
        assert details["matched_input_id"] == read(store)["inputs"][0]["input_id"]


def test_no_change_retry_is_idempotent_and_stale_base_does_not_process_input(tmp_path):
    store = ProjectStore(tmp_path)
    first = execute(store, proposal_for(ingest(store)))["current_revision"]
    original = ingest(store, "continue", raw_text="继续")
    proposal = no_change_for(original, first["revision_id"])
    stale = {**proposal, "expected_revision": "old-version"}
    before = counts(store)
    assert execute(store, stale)["error"] == "stale_revision"
    assert_pending(store, original["input_id"], first)
    assert counts(store) == before
    assert execute(store, proposal)["ok"] is True
    change = ingest(store, "new-condition", raw_text="增加低电量告警。")
    change_proposal = proposal_for(change, first["revision_id"])
    change_proposal["item_patches"][0]["content"] = "增加低电量告警。"
    latest = execute(store, change_proposal)
    assert latest["ok"] is True
    before = counts(store)
    replay = execute(ProjectStore(tmp_path), proposal)
    assert replay["ok"] is True and replay["replayed"] is True
    assert replay["processing_type"] == "no_change"
    assert replay["accepted_revision_id"] == first["revision_id"]
    assert replay["current_revision_id"] == latest["current_revision_id"]
    assert counts(store) == before
    changed = {**proposal, "no_change_reason": "用户再次要求继续已有分析流程。"}
    assert execute(store, changed)["error"] == "input_already_processed"


def test_no_change_processing_failure_rolls_back_without_losing_input(tmp_path):
    store = ProjectStore(tmp_path)
    first = execute(store, proposal_for(ingest(store)))["current_revision"]
    original = ingest(store, "continue", raw_text="继续")
    before = counts(store)
    with closing(sqlite3.connect(store.database)) as connection:
        connection.execute("CREATE TRIGGER fail_no_change BEFORE INSERT ON requirement_input_processing "
                           "BEGIN SELECT RAISE(ABORT, 'no-change storage failure'); END")
    result = execute(store, no_change_for(original, first["revision_id"]))
    assert result["ok"] is False and result["error"] == "tool_error"
    assert_pending(store, original["input_id"], first)
    assert counts(store) == before


def test_no_change_without_existing_revision_leaves_input_pending(tmp_path):
    store = ProjectStore(tmp_path)
    original = ingest(store, raw_text="继续")
    before = counts(store)
    result = execute(store, no_change_for(original, None))
    assert result["ok"] is False and result["error"] == "no_current_revision"
    assert_pending(store, original["input_id"])
    assert counts(store) == before


def test_old_version_input_cannot_be_treated_as_current_version_duplicate(tmp_path):
    store = ProjectStore(tmp_path)
    first = execute(store, proposal_for(ingest(store)))["current_revision"]
    change = ingest(store, "change", raw_text="增加低电量告警。")
    proposal = proposal_for(change, first["revision_id"])
    proposal["item_patches"][0]["content"] = "增加低电量告警。"
    latest = execute(store, proposal)["current_revision"]
    old_text = ingest(store, "old-text-again")
    before = counts(store)
    result = execute(store, no_change_for(old_text, latest["revision_id"], category="duplicate_input"))
    assert result["ok"] is False and result["error"] == "no_change_not_supported"
    assert_pending(store, old_text["input_id"], latest)
    assert counts(store) == before


def test_existing_database_migration_preserves_immutable_records_and_old_retry_digest(tmp_path):
    store = ProjectStore(tmp_path)
    proposal = proposal_for(ingest(store))
    first = execute(store, proposal)
    assert first["ok"] is True
    old_digest = hashlib.sha256(json.dumps(proposal, ensure_ascii=False, sort_keys=True,
                                           separators=(",", ":")).encode("utf-8")).hexdigest()
    with closing(sqlite3.connect(store.database)) as connection:
        before = connection.execute("SELECT input_id,project_id,revision_id,proposal_digest,processed_at FROM requirement_input_processing").fetchone()
        assert before[3] == old_digest
        # Build the actual historical schema, rather than dropping columns
        # referenced by the new null-revision CHECK constraint.
        with connection:
            connection.execute("CREATE TABLE legacy_processing (input_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, "
                               "revision_id TEXT NOT NULL, proposal_digest TEXT NOT NULL, processed_at TEXT NOT NULL, "
                               "FOREIGN KEY(project_id,input_id) REFERENCES requirement_inputs(project_id,input_id), "
                               "FOREIGN KEY(project_id,revision_id) REFERENCES requirement_revisions(project_id,revision_id))")
            columns = "input_id,project_id,revision_id,proposal_digest,processed_at"
            connection.execute(f"INSERT INTO legacy_processing({columns}) SELECT {columns} FROM requirement_input_processing")
            connection.execute("DROP TABLE requirement_input_processing")
            connection.execute("ALTER TABLE legacy_processing RENAME TO requirement_input_processing")
    reopened = ProjectStore(tmp_path)
    assert read(reopened)["inputs"][0]["processing_type"] == "legacy_analysis"
    assert read(reopened)["inputs"][0]["processing_details"] is None
    with closing(sqlite3.connect(store.database)) as connection:
        after = connection.execute("SELECT input_id,project_id,revision_id,proposal_digest,processed_at FROM requirement_input_processing").fetchone()
    assert after == before
    assert read(reopened)["current_revision"] == first["current_revision"]
    before_counts = counts(reopened)
    replay = execute(reopened, proposal)
    assert replay["ok"] is True and replay["replayed"] is True
    assert replay["processing_type"] == "legacy_analysis"
    assert counts(reopened) == before_counts


def test_absent_domain_suggestion_stays_unknown_without_uart_defaults(tmp_path):
    store = ProjectStore(tmp_path)
    proposal = proposal_for(ingest(store))
    proposal["domain_suggestions"] = []
    result = execute(store, proposal)
    assert result["ok"] is True
    assert result["domain_context"]["resolution"] == "unknown"
    assert result["domain_context"]["domains"] == []
    assert result["applied_rule_packages"] == []
    assert result["readiness"]["missing_required_fields"] == []
    assert result["readiness"]["design_ready"] is False


@pytest.mark.parametrize("field", ["assumption_suggestions"])
def test_untyped_assumption_suggestions_rejected_instead_of_dropped(tmp_path, field):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    proposal = proposal_for(original)
    proposal[field] = [{"prompt": "not implemented"}]
    result = execute(store, proposal)
    assert result["ok"] is False and result["error"] == "invalid_arguments"
    assert_pending(store, original["input_id"])
    assert counts(store)["requirement_revisions"] == 0


@pytest.mark.parametrize("field", ["design_ready", "applied_rule_packages", "stage_status"])
def test_model_cannot_supply_authoritative_state_or_rule_bindings(tmp_path, field):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    proposal = proposal_for(original)
    proposal[field] = True
    result = execute(store, proposal)
    assert result["ok"] is False and result["error"] == "invalid_arguments"
    assert_pending(store, original["input_id"])


def test_two_writers_on_same_base_cannot_both_commit(tmp_path):
    store = ProjectStore(tmp_path)
    proposals = [proposal_for(ingest(store, message_id)) for message_id in ("m1", "m2")]
    registries = [registry_for(ProjectStore(tmp_path)) for _ in proposals]
    barrier = threading.Barrier(2)

    def submit(index):
        barrier.wait(timeout=5)
        return registries[index].execute("propose_requirement_analysis", json.dumps(proposals[index], ensure_ascii=False))

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(submit, range(2)))
    assert sum(result["ok"] for result in results) == 1
    failure = next(result for result in results if not result["ok"])
    assert failure["error"] == "stale_revision"
    assert counts(store)["requirement_revisions"] == 1
    assert counts(store)["requirement_input_processing"] == 1
    assert len(read(store)["unprocessed_input_ids"]) == 1
