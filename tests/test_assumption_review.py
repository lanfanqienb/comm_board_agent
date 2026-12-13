"""Independent checks of explicit adoption, invalidation and atomic persistence."""

from __future__ import annotations

import json
import socket
import sqlite3
from contextlib import closing

import pytest

from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


PROJECT = "assumption-review"
STATEMENT = "Assume load <= 100 mA."


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Assumption review must stay offline")
    monkeypatch.setattr(socket.socket, "connect", forbidden)


class ForbiddenEda:
    def __getattr__(self, name):
        pytest.fail(f"Unexpected EDA call: {name}")


def ingest(store, message, text):
    original = RequirementsService(store, PROJECT).ingest_input(
        project_id=PROJECT, task_id="requirements", client_message_id=message, raw_text=text)
    return original, {"kind": "user_text", "input_id": original["input_id"],
                      "start": 0, "end": len(text), "quote": text}


def execute(store, proposal):
    return make_registry(ForbiddenEda(), RequirementsService(store, PROJECT), include_eda=False).execute(
        "propose_requirement_analysis", json.dumps(proposal, ensure_ascii=True))


def read(store):
    return RequirementsService(ProjectStore(store.root), PROJECT).read_requirement_state(PROJECT)


def setup_assumption(store):
    text = "Build a signal monitor. " + STATEMENT
    original, full_source = ingest(store, "initial", text)
    assumption_source = {**full_source, "start": text.index(STATEMENT), "quote": STATEMENT}
    proposal = {"input_id": original["input_id"], "expected_revision": None,
                "goal": {"goal_text": "Signal monitor", "goal_source": [full_source]},
                "item_patches": [{"operation": "add", "content": "Monitor signals", "category": "performance",
                                  "priority": "must", "status": "user_stated", "sources": [full_source],
                                  "verification_method": "Inspect the monitor specification"}],
                "assumption_suggestions": [{"operation": "add", "statement": STATEMENT,
                                            "sources": [assumption_source], "impact": ["Limits target load"],
                                            "risk": "Actual peak load has not been measured"}]}
    result = execute(store, proposal)
    assert result["ok"] is True, result
    return result


def adoption(store, state, *, message="accept", text="按推荐", digest=None):
    assumption = next(a for a in state["current_revision"]["assumptions"] if a["status"] == "active")
    question = next(q for q in state["current_revision"]["questions"]
                    if q["recommendation_assumption_id"] == assumption["assumption_id"] and q["status"] != "cancelled")
    return RequirementsService(store, PROJECT).record_clarification_answer(
        question_id=question["question_id"], client_message_id=message, raw_text=text,
        expected_revision=state["current_revision_id"],
        expected_question_digest=state["question_digests"][question["question_id"]],
        answer_kind="adopt_recommendation",
        expected_assumption_digest=digest or state["assumption_digests"][assumption["assumption_id"]])


def business_rows(store):
    with closing(sqlite3.connect(store.database)) as connection:
        return {name: connection.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall()
                for name in ("requirement_revisions", "requirement_input_processing", "requirement_events")}


def test_negative_text_cannot_be_recorded_as_acceptance(tmp_path):
    store = ProjectStore(tmp_path)
    state = setup_assumption(store)
    before = business_rows(store)
    result = adoption(store, state, text="不接受这个假设")
    assert result["ok"] is False, result
    assert business_rows(store) == before
    reopened = read(store)
    assert reopened["readiness"]["assumptions_requiring_acknowledgement"]
    assert reopened["unprocessed_input_ids"]


def test_new_message_duplicate_acceptance_adds_input_without_duplicate_revision(tmp_path):
    store = ProjectStore(tmp_path)
    state = setup_assumption(store)
    accepted = adoption(store, state)
    assert accepted["ok"] is True, accepted
    before = accepted["current_revision_id"]
    duplicate = adoption(store, read(store), message="repeat-accept")
    assert duplicate["ok"] is True, duplicate
    assert duplicate["current_revision_id"] == before
    assert duplicate["answer_id"] == accepted["answer_id"]
    assert len(duplicate["current_revision"]["answers"]) == 1


@pytest.mark.parametrize("text", ["不要拒绝该假设", "I do not reject this assumption"])
@pytest.mark.parametrize("short_quote", [False, True])
def test_negated_rejection_cannot_change_assumption_status(tmp_path, text, short_quote):
    store = ProjectStore(tmp_path)
    state = setup_assumption(store)
    assumption_id = state["current_revision"]["assumptions"][0]["assumption_id"]
    original, source = ingest(store, "not-rejected", text)
    if short_quote:
        start = text.index("拒绝") if "拒绝" in text else text.index("reject")
        source.update(start=start, quote=text[start:])
    before = business_rows(store)
    result = execute(store, {"input_id": original["input_id"], "expected_revision": state["current_revision_id"],
                            "assumption_suggestions": [{"operation": "reject", "assumption_id": assumption_id,
                                                        "sources": [source]}]})
    assert result["ok"] is False, result
    assert business_rows(store) == before
    reopened = read(store)
    assert reopened["current_revision"]["assumptions"][0]["status"] == "active"
    assert original["input_id"] in reopened["unprocessed_input_ids"]
