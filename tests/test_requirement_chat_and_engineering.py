"""Offline end-to-end tests using the same local store as the CLI."""
import json
from copy import deepcopy

import pytest

from comm_board_agent.reporting.history import history_entries
from comm_board_agent.requirements.analysis import chat_intent
from comm_board_agent.requirements.models import RequirementAnalysisProposal
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.runtime.agent_loop import AgentRuntime
from comm_board_agent.runtime.requirement_context import requirement_request
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry

PROJECT = "chat-check"


class Offline:
    def create_response(self, **kwargs):
        pytest.fail("A local reply must not call a model")


def runtime(store):
    return AgentRuntime(Offline(), make_registry(None, RequirementsService(store, PROJECT),
        include_eda=False, include_uart_math=False), store, requirements_mode=True)


def propose(store, text, facts=(), *, usb=False, prompts=(), previous=None):
    svc = RequirementsService(store, PROJECT)
    row = svc.ingest_input(project_id=PROJECT, task_id="clarify-requirements",
                           client_message_id=text, raw_text=text)
    source = {"kind": "user_text", "input_id": row["input_id"], "start": 0, "end": len(text), "quote": text}
    proposal = {"input_id": row["input_id"], "expected_revision": previous and previous["current_revision_id"],
                "item_patches": [], "question_suggestions": [
                    {"prompt": p, "reason": "需要核实接口", "sources": [source]} for p in prompts]}
    if previous is None:
        proposal["goal"] = {"goal_text": text, "goal_source": [source]}
    if usb:
        proposal["domain_suggestions"] = [{"domain_key": "usb_uart", "sources": [source]}]
    for key, value, unit, *scope in facts:
        patch = {"operation": "add", "content": key, "category": "power", "priority": "must",
                 "status": "user_stated", "sources": [source], "verification_method": "检查规格",
                 "value": value, "unit": unit, "impact_scope": scope}
        if usb:
            patch.update(package_id="usb-uart-minimum", requirement_key=key, impact_scope=["usb_uart"])
        if previous:
            old = next((i for i in previous["current_revision"]["items"] if i["content"] == key), None)
            if old:
                patch.update(operation="update", item_id=old["item_id"])
        proposal["item_patches"].append(patch)
    result = svc.propose_analysis(RequirementAnalysisProposal.model_validate(proposal))
    assert result["ok"], result
    return result


def test_local_status_and_confirmation_are_audited_without_changing_revision(tmp_path):
    store = ProjectStore(tmp_path)
    first = propose(store, "电池供电的温度记录器")
    agent = runtime(store)
    for prompt in ("现在到哪一步了？", "我确认当前版本，可以开始设计了。", "你好"):
        state = agent.run(PROJECT, prompt)
        view = RequirementsService(store, PROJECT).read_requirement_state(PROJECT)
        assert not view["unprocessed_input_ids"] and not view["recoverable_errors"]
        assert not state.design_ready and not state.record_confirmed and state.steps == 0
        assert view["current_revision_id"] == first["current_revision_id"]
        assert view["inputs"][-1]["processing_type"] == "no_change"
        assert history_entries(store, PROJECT)[-1]["text"] == state.final_text
        assert "未确认" in state.final_text
    assert chat_intent("现在到哪一步？输入改成 5 V。") is None
    assert chat_intent("确认版本，最大负载改为 300 mA") is None


def test_named_answers_and_ambiguous_inputs(tmp_path):
    store = ProjectStore(tmp_path)
    propose(store, "做 USB 转 TTL UART 转接板", usb=True)
    agent = runtime(store)
    for prompt, key, value in (("Type-C", "usb_connector", "type_c"), ("一路", "channel_count", 1),
                               ("不向目标板供电", "target_power_enabled", False)):
        state = agent.run(PROJECT, prompt)
        view = RequirementsService(store, PROJECT).read_requirement_state(PROJECT)
        assert state.steps == 0 and not view["unprocessed_input_ids"]
        r = view["current_revision"]
        item = next(i for i in r["items"] if i["requirement_key"] == key)
        assert item["value"] == value
        assert not any(q["requirement_key"] == key and q["status"] == "open" for q in r["questions"])
        assert any(a["source"]["quote"] == prompt for a in r["answers"])
    class Capture:
        def create_response(self, **kwargs):
            raise RuntimeError("ambiguous input requires analysis")
    agent.provider = Capture()
    assert agent.run(PROJECT, "3.3 V").status == "suspended"
    assert len(RequirementsService(store, PROJECT).read_requirement_state(PROJECT)["unprocessed_input_ids"]) == 1


