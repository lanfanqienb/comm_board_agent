"""Independent offline check that runtime status comes from saved requirement facts."""

from __future__ import annotations

import json
import socket

import pytest

from comm_board_agent.models import RunStatus
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.runtime.agent_loop import AgentRuntime
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


PROJECT = "runtime-clarification-review"
RAW = "做一个电池供电温度记录器，每分钟记录一次。"
QUESTION = "环境温度需要覆盖什么范围？"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Runtime requirements review must stay offline")
    monkeypatch.setattr(socket.socket, "connect", forbidden)


class ForbiddenEda:
    def __getattr__(self, name):
        pytest.fail(f"Unexpected EDA call: {name}")


def _response(name, args, call_id):
    return {"id": "mock-" + call_id, "model": "offline-model", "status": "completed",
        "output": [{"type": "function_call", "name": name, "call_id": call_id,
                    "arguments": json.dumps(args, ensure_ascii=False)}], "usage": {}}


class ClarifyingModel:
    name = "offline-clarifier"
    model = "offline-model"

    def __init__(self):
        self.calls = 0

    def create_response(self, *, input_items, tools):
        self.calls += 1
        if self.calls == 1:
            return _response("read_requirement_state", {"project_id": PROJECT}, "read")
        if self.calls == 2:
            state = json.loads(input_items[-1]["output"])
            original = next(item for item in state["inputs"] if item["processing_status"] == "unprocessed")
            source = {"kind": "user_text", "input_id": original["input_id"],
                      "start": 0, "end": len(RAW), "quote": RAW}
            return _response("propose_requirement_analysis", {
                "input_id": original["input_id"], "expected_revision": None,
                "goal": {"goal_text": RAW, "goal_source": [source]},
                "item_patches": [{"operation": "add", "content": "每分钟记录一次环境温度",
                    "category": "performance", "priority": "should", "status": "user_stated",
                    "sources": [source], "verification_method": "核对记录时间戳"}],
                "question_suggestions": [{"prompt": QUESTION, "reason": "测温边界尚未说明",
                    "affected_item_ids": [], "sources": [source],
                    "expected_value_type": "text", "impact": ["测温范围"]}]}, "propose")
        return {"id": "mock-final", "model": "offline-model", "status": "completed",
            "output": [{"type": "message", "role": "assistant", "content": [
                {"type": "output_text", "text": "需求已完整，可以设计。"}]}],
            "output_text": "需求已完整，可以设计。", "usage": {}}


class NoFurtherModel:
    name = "offline-no-call"
    model = "offline-model"

    def create_response(self, *, input_items, tools):
        pytest.fail("Completed runtime should refresh saved requirements without calling a model")


def test_runtime_uses_saved_questions_and_gates_across_restart(tmp_path):
    store = ProjectStore(tmp_path)
    service = RequirementsService(store, PROJECT)
    registry = make_registry(ForbiddenEda(), service, include_eda=False)
    result = AgentRuntime(ClarifyingModel(), registry, store, requirements_mode=True).run(
        PROJECT, RAW, client_message_id="initial")
    assert result.status is RunStatus.COMPLETED
    assert result.final_text == "需求已完整，可以设计。"
    assert result.phase == "requirements_clarification"
    assert result.requirement_stage_status == "READY_FOR_CONFIRMATION"
    assert result.pending_questions == [QUESTION]
    assert result.design_ready is False
    assert result.record_confirmed is False
    saved = ProjectStore(store.root).load(PROJECT)
    assert saved.pending_questions == [QUESTION]
    state = service.read_requirement_state(PROJECT)
    question = next(q for q in state["current_revision"]["questions"] if q["prompt"] == QUESTION)
    answered = service.record_clarification_answer(question_id=question["question_id"],
        client_message_id="answer", raw_text="-10 至 50 °C",
        expected_revision=state["current_revision_id"],
        expected_question_digest=state["question_digests"][question["question_id"]])
    assert answered["ok"] is True, answered
    resumed = AgentRuntime(NoFurtherModel(),
        make_registry(ForbiddenEda(), RequirementsService(ProjectStore(store.root), PROJECT), include_eda=False),
        ProjectStore(store.root), requirements_mode=True).run(PROJECT)
    assert resumed.pending_questions == []
    assert resumed.current_requirement_revision_id == answered["current_revision_id"]
    assert resumed.design_ready is False


def test_attributable_schema_error_is_recoverable_without_echoing_payload(tmp_path):
    store = ProjectStore(tmp_path)
    service = RequirementsService(store, PROJECT)
    original = service.ingest_input(project_id=PROJECT, task_id="requirements",
                                   client_message_id="schema-failure", raw_text=RAW)
    source = {"kind": "user_text", "input_id": original["input_id"],
              "start": 0, "end": len(RAW), "quote": RAW}
    marker = "private-invalid-payload-marker"
    registry = make_registry(ForbiddenEda(), service, include_eda=False)
    result = registry.execute("propose_requirement_analysis", json.dumps({
        "input_id": original["input_id"], "expected_revision": None,
        "goal": {"goal_text": RAW, "goal_source": [source]},
        "item_patches": [{"operation": "add", "content": "每分钟记录环境温度",
            "category": "performance", "priority": "should", "status": "user_stated",
            "sources": [source], "verification_method": "核对记录时间戳"}],
        "unrecognized_private_field": marker}, ensure_ascii=False))
    assert result["ok"] is False and result["error"] == "invalid_arguments"
    assert marker not in json.dumps(result, ensure_ascii=False)
    current = service.read_requirement_state(PROJECT)
    assert current["stage_status"] == "ERROR_RECOVERABLE"
    assert current["analysis_failures"][0]["error_code"] == "invalid_arguments"
    assert marker not in json.dumps(current["analysis_failures"], ensure_ascii=False)
    assert current["current_revision_id"] is None
    assert original["input_id"] in current["unprocessed_input_ids"]
    assert marker.encode() not in store.database.read_bytes()
