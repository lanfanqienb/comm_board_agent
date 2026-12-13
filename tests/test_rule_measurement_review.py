"""Independent integration checks for measurement edits and retry identity."""

from __future__ import annotations

import copy
import json
import socket
import sqlite3
from contextlib import closing

import pytest

from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


PROJECT = "measurement-review"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Measurement review must not contact network or hardware")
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


def initial(store, value="3300", unit="mV"):
    original, source = ingest(store, "initial", "Measure the signal voltage, initially 3300 mV.")
    patch = {"operation": "add", "content": "Signal voltage requirement", "category": "power",
             "priority": "must", "status": "user_stated", "sources": [source],
             "verification_method": "Inspect the voltage specification", "value": value, "unit": unit}
    proposal = {"input_id": original["input_id"], "expected_revision": None,
                "goal": {"goal_text": "Signal monitor", "goal_source": [source]}, "item_patches": [patch]}
    result = execute(store, proposal)
    assert result["ok"] is True, result
    return proposal, result["current_revision"]


def business_rows(store):
    with closing(sqlite3.connect(store.database)) as connection:
        return {name: connection.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall()
                for name in ("requirement_revisions", "requirement_input_processing", "requirement_events")}


def test_value_only_edit_invalidates_criterion_and_preserves_historical_snapshot(tmp_path):
    store = ProjectStore(tmp_path)
    _, first = initial(store)
    item_id = first["items"][0]["item_id"]
    original, source = ingest(store, "criterion", "Acceptance voltage >= 3.3 V, inspect the requirement.")
    result = execute(store, {"input_id": original["input_id"], "expected_revision": first["revision_id"],
                            "criterion_patches": [{"operation": "add", "item_ids": [item_id],
                                "method": "Inspect voltage specification", "pass_condition": "voltage >= 3.3 V",
                                "evidence_expected": "Voltage requirement document", "sources": [source]}]})
    assert result["ok"] is True, result
    second = copy.deepcopy(result["current_revision"])
    assert second["acceptance_criteria"][0]["status"] == "defined"
    original, source = ingest(store, "edit", "Change the signal voltage to 5 V.")
    old_item = second["items"][0]
    patch = {key: old_item[key] for key in ("content", "category", "priority", "status", "verification_method")}
    patch.update(operation="update", item_id=item_id, sources=[source], value="5000", unit="mV")
    result = execute(store, {"input_id": original["input_id"], "expected_revision": second["revision_id"],
                            "item_patches": [patch]})
    assert result["ok"] is True, result
    latest = result["current_revision"]
    assert latest["items"][0]["item_id"] == item_id
    assert latest["items"][0]["value"] == "5" and latest["items"][0]["unit"] == "V"
    assert latest["revision_no"] == second["revision_no"] + 1
    assert latest["content_digest"] != second["content_digest"]
    assert latest["acceptance_criteria"][0]["status"] == "unverifiable"
    assert result["readiness"]["unverifiable_must_requirements"] == [item_id]
    with closing(sqlite3.connect(store.database)) as connection:
        saved = json.loads(connection.execute("SELECT snapshot FROM requirement_revisions WHERE revision_id=?",
                                             (second["revision_id"],)).fetchone()[0])
    assert saved == second


def test_equivalent_array_measurements_replay_but_reordering_changes_meaning(tmp_path):
    store = ProjectStore(tmp_path)
    proposal, first = initial(store, ["3300", "5000"], "mV")
    assert first["items"][0]["value"] == ["3.3", "5"]
    before = business_rows(store)
    equivalent = copy.deepcopy(proposal)
    equivalent["item_patches"][0].update(value=["3.30", "5.000"], unit="V")
    replay = execute(ProjectStore(store.root), equivalent)
    assert replay["ok"] is True and replay["replayed"] is True, replay
    assert business_rows(store) == before
    equivalent["item_patches"][0]["value"].reverse()
    rejected = execute(store, equivalent)
    assert rejected["ok"] is False and rejected["error"] == "input_already_processed"
    assert business_rows(store) == before


@pytest.mark.parametrize("value,unit", [("1e999999999", "V"), ("1e-999999999", "V"),
                                       ({"number": "3.3"}, "V"), ([["3.3"]], "V")])
def test_invalid_measurement_cannot_partially_commit(tmp_path, value, unit):
    store = ProjectStore(tmp_path)
    proposal, first = initial(store)
    original, source = ingest(store, "invalid", "A further voltage condition.")
    proposal["input_id"] = original["input_id"]
    proposal["expected_revision"] = first["revision_id"]
    proposal.pop("goal")
    proposal["item_patches"][0].update(sources=[source], value=value, unit=unit)
    before = business_rows(store)
    result = execute(store, proposal)
    assert result["ok"] is False, result
    assert business_rows(store) == before
    state = RequirementsService(ProjectStore(store.root), PROJECT).read_requirement_state(PROJECT)
    assert state["current_revision_id"] == first["revision_id"]
    assert original["input_id"] in state["unprocessed_input_ids"]
