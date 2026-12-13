"""Independent package applicability, conditional requirements and answer checks."""

from __future__ import annotations

import json
import socket
import sqlite3
from contextlib import closing

import pytest

from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


PROJECT = "domain-review"
PACKAGE = "usb-uart-minimum"
RAW = ("做 USB 转 TTL UART 板，Type-C，USB 标称 5 V 供电，总电流预算 500 mA；"
       "两端 3.3 V，1 路，默认和最高 115200 bps，8N1，TX/RX，不给目标供电；"
       "Windows 10，室内台架，允许共地，不要求隔离。")
FIELDS = {
    "design_function": ("usb_to_ttl_uart", None), "usb_connector": ("type_c", None),
    "board_power_source": ("usb", None), "input_voltage_v": ("5", "V"),
    "input_current_budget_ma": ("500", "mA"), "uart_logic_voltage_v": ("3.3", "V"),
    "target_io_voltage_v": ("3.3", "V"), "channel_count": (1, None),
    "default_baud_rate": (115200, "bps"), "max_baud_rate": (115200, "bps"),
    "uart_framing": ("8N1", None), "uart_signals": (["TX", "RX"], None),
    "target_power_enabled": (False, None), "host_os_families": (["windows_10"], None),
    "usage_environment": ("indoor_bench", None), "isolation_requirement": ("not_required", None),
}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Package review must stay offline")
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


def read(store):
    return RequirementsService(ProjectStore(store.root), PROJECT).read_requirement_state(PROJECT)


def seed(store, *, raw=RAW, fields=None, explicit_package=False, domains=None):
    original, source = ingest(store, "initial", raw)
    suggestion = {"domain_key": "usb_uart", "sources": [source]}
    if explicit_package:
        suggestion.update(package_id=PACKAGE, package_version="1")
    patches = []
    if fields is not None:
        patches = [{"operation": "add", "content": f"Requirement {key}", "category": "other",
                    "priority": "must", "status": "user_stated", "sources": [source],
                    "verification_method": f"Inspect {key}", "value": value, "unit": unit,
                    "package_id": PACKAGE, "requirement_key": key, "impact_scope": ["usb_uart"]}
                   for key, (value, unit) in fields.items()]
    result = execute(store, {"input_id": original["input_id"], "expected_revision": None,
                            "goal": {"goal_text": raw, "goal_source": [source]},
                            "domain_suggestions": domains if domains is not None else [suggestion],
                            "item_patches": patches})
    return result, original


def missing(state):
    return {finding["key"] for finding in state["readiness"]["missing_required_fields"]}


def business_rows(store):
    with closing(sqlite3.connect(store.database)) as connection:
        return {name: connection.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall()
                for name in ("requirement_revisions", "requirement_input_processing", "requirement_events")}


def test_clear_function_automatically_binds_and_missing_questions_use_real_rules(tmp_path):
    store = ProjectStore(tmp_path)
    state, _ = seed(store, raw="做一个 USB 转 TTL UART 板，其他条件待定。")
    assert state["ok"] is True, state
    assert state["applied_rule_packages"][0]["package_id"] == PACKAGE
    assert set(FIELDS) - {"design_function"} <= missing(state)
    if "design_function" not in missing(state):
        assert any(item["requirement_key"] == "design_function" and item["value"] == "usb_to_ttl_uart"
                   and item["status"] == "user_stated" for item in state["current_revision"]["items"])
    questions = state["current_revision"]["questions"]
    assert all(any(q["requirement_key"] == key and q["blocking"] for q in questions) for key in missing(state))
    assert all(all(s["kind"] == "rule" and "input_id" not in s for s in q["sources"])
               for q in questions if q["requirement_key"])
    before = business_rows(store)
    assert read(store)["current_revision_id"] == state["current_revision_id"]
    assert read(store)["readiness"]["design_ready"] is False
    assert business_rows(store) == before


@pytest.mark.parametrize("raw", ["不要做 USB 转 TTL UART，实际只做温度记录器。",
                                "24 V 电机驱动器，UART 只用于调试，不做 USB 转 TTL UART。",
                                "设备接到电脑，功能尚未确定。"])
def test_model_requested_package_cannot_override_real_target(tmp_path, raw):
    store = ProjectStore(tmp_path)
    result, original = seed(store, raw=raw, explicit_package=True)
    assert result["ok"] is False and result["error"] == "package_not_applicable", result
    state = read(store)
    assert state["applied_rule_packages"] == []
    assert original["input_id"] in state["unprocessed_input_ids"]


