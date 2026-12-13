"""Local package applicability, scoped missing fields and typed user answers."""

from __future__ import annotations

import copy
import json
import socket
import sqlite3
from contextlib import closing

import pytest

from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


PROJECT = "domain-package"
PACKAGE = "usb-uart-minimum"
GOAL = "Build a USB to TTL UART bridge for indoor bench use."
FULL_INPUT = (GOAL + " Type-C; USB nominal input 5 V power; total current budget 500 mA; "
              "both ends 3.3 V; 1 channel; default and maximum 115200 bps; 8N1; TX/RX; "
              "no target power; windows; indoor bench; no isolation.")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Local domain package flow must stay offline")
    monkeypatch.setattr(socket.socket, "connect", forbidden)


class ForbiddenEda:
    def __getattr__(self, name):
        pytest.fail(f"Unexpected EDA call: {name}")


def ingest(store, message, text=GOAL):
    original = RequirementsService(store, PROJECT).ingest_input(
        project_id=PROJECT, task_id="requirements", client_message_id=message, raw_text=text)
    return original, {"kind": "user_text", "input_id": original["input_id"], "start": 0, "end": len(text), "quote": text}


def execute(store, proposal):
    return make_registry(ForbiddenEda(), RequirementsService(store, PROJECT), include_eda=False).execute(
        "propose_requirement_analysis", json.dumps(proposal, ensure_ascii=True))


def bind(store, text=None, package=PACKAGE, version="1", items=None):
    text = text if text is not None else FULL_INPUT if items else GOAL
    original, source = ingest(store, "initial", text)
    proposal = {"input_id": original["input_id"], "expected_revision": None,
        "goal": {"goal_text": text, "goal_source": [source]},
        "domain_suggestions": [{"domain_key": "usb_uart", "sources": [source], "package_id": package, "package_version": version}],
        "item_patches": [dict(item, sources=[source]) for item in (items or [])]}
    return proposal, execute(store, proposal)


def field(key, value, unit=None, status="user_stated"):
    return {"operation": "add", "content": key, "category": "interface", "priority": "must", "status": status,
            "verification_method": "Inspect requirement " + key, "package_id": PACKAGE, "requirement_key": key,
            "impact_scope": ["usb_uart"], "value": value, "unit": unit}


COMPLETE = [field("design_function", "usb_to_ttl_uart"), field("usb_connector", "type_c"),
    field("board_power_source", "usb"), field("input_voltage_v", "5", "V"), field("input_current_budget_ma", "500", "mA"),
    field("uart_logic_voltage_v", "3.3", "V"), field("target_io_voltage_v", "3.3", "V"),
    field("channel_count", 1), field("default_baud_rate", 115200, "bps"), field("max_baud_rate", 115200, "bps"),
    field("uart_framing", "8N1"), field("uart_signals", ["TX", "RX"]), field("target_power_enabled", False),
    field("host_os_families", ["windows"]), field("usage_environment", "indoor_bench"), field("isolation_requirement", "not_required")]


def test_explicit_applicable_binding_creates_scoped_rule_only_questions(tmp_path):
    store = ProjectStore(tmp_path)
    proposal, result = bind(store)
    assert result["ok"] is True, result
    binding = result["current_revision"]["applied_rule_packages"][0]
    assert binding["package_id"] == PACKAGE and len(binding["package_digest"]) == 64
    missing = result["readiness"]["missing_required_fields"]
    assert {entry["requirement_key"] for entry in missing} == {item["requirement_key"] for item in COMPLETE}
    questions = result["current_revision"]["questions"]
    assert len(questions) == len(missing)
    assert all(q["blocking"] and q["sources"][0]["kind"] == "rule" and "input_id" not in q["sources"][0] for q in questions)
    assert result["readiness"]["design_ready"] is False
    assert execute(ProjectStore(store.root), proposal)["replayed"] is True
    original, source = ingest(store, "risk", "Record that target-board model is unknown.")
    result2 = execute(store, {"input_id": original["input_id"], "expected_revision": result["current_revision_id"],
        "noncritical_unknown_patches": [{"operation": "add", "key": "target_board_model", "impact": "Exact mechanical fit remains open",
            "risk": "Check pinout later", "follow_up_condition": "Before schematic", "sources": [source]}]})
    assert result2["ok"] is True, result2
    assert {q["question_id"] for q in result2["current_revision"]["questions"]} == {q["question_id"] for q in questions}