def test_explicit_endpoints_and_optional_question_retirement(tmp_path):
    store = ProjectStore(tmp_path)
    old = propose(store, "做 UART 转接板", prompts=[
        "这个转接板需要在什么接口或设备之间转换？请明确两端接口及信号类型（例如 USB 与 TTL UART）。",
        "使用环境是什么？"])
    state = propose(store, "电脑端接 USB，目标端接 MCU 的 3.3 V TTL UART，只需要一路 TX 和 RX。",
                    [("design_function", "usb_to_ttl_uart", None), ("uart_signals", ["TX", "RX"], None),
                     ("channel_count", 1, None), ("target_io_voltage_v", "3.3", "V"),
                     ("uart_logic_voltage_v", "3.3", "V")], usb=True, previous=old)
    assert [e["key"] for e in state["readiness"]["validation_errors"]] == ["uart_logic_voltage_v"]
    questions = state["current_revision"]["questions"]
    assert [q["prompt"] for q in questions if q["status"] == "open" and not q["blocking"]] == ["使用环境是什么？"]
    assert not state["current_revision"]["answers"]


def test_new_budget_replaces_old_and_recognizes_target(tmp_path):
    store = ProjectStore(tmp_path)
    text = ("USB 转 TTL UART，输入标称电压 5 V，把总输入电流预算从 500 mA 改成最多 300 mA，"
            "给目标板供电，目标板只由这块转接板供电，没有其他电源。转接板要向目标板持续输出 3.3 V，最大负载电流为 1000 mA")
    fields = [("input_voltage_v", "5", "V"), ("input_current_budget_ma", "300", "mA"),
              ("target_power_enabled", True, None), ("target_other_power", "absent", None),
              ("target_power_voltage_v", "3.3", "V"), ("target_power_current_ma", "1000", "mA")]
    state = propose(store, text, fields, usb=True)
    assert not state["readiness"]["validation_errors"]
    assert state["readiness"]["blocking_conflicts"][0]["kind"] == "power_budget_precheck"
    fields[1] = ("input_current_budget_ma", "500", "mA")
    wrong = propose(ProjectStore(tmp_path / "old"), text, fields, usb=True)
    assert wrong["readiness"]["validation_errors"][0]["key"] == "input_current_budget_ma"


POWER = [("输入电压", "5", "V"), ("输入电流预算", "300", "mA"),
         ("输出电压", "3.3", "V"), ("最大输出电流", "1", "A")]


def test_generic_power_recalculation_and_no_unsupported_approval(tmp_path):
    store = ProjectStore(tmp_path)
    svc = RequirementsService(store, PROJECT)
    result = propose(store, "传感器电源模块，输入电压 5 V，输入电流预算 300 mA，输出电压 3.3 V，最大输出电流 1 A", POWER)
    assert not result["applied_rule_packages"]
    checks = svc.precheck_requirements(result["current_revision_id"])
    assert checks["validation_status"] == "failed" and checks["blocking_conflicts"]
    old = checks["calculation_records"][0]
    assert old["result"] == "1800"
    new = propose(store, "最大输出电流 200 mA", [("最大输出电流", "200", "mA")], previous=result)
    checks = svc.precheck_requirements(new["current_revision_id"])
    assert not checks["blocking_conflicts"] and checks["validation_status"] == "cannot_evaluate"
    assert old["calculation_id"] in checks["stale_calculation_ids"]
    assert checks["calculation_records"][0]["result"] == "-840"
    assert not new["readiness"]["design_ready"]


def test_generic_scope_and_negation(tmp_path):
    for directory, text, facts in (
        ("scope", "输入电压 5 V，输入电流预算 300 mA，输出电压 3.3 V，最大输出电流 1 A",
         [(*f, "A" if i < 2 else "B") for i, f in enumerate(POWER)]),
        ("negative", "输入电压 5 V，输入电流预算 300 mA，输出电压 3.3 V，不是最大输出电流 1 A", POWER)):
        state = propose(ProjectStore(tmp_path / directory), text, facts)
        assert not state["current_revision"]["precheck_calculation_ids"]
        assert not state["readiness"]["blocking_conflicts"]


