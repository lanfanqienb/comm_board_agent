"""Independent offline checks for deterministic precheck and calculation history."""

from __future__ import annotations

import json
import socket
import sqlite3

import pytest

from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


PROJECT = "precheck-review"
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
        pytest.fail("Precheck review must stay offline")
    monkeypatch.setattr(socket.socket, "connect", forbidden)


class ForbiddenEda:
    def __getattr__(self, name):
        pytest.fail(f"Unexpected EDA call: {name}")


def _ingest(store, message, raw):
    record = RequirementsService(store, PROJECT).ingest_input(
        project_id=PROJECT, task_id="requirements", client_message_id=message, raw_text=raw)
    return record, {"kind": "user_text", "input_id": record["input_id"],
                    "start": 0, "end": len(raw), "quote": raw}


def _execute(store, proposal):
    return make_registry(ForbiddenEda(), RequirementsService(store, PROJECT), include_eda=False).execute(
        "propose_requirement_analysis", json.dumps(proposal, ensure_ascii=True))


def _item_patch(key, value, unit, source, *, operation="update", item_id=None):
    patch = {"operation": operation, "content": "Requirement " + key, "category": "other",
             "priority": "must", "status": "user_stated", "sources": [source],
             "verification_method": "Inspect " + key, "value": value, "unit": unit,
             "package_id": PACKAGE, "requirement_key": key, "impact_scope": ["usb_uart"]}
    if item_id:
        patch["item_id"] = item_id
    return patch


def _seed(store):
    record, source = _ingest(store, "initial", RAW)
    result = _execute(store, {"input_id": record["input_id"], "expected_revision": None,
        "goal": {"goal_text": RAW, "goal_source": [source]},
        "domain_suggestions": [{"domain_key": "usb_uart", "sources": [source]}],
        "item_patches": [_item_patch(key, value, unit, source, operation="add")
                         for key, (value, unit) in FIELDS.items()]})
    assert result["ok"] is True, result
    return result


def _revise(store, previous, message, raw, changes):
    record, source = _ingest(store, message, raw)
    old = {item["requirement_key"]: item for item in previous["current_revision"]["items"]}
    patches = [_item_patch(key, value, unit, source,
                           operation="update" if key in old else "add",
                           item_id=old[key]["item_id"] if key in old else None)
               for key, (value, unit) in changes.items()]
    result = _execute(store, {"input_id": record["input_id"],
                              "expected_revision": previous["current_revision_id"],
                              "item_patches": patches})
    assert result["ok"] is True, result
    return result


def _result(precheck, suffix):
    return next(row for row in precheck["validation_results"] if row["rule_id"].endswith(suffix))


def test_baud_inversion_is_a_sourced_blocking_conflict(tmp_path):
    store = ProjectStore(tmp_path)
    first = _seed(store)
    changed = _revise(store, first, "slow-max", "最高速率改为 9600 bps。 max_baud_rate:9600 bps",
                      {"max_baud_rate": (9600, "bps")})
    service = RequirementsService(store, PROJECT)
    precheck = service.precheck_requirements(changed["current_revision_id"])
    assert precheck["ok"] is True, precheck
    assert _result(precheck, "baud_order")["status"] == "failed"
    assert precheck["blocking_conflicts"]
    assert changed["current_revision"]["conflicts"]
    assert any(c["status"] == "open" and c["blocking"] and c["evidence"]
               for c in changed["current_revision"]["conflicts"])
    assert service.read_requirement_state(PROJECT)["readiness"]["blocking_conflicts"]
    assert service.precheck_requirements(first["current_revision_id"])["error"] == "stale_revision"


@pytest.mark.parametrize("raw", ["目标 IO 电平改为 5 V。 target_io_voltage_v:5 V",
    "目标 IO 电平改为 5 V；不要说不加电平转换，转换方式待确认。 target_io_voltage_v:5 V"])
