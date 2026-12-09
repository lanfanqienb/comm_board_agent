"""Contract tests use scripted replies; no model vendor API call is claimed."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

from comm_board_agent.tools.builtin import NoArguments

from comm_board_agent.models import RunStatus
from comm_board_agent.runtime.agent_loop import AgentRuntime, RunLimits
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import UartFrameInput, calculate_uart_frame
from comm_board_agent.tools.registry import ToolDefinition, ToolRegistry


class ScriptedProvider:
    name = "scripted-test"
    model = "scripted-test-model"

    def __init__(self, responses: list[dict]) -> None:
        self.responses = responses
        self.inputs: list[list[dict]] = []

    def create_response(self, *, input_items: list[dict], tools: list[dict]) -> dict:
        self.inputs.append(list(input_items))
        assert any(tool["name"] == "calculate_uart_frame" for tool in tools)
        return self.responses.pop(0)


def registry() -> ToolRegistry:
    result = ToolRegistry()
    result.register(ToolDefinition("calculate_uart_frame", "Calculate UART time", UartFrameInput, calculate_uart_frame))
    return result


def tool_response() -> dict:
    return {
        "id": "resp-1", "status": "completed", "model": "scripted-test-model",
        "usage": {"input_tokens": 10, "output_tokens": 8},
        "output": [{
            "type": "function_call", "name": "calculate_uart_frame", "call_id": "call-1",
            "arguments": json.dumps({"baud_rate": 9600, "data_bits": 8, "parity": "none", "stop_bits": 1, "frames": 1}),
        }],
    }


def final_response() -> dict:
    return {
        "id": "resp-2", "status": "completed", "model": "scripted-test-model",
        "usage": {"input_tokens": 20, "output_tokens": 12},
        "output": [{"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "约 1.04 毫秒"}]}],
        "output_text": "约 1.04 毫秒",
    }


def test_uart_math_and_registry_rejects_untrusted_calls() -> None:
    tools = registry()
    assert tools.execute("calculate_uart_frame", tool_response()["output"][0]["arguments"])["duration_milliseconds"] == 10 / 9.6
    assert tools.execute("shell", '{"command":"erase C:"}')["error"] == "unknown_tool"
    assert tools.execute("calculate_uart_frame", '{"baud_rate":9600,"data_bits":8,"parity":"none","stop_bits":1,"frames":1,"command":"x"}')["error"] == "invalid_arguments"


def test_tool_result_is_returned_to_model_and_persisted(tmp_path) -> None:
    provider = ScriptedProvider([tool_response(), final_response()])
    store = ProjectStore(tmp_path)
    state = AgentRuntime(provider, registry(), store).run("demo", "计算 9600 8N1 一帧")
    assert state.status is RunStatus.COMPLETED
    returned = provider.inputs[1][-1]
    assert returned["type"] == "function_call_output"
    assert json.loads(returned["output"])["duration_milliseconds"] == 10 / 9.6
    assert store.load("demo").final_text == "约 1.04 毫秒"
    assert [event["event_type"] for event in store.events("demo")] == [
        "user_prompt", "model_response", "tool_result", "model_response", "turn_finished"
    ]


def test_resume_executes_saved_pending_read_only_call(tmp_path) -> None:
    store = ProjectStore(tmp_path)
    state = store.load("resume")
    state.conversation = [{"role": "user", "content": "计算"}, *tool_response()["output"]]
    store.save(state, "simulated_interruption", {})
    provider = ScriptedProvider([final_response()])
    result = AgentRuntime(provider, registry(), store).run("resume")
    assert result.status is RunStatus.COMPLETED
    assert provider.inputs[0][-1]["type"] == "function_call_output"
    assert len([x for x in result.conversation if x.get("call_id") == "call-1" and x.get("type") == "function_call_output"]) == 1


def test_limit_saves_suspended_state(tmp_path) -> None:
    provider = ScriptedProvider([tool_response()])
    store = ProjectStore(tmp_path)
    state = AgentRuntime(provider, registry(), store, RunLimits(max_steps=1)).run("limited", "计算")
    assert state.status is RunStatus.SUSPENDED
    assert store.load("limited").steps == 1
    assert any(event["event_type"] == "limit_reached" for event in store.events("limited"))


def test_default_run_continues_after_previous_soft_token_threshold(tmp_path) -> None:
    first = tool_response()
    first["usage"] = {"input_tokens": 25_000, "output_tokens": 50}
    provider = ScriptedProvider([first, final_response()])
    store = ProjectStore(tmp_path)
    state = AgentRuntime(provider, registry(), store).run("no-default-limit", "计算")
    assert state.status is RunStatus.COMPLETED
    assert state.steps == 2
    assert state.input_tokens + state.output_tokens > 20_000
    assert not any(event["event_type"] == "limit_reached" for event in store.events("no-default-limit"))


def test_explicit_token_limit_still_pauses_before_next_model_request(tmp_path) -> None:
    first = tool_response()
    first["usage"] = {"input_tokens": 25_000, "output_tokens": 50}
    provider = ScriptedProvider([first, final_response()])
    store = ProjectStore(tmp_path)
    state = AgentRuntime(provider, registry(), store, RunLimits(max_total_tokens=20_000)).run("opt-in-limit", "计算")
    assert state.status is RunStatus.SUSPENDED
    assert len(provider.inputs) == 1
    assert any(event["event_type"] == "limit_reached" for event in store.events("opt-in-limit"))


def test_completed_snapshot_does_not_repeat_model_request(tmp_path) -> None:
    store = ProjectStore(tmp_path)
    provider = ScriptedProvider([final_response()])
    runtime = AgentRuntime(provider, registry(), store)
    runtime.run("finished", "回答一次")
    assert runtime.run("finished").status is RunStatus.COMPLETED
    assert len(provider.inputs) == 1


def test_configured_api_key_is_redacted_from_local_state(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "local-secret-for-test")
    store = ProjectStore(tmp_path)
    state = store.load("redaction")
    state.conversation.append({"role": "user", "content": "local-secret-for-test"})
    store.save(state, "user_prompt", {"prompt": "local-secret-for-test"})
    assert b"local-secret-for-test" not in store.database.read_bytes()


def test_failures_are_returned_to_model_and_recorded(tmp_path) -> None:
    calls = [
        {"type": "function_call", "name": "shell", "call_id": "unknown", "arguments": "{}"},
        {"type": "function_call", "name": "calculate_uart_frame", "call_id": "invalid", "arguments": "{}"},
        {"type": "function_call", "name": "broken_read", "call_id": "failure", "arguments": "{}"},
    ]
    tools = registry()

    def broken_read(_args):
        raise OSError("EDA CLI unavailable")

    tools.register(ToolDefinition("broken_read", "Failing EDA read", NoArguments, broken_read))
    provider = ScriptedProvider([{"id": "failure-response", "model": provider_model(), "status": "completed", "output": calls}, final_response()])
    store = ProjectStore(tmp_path)
    state = AgentRuntime(provider, tools, store).run("failures", "try reads")
    assert state.status is RunStatus.COMPLETED
    results = [json.loads(item["output"]) for item in provider.inputs[1] if item.get("type") == "function_call_output"]
    assert [item["error"] for item in results] == ["unknown_tool", "invalid_arguments", "tool_error"]
    assert len([event for event in store.events("failures") if event["event_type"] == "tool_result"]) == 3


def provider_model() -> str:
    return "scripted-test-model"


def test_model_failure_suspends_and_can_resume(tmp_path) -> None:
    class FailingProvider(ScriptedProvider):
        def create_response(self, *, input_items, tools):
            raise TimeoutError("model request timed out")

    store = ProjectStore(tmp_path)
    assert AgentRuntime(FailingProvider([]), registry(), store).run("retryable", "start").status is RunStatus.SUSPENDED
    assert any(event["event_type"] == "model_error" for event in store.events("retryable"))
    resumed = AgentRuntime(ScriptedProvider([final_response()]), registry(), store).run("retryable")
    assert resumed.status is RunStatus.COMPLETED


def test_real_process_termination_then_resume_read_only_call(tmp_path) -> None:
    marker = tmp_path / "started.txt"
    worker = Path(__file__).with_name("interrupt_worker.py")
    process = subprocess.Popen([sys.executable, str(worker), str(tmp_path), str(marker)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        deadline = time.monotonic() + 10
        while not marker.exists() and time.monotonic() < deadline and process.poll() is None:
            time.sleep(0.05)
        assert marker.exists(), process.stderr.read().decode(errors="replace") if process.poll() is not None else "worker did not start"
    finally:
        process.terminate()
        process.wait(timeout=5)
        process.stderr.close()
    store = ProjectStore(tmp_path)
    assert [event["event_type"] for event in store.events("interrupted")] == ["user_prompt", "model_response"]
    tools = registry()
    tools.register(ToolDefinition("slow_read", "Simulated read-only operation", NoArguments, lambda _args: {"ok": True, "value": "resumed"}))
    provider = ScriptedProvider([final_response()])
    result = AgentRuntime(provider, tools, store).run("interrupted")
    assert result.status is RunStatus.COMPLETED
    outputs = [item for item in result.conversation if item.get("type") == "function_call_output"]
    assert len(outputs) == 1
    assert json.loads(outputs[0]["output"])["value"] == "resumed"


def test_new_turn_has_fresh_run_step_budget(tmp_path) -> None:
    store = ProjectStore(tmp_path)
    provider = ScriptedProvider([final_response(), final_response()])
    runtime = AgentRuntime(provider, registry(), store, RunLimits(max_steps=1))
    assert runtime.run("multi-turn", "first").status is RunStatus.COMPLETED
    assert runtime.run("multi-turn", "second").status is RunStatus.COMPLETED
    assert store.load("multi-turn").steps == 2
