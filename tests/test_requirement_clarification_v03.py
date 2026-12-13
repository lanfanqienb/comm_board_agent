"""First three v0.3 contract tests; only the model/EDA/network are test doubles.

Uses real ProjectStore SQLite files under tmp_path. Missing production entry
points/tools must fail normally, never skip, xfail, or receive a fake handler.
The first test requires a separate committed RequirementInput as well as logs.
The other two specify the next generic intake and
analysis contracts from sections C, E, G and H of the specification.
"""

from __future__ import annotations

import json
import socket

import pytest

from comm_board_agent.models import RunStatus
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.runtime.agent_loop import AgentRuntime
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


PROJECT = "temperature-logger"
TASK = "clarify-requirements"
RAW_MESSAGE = "做一个电池供电温度记录器，每分钟记录一次，连续保存30天。"


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    def forbidden(*_args, **_kwargs):
        pytest.fail("These requirement tests must not access the network")

    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "connect_ex", forbidden)


class ForbiddenEda:
    def __getattr__(self, name):
        pytest.fail(f"Requirements clarification must not call EDA: {name}")


def tools_for(store):
    return make_registry(
        ForbiddenEda(), RequirementsService(store, PROJECT), include_eda=False,
    )


def final_response(text):
    return {
        "id": "mock-final", "model": "offline-model", "status": "completed",
        "output": [{"type": "message", "role": "assistant", "content": [
            {"type": "output_text", "text": text},
        ]}],
        "output_text": text, "usage": {},
    }


def tool_response(name, arguments, call_id):
    return {
        "id": f"mock-{call_id}", "model": "offline-model", "status": "completed",
        "output": [{"type": "function_call", "name": name, "call_id": call_id,
                    "arguments": json.dumps(arguments, ensure_ascii=False)}],
        "usage": {},
    }


def test_raw_message_is_committed_before_model_and_survives_model_failure(tmp_path):
    raw = "  做温度记录器。\r\n保留这行原话及末尾空格。  "
    database_root = tmp_path / "sqlite"
    observed_before_analysis = []
    inputs_before_analysis = []

    class FailingModel:
        name = "offline-failure"
        model = "offline-model"
        calls = 0

        def create_response(self, *, input_items, tools):
            self.calls += 1
            # A fresh store/connection proves the message was committed before
            # the model ran, rather than just added to an in-memory prompt.
            independent_store = ProjectStore(database_root)
            observed_before_analysis.extend(independent_store.events(PROJECT))
            inputs_before_analysis.extend(independent_store.requirement_inputs(PROJECT))
            raise TimeoutError("simulated model analysis failure")

    store = ProjectStore(database_root)
    model = FailingModel()
    result = AgentRuntime(model, tools_for(store), store, requirements_mode=True).run(
        PROJECT, raw, task_id=TASK, client_message_id="before-model-001",
    )

    assert model.calls == 1
    before = [e for e in observed_before_analysis if e["event_type"] == "user_prompt"]
    assert len(before) == 1
    assert before[0]["payload"]["prompt"] == raw
    assert before[0]["recorded_at"]
    assert result.status is RunStatus.SUSPENDED
    assert len(inputs_before_analysis) == 1
    saved_input = inputs_before_analysis[0]
    assert saved_input["input_id"]
    assert saved_input["project_id"] == PROJECT
    assert saved_input["task_id"] == TASK
    assert saved_input["client_message_id"] == "before-model-001"
    assert saved_input["raw_text"] == raw
    assert saved_input["received_at"]
    assert saved_input["processing_status"] == "unprocessed"
    assert saved_input["processed_revision_id"] is None

    reopened = ProjectStore(database_root)
    assert reopened.requirement_inputs(PROJECT) == inputs_before_analysis
    after = [e for e in reopened.events(PROJECT) if e["event_type"] == "user_prompt"]
    assert after == before
    assert reopened.load(PROJECT).conversation[0] == {"role": "user", "content": raw}
    assert any(e["event_type"] == "model_error" for e in reopened.events(PROJECT))


