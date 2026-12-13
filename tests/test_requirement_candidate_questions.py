"""Persistent free-form analysis suggestions, without answering or approval."""

from __future__ import annotations

import copy
import hashlib
import json
import socket
import sqlite3
from contextlib import closing

import pytest

from comm_board_agent.requirements.analysis import RequirementAnalysisError, build_revision, canonical_json, content_projection
from comm_board_agent.requirements.models import RequirementAnalysisProposal
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


PROJECT = "candidate-questions"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Candidate questions must stay offline")
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)


class ForbiddenEda:
    def __getattr__(self, name):
        pytest.fail(f"Candidate questions must not call EDA: {name}")


def ingest(store, message_id, text, project=PROJECT):
    return RequirementsService(store, project).ingest_input(
        project_id=project, task_id="requirements", client_message_id=message_id, raw_text=text)


def source(original):
    return {"kind": "user_text", "input_id": original["input_id"], "start": 0,
            "end": len(original["raw_text"]), "quote": original["raw_text"]}


def execute(store, proposal, project=PROJECT):
    tools = make_registry(ForbiddenEda(), RequirementsService(store, project), include_eda=False)
    return tools.execute("propose_requirement_analysis", json.dumps(proposal, ensure_ascii=False))


def read(store):
    return RequirementsService(ProjectStore(store.root), PROJECT).read_requirement_state(PROJECT)


def rows(store):
    with closing(sqlite3.connect(store.database)) as connection:
        return {table: connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
                for table in ("requirement_inputs", "requirement_revisions", "requirement_input_processing", "requirement_events")}


def item(original, content):
    return {"operation": "add", "content": content, "category": "performance", "priority": "must",
            "status": "user_stated", "sources": [source(original)], "verification_method": "Inspect timestamp log"}


def question(original, affected=()):
    return {"prompt": "What temperature range must be recorded?", "reason": "The requested recording range is unspecified.",
            "affected_item_ids": list(affected), "sources": [source(original)],
            "expected_value_type": "string", "expected_unit": None, "impact": ["measurement range"]}


@pytest.fixture
def case(tmp_path):
    store = ProjectStore(tmp_path)
    original = ingest(store, "m1", "Make a temperature logger and record once per minute.")
    first_proposal = {"input_id": original["input_id"], "expected_revision": None,
                      "goal": {"goal_text": "Temperature logger", "goal_source": [source(original)]},
                      "item_patches": [item(original, "Record once per minute.")]}
    first = execute(store, first_proposal)["current_revision"]
    added = ingest(store, "m2", "The temperature recording range needs clarification.")
    proposal = {"input_id": added["input_id"], "expected_revision": first["revision_id"],
                "question_suggestions": [question(added, [first["items"][0]["item_id"]])]}
    return store, original, first, added, proposal


def test_question_only_change_persists_complete_free_form_snapshot_and_readback(case):
    store, _original, first, added, proposal = case
    result = execute(store, proposal)
    assert result["ok"] is True, result
    state = read(store)
    revision = state["current_revision"]
    assert revision["revision_no"] == 2 and revision["parent_revision_id"] == first["revision_id"]
    assert len(revision["questions"]) == 1
    q = revision["questions"][0]
    assert q["question_id"] and q["revision_id"] == revision["revision_id"]
    assert q["answer_mode"] == "free_form" and q["options"] == []
    assert q["recommended_option_id"] is None and q["status"] == "open"
    assert q["blocking"] is False and q["other_answer_allowed"] is True
    assert q["allow_recommendation_adoption"] is False
    assert q["recommendation_assumption_id"] is None and q["requirement_key"] is None
    assert "分析建议" in q["reason"] and "未核验" in q["reason"]
    assert q["sources"] == [source(added)]
    assert state["open_question_ids"] == [q["question_id"]]
    assert state["readiness"]["blocking_questions"] == [] and state["readiness"]["design_ready"] is False
    assert state["unprocessed_input_ids"] == []
    assert state["domain_context"]["resolution"] == "unknown" and state["applied_rule_packages"] == []
    with closing(sqlite3.connect(store.database)) as connection:
        assert json.loads(connection.execute("SELECT snapshot FROM requirement_revisions WHERE revision_id=?",
                                             (first["revision_id"],)).fetchone()[0]) == first


@pytest.mark.parametrize("field,value", [("question_id", "forged"), ("revision_id", "forged"), ("status", "answered"),
                                        ("blocking", True), ("options", []), ("recommended_option_id", "x"),
                                        ("allow_recommendation_adoption", True), ("rule_id", "invented")])
def test_model_cannot_inject_authoritative_question_fields(case, field, value):
    store, _original, first, added, proposal = case
    proposal["question_suggestions"][0][field] = value
    before = rows(store)
    result = execute(store, proposal)
    assert result["ok"] is False and result["error"] == "invalid_arguments"
    assert rows(store) == before and read(store)["current_revision"] == first
    assert added["input_id"] in read(store)["unprocessed_input_ids"]


