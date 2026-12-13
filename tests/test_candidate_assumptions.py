"""Offline sidecar invariants beyond the independent reviewer scenarios."""

from __future__ import annotations

import json
import sqlite3

from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


class NoEda:
    pass


def _input(store, message_id, raw):
    service = RequirementsService(store, "candidate-project")
    original = service.ingest_input(project_id="candidate-project", task_id="requirements",
                                    client_message_id=message_id, raw_text=raw)
    return original, {"kind": "user_text", "input_id": original["input_id"],
                      "start": 0, "end": len(raw), "quote": raw}


def _execute(store, payload):
    service = RequirementsService(store, "candidate-project")
    return make_registry(NoEda(), service, include_eda=False).execute(
        "propose_requirement_analysis", json.dumps(payload, ensure_ascii=False))


def _first(original, source):
    return {"input_id": original["input_id"], "expected_revision": None,
            "goal": {"goal_text": "通信板", "goal_source": [source]},
            "item_patches": [{"operation": "add", "content": "记录电流预算尚未确定",
                              "category": "power", "priority": "should", "status": "user_stated",
                              "sources": [source], "verification_method": "核对预算记录"}],
            "candidate_assumptions": [{
                "statement": "可考虑暂按 0.1 A 作为设计上限", "value": "0.1", "unit": "A",
                "impact": ["供电预算"], "risk": "真实负载电流尚未测量",
                "context_sources": [source],
            }]}


def test_candidate_unit_normalizes_and_stales_after_later_revision(tmp_path, monkeypatch):
    monkeypatch.setattr("comm_board_agent.requirements.service.local_os_identity", lambda: "S-1-5-21-test")
    store = ProjectStore(tmp_path)
    original, source = _input(store, "first", "通信板输入电流预算尚未给出。")
    first = _execute(store, _first(original, source))
    assert first["ok"] is True, first
    service = RequirementsService(store, "candidate-project")
    candidate = service.read_requirement_state("candidate-project")["candidate_assumptions"][0]
    assert (candidate["value"], candidate["unit"]) == ("100", "mA")
    second_raw = "加入状态指示灯。"
    next_input, next_source = _input(store, "second", second_raw)
    second = _execute(store, {"input_id": next_input["input_id"],
        "expected_revision": first["current_revision_id"],
        "item_patches": [{"operation": "add", "content": second_raw, "category": "interface",
                          "priority": "should", "status": "user_stated", "sources": [next_source],
                          "verification_method": "检查指示灯"}]})
    assert second["ok"] is True, second
    state = service.read_requirement_state("candidate-project")
    assert state["candidate_assumptions"][0]["current_revision"] is False
    preview = service.preview_revision()
    assert preview["ok"] is True and preview["display"]["candidate_assumptions"] == []


def test_candidate_and_revision_roll_back_together_on_processing_failure(tmp_path):
    store = ProjectStore(tmp_path)
    original, source = _input(store, "first", "通信板输入电流预算尚未给出。")
    with sqlite3.connect(store.database) as connection:
        connection.execute("CREATE TRIGGER reject_processing BEFORE INSERT ON requirement_input_processing "
                           "BEGIN SELECT RAISE(ABORT, 'injected processing failure'); END")
    failed = _execute(store, _first(original, source))
    assert failed["ok"] is False
    with sqlite3.connect(store.database) as connection:
        assert connection.execute("SELECT count(*) FROM requirement_candidate_assumptions").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM requirement_revisions").fetchone()[0] == 0
    state = RequirementsService(store, "candidate-project").read_requirement_state("candidate-project")
    assert original["input_id"] in state["unprocessed_input_ids"]