def test_generated_key_answer_merges_only_its_own_requirement(tmp_path):
    store = ProjectStore(tmp_path)
    fields = {key: value for key, value in FIELDS.items() if key != "channel_count"}
    state, _ = seed(store, fields=fields)
    assert state["ok"] is True, state
    assert missing(state) == {"channel_count"}
    prior_items = {item["item_id"]: item for item in state["current_revision"]["items"]}
    question = next(q for q in state["current_revision"]["questions"] if q["requirement_key"] == "channel_count")
    result = RequirementsService(store, PROJECT).record_clarification_answer(
        question_id=question["question_id"], client_message_id="channels", raw_text="2",
        expected_revision=state["current_revision_id"],
        expected_question_digest=state["question_digests"][question["question_id"]])
    assert result["ok"] is True, result
    assert result["answer_validation"]["merged_into_items"] is True
    assert "channel_count" not in missing(result)
    current = result["current_revision"]["items"]
    channels = [item for item in current if item["requirement_key"] == "channel_count" and item["status"] != "withdrawn"]
    assert len(channels) == 1 and channels[0]["value"] == 2
    assert any(s["kind"] == "user_text" and s["quote"] == "2" for s in channels[0]["sources"])
    for item in current:
        if item["item_id"] in prior_items:
            previous = prior_items[item["item_id"]]
            assert {key: value for key, value in item.items() if key != "revision_id"} == {
                key: value for key, value in previous.items() if key != "revision_id"}


@pytest.mark.parametrize(
    "raw,explicit_package",
    [
        pytest.param(RAW.replace("不给目标供电", "还要给目标供电"), False, id="chinese-inferred-package"),
        pytest.param(
            "Build a USB to TTL UART bridge for indoor bench use. Type-C; USB nominal input 5 V power; "
            "total current budget 500 mA; both ends 3.3 V; 1 channel; default and maximum 115200 bps; "
            "8N1; TX/RX; power the target; Windows 10; no isolation.",
            True,
            id="english-explicit-package",
        ),
    ],
)
def test_target_power_true_requires_all_three_output_conditions(tmp_path, raw, explicit_package):
    store = ProjectStore(tmp_path)
    fields = {**FIELDS, "target_power_enabled": (True, None)}
    state, _ = seed(store, raw=raw, fields=fields, explicit_package=explicit_package)
    assert state["ok"] is True, state
    assert missing(state) == {"target_power_voltage_v", "target_power_current_ma", "target_other_power"}
    assert state["readiness"]["design_ready"] is False


def test_mixed_goal_does_not_claim_full_coverage(tmp_path):
    store = ProjectStore(tmp_path)
    raw = RAW + " 同时做电池供电温度记录，连续保存一个月。"
    original, source = ingest(store, "mixed", raw)
    fields = [{"operation": "add", "content": f"Requirement {key}", "category": "other",
               "priority": "must", "status": "user_stated", "sources": [source],
               "verification_method": f"Inspect {key}", "value": value, "unit": unit,
               "package_id": PACKAGE, "requirement_key": key, "impact_scope": ["usb_uart"]}
              for key, (value, unit) in FIELDS.items()]
    result = execute(store, {"input_id": original["input_id"], "expected_revision": None,
                            "goal": {"goal_text": "USB-UART and temperature logging", "goal_source": [source]},
                            "domain_suggestions": [{"domain_key": "usb_uart", "sources": [source]},
                                                   {"domain_key": "temperature_logger", "sources": [source]}],
                            "item_patches": fields})
    assert result["ok"] is True, result
    assert result["applied_rule_packages"]
    assert result["readiness"]["coverage_status"] == "partial"
    assert "temperature_logger" in result["readiness"]["uncovered_domains"]
    assert result["readiness"]["design_ready"] is False


@pytest.mark.parametrize("key,value", [("isolation_requirement", "required"), ("usage_environment", "other")])
def test_declared_conditions_outside_package_scope_remain_unverified(tmp_path, key, value):
    store = ProjectStore(tmp_path)
    fields = {**FIELDS, key: (value, None)}
    raw = RAW.replace("不要求隔离", "要求隔离") if key == "isolation_requirement" else RAW.replace("室内台架", "户外设备")
    result, _ = seed(store, raw=raw, fields=fields)
    assert result["ok"] is True, result
    assert result["readiness"]["coverage_status"] != "full"
    assert result["readiness"]["uncovered_domains"]
    assert result["readiness"]["completeness_status"] != "verified_by_rules"
    assert result["readiness"]["design_ready"] is False


def test_known_required_power_field_cannot_be_reclassified_as_noncritical(tmp_path):
    store = ProjectStore(tmp_path)
    fields = {key: value for key, value in FIELDS.items() if key != "input_voltage_v"}
    state, _ = seed(store, fields=fields)
    assert state["ok"] is True, state
    original, source = ingest(store, "waive-voltage", "输入电压未知，先留待核实。")
    before = business_rows(store)
    result = execute(store, {"input_id": original["input_id"], "expected_revision": state["current_revision_id"],
                            "noncritical_unknown_patches": [{"operation": "add", "key": "input_voltage_v",
                                "impact": "Supply boundary is not yet specified", "risk": "Unknown input voltage",
                                "follow_up_condition": "Check the source later", "sources": [source]}]})
    assert result["ok"] is False, result
    assert business_rows(store) == before
    assert "input_voltage_v" in missing(read(store))