@pytest.mark.parametrize("text", ["Build a temperature recorder with UART output to a computer.", "Build a motor controller; use UART for diagnostics.", "UART and a computer.", "Do not build a USB to TTL UART bridge."])
def test_incidental_or_negated_uart_does_not_authorize_package(tmp_path, text):
    store = ProjectStore(tmp_path)
    _, result = bind(store, text)
    assert result["ok"] is False and result["error"] == "package_not_applicable", result
    state = RequirementsService(store, PROJECT).read_requirement_state(PROJECT)
    assert state["current_revision"] is None and state["unprocessed_input_ids"]


@pytest.mark.parametrize("package,version,error", [("not-installed", "1", "package_unavailable"), (PACKAGE, "99", "package_version_unavailable")])
def test_unavailable_package_never_falls_back(tmp_path, package, version, error):
    _, result = bind(ProjectStore(tmp_path), package=package, version=version)
    assert result["ok"] is False and result["error"] == error, result


def test_complete_fields_can_pass_local_precheck_while_design_remains_closed(tmp_path):
    _, result = bind(ProjectStore(tmp_path), items=COMPLETE)
    assert result["ok"] is True, result
    assert result["readiness"]["missing_required_fields"] == []
    assert result["readiness"]["coverage_status"] == "full"
    assert result["readiness"]["completeness_status"] != "verified_by_rules"
    package_result = result["completeness_assessment"]["applied_package_results"][0]
    assert package_result["validation_status"] == "passed"
    assert result["readiness"]["design_ready"] is False


def test_logic_mismatch_has_a_program_owned_blocking_question(tmp_path):
    store = ProjectStore(tmp_path)
    items = copy.deepcopy(COMPLETE)
    next(item for item in items if item["requirement_key"] == "target_io_voltage_v")["value"] = "5"
    raw = FULL_INPUT.replace("both ends 3.3 V", "UART logic 3.3 V; target IO 5 V")
    _, result = bind(store, text=raw, items=items)
    assert result["ok"] is True, result
    questions = [question for question in result["current_revision"]["questions"]
                 if question["reason"].startswith("precheck:logic_level_consistency:")]
    assert len(questions) == 1 and questions[0]["status"] == "open"
    assert questions[0]["blocking"] is True and questions[0]["answer_mode"] == "free_form"
    assert any(source["kind"] == "rule" and source["clause"] == "validation:logic_level_consistency"
               for source in questions[0]["sources"])
    assert questions[0]["question_id"] in result["readiness"]["blocking_questions"]
    assert result["readiness"]["blocking_conflicts"] == []


def test_model_cannot_reuse_a_historical_calculation_as_new_requirement_evidence(tmp_path):
    store = ProjectStore(tmp_path)
    items = copy.deepcopy(COMPLETE)
    next(item for item in items if item["requirement_key"] == "target_power_enabled")["value"] = True
    next(item for item in items if item["requirement_key"] == "input_current_budget_ma")["value"] = "100"
    items += [field("target_power_voltage_v", "5", "V"),
              field("target_power_current_ma", "200", "mA"),
              field("target_other_power", "absent")]
    raw = FULL_INPUT.replace("total current budget 500 mA", "total current budget 100 mA").replace(
        "no target power", "power the target; target_power_voltage_v:5 V; target_power_current_ma:200 mA; target_other_power:absent")
    _, state = bind(store, text=raw, items=items)
    assert state["ok"] is True, state
    calculation_id = RequirementsService(store, PROJECT).precheck_requirements(state["current_revision_id"])["calculation_records"][0]["calculation_id"]
    original, source = ingest(store, "new-budget", "input_current_budget_ma:500 mA")
    previous = next(item for item in state["current_revision"]["items"] if item["requirement_key"] == "input_current_budget_ma")
    replacement = dict(field("input_current_budget_ma", "500", "mA"), operation="update", item_id=previous["item_id"], sources=[source])
    state = execute(store, {"input_id": original["input_id"], "expected_revision": state["current_revision_id"],
                            "item_patches": [replacement]})
    assert state["ok"] is True, state
    original, source = ingest(store, "fake-calculation", "Add a conclusion based on the old budget.")
    patch = {"operation": "add", "content": "Claimed result", "category": "verification", "priority": "should",
             "status": "proposed", "sources": [source, {"kind": "calculation", "calculation_id": calculation_id}],
             "verification_method": "Recalculate"}
    result = execute(store, {"input_id": original["input_id"], "expected_revision": state["current_revision_id"],
                             "item_patches": [patch]})
    assert result["ok"] is False and result["error"] == "invalid_arguments", result
    assert original["input_id"] in RequirementsService(store, PROJECT).read_requirement_state(PROJECT)["unprocessed_input_ids"]
    assert store.read_requirement_calculation(PROJECT, calculation_id) is not None


