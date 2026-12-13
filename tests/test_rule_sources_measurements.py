"""Immutable local rule references and exact, explicit measurement values."""

from __future__ import annotations

import copy
import hashlib
import json
import socket
import sqlite3
from contextlib import closing

import pytest

from comm_board_agent.requirements.analysis import canonical_json, content_projection, proposal_digest
from comm_board_agent.requirements.models import RequirementAnalysisProposal
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


PROJECT = "rule-measurement"
QUESTION_RULE = {"kind": "rule", "rule_id": "generic-clarification", "rule_version": "1", "clause": "candidate-question"}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Local rules and measurements must stay offline")
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)


class ForbiddenEda:
    def __getattr__(self, name):
        pytest.fail(f"No EDA for rule/measurement foundation: {name}")


def source(original):
    return {"kind": "user_text", "input_id": original["input_id"], "start": 0,
            "end": len(original["raw_text"]), "quote": original["raw_text"]}


def ingest(store, message_id="m1", text="The measured voltage is explicitly 3300 mV."):
    return RequirementsService(store, PROJECT).ingest_input(
        project_id=PROJECT, task_id="requirements", client_message_id=message_id, raw_text=text)


def proposal_for(original):
    return {"input_id": original["input_id"], "expected_revision": None,
            "goal": {"goal_text": "Voltage logger", "goal_source": [source(original)]},
            "item_patches": [{"operation": "add", "content": "Use the explicit voltage requirement.", "category": "power",
                              "priority": "must", "status": "user_stated", "sources": [source(original)],
                              "verification_method": "Read the voltage condition"}]}


def execute(store, proposal):
    return make_registry(ForbiddenEda(), RequirementsService(store, PROJECT), include_eda=False).execute(
        "propose_requirement_analysis", json.dumps(proposal, ensure_ascii=True))


def read(store):
    return RequirementsService(ProjectStore(store.root), PROJECT).read_requirement_state(PROJECT)


def rows(store):
    with closing(sqlite3.connect(store.database)) as connection:
        return {table: connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
                for table in ("requirement_inputs", "requirement_revisions", "requirement_input_processing", "requirement_events")}


def test_registered_rule_source_resolves_digest_without_faking_user_input(tmp_path):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    proposal = proposal_for(original)
    proposal["item_patches"][0]["sources"].append(QUESTION_RULE)
    result = execute(store, proposal)
    assert result["ok"] is True, result
    revision = read(store)["current_revision"]
    saved_rule = next(s for s in revision["items"][0]["sources"] if s["kind"] == "rule")
    assert saved_rule == QUESTION_RULE and "input_id" not in saved_rule
    projected = next(s for s in revision["content_projection"]["items"][0]["sources"] if s["kind"] == "rule")
    assert len(projected["rule_digest"]) == 64
    assert "input_id" not in projected
    assert result["readiness"]["design_ready"] is False and result["applied_rule_packages"] == []


@pytest.mark.parametrize("invalid", ["missing-rule", "wrong-version", "wrong-clause", "mixed-input", "calculation", "rule-only"])
def test_invalid_or_mixed_rule_sources_cannot_consume_input(tmp_path, invalid):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    proposal = proposal_for(original)
    rule = copy.deepcopy(QUESTION_RULE)
    if invalid == "missing-rule":
        rule["rule_id"] = "model-invented"
    elif invalid == "wrong-version":
        rule["rule_version"] = "999"
    elif invalid == "wrong-clause":
        rule["clause"] = "invented"
    elif invalid == "mixed-input":
        rule["input_id"] = original["input_id"]
    elif invalid == "calculation":
        rule = {"kind": "calculation", "calculation_id": "unregistered"}
    proposal["item_patches"][0]["sources"] = [rule] if invalid == "rule-only" else [source(original), rule]
    before = rows(store)
    result = execute(store, proposal)
    assert result["ok"] is False
    assert result["error"] in {"invalid_rule", "invalid_arguments", "missing_current_input_source"}
    assert rows(store) == before
    assert original["input_id"] in read(store)["unprocessed_input_ids"]


