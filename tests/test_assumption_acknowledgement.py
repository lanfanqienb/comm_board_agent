"""Sourced design assumptions are accepted only through a trusted user action."""

from __future__ import annotations

import copy
import hashlib
import json
import socket
import sqlite3
from contextlib import closing

import pytest

from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


PROJECT = "assumption-check"
STATEMENT = "Use a 100 mA design limit until the actual load is measured."


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Assumption flow must stay offline")
    monkeypatch.setattr(socket.socket, "connect", forbidden)


class ForbiddenEda:
    def __getattr__(self, name):
        pytest.fail(f"Unexpected EDA call: {name}")


def ingest(store, message, text=STATEMENT):
    original = RequirementsService(store, PROJECT).ingest_input(
        project_id=PROJECT, task_id="requirements", client_message_id=message, raw_text=text)
    return original, {"kind": "user_text", "input_id": original["input_id"], "start": 0,
                      "end": len(text), "quote": text}


def execute(store, proposal):
    return make_registry(ForbiddenEda(), RequirementsService(store, PROJECT), include_eda=False).execute(
        "propose_requirement_analysis", json.dumps(proposal))


def initial(store):
    original, source = ingest(store, "first")
    proposal = {"input_id": original["input_id"], "expected_revision": None,
                "goal": {"goal_text": "Supply monitor", "goal_source": [source]},
                "assumption_suggestions": [{"operation": "add", "statement": STATEMENT, "sources": [source],
                    "impact": ["Supply sizing depends on this temporary limit"], "risk": "Actual load may exceed this limit"}]}
    result = execute(store, proposal)
    assert result["ok"] is True, result
    return proposal, result


def accept(store, state, message="accept", **changes):
    assumption = next(a for a in state["current_revision"]["assumptions"] if a["status"] == "active")
    question = next(q for q in state["current_revision"]["questions"] if q["recommendation_assumption_id"] == assumption["assumption_id"] and q["status"] != "cancelled")
    args = {"question_id": question["question_id"], "client_message_id": message, "raw_text": "按推荐",
            "expected_revision": state["current_revision_id"],
            "expected_question_digest": state["question_digests"][question["question_id"]],
            "answer_kind": "adopt_recommendation",
            "expected_assumption_digest": state["assumption_digests"][assumption["assumption_id"]]}
    args.update(changes)
    return RequirementsService(store, PROJECT).record_clarification_answer(**args)


def rows(store):
    with closing(sqlite3.connect(store.database)) as connection:
        return {name: connection.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall()
                for name in ("requirement_revisions", "requirement_input_processing", "requirement_events")}


def test_assumption_can_be_explicitly_accepted_and_read_after_restart(tmp_path):
    store = ProjectStore(tmp_path)
    proposal, state = initial(store)
    assumption = state["current_revision"]["assumptions"][0]
    assert assumption["status"] == "active" and assumption["requires_acknowledgement"] is True
    assert assumption["assumption_id"] in state["readiness"]["assumptions_requiring_acknowledgement"]
    assert state["readiness"]["completeness_status"] == "incomplete"
    assert "assumptions_requiring_acknowledgement" in state["readiness"]["confirmation_blockers"]
    question = state["current_revision"]["questions"][0]
    assert assumption["statement"] in question["prompt"] and assumption["risk"] in question["prompt"]
    assert question["allow_recommendation_adoption"] is True
    result = accept(store, state)
    assert result["ok"] is True, result
    saved = result["current_revision"]["assumptions"][0]
    assert saved["status"] == "active"
    assert saved["statement"] == STATEMENT
    assert result["current_revision"]["items"] == []
    assert saved["acknowledged_statement_digest"] == state["assumption_digests"][assumption["assumption_id"]]
    assert saved["acknowledgement_source"]["quote"] == "按推荐"
    answer = result["current_revision"]["answers"][0]
    assert answer["answer_kind"] == "adopt_recommendation" and answer["adopted_assumption_id"] == saved["assumption_id"]
    assert saved["acknowledgement_answer_id"] == answer["answer_id"]
    assert result["readiness"]["assumptions_requiring_acknowledgement"] == []
    assert result["readiness"]["design_ready"] is False and result["readiness"]["record_confirmed"] is False
    before = rows(store)
    replay = accept(ProjectStore(store.root), state)
    assert replay["ok"] is True and replay["replayed"] is True, replay
    assert rows(store) == before
    reloaded = RequirementsService(ProjectStore(store.root), PROJECT).read_requirement_state(PROJECT)
    assert reloaded["current_revision"] == result["current_revision"]
    assert execute(store, proposal)["replayed"] is True