def test_voltage_mismatch_needs_clarification_without_invented_hard_conflict(tmp_path, raw):
    store = ProjectStore(tmp_path)
    first = _seed(store)
    changed = _revise(store, first, "target-voltage", raw,
                      {"target_io_voltage_v": ("5", "V")})
    precheck = RequirementsService(store, PROJECT).precheck_requirements(changed["current_revision_id"])
    assert precheck["ok"] is True, precheck
    assert _result(precheck, "logic_level_consistency")["status"] == "cannot_evaluate"
    assert not any(c["kind"] == "logic_level_consistency" and c["status"] == "open"
                   for c in changed["current_revision"]["conflicts"])
    assert any(q["status"] == "open" and q["blocking"] and q["answer_mode"] == "free_form"
               and "电平" in q["prompt"] for q in changed["current_revision"]["questions"])
    assert changed["readiness"]["design_ready"] is False


def test_power_calculation_is_immutable_and_stale_after_budget_change(tmp_path):
    store = ProjectStore(tmp_path)
    first = _seed(store)
    changed = _revise(store, first, "power", "现在改为给目标供电。 target_power_enabled:true; "
        "target_power_voltage_v:5 V; target_power_current_ma:200 mA; "
        "target_other_power:absent; input_current_budget_ma:100 mA",
        {"target_power_enabled": (True, None), "target_power_voltage_v": ("5", "V"),
         "target_power_current_ma": ("200", "mA"), "target_other_power": ("absent", None),
         "input_current_budget_ma": ("100", "mA")})
    service = RequirementsService(store, PROJECT)
    failed = service.precheck_requirements(changed["current_revision_id"])
    assert failed["ok"] is True, failed
    assert _result(failed, "power_budget_precheck")["status"] == "failed"
    assert failed["blocking_conflicts"]
    assert failed["calculation_records"]
    calculation = next(c for c in failed["calculation_records"] if c["rule_id"].endswith("power_budget_precheck"))
    assert {o["key"] for o in calculation["operands"]} == {
        "input_voltage_v", "input_current_budget_ma", "target_power_voltage_v", "target_power_current_ma"}
    assert all(o["sources"] for o in calculation["operands"])
    saved = store.read_requirement_calculation(PROJECT, calculation["calculation_id"])
    assert saved is not None and saved["record_digest"]
    assert store.read_requirement_calculation("another-project", calculation["calculation_id"]) is None
    with sqlite3.connect(store.database) as connection:
        count_before = connection.execute("SELECT count(*) FROM requirement_calculations").fetchone()[0]
    service.read_requirement_state(PROJECT)
    service.precheck_requirements(changed["current_revision_id"])
    with sqlite3.connect(store.database) as connection:
        assert connection.execute("SELECT count(*) FROM requirement_calculations").fetchone()[0] == count_before
    relaxed = _revise(store, changed, "relax-budget",
                      "把总输入电流预算改为 500 mA。 input_current_budget_ma:500 mA",
                      {"input_current_budget_ma": ("500", "mA")})
    current = service.precheck_requirements(relaxed["current_revision_id"])
    assert current["ok"] is True, current
    assert _result(current, "power_budget_precheck")["status"] == "cannot_evaluate"
    assert calculation["calculation_id"] in current["stale_calculation_ids"]
    assert store.read_requirement_calculation(PROJECT, calculation["calculation_id"]) == saved
    assert not any(c["kind"] == "power_budget_precheck" and c["status"] == "open"
                   for c in relaxed["current_revision"]["conflicts"])