@pytest.mark.parametrize("value,unit,expected,canonical_unit", [
    ("3300.12345678901234567890123456789", "mV", "3.30012345678901234567890123456789", "V"),
    ("0.0012345678901234567890123456789", "A", "1.2345678901234567890123456789", "mA"),
    ("3.30e0", "V", "3.3", "V"), ("-000.000", None, "0", None),
    (3, None, 3, None), (True, None, True, None), ("12.00", "furlong", "12", "furlong")])
def test_explicit_values_are_exact_without_float_or_unknown_unit_guessing(tmp_path, value, unit, expected, canonical_unit):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    proposal = proposal_for(original)
    proposal["item_patches"][0].update(value=value, unit=unit)
    result = execute(store, proposal)
    assert result["ok"] is True, result
    item = read(store)["current_revision"]["items"][0]
    assert item["value"] == expected and type(item["value"]) is type(expected)
    assert item["unit"] == canonical_unit
    if unit in {"mV", "V", "A", "mA"}:
        assert any(s["kind"] == "rule" and s["rule_id"] == "generic-unit-normalization" for s in item["sources"])
    else:
        assert not any(s["kind"] == "rule" for s in item["sources"])


@pytest.mark.parametrize("invalid", [3.3, float("nan"), "NaN", "Infinity", "-inf"])
def test_illegal_measurement_values_are_rejected_and_input_is_retained(tmp_path, invalid):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    proposal = proposal_for(original)
    proposal["item_patches"][0].update(value=invalid, unit="V")
    before = rows(store)
    result = execute(store, proposal)
    assert result["ok"] is False
    assert rows(store) == before


@pytest.mark.parametrize("field", ["content", "unit", "value"])
def test_invalid_unicode_in_proposal_is_rejected_before_business_write(tmp_path, field):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    proposal = proposal_for(original)
    proposal["item_patches"][0][field] = "bad\ud800text"
    before = rows(store)
    result = execute(store, proposal)
    assert result["ok"] is False and result["error"] == "invalid_arguments"
    assert rows(store) == before


def test_same_source_equivalent_units_have_same_projection_and_keep_history(tmp_path):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    proposal = proposal_for(original)
    proposal["item_patches"][0].update(value="3300", unit="mV")
    result = execute(store, proposal)
    assert result["ok"] is True
    revision = result["current_revision"]
    inputs = {i["input_id"]: i for i in result["inputs"]}
    variant = copy.deepcopy(revision)
    variant["items"][0].update(value="3.300", unit="V")
    assert content_projection(variant, inputs) == revision["content_projection"]
    variant["items"][0].update(value="3300.0", unit="mV")
    assert content_projection(variant, inputs) == revision["content_projection"]
    before = rows(store)
    equivalent_proposal = copy.deepcopy(proposal)
    equivalent_proposal["item_patches"][0].update(value="3.3", unit="V")
    replay = execute(ProjectStore(store.root), equivalent_proposal)
    assert replay["ok"] is True and replay["replayed"] is True
    assert rows(store) == before


def test_old_payload_without_value_unit_has_identical_retry_digest(tmp_path):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    proposal = proposal_for(original)
    old = {"goal": None, "item_patches": [], "domain_suggestions": [], "question_suggestions": [], "assumption_suggestions": [], **proposal}
    assert proposal_digest(RequirementAnalysisProposal.model_validate(proposal)) == hashlib.sha256(canonical_json(old).encode()).hexdigest()
    first = execute(store, proposal)
    assert first["ok"] is True
    before = rows(store)
    assert execute(ProjectStore(store.root), proposal)["replayed"] is True
    assert rows(store) == before


def test_rule_templates_work_for_questions_and_criterion_audits(tmp_path):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    first = execute(store, proposal_for(original))
    assert first["ok"] is True
    additional = ingest(store, "m2", "Clarify the voltage range and define voltage >= 3.3 V.")
    sources = [source(additional), QUESTION_RULE]
    proposal = {"input_id": additional["input_id"], "expected_revision": first["current_revision_id"],
                "question_suggestions": [{"prompt": "What voltage range is needed?", "reason": "Range is unspecified.",
                                          "affected_item_ids": [], "sources": sources, "expected_value_type": "text", "expected_unit": None, "impact": []}],
                "criterion_patches": [{"operation": "add", "item_ids": [first["current_revision"]["items"][0]["item_id"]],
                                       "method": "Inspect voltage requirement", "pass_condition": "voltage >= 3.3 V",
                                       "evidence_expected": "Voltage requirement record", "risk_note": None, "sources": sources}]}
    result = execute(store, proposal)
    assert result["ok"] is True, result
    projected_rule = next(s for s in result["current_revision"]["content_projection"]["questions"][0]["sources"] if s["kind"] == "rule")
    assert len(projected_rule["rule_digest"]) == 64
    audit = store.requirement_events(PROJECT)[-1]["payload"]["criterion_provenance"][0]
    assert any(s["kind"] == "rule" and "rule_digest" in s for s in audit["sources"])