@pytest.mark.parametrize("invalid", ["old-source", "forged-source", "missing-item", "foreign-item", "blank-prompt", "blank-reason"])
def test_question_evidence_and_item_links_are_checked(case, invalid):
    store, original, first, added, proposal = case
    q = proposal["question_suggestions"][0]
    if invalid == "old-source":
        q["sources"] = [source(original)]
    elif invalid == "forged-source":
        q["sources"][0]["quote"] = "forged"
    elif invalid == "blank-prompt":
        q["prompt"] = "   "
    elif invalid == "blank-reason":
        q["reason"] = "   "
    else:
        q["affected_item_ids"] = ["not-in-this-project"]
        if invalid == "foreign-item":
            other = ingest(store, "foreign", "Other logger", project="other")
            r = execute(store, {"input_id": other["input_id"], "expected_revision": None,
                                "goal": {"goal_text": "Other logger", "goal_source": [source(other)]},
                                "item_patches": [item(other, "Other recording")]}, project="other")
            q["affected_item_ids"] = [r["current_revision"]["items"][0]["item_id"]]
    before = rows(store)
    result = execute(store, proposal)
    assert result["ok"] is False
    assert rows(store) == before and read(store)["current_revision"] == first
    assert added["input_id"] in read(store)["unprocessed_input_ids"]
    if invalid == "forged-source":
        assert result["error"] == "invalid_source"


def test_goal_exploration_question_can_have_no_affected_items(tmp_path):
    store = ProjectStore(tmp_path)
    original = ingest(store, "m1", "Make a device that connects to a computer.")
    result = execute(store, {"input_id": original["input_id"], "expected_revision": None,
                             "goal": {"goal_text": "Computer-connected device", "goal_source": [source(original)]},
                             "question_suggestions": [{**question(original), "prompt": "What task should the device perform?"}]})
    assert result["ok"] is True, result
    assert result["current_revision"]["questions"][0]["affected_item_ids"] == []
    assert result["readiness"]["design_ready"] is False


def test_duplicate_open_question_does_not_consume_input_or_add_sources(case):
    store, _original, _first, _added, proposal = case
    first_result = execute(store, proposal)
    assert first_result["ok"] is True
    q_before = first_result["current_revision"]["questions"][0]
    another = ingest(store, "repeat", "Still unsure about the recording range.")
    repeat_q = question(another, q_before["affected_item_ids"])
    repeated = {"input_id": another["input_id"], "expected_revision": first_result["current_revision_id"],
                "question_suggestions": [repeat_q]}
    before = rows(store)
    result = execute(store, repeated)
    assert result["ok"] is False and result["error"] == "content_change_required"
    assert rows(store) == before
    assert read(store)["current_revision"]["questions"] == [q_before]
    assert another["input_id"] in read(store)["unprocessed_input_ids"]
    # Another genuine change may reuse the question without modifying its sources.
    repeated["item_patches"] = [item(another, "Add timestamp labels.")]
    result = execute(store, repeated)
    assert result["ok"] is True
    expected_q = {**q_before, "revision_id": result["current_revision_id"]}
    assert result["current_revision"]["questions"] == [expected_q]


def test_same_proposal_duplicate_question_is_rejected(case):
    store, _original, _first, _added, proposal = case
    proposal["question_suggestions"].append(copy.deepcopy(proposal["question_suggestions"][0]))
    before = rows(store)
    result = execute(store, proposal)
    assert result["ok"] is False and rows(store) == before


def test_normalized_question_business_reuses_id_without_merging_sources(case):
    store, _original, _first, _added, proposal = case
    q = proposal["question_suggestions"][0]
    q["prompt"] = "What range?\r\nProvide precision e\u0301."
    q["impact"] = ["range", "precision"]
    first = execute(store, proposal)
    assert first["ok"] is True
    before_question = first["current_revision"]["questions"][0]
    original = ingest(store, "normalized-repeat", "Range and precision still need clarification.")
    repeated_question = {**q, "prompt": "What range?\nProvide precision é.",
                         "sources": [source(original)], "impact": ["precision", "range", "range"]}
    repeated = {"input_id": original["input_id"], "expected_revision": first["current_revision_id"],
                "question_suggestions": [repeated_question]}
    before = rows(store)
    rejected = execute(store, repeated)
    assert rejected["ok"] is False and rejected["error"] == "content_change_required"
    assert rows(store) == before
    repeated["item_patches"] = [item(original, "Add timestamp labels.")]
    second = execute(store, repeated)
    assert second["ok"] is True
    assert second["current_revision"]["questions"] == [{**before_question, "revision_id": second["current_revision_id"]}]


