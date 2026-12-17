"""Request-only projections preserve local actions, evidence and recovery."""
import json
import re
import socket
import sys
from copy import deepcopy
from pathlib import Path

import pytest

from comm_board_agent.models import RunStatus
from comm_board_agent.runtime.requirement_context import _compact_state, requirement_request, single_edit
from comm_board_agent.runtime.local_chat import saved_reply
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from test_guided_chat import session
from test_requirement_chat_and_engineering import propose, POWER, PROJECT as CHAT_PROJECT
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from measure_requirement_tokens import (
    BASELINE, PROJECT, AgentRuntime, RunLimits, codex, ingest, make_registry, packed, proposal, setup, simulate,
)
sys.path.pop(0)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(socket.socket, "connect", lambda *_: pytest.fail("network call"))


@pytest.mark.parametrize("route", ("api", "codex"))
@pytest.mark.parametrize("case", ("new", "partial", "complete", "mixed"))
def test_adapters_use_fewer_calls_but_keep_full_history(tmp_path, route, case):
    requests = simulate(tmp_path, route, case)
    assert len(requests) == (2 if case == "mixed" else 1)
    assert sum(len(r.encode()) for r in requests) < BASELINE[route + "." + case][1] * 0.75
    assert all("content_projection" not in r for r in requests)
    if case == "mixed":
        assert "另外解释" in requests[-1]
    if case in ("partial", "complete"):
        assert "edit_target" in requests[0]
    state = ProjectStore(tmp_path).load(PROJECT)
    assert state.steps == len(requests)
    writes = [m for m in state.conversation if m.get("type") == "function_call_output"]
    assert len(writes) == 2 and "content_projection" in writes[-1]["output"]
    assert not state.record_confirmed and not state.design_ready
    if case == "complete":
        assert "460800 bps" in state.final_text
        criteria = json.loads(writes[-1]["output"])["current_revision"]["acceptance_criteria"]
        assert len(criteria) == 16 and any("460800" in c["pass_condition"] for c in criteria)


def test_all_open_ended_answer_sources_survive_projection(tmp_path):
    store = ProjectStore(tmp_path)
    propose(store, "温度记录器", [("电池供电", True, None)],
            prompts=["如何导出数据？", "测量对象是什么？", "安装位置是什么？", "如何保存数据？"])
    chat = session(store)
    for text in ("通过电脑导出", "室内空气", "室内墙面", "断电后保留全部历史数据"):
        chat.send("/questions")
        assert "已保存问题回答" in chat.send("/answer 1 " + text)
    view = RequirementsService(store, CHAT_PROJECT).read_requirement_state(CHAT_PROJECT)
    records = view["current_revision"]["answers"]
    projected = _compact_state(view)["current_revision"]["answers"]
    assert len(projected) == 4
    assert {a["input_id"]: a["raw_text"] for a in projected} == {
        a["input_id"]: a["source"]["quote"] for a in records}
    assert all(a["prompt"] for a in projected)


def test_scoped_edit_requires_correct_field_and_value(tmp_path):
    store = ProjectStore(tmp_path)
    prompt = setup(store, "complete")
    ingest(store, "change", prompt)
    view = RequirementsService(store, PROJECT).read_requirement_state(PROJECT)
    assert single_edit(view)
    for raw in (prompt.replace("最高", "默认"), prompt.replace("921600", "115200"),
                prompt + "还需要解释决定。", "不要" + prompt, "讨论" + prompt):
        view["inputs"][-1]["raw_text"] = raw
        assert single_edit(view) is None
    view["inputs"][-1]["raw_text"] = prompt
    view["recoverable_errors"] = [{"message": "fix proposal"}]
    assert single_edit(view) is None


@pytest.mark.parametrize("case", ("new", "partial", "complete", "mixed"))
def test_request_schema_is_self_contained_without_mutating_registry(tmp_path, case):
    store = ProjectStore(tmp_path)
    prompt = setup(store, case)
    ingest(store, "change", prompt)
    svc = RequirementsService(store, PROJECT)
    view = svc.read_requirement_state(PROJECT)
    tools = make_registry(None, svc, include_eda=False, include_uart_math=False).schemas()
    before = deepcopy(tools)
    turn = [{"role": "user", "content": prompt},
            {"type": "function_call", "name": "read_requirement_state", "call_id": "read"},
            {"type": "function_call_output", "call_id": "read", "output": packed(view)}]
    _, projected = requirement_request(turn, tools)
    assert before == tools
    params = next(t["parameters"] for t in projected if t["name"] == "propose_requirement_analysis")
    refs = set(re.findall(r'#/\$defs/(\w+)', packed(params)))
    assert refs == set(params["$defs"])
    assert set(proposal(view)) <= set(params["properties"])
    if case == "mixed":
        assert "RequirementItemProposal" in refs and "CriterionUpdateProposal" in refs