def test_risk_change_invalidates_acceptance_and_cancels_old_question(tmp_path):
    store = ProjectStore(tmp_path)
    _, state = initial(store)
    accepted = accept(store, state)
    assert accepted["ok"] is True, accepted
    old = copy.deepcopy(accepted["current_revision"])
    original, source = ingest(store, "risk-change")
    assumption = old["assumptions"][0]
    updated = execute(store, {"input_id": original["input_id"], "expected_revision": old["revision_id"],
        "assumption_suggestions": [{"operation": "update", "assumption_id": assumption["assumption_id"],
            "statement": STATEMENT, "sources": [source], "impact": assumption["impact"],
            "risk": "A startup transient may exceed the temporary limit"}]})
    assert updated["ok"] is True, updated
    new = updated["current_revision"]["assumptions"][0]
    assert new["assumption_id"] == assumption["assumption_id"] and new["acknowledgement_answer_id"] is None
    old_question_id = old["questions"][0]["question_id"]
    assert next(q for q in updated["current_revision"]["questions"] if q["question_id"] == old_question_id)["status"] == "cancelled"
    assert any(q["status"] == "open" and q["question_id"] != old_question_id for q in updated["current_revision"]["questions"])
    assert updated["readiness"]["assumptions_requiring_acknowledgement"] == [new["assumption_id"]]
    assert len(updated["current_revision"]["answers"]) == 1
    stale = accept(store, updated, "stale-accept",
                   expected_assumption_digest=state["assumption_digests"][assumption["assumption_id"]])
    assert stale["ok"] is False, stale
    assert RequirementsService(ProjectStore(store.root), PROJECT).read_requirement_state(PROJECT)["current_revision_id"] == updated["current_revision_id"]
    reaccepted = accept(store, updated, "accept-again")
    assert reaccepted["ok"] is True, reaccepted
    assert len(reaccepted["current_revision"]["answers"]) == 2
    with closing(sqlite3.connect(store.database)) as connection:
        assert json.loads(connection.execute("SELECT snapshot FROM requirement_revisions WHERE revision_id=?", (old["revision_id"],)).fetchone()[0]) == old


@pytest.mark.parametrize("change", ["invented", "model-ack", "stale-digest", "missing-digest", "free-text"])
def test_model_cannot_fabricate_assumption_or_user_acceptance(tmp_path, change):
    store = ProjectStore(tmp_path)
    _, state = initial(store)
    original, source = ingest(store, "further", "Please explain the load requirement.")
    patch = {"operation": "add", "statement": "Assume a fabricated 900 mA value.", "sources": [source],
             "impact": ["Supply sizing"], "risk": "Unmeasured load"}
    before = rows(store)
    if change in {"invented", "model-ack"}:
        if change == "model-ack":
            patch["acknowledgement_answer_id"] = "invented-answer"
        result = execute(store, {"input_id": original["input_id"], "expected_revision": state["current_revision_id"],
                                 "assumption_suggestions": [patch]})
    else:
        changes = {"expected_assumption_digest": "bad"} if change == "stale-digest" else {"expected_assumption_digest": None} if change == "missing-digest" else {"answer_kind": "free_text", "raw_text": "按推荐"}
        result = accept(store, state, **changes)
    assert result["ok"] is False, result
    assert rows(store) == before
    saved = RequirementsService(ProjectStore(store.root), PROJECT).read_requirement_state(PROJECT)
    assert saved["current_revision_id"] == state["current_revision_id"]


def test_assumption_acceptance_storage_failure_rolls_back_but_keeps_original(tmp_path):
    store = ProjectStore(tmp_path)
    _, state = initial(store)
    before = rows(store)
    with closing(sqlite3.connect(store.database)) as connection:
        connection.execute("CREATE TRIGGER fail_ack BEFORE INSERT ON requirement_input_processing BEGIN SELECT RAISE(ABORT, 'ack failure'); END")
    result = accept(store, state)
    assert result["ok"] is False and result["error"] == "storage_error", result
    assert rows(store) == before
    saved = RequirementsService(ProjectStore(store.root), PROJECT).read_requirement_state(PROJECT)
    assert saved["current_revision"]["answers"] == []
    assert saved["current_revision"]["assumptions"][0]["acknowledgement_answer_id"] is None
    assert result["input_id"] in saved["unprocessed_input_ids"]