def test_single_label_resolves_optional_question_but_not_multi_part(tmp_path):
    store = ProjectStore(tmp_path)
    old = propose(store, "做一个温度记录器", prompts=["采样间隔是多少？", "采样间隔和精度是多少？"])
    new = propose(store, "采样间隔为 10 秒。", [("采样间隔", "10", "秒")], previous=old)
    open_prompts = [q["prompt"] for q in new["current_revision"]["questions"] if q["status"] == "open"]
    assert open_prompts == ["采样间隔和精度是多少？"]


def test_explicit_evidence_can_repair_unsubstantiated_value(tmp_path):
    store = ProjectStore(tmp_path)
    facts = [("target_io_voltage_v", "3.3", "V")]
    old = propose(store, "USB 转 TTL UART，供电 3.3 V", facts, usb=True)
    assert old["readiness"]["validation_errors"]
    new = propose(store, "目标端 IO 电平为 3.3 V", facts, usb=True, previous=old)
    assert not new["readiness"]["validation_errors"]
    assert new["current_revision"]["items"][0]["item_id"] == old["current_revision"]["items"][0]["item_id"]


def test_redundant_read_removed_as_a_complete_pair(tmp_path):
    store = ProjectStore(tmp_path)
    svc = RequirementsService(store, PROJECT)
    final = propose(store, "做温度记录器")
    before = deepcopy(final)
    before["unprocessed_input_ids"] = [before["inputs"][0]["input_id"]]
    conversation = [{"role": "user", "content": "做温度记录器"}]
    for tool, state in [("read_requirement_state", before), ("propose_requirement_analysis", final)]:
        conversation.extend([{"type": "reasoning", "id": "opaque-" + tool},
                             {"type": "function_call", "name": tool, "call_id": tool},
                             {"type": "function_call_output", "call_id": tool, "output": json.dumps(state)}])
    items, tools = requirement_request(conversation, runtime(store).tools.schemas())
    assert len(items) == 4 and len(conversation) == 7
    assert items[1]["id"] == "opaque-propose_requirement_analysis"
    assert items[2]["call_id"] == items[3]["call_id"]
    assert "propose_requirement_analysis" not in [t["name"] for t in tools]
    assert "content_projection" not in json.loads(items[-1]["output"])["current_revision"]
    assert "content_projection" in svc.read_requirement_state(PROJECT)["current_revision"]


def test_non_uart_levels_and_temperature_bounds(tmp_path):
    result = propose(ProjectStore(tmp_path), "温度记录器，工作温度下限 40 °C，工作温度上限 20 °C，板端逻辑电平 3.3 V，传感器端电平 5 V",
                     [("板端逻辑电平", "3.3", "V"), ("传感器端电平", "5", "V"),
                      ("工作温度下限", "40", "°C"), ("工作温度上限", "20", "°C")])
    assert result["readiness"]["blocking_conflicts"][0]["kind"] == "temperature_order"
    assert any("电平转换" in q["prompt"] and "UART" not in q["prompt"] and q["blocking"]
               for q in result["current_revision"]["questions"])
    assert not result["applied_rule_packages"]


def test_request_is_bounded_and_preserves_pending_input_and_originals(tmp_path):
    store = ProjectStore(tmp_path)
    svc = RequirementsService(store, PROJECT)
    tools = runtime(store).tools.schemas()
    svc.ingest_input(project_id=PROJECT, task_id="clarify-requirements", client_message_id="one", raw_text="温度记录器")
    data = svc.read_requirement_state(PROJECT)
    current = [{"role": "user", "content": "温度记录器"},
               {"type": "function_call", "name": "read_requirement_state", "call_id": "a"},
               {"type": "function_call_output", "call_id": "a", "output": json.dumps(data)}]
    old = [{"role": "user", "content": "旧问题"}, {"type": "reasoning", "encrypted_content": "private" * 5000}]
    before = deepcopy((current, tools))
    items, schemas = requirement_request(old * 20 + current, tools)
    assert (current, tools) == before
    assert len(items) <= 5 and "private" not in json.dumps(items)
    assert json.loads(items[-1]["output"])["inputs"][-1]["raw_text"] == "温度记录器"
    assert "propose_requirement_analysis" in {t["name"] for t in schemas}
    assert [t["name"] for t in requirement_request(current[:1], tools)[1]] == ["read_requirement_state"]