def test_simultaneous_power_without_protection_standard_asks_a_blocking_question(tmp_path):
    store = ProjectStore(tmp_path)
    items = copy.deepcopy(COMPLETE)
    next(item for item in items if item["requirement_key"] == "target_power_enabled")["value"] = True
    items += [field("target_power_voltage_v", "5", "V"),
              field("target_power_current_ma", "100", "mA"),
              field("target_other_power", "present")]
    raw = FULL_INPUT.replace("no target power", "power the target; target_power_voltage_v:5 V; "
                             "target_power_current_ma:100 mA; target_other_power:present")
    _, result = bind(store, text=raw, items=items)
    assert result["ok"] is True, result
    questions = [question for question in result["current_revision"]["questions"]
                 if question["reason"].startswith("precheck:simultaneous_power_protection:")]
    assert len(questions) == 1 and questions[0]["blocking"] is True
    assert questions[0]["question_id"] in result["readiness"]["blocking_questions"]
    assert not any(conflict["kind"] == "simultaneous_power_protection"
                   for conflict in result["readiness"]["blocking_conflicts"])


def test_fully_covered_package_rules_can_verify_before_separate_record_confirmation(tmp_path, monkeypatch):
    monkeypatch.setattr("comm_board_agent.requirements.service.local_os_identity", lambda: "S-1-5-21-test")
    store = ProjectStore(tmp_path)
    items = [dict(item, priority="should") for item in COMPLETE]
    _, state = bind(store, items=items)
    assert state["ok"] is True, state
    assert state["readiness"]["completeness_status"] == "verified_by_rules"
    assert state["readiness"]["record_confirmed"] is False
    assert state["readiness"]["design_ready"] is False
    service = RequirementsService(store, PROJECT)
    preview = service.preview_revision()
    assert preview["ok"] is True, preview
    revision = state["current_revision"]
    confirmed = service.confirm_revision(action_id="rules-accept", preview_id=preview["preview_id"],
        revision_id=revision["revision_id"], revision_no=revision["revision_no"],
        digest_algorithm=revision["digest_algorithm"], content_digest=revision["content_digest"])
    assert confirmed["ok"] is True, confirmed
    assert confirmed["readiness"]["record_confirmed"] is True
    assert confirmed["readiness"]["design_ready"] is True


def test_manual_review_after_rule_verification_preserves_rule_priority(tmp_path, monkeypatch):
    monkeypatch.setattr("comm_board_agent.requirements.service.local_os_identity", lambda: "S-1-5-21-test")
    store = ProjectStore(tmp_path)
    _, state = bind(store, items=[dict(item, priority="should") for item in COMPLETE])
    assert state["readiness"]["completeness_status"] == "verified_by_rules"
    revision = state["current_revision"]
    source = revision["goal_source"][0]
    topics = ("goal_and_usage", "interfaces_and_external_objects", "power_and_load",
              "core_performance", "environment_and_safety", "acceptance_methods", "unknowns")
    review = RequirementsService(store, PROJECT).submit_manual_completeness_review(
        action_id="rule-first-review", revision_id=revision["revision_id"],
        content_digest=revision["content_digest"], reviewed_domains=["all_project", "usb_uart"],
        checklist=[{"topic": topic, "applicability": "applicable", "findings": ["已核对当前范围"],
                    "evidence": [source]} for topic in topics],
        unresolved_findings=[], decision="approved", scope_limits=[], rationale="当前范围逐项审核完成。")
    assert review["ok"] is True, review
    assert review["readiness"]["completeness_status"] == "verified_by_rules"
    assessment = RequirementsService(store, PROJECT).read_requirement_state(PROJECT)["readiness"]
    assert assessment["completeness_status"] == "verified_by_rules"
    assert any(ref.get("kind") == "manual_review" for ref in assessment["assessment_refs"])
    assert any(ref.get("kind") == "rule_package" for ref in assessment["assessment_refs"])