def test_reject_and_supersede_preserve_old_accepted_records(tmp_path):
    store = ProjectStore(tmp_path)
    _, state = initial(store)
    accepted = accept(store, state)
    assert accepted["ok"] is True, accepted
    prior = copy.deepcopy(accepted["current_revision"])
    original, source = ingest(store, "replacement", "Use a 200 mA design limit until the actual load is measured.")
    old_id = prior["assumptions"][0]["assumption_id"]
    result = execute(store, {"input_id": original["input_id"], "expected_revision": prior["revision_id"],
        "assumption_suggestions": [{"operation": "supersede", "assumption_id": old_id,
             "statement": original["raw_text"], "sources": [source], "impact": ["Revise supply sizing"],
             "risk": "Actual load remains unmeasured"}]})
    assert result["ok"] is True, result
    old_assumption = next(a for a in result["current_revision"]["assumptions"] if a["assumption_id"] == old_id)
    assert old_assumption["status"] == "superseded" and old_assumption["acknowledgement_answer_id"] is None
    assert len(result["current_revision"]["answers"]) == 1
    assert all(q["status"] == "cancelled" for q in result["current_revision"]["questions"] if q["recommendation_assumption_id"] == old_id)
    active_id = next(a["assumption_id"] for a in result["current_revision"]["assumptions"] if a["status"] == "active")
    original, source = ingest(store, "rejection", "拒绝该假设")
    rejection = execute(store, {"input_id": original["input_id"], "expected_revision": result["current_revision_id"],
        "assumption_suggestions": [{"operation": "reject", "assumption_id": active_id, "sources": [source]}]})
    assert rejection["ok"] is True, rejection
    assert next(a for a in rejection["current_revision"]["assumptions"] if a["assumption_id"] == active_id)["status"] == "rejected"
    assert rejection["readiness"]["assumptions_requiring_acknowledgement"] == []
    with closing(sqlite3.connect(store.database)) as connection:
        assert json.loads(connection.execute("SELECT snapshot FROM requirement_revisions WHERE revision_id=?", (prior["revision_id"],)).fetchone()[0]) == prior


@pytest.mark.parametrize("change", ["revision", "question", "project"])
def test_acceptance_cannot_use_stale_or_foreign_context(tmp_path, change):
    store = ProjectStore(tmp_path)
    _, state = initial(store)
    before = rows(store)
    if change == "project":
        assumption = state["current_revision"]["assumptions"][0]
        question = state["current_revision"]["questions"][0]
        result = RequirementsService(store, "another-project").record_clarification_answer(
            question_id=question["question_id"], client_message_id="accept", raw_text="按推荐",
            expected_revision=state["current_revision_id"], expected_question_digest=state["question_digests"][question["question_id"]],
            answer_kind="adopt_recommendation", expected_assumption_digest=state["assumption_digests"][assumption["assumption_id"]])
    else:
        changes = {"expected_revision": "stale"} if change == "revision" else {"expected_question_digest": "stale"}
        result = accept(store, state, **changes)
    assert result["ok"] is False, result
    assert rows(store) == before


def test_ordinary_answer_digest_keeps_legacy_key_set(tmp_path):
    store = ProjectStore(tmp_path)
    _, state = initial(store)
    original, source = ingest(store, "question", "What connector label is needed?")
    state = execute(store, {"input_id": original["input_id"], "expected_revision": state["current_revision_id"],
        "question_suggestions": [{"prompt": "What connector label is needed?", "reason": "Label unspecified",
            "affected_item_ids": [], "sources": [source], "expected_value_type": "text", "expected_unit": None, "impact": []}]})
    assert state["ok"] is True, state
    question = next(q for q in state["current_revision"]["questions"] if not q["allow_recommendation_adoption"])
    args = {"question_id": question["question_id"], "client_message_id": "normal-answer", "raw_text": "Monitor connector",
            "expected_revision": state["current_revision_id"], "expected_question_digest": state["question_digests"][question["question_id"]]}
    result = RequirementsService(store, PROJECT).record_clarification_answer(**args)
    assert result["ok"] is True, result
    from comm_board_agent.requirements.analysis import canonical_json
    legacy_identity = {"operation": "record_clarification_answer", "input_id": result["input_id"],
                       "question_id": args["question_id"], "expected_revision": args["expected_revision"],
                       "expected_question_digest": args["expected_question_digest"]}
    expected = hashlib.sha256(canonical_json(legacy_identity).encode()).hexdigest()
    with closing(sqlite3.connect(store.database)) as connection:
        assert connection.execute("SELECT proposal_digest FROM requirement_input_processing WHERE input_id=?", (result["input_id"],)).fetchone()[0] == expected
    assert RequirementsService(ProjectStore(store.root), PROJECT).record_clarification_answer(**args)["replayed"] is True


@pytest.mark.parametrize("raw_text,statement", [
    ("不要假设负载为100mA。", "假设负载为100mA"),
    ("Do not assume load <= 100 mA.", "assume load <= 100 mA."),
    ("Is a 100 mA design limit reasonable?", "100 mA design limit"),
    ("100 mA is the measured current.", "100 mA"),
])
def test_cropped_negation_question_or_fact_is_not_an_explicit_design_assumption(tmp_path, raw_text, statement):
    store = ProjectStore(tmp_path)
    _, state = initial(store)
    original, source = ingest(store, "ambiguous-assumption", raw_text)
    start = raw_text.index(statement)
    source.update(start=start, end=start + len(statement), quote=statement)
    before = rows(store)
    result = execute(store, {"input_id": original["input_id"], "expected_revision": state["current_revision_id"],
        "assumption_suggestions": [{"operation": "add", "statement": statement, "sources": [source],
            "impact": ["Supply sizing"], "risk": "Unmeasured load"}]})
    assert result["ok"] is False, result
    assert rows(store) == before