def test_withdraw_defined_field_updates_current_links_and_restores_missing_question(tmp_path):
    store = ProjectStore(tmp_path)
    state, _ = seed(store, fields=FIELDS)
    assert state["ok"] is True, state
    target = next(item for item in state["current_revision"]["items"] if item["requirement_key"] == "channel_count")
    item_id = target["item_id"]
    original, source = ingest(store, "channel-criterion", "Acceptance: channel count >= 1.")
    defined = execute(store, {"input_id": original["input_id"], "expected_revision": state["current_revision_id"],
                             "criterion_patches": [{"operation": "add", "item_ids": [item_id],
                                 "method": "Inspect channel count", "pass_condition": "channel count >= 1",
                                 "evidence_expected": "Channel requirement record", "sources": [source]}]})
    assert defined["ok"] is True, defined
    prior = defined["current_revision"]
    original, source = ingest(store, "withdraw-channel", "withdraw item " + item_id)
    result = execute(store, {"input_id": original["input_id"], "expected_revision": prior["revision_id"],
                            "item_patches": [{"operation": "withdraw", "item_id": item_id, "sources": [source]}]})
    assert result["ok"] is True, result
    assert next(item for item in result["current_revision"]["items"] if item["item_id"] == item_id)["status"] == "withdrawn"
    assert "channel_count" in missing(result)
    assert all(item_id not in binding["scope_item_ids"] for binding in result["applied_rule_packages"])
    assert all(item_id not in criterion["item_ids"] for criterion in result["current_revision"]["acceptance_criteria"])
    with closing(sqlite3.connect(store.database)) as connection:
        saved = json.loads(connection.execute("SELECT snapshot FROM requirement_revisions WHERE revision_id=?",
                                             (prior["revision_id"],)).fetchone()[0])
    assert saved == prior


def test_noncritical_width_can_become_a_hard_limit_without_inventing_height(tmp_path):
    store = ProjectStore(tmp_path)
    state, _ = seed(store, fields=FIELDS)
    assert state["ok"] is True, state
    original, source = ingest(store, "unknown-width", "板宽暂不限，后续装配时再确认。")
    unknown = execute(store, {"input_id": original["input_id"], "expected_revision": state["current_revision_id"],
                             "noncritical_unknown_patches": [{"operation": "add", "key": "board_width_mm",
                                 "impact": "Mechanical layout remains flexible", "risk": "Final enclosure is unspecified",
                                 "follow_up_condition": "Check during enclosure integration", "sources": [source]}]})
    assert unknown["ok"] is True, unknown
    original, source = ingest(store, "hard-width", "板宽必须不超过 20 mm，板高不作要求。")
    result = execute(store, {"input_id": original["input_id"], "expected_revision": unknown["current_revision_id"],
                            "item_patches": [{"operation": "add", "content": "Board width limit", "category": "mechanical",
                                "priority": "must", "status": "user_stated", "sources": [source],
                                "verification_method": "Measure board width", "value": "20", "unit": "mm",
                                "package_id": PACKAGE, "requirement_key": "board_width_mm", "impact_scope": ["usb_uart"]}],
                            "noncritical_unknown_patches": [{"operation": "remove", "key": "board_width_mm", "sources": [source]}]})
    assert result["ok"] is True, result
    assert not any(value["key"] == "board_width_mm" for value in result["readiness"]["nonblocking_unknowns"])
    assert any(item["requirement_key"] == "board_width_mm" and item["priority"] == "must"
               for item in result["current_revision"]["items"])
    assert "board_height_mm" not in missing(result)


def test_sparse_user_words_cannot_be_used_as_default_budget_or_two_baud_limits(tmp_path):
    store = ProjectStore(tmp_path)
    state, _ = seed(store, raw="做 USB 转 TTL UART 板，USB 供电，115200 bps。", fields=FIELDS)
    assert state["ok"] is True, state
    assert {"input_current_budget_ma", "default_baud_rate", "max_baud_rate", "target_power_enabled"} <= missing(state)
    errors = state["readiness"]["validation_errors"]
    assert any(error["code"] == "unsubstantiated_field" and error["key"] == "input_current_budget_ma" for error in errors)
    assert "validation_errors" in state["readiness"]["confirmation_blockers"]
    assert "validation_errors" in state["readiness"]["design_blockers"]
    assert state["readiness"]["design_ready"] is False


@pytest.mark.parametrize("clause", ["总输入电流预算不是 500 mA，实际为 300 mA。",
                                   "总输入电流预算 300 mA；目标负载的设计上限为 500 mA。",
                                   "总输入电流预算 300 mA 和目标负载上限 500 mA。"])
def test_negative_or_different_load_current_is_not_the_total_input_budget(tmp_path, clause):
    store = ProjectStore(tmp_path)
    state, _ = seed(store, raw="做 USB 转 TTL UART 板。" + clause, fields=FIELDS)
    assert state["ok"] is True, state
    assert "input_current_budget_ma" in missing(state)
