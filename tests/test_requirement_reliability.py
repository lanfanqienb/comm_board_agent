"""Regression cases from graphical acceptance, with isolated local project data."""
from copy import deepcopy

import pytest

from comm_board_agent.requirements.answers import build_answer_revision
from comm_board_agent.requirements.domains import _field_evidence, assess_domains, redundant_suggestions
from comm_board_agent.requirements.packages import DOMAIN_PACKAGES
from comm_board_agent.requirements.rules import normalize_measurement
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from test_domain_packages import PROJECT, bind, execute, field, ingest
from test_requirement_chat_and_engineering import POWER, propose, runtime


def test_identifier_and_framing_strings_remain_text():
    identifiers = ["8E1", "7E2", "0603", "0402", "1E12", "STM32F103"]
    assert normalize_measurement(identifiers, None) == (identifiers, None, False)
    assert normalize_measurement("8E1", "mV") == ("0.08", "V", True)


def test_explicit_frame_in_chat_needs_no_model(tmp_path):
    store = ProjectStore(tmp_path)
    first = propose(store, "做 USB 转 TTL UART 板", usb=True)
    pid = first["current_revision"]["project_id"]
    state = runtime(store).run(pid, "8E1")
    assert state.steps == 0
    saved = RequirementsService(store, pid).read_requirement_state(pid)["current_revision"]
    assert saved["items"][0]["value"] == "8E1"


@pytest.mark.parametrize("raw", ["8E1", "8e1", "7E2", "8O1"])
def test_framing_answers_survive_restart_and_close_the_question(tmp_path, raw):
    store = ProjectStore(tmp_path)
    _, state = bind(store)
    result = _answer(store, state, "uart_framing", raw)
    assert result["ok"], result
    revision = RequirementsService(ProjectStore(tmp_path), PROJECT).read_requirement_state(PROJECT)["current_revision"]
    assert revision["items"][0]["value"] == raw.upper()
    assert not any(q["status"] == "open" and q["requirement_key"] == "uart_framing" for q in revision["questions"])


def _answer(store, state, key, raw):
    question = next(q for q in state["current_revision"]["questions"] if q["requirement_key"] == key and q["status"] == "open")
    return RequirementsService(store, PROJECT).record_clarification_answer(
        question_id=question["question_id"], client_message_id="answer-" + key, raw_text=raw,
        expected_revision=state["current_revision_id"], expected_question_digest=state["question_digests"][question["question_id"]])


def test_old_questions_can_still_record_new_framing_answers(tmp_path):
    store = ProjectStore(tmp_path)
    _, state = bind(store)
    revision = state["current_revision"]
    revision["evidence_semantics_version"] = 3
    first = state["inputs"][0]
    row, _ = ingest(store, "frame", "8E1")
    inputs = {first["input_id"]: first, row["input_id"]: row}
    question = next(q for q in revision["questions"] if q["requirement_key"] == "uart_framing")
    new, _ = build_answer_revision(revision, row, question["question_id"], inputs, row["received_at"])
    assert new["items"][0]["value"] == "8E1"
    assert not assess_domains(new, inputs)["validation_errors"]
    assert not revision["items"]


def _supported(raw, key, value, semantics=4, end=None):
    rules = DOMAIN_PACKAGES[("usb-uart-minimum", "1")].configuration["required_information_rules"][key]
    source = {"kind": "user_text", "input_id": "input", "start": 0, "end": end or len(raw), "quote": raw[:end]}
    item = dict(field(key, value, rules["unit"]), sources=[source])
    return _field_evidence(item, rules, {"input": {"raw_text": raw}}, [], semantics)


CHANGE = "将最高波特率从 921600 bps 调整为 460800 bps，默认波特率仍然保持 115200 bps。"


@pytest.mark.parametrize("text,key,old,new", [
    (CHANGE, "max_baud_rate", 921600, 460800),
    ("最高波特率 921600 → 460800 bps", "max_baud_rate", 921600, 460800),
    ("默认波特率由 9600 改为 115200", "default_baud_rate", 9600, 115200),
    ("maximum baud rate from 115200 bps to 921600 bps", "max_baud_rate", 115200, 921600),
    ("帧格式从 8N1 改为 8E1", "uart_framing", "8N1", "8E1"),
    ("UART 通道数从一路改成两路", "channel_count", 1, 2),
    ("总输入电流预算由 0.5 A 改成最多 300 mA", "input_current_budget_ma", "500", "300"),
])
def test_only_new_value_is_evidence(text, key, old, new):
    assert _supported(text, key, new)
    assert not _supported(text, key, old)


def test_old_semantics_and_ambiguous_changes():
    assert not _supported(CHANGE, "max_baud_rate", 460800, semantics=3)
    assert _supported(CHANGE, "default_baud_rate", 115200)
    assert not _supported(CHANGE, "max_baud_rate", 921600, end=CHANGE.index("调整"))
    for raw in ["如果" + CHANGE, "不要" + CHANGE, "最高波特率从 5 V 改为 460800 bps",
                "最高波特率 460800 或 921600 bps", "最大负载电流 460800 mA"]:
        assert not _supported(raw, "max_baud_rate", 460800)


