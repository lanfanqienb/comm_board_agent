"""Sourced updates retain logical identity and immutable revision history."""

from __future__ import annotations

import copy
import hashlib
import json
import socket
import sqlite3
from contextlib import closing

import pytest

from comm_board_agent.requirements.analysis import canonical_json, proposal_digest
from comm_board_agent.requirements.models import RequirementAnalysisProposal
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


PROJECT = "item-update"


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Requirement updates must remain offline")
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)


class ForbiddenEda:
    def __getattr__(self, name):
        pytest.fail(f"Requirement updates must not call EDA: {name}")


def ingest(store, message, text, project=PROJECT):
    return RequirementsService(store, project).ingest_input(
        project_id=project, task_id="requirements", client_message_id=message, raw_text=text)


def source(original):
    return {"kind": "user_text", "input_id": original["input_id"], "start": 0,
            "end": len(original["raw_text"]), "quote": original["raw_text"]}


def item(original, content, *, item_id=None):
    result = {"operation": "add" if item_id is None else "update", "content": content,
              "category": "performance", "priority": "must", "status": "user_stated",
              "sources": [source(original)], "verification_method": "Inspect recorded timestamps"}
    if item_id is not None:
        result["item_id"] = item_id
    return result


def execute(store, proposal, project=PROJECT):
    tools = make_registry(ForbiddenEda(), RequirementsService(store, project), include_eda=False)
    return tools.execute("propose_requirement_analysis", json.dumps(proposal, ensure_ascii=False))


def read(store):
    return RequirementsService(ProjectStore(store.root), PROJECT).read_requirement_state(PROJECT)


def rows(store):
    with closing(sqlite3.connect(store.database)) as connection:
        return {table: connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
                for table in ("requirement_inputs", "requirement_revisions", "requirement_input_processing",
                              "requirement_events")}


@pytest.fixture
def case(tmp_path):
    store = ProjectStore(tmp_path)
    original = ingest(store, "m1", "Temperature logger; record once per minute; retain for 30 days.")
    first_proposal = {"input_id": original["input_id"], "expected_revision": None,
                      "goal": {"goal_text": "Temperature logger", "goal_source": [source(original)]},
                      "item_patches": [item(original, "Record once per minute."),
                                       item(original, "Retain data for 30 days.")]}
    first = execute(store, first_proposal)["current_revision"]
    target = next(i for i in first["items"] if i["content"] == "Record once per minute.")
    changed = ingest(store, "m2", "Change recording to once per second.")
    proposal = {"input_id": changed["input_id"], "expected_revision": first["revision_id"],
                "item_patches": [item(changed, "Record once per second.", item_id=target["item_id"])]}
    return store, original, first_proposal, first, target, changed, proposal


def test_update_changes_same_item_and_preserves_old_snapshot_and_other_items(case):
    store, _original, _first_proposal, first, target, changed, proposal = case
    result = execute(store, proposal)
    assert result["ok"] is True, result
    second = read(store)["current_revision"]
    assert second["revision_no"] == 2
    assert second["parent_revision_id"] == first["revision_id"]
    assert second["content_digest"] != first["content_digest"]
    assert second["changed_item_ids"] == [target["item_id"]]
    assert len(second["items"]) == len(first["items"]) == 2
    updated = next(i for i in second["items"] if i["item_id"] == target["item_id"])
    assert updated["content"] == "Record once per second."
    assert updated["sources"] == [source(changed)]
    assert updated["revision_id"] == second["revision_id"]
    untouched = next(i for i in first["items"] if i["item_id"] != target["item_id"])
    assert next(i for i in second["items"] if i["item_id"] == untouched["item_id"]) == {
        **untouched, "revision_id": second["revision_id"]}
    with closing(sqlite3.connect(store.database)) as connection:
        assert json.loads(connection.execute("SELECT snapshot FROM requirement_revisions WHERE revision_id=?",
                                             (first["revision_id"],)).fetchone()[0]) == first
    assert result["unprocessed_input_ids"] == []
    assert result["readiness"]["design_ready"] is False


def test_update_replay_preserves_all_rows_and_original_add_digest(case):
    store, _original, first_proposal, _first, _target, _changed, proposal = case
    old_payload = {"goal": None, "domain_suggestions": [], "item_patches": [],
                   "question_suggestions": [], "assumption_suggestions": [], **first_proposal}
    expected = hashlib.sha256(canonical_json(old_payload).encode("utf-8")).hexdigest()
    assert proposal_digest(RequirementAnalysisProposal.model_validate(first_proposal)) == expected
    assert execute(store, proposal)["ok"] is True
    before = rows(store)
    replay = execute(ProjectStore(store.root), proposal)
    assert replay["ok"] is True and replay["replayed"] is True
    assert rows(store) == before
    old_replay = execute(ProjectStore(store.root), first_proposal)
    assert old_replay["ok"] is True and old_replay["replayed"] is True
    assert rows(store) == before