def test_copied_readback_question_reason_is_idempotent_and_does_not_consume_input(case):
    store, _original, _first, _added, proposal = case
    first = execute(store, proposal)
    assert first["ok"] is True
    saved = first["current_revision"]["questions"][0]
    original = ingest(store, "readback-repeat", "The same question still needs clarification.")
    copied = {key: copy.deepcopy(saved[key]) for key in (
        "prompt", "reason", "affected_item_ids", "expected_value_type", "expected_unit", "impact")}
    copied["sources"] = [source(original)]
    repeated = {"input_id": original["input_id"], "expected_revision": first["current_revision_id"],
                "question_suggestions": [copied]}
    before = rows(store)
    result = execute(store, repeated)
    assert result["ok"] is False and result["error"] == "content_change_required"
    assert rows(store) == before
    assert original["input_id"] in read(store)["unprocessed_input_ids"]
    repeated["item_patches"] = [item(original, "Add timestamp labels.")]
    result = execute(store, repeated)
    assert result["ok"] is True
    assert result["current_revision"]["questions"] == [{**saved, "revision_id": result["current_revision_id"]}]


def test_unrelated_item_update_keeps_old_question_id_and_business_content(case):
    store, _original, _first, _added, proposal = case
    result = execute(store, proposal)
    assert result["ok"] is True
    q_before = result["current_revision"]["questions"][0]
    old_item = result["current_revision"]["items"][0]
    changed = ingest(store, "update", "Record once per second instead.")
    patch = item(changed, "Record once per second.")
    patch.update(operation="update", item_id=old_item["item_id"])
    result = execute(store, {"input_id": changed["input_id"], "expected_revision": result["current_revision_id"],
                             "item_patches": [patch]})
    assert result["ok"] is True
    assert result["current_revision"]["questions"] == [{**q_before, "revision_id": result["current_revision_id"]}]


def test_question_projection_includes_business_fields_sources_and_stable_order(case):
    store, _original, _first, added, proposal = case
    proposal["question_suggestions"].append({**question(added), "prompt": "How should data be exported?"})
    result = execute(store, proposal)
    assert result["ok"] is True
    revision = result["current_revision"]
    inputs = {record["input_id"]: record for record in result["inputs"]}
    projected = content_projection(revision, inputs)
    assert len(projected["questions"]) == 2
    assert projected["questions"][0]["sources"][0]["input_digest"] == added["content_hash"]
    assert {q["question_id"] for q in projected["questions"]} == set(result["open_question_ids"])
    reordered = copy.deepcopy(revision)
    reordered["questions"].reverse()
    assert content_projection(reordered, inputs) == projected
    for field in ("prompt", "reason", "expected_unit"):
        changed = copy.deepcopy(revision)
        changed["questions"][0][field] = "changed"
        assert content_projection(changed, inputs) != projected
    changed = copy.deepcopy(revision)
    changed["questions"][0]["sources"] = [source(result["inputs"][0])]
    assert content_projection(changed, inputs) != projected


@pytest.mark.parametrize("unsupported", ["answers", "assumptions", "conflicts", "acceptance_criteria",
                                        "noncritical_unknowns", "risk_notes", "applied_rule_packages"])
def test_malformed_or_unsupported_snapshot_collections_fail_closed(case, unsupported):
    store, _original, first, added, proposal = case
    unsupported_snapshot = copy.deepcopy(first)
    unsupported_snapshot[unsupported] = ["nonempty unsupported data"]
    if unsupported == "risk_notes":
        # Text risk notes are now supported; objects remain invalid snapshots.
        unsupported_snapshot[unsupported] = [{"text": "untyped risk data"}]
    inputs = {i["input_id"]: i for i in read(store)["inputs"]}
    with pytest.raises(RequirementAnalysisError):
        content_projection(unsupported_snapshot, inputs)
    with pytest.raises(RequirementAnalysisError):
        build_revision(RequirementAnalysisProposal.model_validate(proposal), unsupported_snapshot, inputs, PROJECT, "now")


def test_empty_question_projection_remains_byte_compatible(case):
    store, _original, first, _added, _proposal = case
    projection = first["content_projection"]
    assert projection["questions"] == []
    assert hashlib.sha256(canonical_json(projection).encode("utf-8")).hexdigest() == first["content_digest"]
    assert content_projection(first, {i["input_id"]: i for i in read(store)["inputs"]}) == projection


def test_question_processing_failure_rolls_back_new_question_and_revision(case):
    store, _original, first, added, proposal = case
    before = rows(store)
    with closing(sqlite3.connect(store.database)) as connection:
        connection.execute("CREATE TRIGGER fail_question_processing BEFORE INSERT ON requirement_input_processing "
                           "BEGIN SELECT RAISE(ABORT, 'question processing failure'); END")
    result = execute(store, proposal)
    assert result["ok"] is False and result["error"] == "tool_error"
    assert rows(store) == before and read(store)["current_revision"] == first
    assert added["input_id"] in read(store)["unprocessed_input_ids"]
