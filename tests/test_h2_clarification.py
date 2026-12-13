"""Offline regression for a vague must requirement with no applicable rule package."""

from __future__ import annotations

import json

from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


class NoEda:
    pass


def _execute(store, payload):
    return make_registry(NoEda(), RequirementsService(store, "serial-board"), include_eda=False).execute(
        "propose_requirement_analysis", json.dumps(payload, ensure_ascii=False))


def test_vague_serial_board_must_is_blocked_without_faking_candidate_links(tmp_path):
    store = ProjectStore(tmp_path)
    service = RequirementsService(store, "serial-board")
    raw = "做个串口板"
    original = service.ingest_input(project_id="serial-board", task_id="requirements",
                                    client_message_id="initial", raw_text=raw)
    source = {"kind": "user_text", "input_id": original["input_id"],
              "start": 0, "end": len(raw), "quote": raw}
    first = _execute(store, {"input_id": original["input_id"], "expected_revision": None,
        "goal": {"goal_text": "串口板", "goal_source": [source]},
        "item_patches": [{"operation": "add", "content": "串口板的具体接口类型与功能尚未明确",
                          "category": "interface", "priority": "must", "status": "needs_clarification",
                          "sources": [source], "verification_method": "明确功能后核对接口要求"}],
        "question_suggestions": [{"prompt": "目标设备和用途是什么？", "reason": "功能尚不明确",
                                  "affected_item_ids": [], "sources": [source],
                                  "expected_value_type": "text", "impact": ["接口边界"]}],
    })
    assert first["ok"] is True, first
    item_id = first["current_revision"]["items"][0]["item_id"]
    assert first["stage_status"] == "NEEDS_CLARIFICATION"
    assert first["readiness"]["record_confirmation_eligible"] is False
    assert first["readiness"]["design_ready"] is False
    assert first["applied_rule_packages"] == []
    assert item_id in first["readiness"]["must_needs_clarification"]
    questions = first["current_revision"]["questions"]
    candidate = next(q for q in questions if q["blocking"] is False)
    program = next(q for q in questions if q["blocking"] is True)
    assert candidate["affected_item_ids"] == []
    assert program["affected_item_ids"] == [item_id]
    assert program["sources"] == [source]
    assert "外部对象" in program["prompt"]
    reopened = RequirementsService(ProjectStore(tmp_path), "serial-board").read_requirement_state("serial-board")
    assert reopened["stage_status"] == "NEEDS_CLARIFICATION"
    assert [q["question_id"] for q in reopened["current_revision"]["questions"]] == [q["question_id"] for q in questions]

    revised_raw = "该板连接电脑与 3.3 V 传感器，传输传感器日志。"
    revised = service.ingest_input(project_id="serial-board", task_id="requirements",
                                   client_message_id="detail", raw_text=revised_raw)
    new_source = {"kind": "user_text", "input_id": revised["input_id"],
                  "start": 0, "end": len(revised_raw), "quote": revised_raw}
    updated = _execute(store, {"input_id": revised["input_id"],
        "expected_revision": first["current_revision_id"],
        "item_patches": [{"operation": "update", "item_id": item_id,
                          "content": "连接电脑与 3.3 V 传感器传输日志", "category": "interface",
                          "priority": "must", "status": "user_stated", "sources": [new_source],
                          "verification_method": "检查日志传输"}]})
    assert updated["ok"] is True, updated
    assert updated["readiness"]["must_needs_clarification"] == []
    assert updated["readiness"]["record_confirmation_eligible"] is True
    assert next(q for q in updated["current_revision"]["questions"]
                if q["question_id"] == program["question_id"])["status"] == "cancelled"


def test_goal_only_with_model_candidate_gets_separate_blocking_scope_question(tmp_path):
    store = ProjectStore(tmp_path)
    service = RequirementsService(store, "serial-board")
    raw = "做个串口板"
    original = service.ingest_input(project_id="serial-board", task_id="requirements",
                                    client_message_id="goal-only", raw_text=raw)
    source = {"kind": "user_text", "input_id": original["input_id"],
              "start": 0, "end": len(raw), "quote": raw}
    result = _execute(store, {"input_id": original["input_id"], "expected_revision": None,
        "goal": {"goal_text": "串口板", "goal_source": [source]},
        "question_suggestions": [{"prompt": "准备连接什么设备？", "reason": "对象不明",
                                  "affected_item_ids": [], "sources": [source],
                                  "expected_value_type": "text", "impact": ["用途边界"]}],
    })
    assert result["ok"] is True, result
    assert result["stage_status"] == "NEEDS_CLARIFICATION"
    assert result["readiness"]["record_confirmation_eligible"] is False
    questions = [q for q in result["current_revision"]["questions"] if q["status"] == "open"]
    assert len(questions) == 2
    assert len([q for q in questions if q["blocking"]]) == 1
    assert len([q for q in questions if not q["blocking"]]) == 1
    assert all(q["affected_item_ids"] == [] for q in questions)
    assert "外部对象" in next(q["prompt"] for q in questions if q["blocking"])