def test_failed_inference_resumes_after_saved_read(tmp_path):
    store = ProjectStore(tmp_path)
    svc = RequirementsService(store, PROJECT)
    provider = codex.CodexProvider(PROJECT)
    tools = make_registry(None, svc, include_eda=False, include_uart_math=False)
    runtime = AgentRuntime(provider, tools, store, RunLimits(max_steps=3), requirements_mode=True)

    def fail(prompt, actions):
        raise TimeoutError

    provider._infer = fail
    failed = runtime.run(PROJECT, "我要做一个 UART 转接板")
    assert failed.status == RunStatus.SUSPENDED
    assert failed.steps == 0 and len(svc.read_requirement_state(PROJECT)["unprocessed_input_ids"]) == 1

    def infer(prompt, actions):
        if "propose_requirement_analysis" in actions:
            args = proposal(svc.read_requirement_state(PROJECT))
            return dict(status="completed", output=[codex._call("propose_requirement_analysis", packed(args))],
                        usage={"input_tokens": 7})
        return dict(status="completed", output_text="已恢复", usage={"output_tokens": 3})

    provider._infer = infer
    resumed = runtime.run(PROJECT)
    assert resumed.status == RunStatus.COMPLETED and resumed.final_text == "已恢复"
    assert resumed.input_tokens == 7 and resumed.output_tokens == 3
    assert [m["name"] for m in resumed.conversation if m.get("type") == "function_call"] == [
        "read_requirement_state", "propose_requirement_analysis"]
    assert len(svc.read_requirement_state(PROJECT)["inputs"]) == 1


def test_local_receipt_is_not_used_for_rejected_or_mixed_requests(tmp_path):
    store = ProjectStore(tmp_path)
    prompt = "我要做一个 UART 转接板并推荐一个开发板"
    ingest(store, "start", prompt)
    svc = RequirementsService(store, PROJECT)
    before = svc.read_requirement_state(PROJECT)
    registry = make_registry(None, svc, include_eda=False, include_uart_math=False)
    result = registry.execute("propose_requirement_analysis", packed(proposal(before)))
    after = svc.read_requirement_state(PROJECT)
    assert result["ok"]
    assert saved_reply(before, result, after, prompt) is None
    assert saved_reply(before, {"ok": False}, after, prompt) is None


def test_precheck_projection_keeps_sources_and_failed_result(tmp_path):
    store = ProjectStore(tmp_path)
    view = propose(store, "传感器电源模块，输入电压 5 V，输入电流预算 300 mA，输出电压 3.3 V，最大输出电流 1 A", POWER)
    svc = RequirementsService(store, CHAT_PROJECT)
    checks = svc.precheck_requirements(view["current_revision_id"])
    tools = make_registry(None, svc, include_eda=False, include_uart_math=False).schemas()
    turn = [{"role": "user", "content": "请检查功率预算"},
            {"type": "function_call", "name": "read_requirement_state", "call_id": "read"},
            {"type": "function_call_output", "call_id": "read", "output": packed(view)},
            {"type": "function_call", "name": "precheck_requirements", "call_id": "calc"},
            {"type": "function_call_output", "call_id": "calc", "output": packed(checks)}]
    projected, _ = requirement_request(turn, tools)
    data = json.loads(projected[-1]["output"])
    assert sum(s["kind"] == "user_text" for s in data["sources"]) == 1
    assert any(s["kind"] == "rule" for s in data["sources"])
    assert data["validation_status"] == "failed" and data["blocking_conflicts"]
    assert data["calculation_records"][0]["result"] == "1800"
    for operand, saved in zip(data["calculation_records"][0]["operands"],
                              checks["calculation_records"][0]["operands"], strict=True):
        assert [data["sources"][k] for k in operand["source_indices"]] == saved["sources"]
    assert json.loads(turn[-1]["output"]) == checks