def test_typed_domain_answer_creates_one_field_and_survives_restart(tmp_path):
    store = ProjectStore(tmp_path)
    _, state = bind(store)
    assert state["ok"] is True, state
    question = next(q for q in state["current_revision"]["questions"] if q["requirement_key"] == "input_current_budget_ma")
    result = RequirementsService(store, PROJECT).record_clarification_answer(
        question_id=question["question_id"], client_message_id="budget-answer", raw_text="250 mA",
        expected_revision=state["current_revision_id"], expected_question_digest=state["question_digests"][question["question_id"]])
    assert result["ok"] is True, result
    saved = RequirementsService(ProjectStore(store.root), PROJECT).read_requirement_state(PROJECT)
    item = next(i for i in saved["current_revision"]["items"] if i["requirement_key"] == "input_current_budget_ma")
    assert item["value"] == "250" and item["unit"] == "mA" and item["status"] == "user_stated"
    assert all(entry["requirement_key"] != "input_current_budget_ma" for entry in saved["readiness"]["missing_required_fields"])
    assert next(q for q in saved["current_revision"]["questions"] if q["question_id"] == question["question_id"])["status"] == "answered"


def business_rows(store):
    with closing(sqlite3.connect(store.database)) as connection:
        return {name: connection.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall()
                for name in ("requirement_revisions", "requirement_input_processing", "requirement_events")}


def test_set_values_replay_without_order_changes_or_duplicate_revisions(tmp_path):
    store = ProjectStore(tmp_path)
    proposal, state = bind(store, items=COMPLETE)
    assert state["ok"] is True, state
    before = business_rows(store)
    next(item for item in proposal["item_patches"] if item["requirement_key"] == "uart_signals")["value"] = ["RX", "TX", "RX"]
    replay = execute(ProjectStore(store.root), proposal)
    assert replay["ok"] is True and replay["replayed"] is True, replay
    assert business_rows(store) == before


def test_source_only_domain_add_cannot_consume_a_new_parameter_input(tmp_path):
    store = ProjectStore(tmp_path)
    _, state = bind(store)
    assert state["ok"] is True, state
    original, source = ingest(store, "new-voltage", "Change the logic voltage to 5 V.")
    before = business_rows(store)
    result = execute(store, {"input_id": original["input_id"], "expected_revision": state["current_revision_id"],
                            "domain_suggestions": [{"domain_key": "usb_uart", "sources": [source]}]})
    assert result["ok"] is False and result["error"] == "content_change_required", result
    assert business_rows(store) == before
    assert original["input_id"] in RequirementsService(store, PROJECT).read_requirement_state(PROJECT)["unprocessed_input_ids"]


def test_cancelled_conditional_question_cannot_reenable_or_fill_the_old_field(tmp_path):
    store = ProjectStore(tmp_path)
    items = copy.deepcopy(COMPLETE)
    next(item for item in items if item["requirement_key"] == "target_power_enabled")["value"] = True
    _, state = bind(store, text=FULL_INPUT.replace("no target power", "power the target"), items=items)
    assert state["ok"] is True, state
    old_question = next(q for q in state["current_revision"]["questions"] if q["requirement_key"] == "target_power_current_ma")
    target = next(item for item in state["current_revision"]["items"] if item["requirement_key"] == "target_power_enabled")
    original, source = ingest(store, "disable", "no target power")
    replacement = {key: target[key] for key in ("content", "category", "priority", "status", "verification_method", "package_id", "requirement_key", "impact_scope")}
    replacement.update(operation="update", item_id=target["item_id"], sources=[source], value=False, unit=None)
    changed = execute(store, {"input_id": original["input_id"], "expected_revision": state["current_revision_id"], "item_patches": [replacement]})
    assert changed["ok"] is True, changed
    assert next(q for q in changed["current_revision"]["questions"] if q["question_id"] == old_question["question_id"])["status"] == "cancelled"
    before = business_rows(store)
    answer = RequirementsService(store, PROJECT).record_clarification_answer(question_id=old_question["question_id"],
        client_message_id="obsolete-current", raw_text="100 mA", expected_revision=changed["current_revision_id"],
        expected_question_digest=changed["question_digests"][old_question["question_id"]])
    assert answer["ok"] is False and answer["error"] == "stale_question", answer
    assert business_rows(store) == before


