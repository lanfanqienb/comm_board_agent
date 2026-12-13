"""Independent offline checks for unadopted model suggestions outside the revision."""

from __future__ import annotations

import json
import socket
import sqlite3

import pytest

from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


PROJECT = "candidate-assumption-review"
RAW = "做一块通信接口板，输入电流预算尚未给出。"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Candidate assumption review must stay offline")
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr("comm_board_agent.requirements.service.local_os_identity", lambda: "S-1-5-21-A")


class ForbiddenEda:
    def __getattr__(self, name):
        pytest.fail(f"Unexpected EDA call: {name}")


def _ingest(store, message, raw):
    original = RequirementsService(store, PROJECT).ingest_input(
        project_id=PROJECT, task_id="requirements", client_message_id=message, raw_text=raw)
    return original, {"kind": "user_text", "input_id": original["input_id"],
                      "start": 0, "end": len(raw), "quote": raw}


def _execute(store, proposal):
    return make_registry(ForbiddenEda(), RequirementsService(store, PROJECT), include_eda=False).execute(
        "propose_requirement_analysis", json.dumps(proposal, ensure_ascii=False))


def _proposal(original, source, candidate):
    return {"input_id": original["input_id"], "expected_revision": None,
        "goal": {"goal_text": RAW, "goal_source": [source]},
        "item_patches": [{"operation": "add", "content": "通信接口板需有输入电流预算边界",
            "category": "power", "priority": "should", "status": "user_stated",
            "sources": [source], "verification_method": "核对预算边界记录"}],
        "candidate_assumptions": [candidate]}


def _candidate(source):
    return {"statement": "可考虑将输入电流预算暂按 100 mA 作为设计上限",
            "value": "100", "unit": "mA", "impact": ["输入供电边界"],
            "risk": "用户尚未指定电流预算；该候选值可能不足或过高",
            "context_sources": [source]}


def test_model_candidate_is_visible_but_never_becomes_a_requirement_or_confirmation(tmp_path):
    store = ProjectStore(tmp_path)
    original, source = _ingest(store, "initial", RAW)
    proposal = _proposal(original, source, _candidate(source))
    result = _execute(store, proposal)
    assert result["ok"] is True, result
    service = RequirementsService(store, PROJECT)
    current = service.read_requirement_state(PROJECT)
    candidates = current["candidate_assumptions"]
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate["status"] == "unadopted_model_candidate"
    assert candidate["current_revision"] is True
    assert candidate["value"] == "100" and candidate["unit"] == "mA"
    assert candidate["risk"]
    assert "candidate_assumptions" not in current["current_revision"]["content_projection"]
    assert all(item.get("value") != "100" for item in current["current_revision"]["items"])
    assert current["readiness"]["record_confirmed"] is False
    assert current["readiness"]["design_ready"] is False
    preview = service.preview_revision()
    assert preview["ok"] is True, preview
    assert preview["display"]["candidate_assumptions"]
    assert "未采纳" in json.dumps(preview["display"]["candidate_assumptions"], ensure_ascii=False)
    with sqlite3.connect(store.database) as connection:
        count = connection.execute("SELECT count(*) FROM requirement_candidate_assumptions").fetchone()[0]
    replay = _execute(store, proposal)
    assert replay["ok"] is True and replay["replayed"] is True
    with sqlite3.connect(store.database) as connection:
        assert connection.execute("SELECT count(*) FROM requirement_candidate_assumptions").fetchone()[0] == count


def test_candidate_needs_current_exact_context_and_invalid_value_is_atomic(tmp_path):
    store = ProjectStore(tmp_path)
    original, source = _ingest(store, "initial", RAW)
    forged = _candidate({**source, "quote": "输入电流预算为 100 mA"})
    before = RequirementsService(store, PROJECT).read_requirement_state(PROJECT)
    rejected = _execute(store, _proposal(original, source, forged))
    assert rejected["ok"] is False, rejected
    after = RequirementsService(store, PROJECT).read_requirement_state(PROJECT)
    assert after["current_revision_id"] is None
    assert after["candidate_assumptions"] == []
    assert original["input_id"] in after["unprocessed_input_ids"]
    with sqlite3.connect(store.database) as connection:
        assert connection.execute("SELECT count(*) FROM requirement_candidate_assumptions").fetchone()[0] == 0
    assert before["current_revision_id"] == after["current_revision_id"]
    invalid = _execute(store, _proposal(original, source, {**_candidate(source), "value": 100.0}))
    assert invalid["ok"] is False and invalid["error"] == "invalid_arguments"
    contradictory = _execute(store, _proposal(original, source, {
        **_candidate(source), "statement": "建议暂按 500 mA 作为设计上限", "value": "100"}))
    assert contradictory["ok"] is False
    with sqlite3.connect(store.database) as connection:
        assert connection.execute("SELECT count(*) FROM requirement_candidate_assumptions").fetchone()[0] == 0