def test_temperature_record_has_provenance_no_uart_binding_and_unverified_completeness(tmp_path):
    class TemperatureModel:
        """Only emits model replies; never writes inputs or requirement records."""

        name = "offline-temperature"
        model = "offline-model"
        calls = 0
        source_input_id = None

        def create_response(self, *, input_items, tools):
            self.calls += 1
            if self.calls == 1:
                return tool_response("read_requirement_state", {"project_id": PROJECT}, "read")
            returned = json.loads(input_items[-1]["output"])
            if returned.get("ok") is not True:
                # Return the real failure to the test, instead of inventing
                # successful tool data or concealing a missing tool.
                return final_response("通用需求工具失败，不能宣称需求已保存。")
            if self.calls == 2:
                self.source_input_id = returned["unprocessed_input_ids"][0]
                source = {"kind": "user_text", "input_id": self.source_input_id,
                          "start": 0, "end": len(RAW_MESSAGE), "quote": RAW_MESSAGE}
                return tool_response("propose_requirement_analysis", {
                    "input_id": self.source_input_id,
                    "expected_revision": returned["current_revision_id"],
                    "goal": {"goal_text": "温度记录器", "goal_source": [source]},
                    "domain_suggestions": [{"domain_key": "temperature_logger", "sources": [source]}],
                    "item_patches": [{
                        "operation": "add", "content": "电池供电；每分钟记录一次；连续保存30天。",
                        "category": "performance", "priority": "must", "status": "user_stated",
                        "sources": [source],
                        "verification_method": "核对供电来源、记录时间戳及数据保存期限",
                    }],
                    "question_suggestions": [], "assumption_suggestions": [],
                }, "analyze")
            return final_response("已记录已知条件；该领域需求完整性尚未核验。")

    store = ProjectStore(tmp_path / "sqlite")
    model = TemperatureModel()
    result = AgentRuntime(model, tools_for(store), store, requirements_mode=True).run(PROJECT, RAW_MESSAGE)
    assert result.status is RunStatus.COMPLETED
    actual_tool_results = [e["payload"] for e in store.events(PROJECT)
                           if e["event_type"] == "tool_result"]
    assert actual_tool_results, "The model's proposal must invoke real production tools"
    assert {call["tool"] for call in actual_tool_results} == {
        "read_requirement_state", "propose_requirement_analysis",
    }

    # Read back through fresh production objects. Assertions concern stored
    # facts, not the mock model's final natural-language claim.
    reopened = ProjectStore(tmp_path / "sqlite")
    state = tools_for(reopened).execute("read_requirement_state", json.dumps({"project_id": PROJECT}))
    assert state["ok"] is True
    assert state["applied_rule_packages"] == []
    assert state["readiness"]["completeness_status"] in {"unverified", "incomplete"}
    assert state["readiness"]["design_ready"] is False
    assert all("uart" not in str(field).lower()
               for field in state["readiness"]["missing_required_fields"])
    original_inputs = reopened.requirement_inputs(PROJECT)
    assert len(original_inputs) == 1
    assert original_inputs[0]["input_id"] == model.source_input_id
    assert original_inputs[0]["raw_text"] == RAW_MESSAGE
    read_result = next(call["result"] for call in actual_tool_results
                       if call["tool"] == "read_requirement_state")
    assert read_result["ok"] is True
    # Raw input identity/content are immutable; analysis appends a separate
    # processing record, so these derived view fields must now change.
    derived_fields = {"processing_status", "processed_revision_id", "processed_at", "processing_type", "processing_details"}
    assert [{k: v for k, v in record.items() if k not in derived_fields}
            for record in read_result["inputs"]] == [
                {k: v for k, v in record.items() if k not in derived_fields} for record in original_inputs]
    assert read_result["inputs"][0]["processing_status"] == "unprocessed"
    assert original_inputs[0]["processing_status"] == "processed"
    assert original_inputs[0]["processed_revision_id"] == state["current_revision_id"]
    assert state["unprocessed_input_ids"] == []
    assert read_result["applied_rule_packages"] == []
    # This first read sees only a pending raw input; no requirement revision
    # exists yet, so there is no completeness assessment to verify.
    assert read_result["readiness"]["completeness_status"] == "not_assessed"
    assert read_result["readiness"]["design_ready"] is False
    assert read_result["readiness"]["missing_required_fields"] == []
    for call in actual_tool_results:
        assert call["result"].get("ok") is True, (
            f"Required production tool {call['tool']} failed: {call['result']}"
        )

    # Read back the actual stored generic revision and its exact user provenance.
    revision = state["current_revision"]
    assert revision is not None
    assert revision["applied_rule_packages"] == []
    assert revision["items"]
    source = revision["items"][0]["sources"][0]
    assert source["input_id"] == model.source_input_id
    original_text = original_inputs[0]["raw_text"]
    assert original_text == RAW_MESSAGE
    assert original_text[source["start"]:source["end"]] == source["quote"]
    state = tools_for(reopened).execute("read_requirement_state", json.dumps({"project_id": PROJECT}))
    assert state["ok"] is True
    assert state["readiness"]["completeness_status"] in {"unverified", "incomplete"}
    assert state["readiness"]["design_ready"] is False
    assert all("uart" not in str(field).lower()
               for field in state["readiness"]["missing_required_fields"])


def test_same_message_id_retry_does_not_create_second_input(tmp_path):
    database_root = tmp_path / "sqlite"
    service = RequirementsService(ProjectStore(database_root), PROJECT)
    message = {"project_id": PROJECT, "task_id": TASK,
               "client_message_id": "temperature-message-001", "raw_text": RAW_MESSAGE}

    # Retry through a fresh service/connection, not an in-memory cache.
    first = service.ingest_input(**message)
    reopened = ProjectStore(database_root)
    second = RequirementsService(reopened, PROJECT).ingest_input(**message)
    assert second["input_id"] == first["input_id"]
    assert second["received_at"] == first["received_at"]
    assert reopened.requirement_inputs(PROJECT) == [first]
    state = tools_for(reopened).execute("read_requirement_state", json.dumps({"project_id": PROJECT}))
    assert state["ok"] is True
    # No analysis/model ran, so the entire input queue must contain exactly
    # that one original input, not a second record for the retry.
    assert state["unprocessed_input_ids"] == [first["input_id"]]