def test_generic_new_load_replaces_old_and_recomputes_the_budget(tmp_path):
    store = ProjectStore(tmp_path)
    first = propose(store, "输入电压 5 V，输入电流预算 300 mA，输出电压 3.3 V，最大输出电流 1 A", POWER)
    assert first["readiness"]["blocking_conflicts"]
    new = propose(store, "最大输出电流由 1 A 调整为 200 mA", [("最大输出电流", "200", "mA")], previous=first)
    assert not new["readiness"]["blocking_conflicts"]
    assert new["current_revision"]["precheck_calculation_ids"]


def _with_criterion(store, text, value):
    _, state = bind(store, text="做 USB 转 TTL UART 板，" + text, items=[field("max_baud_rate", value, "bps")])
    row, source = ingest(store, "define", "补充最高波特率验收标准")
    criterion = {"operation": "add", "item_ids": [state["current_revision"]["items"][0]["item_id"]],
                 "method": "串口测试", "pass_condition": f"最高波特率 = {value} bps",
                 "evidence_expected": "双向通信记录", "sources": [source]}
    result = execute(store, {"input_id": row["input_id"], "expected_revision": state["current_revision_id"],
                             "criterion_patches": [criterion]})
    assert result["ok"], result
    assert result["current_revision"]["acceptance_criteria"][0]["status"] == "defined"
    return result, criterion


@pytest.mark.parametrize("threshold,expected", [(None, "unverifiable"), (921600, "unverifiable"), (460800, "defined")])
def test_baud_change_preserves_identity_and_expires_old_criterion(tmp_path, threshold, expected):
    store = ProjectStore(tmp_path)
    old, patch = _with_criterion(store, "最高波特率 921600 bps", 921600)
    criterion = old["current_revision"]["acceptance_criteria"][0]
    row, source = ingest(store, "change", CHANGE)
    update = dict(field("max_baud_rate", 460800, "bps"), operation="update", item_id=patch["item_ids"][0], sources=[source])
    patches = [dict(patch, operation="update", criterion_id=criterion["criterion_id"], sources=[source],
                    pass_condition=f"最高波特率 = {threshold} bps")] if threshold else []
    new = execute(store, {"input_id": row["input_id"], "expected_revision": old["current_revision_id"],
                          "item_patches": [update], "criterion_patches": patches})
    assert new["ok"], new
    assert not new["readiness"]["validation_errors"]
    assert not new["readiness"]["record_confirmed"]
    saved, = new["current_revision"]["acceptance_criteria"]
    assert saved["status"] == expected and saved["criterion_id"] == criterion["criterion_id"]
    assert saved["item_ids"] == patch["item_ids"]
    assert criterion["status"] == "defined"


def test_direct_confirmation_of_unchanged_candidate_keeps_matching_criterion(tmp_path):
    store = ProjectStore(tmp_path)
    old, _ = _with_criterion(store, "串口速率 460800 bps", 460800)
    assert old["readiness"]["validation_errors"]
    new = _answer(store, old, "max_baud_rate", "460800 bps")
    assert new["ok"] and not new["readiness"]["validation_errors"]
    assert new["current_revision"]["acceptance_criteria"][0]["status"] == "defined"


def test_known_answers_retire_only_related_optional_prompts(tmp_path):
    prompts = [
        "希望实现哪种转接功能？例如 USB 转 UART、UART 电平转换、UART 与 RS-232 或 RS-485 互转，还是仅转换接头或引脚排列？",
        "转接板两端分别要连接什么设备？各自使用什么接口？",
        "需要连接的 UART 设备使用什么信号电平？如果不清楚，可以提供设备型号。",
        "希望实现哪种转接功能？还需要防水吗？",
        "使用环境是什么？",
    ]
    store = ProjectStore(tmp_path)
    old = propose(store, "做 UART 转接板", prompts=prompts)
    new = propose(store, "USB 转 TTL UART，电脑端使用 USB Type-C，目标端为 STM32，目标端 IO 电平 3.3 V",
                  [("design_function", "usb_to_ttl_uart", None), ("usb_connector", "type_c", None),
                   ("target_io_voltage_v", "3.3", "V")], usb=True, previous=old)
    assert all(q["status"] == "open" for q in old["current_revision"]["questions"])
    questions = new["current_revision"]["questions"]
    assert {q["prompt"] for q in questions if not q["blocking"] and q["status"] == "cancelled"} == set(prompts[:3])
    assert all(q["status"] == "open" for q in questions if q["blocking"] and q["requirement_key"])
    assert not new["current_revision"]["answers"]
    archived = deepcopy(new["current_revision"])
    archived["evidence_semantics_version"] = 3
    for q in archived["questions"]:
        q["status"] = "open"
    hidden = redundant_suggestions(archived, new["readiness"])
    assert {q["prompt"] for q in archived["questions"] if q["question_id"] in hidden} == set(prompts[:3])
    assert all(q["status"] == "open" for q in archived["questions"])


def test_generic_multi_answer_requires_unambiguous_evidence(tmp_path):
    store = ProjectStore(tmp_path)
    first = propose(store, "做一个电池供电的温度记录器", prompts=["采样间隔是多少？", "测温误差是多少？", "续航是多少？"])
    new = propose(store, "采样间隔为 60 秒，测温误差为 1 °C，续航为 30 天或 40 天。",
                  [("采样间隔", "60", "秒"), ("测温误差", "1", "°C"), ("续航", "30", "天")], previous=first)
    assert {q["prompt"] for q in new["current_revision"]["questions"] if q["status"] == "open"} == {"续航是多少？"}