@pytest.mark.parametrize("invalid", ["missing-item", "foreign-item", "duplicate-update", "stale", "no-change", "partial"])
def test_invalid_update_does_not_process_input_or_mutate_business(case, invalid):
    store, _original, _first_proposal, first, target, changed, proposal = case
    rejected = copy.deepcopy(proposal)
    if invalid == "missing-item":
        rejected["item_patches"][0]["item_id"] = "not-found"
    elif invalid == "foreign-item":
        other = ingest(store, "other", "Other project temperature logger.", project="other")
        result = execute(store, {"input_id": other["input_id"], "expected_revision": None,
                                 "goal": {"goal_text": "Other logger", "goal_source": [source(other)]},
                                 "item_patches": [item(other, "Other recording requirement.")]}, project="other")
        rejected["item_patches"][0]["item_id"] = result["current_revision"]["items"][0]["item_id"]
    elif invalid == "duplicate-update":
        rejected["item_patches"].append(copy.deepcopy(rejected["item_patches"][0]))
    elif invalid == "stale":
        rejected["expected_revision"] = None
    elif invalid == "no-change":
        rejected["item_patches"][0]["content"] = target["content"]
    else:
        rejected["item_patches"][0].pop("priority")
    before = rows(store)
    result = execute(store, rejected)
    assert result["ok"] is False
    assert rows(store) == before
    state = read(store)
    assert state["current_revision"] == first
    assert changed["input_id"] in state["unprocessed_input_ids"]


def test_update_requires_current_source_and_cannot_reuse_only_old_source(case):
    store, original, _first_proposal, first, _target, changed, proposal = case
    proposal["item_patches"][0]["sources"] = [source(original)]
    before = rows(store)
    result = execute(store, proposal)
    assert result["ok"] is False and result["error"] == "missing_current_input_source"
    assert rows(store) == before
    assert read(store)["current_revision"] == first
    assert changed["input_id"] in read(store)["unprocessed_input_ids"]


def test_update_invalid_source_survives_restart_and_corrected_update_recovers(case):
    store, _original, _first_proposal, first, _target, changed, proposal = case
    bad = copy.deepcopy(proposal)
    bad["item_patches"][0]["sources"][0]["quote"] = "invented"
    result = execute(store, bad)
    assert result["ok"] is False and result["error"] == "invalid_source"
    state = read(store)
    assert state["stage_status"] == "ERROR_RECOVERABLE"
    assert state["current_revision"] == first
    assert changed["input_id"] in state["unprocessed_input_ids"]
    assert execute(ProjectStore(store.root), proposal)["ok"] is True
    state = read(store)
    assert state["recoverable_errors"] == []
    assert len(state["analysis_failures"]) == len(state["analysis_recoveries"]) == 1


def test_processing_failure_rolls_back_update_and_keeps_original_snapshot(case):
    store, _original, _first_proposal, first, _target, changed, proposal = case
    before = rows(store)
    with closing(sqlite3.connect(store.database)) as connection:
        connection.execute("CREATE TRIGGER fail_update_processing BEFORE INSERT ON requirement_input_processing "
                           "BEGIN SELECT RAISE(ABORT, 'update processing failure'); END")
    result = execute(store, proposal)
    assert result["ok"] is False and result["error"] == "tool_error"
    assert rows(store) == before
    assert read(store)["current_revision"] == first
    assert changed["input_id"] in read(store)["unprocessed_input_ids"]


def test_update_cannot_duplicate_another_current_item(case):
    store, _original, _first_proposal, _first, _target, _changed, proposal = case
    proposal["item_patches"][0]["content"] = "Retain data for 30 days."
    before = rows(store)
    assert execute(store, proposal)["ok"] is False
    assert rows(store) == before


@pytest.mark.parametrize("reverse", [False, True])
def test_distinct_add_and_update_can_commit_together_and_replay_in_any_order(case, reverse):
    store, _original, _first_proposal, _first, _target, changed, proposal = case
    proposal["item_patches"].append(item(changed, "Add timestamp labels."))
    if reverse:
        proposal["item_patches"].reverse()
    result = execute(store, proposal)
    assert result["ok"] is True, result
    assert len(result["current_revision"]["items"]) == 3
    assert len(result["current_revision"]["changed_item_ids"]) == 2
    proposal["item_patches"].reverse()
    before = rows(store)
    assert execute(ProjectStore(store.root), proposal)["replayed"] is True
    assert rows(store) == before