def test_rule_measurement_failure_rolls_back_whole_business_transaction(tmp_path):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    proposal = proposal_for(original)
    proposal["item_patches"][0].update(value="3300", unit="mV")
    before = rows(store)
    with closing(sqlite3.connect(store.database)) as connection:
        connection.execute("CREATE TRIGGER fail_rule_measurement BEFORE INSERT ON requirement_input_processing "
                           "BEGIN SELECT RAISE(ABORT, 'measurement processing failure'); END")
    result = execute(store, proposal)
    assert result["ok"] is False and result["error"] == "tool_error"
    assert rows(store) == before


def test_rule_registry_and_nested_clauses_are_immutable():
    from comm_board_agent.requirements.rules import LOCAL_RULES, resolve_rule
    before = resolve_rule(QUESTION_RULE)
    with pytest.raises(TypeError):
        LOCAL_RULES[("generic-clarification", "1")] = None
    with pytest.raises(TypeError):
        LOCAL_RULES[("generic-clarification", "1")].clauses["candidate-question"] = "changed"
    assert resolve_rule(QUESTION_RULE) == before


@pytest.mark.parametrize("value", ["1e999999999999999999999999", "1e-999999999999999999999999",
                                  "1e10000", "1e-10000", "1" * 10001])
def test_unrepresentable_or_oversized_decimal_is_invalid_arguments_without_writes(tmp_path, value):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    proposal = proposal_for(original)
    proposal["item_patches"][0].update(value=value, unit="V")
    before = rows(store)
    result = execute(store, proposal)
    assert result["ok"] is False and result["error"] == "invalid_arguments", result
    assert rows(store) == before


def test_explicit_normalization_rule_and_automatic_rule_have_same_retry_identity(tmp_path):
    from comm_board_agent.requirements.rules import UNIT_RULE_SOURCE
    store = ProjectStore(tmp_path)
    original = ingest(store)
    proposal = proposal_for(original)
    proposal["item_patches"][0].update(value="3300", unit="mV")
    first = execute(store, proposal)
    assert first["ok"] is True, first
    before = rows(store)
    proposal["item_patches"][0].update(value="3.300", unit="V")
    proposal["item_patches"][0]["sources"].append(dict(UNIT_RULE_SOURCE))
    replay = execute(ProjectStore(store.root), proposal)
    assert replay["ok"] is True and replay["replayed"] is True, replay
    assert rows(store) == before


def test_omitted_measurement_in_update_cannot_silently_clear_saved_value(tmp_path):
    store = ProjectStore(tmp_path)
    original = ingest(store)
    proposal = proposal_for(original)
    proposal["item_patches"][0].update(value="3300", unit="mV")
    first = execute(store, proposal)
    assert first["ok"] is True, first
    additional = ingest(store, "m2", "Revise the verification method while retaining the voltage.")
    patch = proposal_for(additional)["item_patches"][0]
    patch.update(operation="update", item_id=first["current_revision"]["items"][0]["item_id"],
                 verification_method="Inspect the revised verification protocol")
    replacement = {"input_id": additional["input_id"], "expected_revision": first["current_revision_id"],
                   "item_patches": [patch]}
    before = rows(store)
    result = execute(store, replacement)
    assert result["ok"] is False and result["error"] == "explicit_measurement_required", result
    assert rows(store) == before
    patch.update(value=None, unit=None)
    result = execute(store, replacement)
    assert result["ok"] is True, result
    assert result["current_revision"]["items"][0]["value"] is None
    assert result["current_revision"]["items"][0]["unit"] is None