def test_unknown_efficiency_allows_record_confirmation_but_not_design(tmp_path, monkeypatch):
    monkeypatch.setattr("comm_board_agent.requirements.service.local_os_identity", lambda: "S-1-5-21-A")
    store = ProjectStore(tmp_path)
    first = _seed(store)
    changed = _revise(store, first, "power-within-ideal-budget",
        "现在改为给目标供电。 target_power_enabled:true; target_power_voltage_v:5 V; "
        "target_power_current_ma:200 mA; target_other_power:absent",
        {"target_power_enabled": (True, None), "target_power_voltage_v": ("5", "V"),
         "target_power_current_ma": ("200", "mA"), "target_other_power": ("absent", None)})
    service = RequirementsService(store, PROJECT)
    precheck = service.precheck_requirements(changed["current_revision_id"])
    assert _result(precheck, "power_budget_precheck")["status"] == "cannot_evaluate"
    assert not changed["readiness"]["blocking_conflicts"]
    assert changed["readiness"]["record_confirmation_eligible"] is True
    preview = service.preview_revision()
    revision = changed["current_revision"]
    result = service.confirm_revision(action_id="accept-record", preview_id=preview["preview_id"],
        revision_id=revision["revision_id"], revision_no=revision["revision_no"],
        digest_algorithm=revision["digest_algorithm"], content_digest=revision["content_digest"])
    assert result["ok"] is True, result
    current = service.read_requirement_state(PROJECT)
    assert current["readiness"]["record_confirmed"] is True
    assert current["readiness"]["design_ready"] is False


def test_explicit_goal_correction_retires_old_package_requirements(tmp_path, monkeypatch):
    monkeypatch.setattr("comm_board_agent.requirements.service.local_os_identity", lambda: "S-1-5-21-A")
    store = ProjectStore(tmp_path)
    first = _seed(store)
    service = RequirementsService(store, PROJECT)
    preview = service.preview_revision()
    revision = first["current_revision"]
    confirmed = service.confirm_revision(action_id="confirm-uart", preview_id=preview["preview_id"],
        revision_id=revision["revision_id"], revision_no=revision["revision_no"],
        digest_algorithm=revision["digest_algorithm"], content_digest=revision["content_digest"])
    assert confirmed["ok"] is True, confirmed
    raw = "实际只做温度记录，不需要串口转换。"
    original, source = _ingest(store, "correct-goal", raw)
    corrected = _execute(store, {"input_id": original["input_id"],
        "expected_revision": first["current_revision_id"],
        "goal": {"goal_text": "温度记录", "goal_source": [source]},
        "domain_suggestions": [
            {"operation": "remove", "domain_key": "usb_uart", "sources": [source]},
            {"operation": "add", "domain_key": "temperature_logger", "sources": [source]}],
        "item_patches": [_item_patch("temperature_recording", "record_temperature", None, source,
                                     operation="add") | {"package_id": None, "requirement_key": None,
                                                         "impact_scope": ["temperature_logger"]}]})
    assert corrected["ok"] is True, corrected
    assert corrected["applied_rule_packages"] == []
    assert {domain["domain_key"] for domain in corrected["domain_context"]["domains"]} == {"temperature_logger"}
    assert all(item["status"] == "withdrawn" for item in corrected["current_revision"]["items"]
               if item["package_id"] == PACKAGE)
    assert all(field["package_id"] != PACKAGE for field in corrected["readiness"]["missing_required_fields"])
    assert corrected["readiness"]["record_confirmed"] is False
    assert corrected["readiness"]["design_ready"] is False
    with sqlite3.connect(store.database) as connection:
        old = json.loads(connection.execute("SELECT snapshot FROM requirement_revisions WHERE revision_id=?",
                         (first["current_revision_id"],)).fetchone()[0])
    assert old == first["current_revision"]


def test_goal_correction_cannot_leave_old_goal_without_replacement(tmp_path):
    store = ProjectStore(tmp_path)
    first = _seed(store)
    raw = "实际只做温度记录，不需要串口转换。"
    original, source = _ingest(store, "incomplete-correction", raw)
    rejected = _execute(store, {"input_id": original["input_id"],
        "expected_revision": first["current_revision_id"],
        "domain_suggestions": [{"operation": "remove", "domain_key": "usb_uart", "sources": [source]}]})
    assert rejected["ok"] is False, rejected
    current = RequirementsService(store, PROJECT).read_requirement_state(PROJECT)
    assert current["current_revision_id"] == first["current_revision_id"]
    assert current["applied_rule_packages"][0]["package_id"] == PACKAGE
    assert original["input_id"] in current["unprocessed_input_ids"]