@pytest.mark.parametrize("suffix,expected", [
    (" 同时做电池供电温度记录。", "partial"),
    (" 不需要温度记录。", "full"),
    (" The USB-UART board is used to debug a motor controller.", "full"),
])
def test_coverage_uses_real_goal_text_without_inventing_external_device_domains(tmp_path, suffix, expected):
    store = ProjectStore(tmp_path)
    original, source = ingest(store, "mixed-source", FULL_INPUT + suffix)
    result = execute(store, {"input_id": original["input_id"], "expected_revision": None,
        "goal": {"goal_text": GOAL, "goal_source": [source]},
        "domain_suggestions": [{"domain_key": "usb_uart", "sources": [source]}],
        "item_patches": [dict(item, sources=[source]) for item in COMPLETE]})
    assert result["ok"] is True, result
    assert result["readiness"]["coverage_status"] == expected, result["completeness_assessment"]


def test_equivalent_explicit_source_units_support_the_correct_fields(tmp_path):
    text = FULL_INPUT.replace("budget 500 mA", "budget 0.5 A").replace("both ends 3.3 V", "both ends 3300 mV")
    _, state = bind(ProjectStore(tmp_path), text=text, items=COMPLETE)
    assert state["ok"] is True, state
    assert state["readiness"]["missing_required_fields"] == [], state["readiness"]["missing_required_fields"]
    assert state["readiness"]["validation_errors"] == []


def test_package_questions_and_bindings_roll_back_with_processing_failure(tmp_path):
    store = ProjectStore(tmp_path)
    original, source = ingest(store, "atomic")
    before = business_rows(store)
    with closing(sqlite3.connect(store.database)) as connection:
        connection.execute("CREATE TRIGGER fail_package BEFORE INSERT ON requirement_input_processing BEGIN SELECT RAISE(ABORT, 'package failure'); END")
    result = execute(store, {"input_id": original["input_id"], "expected_revision": None,
        "goal": {"goal_text": GOAL, "goal_source": [source]}, "domain_suggestions": [{"domain_key": "usb_uart", "sources": [source]}]})
    assert result["ok"] is False and result["error"] == "tool_error", result
    assert business_rows(store) == before
    view = RequirementsService(ProjectStore(store.root), PROJECT).read_requirement_state(PROJECT)
    assert view["current_revision"] is None and original["input_id"] in view["unprocessed_input_ids"]


@pytest.mark.parametrize("text", ["remove domain motor_driver, not usb_uart", "remove domain usb_uart?", "do not remove domain usb_uart"])
def test_domain_removal_requires_the_exact_target_and_affirmative_command(tmp_path, text):
    store = ProjectStore(tmp_path)
    _, state = bind(store)
    assert state["ok"] is True, state
    original, source = ingest(store, "remove-denied", text)
    before = business_rows(store)
    result = execute(store, {"input_id": original["input_id"], "expected_revision": state["current_revision_id"],
        "domain_suggestions": [{"operation": "remove", "domain_key": "usb_uart", "sources": [source]}]})
    assert result["ok"] is False and result["error"] == "explicit_domain_removal_required", result
    assert business_rows(store) == before


def test_a_new_hard_limit_cannot_silently_remain_in_noncritical_unknowns(tmp_path):
    store = ProjectStore(tmp_path)
    _, state = bind(store, items=COMPLETE)
    assert state["ok"] is True, state
    original, source = ingest(store, "width-unknown", "Exact board width is not yet decided.")
    state = execute(store, {"input_id": original["input_id"], "expected_revision": state["current_revision_id"],
        "noncritical_unknown_patches": [{"operation": "add", "key": "board_width_mm", "impact": "Mechanical fit pending",
            "risk": "May need resizing", "follow_up_condition": "Before PCB design", "sources": [source]}]})
    assert state["ok"] is True, state
    original, source = ingest(store, "width-hard", "The board width must be <= 20 mm.")
    before = business_rows(store)
    patch = {"operation": "add", "content": "Board width is a hard limit", "category": "mechanical", "priority": "must",
             "status": "user_stated", "sources": [source], "verification_method": "Measure board width", "value": "20", "unit": "mm", "impact_scope": ["usb_uart"]}
    result = execute(store, {"input_id": original["input_id"], "expected_revision": state["current_revision_id"], "item_patches": [patch]})
    assert result["ok"] is False and result["error"] == "critical_unknown_reclassification_required", result
    assert business_rows(store) == before


@pytest.mark.parametrize("text,satisfied", [("input_current_budget_ma: 500 A", False),
                                            ("input_current_budget_ma: 0.5 A", True)])
def test_machine_field_label_does_not_override_the_explicit_unit(tmp_path, text, satisfied):
    raw = FULL_INPUT.replace("total current budget 500 mA", text)
    _, state = bind(ProjectStore(tmp_path), text=raw, items=COMPLETE)
    assert state["ok"] is True, state
    missing = {finding["key"] for finding in state["readiness"]["missing_required_fields"]}
    assert ("input_current_budget_ma" not in missing) is satisfied
    if not satisfied:
        assert any(error["code"] == "unsubstantiated_field" and error["key"] == "input_current_budget_ma" for error in state["readiness"]["validation_errors"])


def test_trusted_answer_context_cannot_be_reused_for_another_key(tmp_path):
    store = ProjectStore(tmp_path)
    _, state = bind(store)
    assert state["ok"] is True, state
    question = next(q for q in state["current_revision"]["questions"] if q["requirement_key"] == "input_current_budget_ma")
    state = RequirementsService(store, PROJECT).record_clarification_answer(question_id=question["question_id"],
        client_message_id="budget", raw_text="250 mA", expected_revision=state["current_revision_id"],
        expected_question_digest=state["question_digests"][question["question_id"]])
    assert state["ok"] is True, state
    answer_source = state["current_revision"]["answers"][0]["source"]
    original, source = ingest(store, "other-load", "The target load current remains unknown.")
    patch = field("target_power_current_ma", "250", "mA")
    patch["sources"] = [source, answer_source]
    result = execute(store, {"input_id": original["input_id"], "expected_revision": state["current_revision_id"], "item_patches": [patch]})
    assert result["ok"] is True, result
    assert any(error["code"] == "unsubstantiated_field" and error["key"] == "target_power_current_ma" for error in result["readiness"]["validation_errors"])


def test_keyed_answer_failure_keeps_old_fields_and_original_input(tmp_path):
    store = ProjectStore(tmp_path)
    _, state = bind(store)
    assert state["ok"] is True, state
    question = next(q for q in state["current_revision"]["questions"] if q["requirement_key"] == "usb_connector")
    before = business_rows(store)
    with closing(sqlite3.connect(store.database)) as connection:
        connection.execute("CREATE TRIGGER fail_domain_answer BEFORE INSERT ON requirement_input_processing BEGIN SELECT RAISE(ABORT, 'answer failure'); END")
    result = RequirementsService(store, PROJECT).record_clarification_answer(question_id=question["question_id"],
        client_message_id="connector-answer", raw_text="type_c", expected_revision=state["current_revision_id"],
        expected_question_digest=state["question_digests"][question["question_id"]])
    assert result["ok"] is False and result["error"] == "storage_error", result
    assert business_rows(store) == before
    reopened = RequirementsService(ProjectStore(store.root), PROJECT).read_requirement_state(PROJECT)
    assert reopened["current_revision"]["items"] == state["current_revision"]["items"]
    assert result["input_id"] in reopened["unprocessed_input_ids"]
