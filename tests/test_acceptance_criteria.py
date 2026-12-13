"""Versioned acceptance criteria and conservative must-item verifiability."""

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


PROJECT = "criteria-flow"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Acceptance criteria do not execute network, hardware or EDA")
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)


class ForbiddenEda:
    def __getattr__(self, name):
        pytest.fail(f"No EDA during acceptance definition: {name}")


def read(store):
    return RequirementsService(ProjectStore(store.root), PROJECT).read_requirement_state(PROJECT)


def rows(store, audits=False):
    tables = ["requirement_inputs", "requirement_revisions", "requirement_input_processing", "requirement_events"]
    if audits:
        tables += ["requirement_analysis_failures", "requirement_analysis_recoveries"]
    with closing(sqlite3.connect(store.database)) as connection:
        return {table: connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall() for table in tables}


def ingest(store, message_id, text, project=PROJECT):
    return RequirementsService(store, project).ingest_input(
        project_id=project, task_id="requirements", client_message_id=message_id, raw_text=text)


def source(original):
    return {"kind": "user_text", "input_id": original["input_id"], "start": 0,
            "end": len(original["raw_text"]), "quote": original["raw_text"]}


def execute(store, proposal, project=PROJECT):
    return make_registry(ForbiddenEda(), RequirementsService(store, project), include_eda=False).execute(
        "propose_requirement_analysis", json.dumps(proposal, ensure_ascii=False))


def criterion(original, item_id, *, criterion_id=None, pass_condition="sampling interval <= 60 s"):
    patch = {"operation": "add" if criterion_id is None else "update", "item_ids": [item_id],
             "method": "Inspect timestamp differences in the recording log", "pass_condition": pass_condition,
             "evidence_expected": "CSV log with at least 20 consecutive samples", "risk_note": None,
             "sources": [source(original)]}
    if criterion_id is not None:
        patch["criterion_id"] = criterion_id
    return patch


@pytest.fixture
def case(tmp_path):
    store = ProjectStore(tmp_path)
    original = ingest(store, "goal", "Record a temperature sample every minute.")
    first_proposal = {"input_id": original["input_id"], "expected_revision": None,
                      "goal": {"goal_text": "Temperature logger", "goal_source": [source(original)]},
                      "item_patches": [{"operation": "add", "content": "Record every minute.", "category": "performance",
                                        "priority": "must", "status": "user_stated", "sources": [source(original)],
                                        "verification_method": "Inspect timestamp differences"}]}
    first = execute(store, first_proposal)["current_revision"]
    added = ingest(store, "criterion", "Acceptance: inspect 20 CSV samples; sampling interval <= 60 s.")
    patch = criterion(added, first["items"][0]["item_id"])
    proposal = {"input_id": added["input_id"], "expected_revision": first["revision_id"], "criterion_patches": [patch]}
    return store, original, first_proposal, first, added, proposal


def test_criterion_is_persisted_linked_and_source_is_audited_without_polluting_projection(case):
    store, _original, _first_proposal, first, added, proposal = case
    result = execute(store, proposal)
    assert result["ok"] is True, result
    state = read(store)
    revision = state["current_revision"]
    assert revision["revision_no"] == 2 and revision["parent_revision_id"] == first["revision_id"]
    saved = revision["acceptance_criteria"][0]
    item = revision["items"][0]
    assert saved["criterion_id"] and saved["revision_id"] == revision["revision_id"]
    assert saved["status"] == "defined" and saved["item_ids"] == [item["item_id"]]
    assert item["acceptance_criterion_ids"] == [saved["criterion_id"]]
    assert revision["changed_item_ids"] == [item["item_id"]]
    assert state["readiness"]["unverifiable_must_requirements"] == []
    assert state["readiness"]["design_ready"] is False
    assert state["readiness"]["completeness_status"] == "unverified"
    projected = revision["content_projection"]["acceptance_criteria"][0]
    assert set(projected) == {"criterion_id", "item_ids", "method", "pass_condition", "evidence_expected", "status", "risk_note"}
    assert "sources" not in saved and "sources" not in projected
    event = store.requirement_events(PROJECT)[-1]
    audit = event["payload"]["criterion_provenance"][0]
    assert audit["criterion_id"] == saved["criterion_id"] and audit["sources"] == [source(added)]
    with closing(sqlite3.connect(store.database)) as connection:
        assert json.loads(connection.execute("SELECT snapshot FROM requirement_revisions WHERE revision_id=?", (first["revision_id"],)).fetchone()[0]) == first


@pytest.mark.parametrize("condition", ["", "性能良好", "timing should be good", "sampling interval about 60 s", "sampling interval <= 60 s approximately"])
def test_empty_or_vague_conditions_never_satisfy_must(case, condition):
    store, _original, _first_proposal, first, _added, proposal = case
    proposal["criterion_patches"][0]["pass_condition"] = condition
    result = execute(store, proposal)
    assert result["ok"] is True, result
    assert result["current_revision"]["acceptance_criteria"][0]["status"] == "unverifiable"
    assert result["readiness"]["unverifiable_must_requirements"] == [first["items"][0]["item_id"]]


@pytest.mark.parametrize("field,value", [("status", "defined"), ("criterion_id", "forged"), ("revision_id", "forged")])
def test_model_cannot_set_program_criterion_fields(case, field, value):
    store, _original, _first_proposal, first, added, proposal = case
    proposal["criterion_patches"][0][field] = value
    before = rows(store)
    result = execute(store, proposal)
    assert result["ok"] is False and result["error"] == "invalid_arguments"
    assert rows(store) == before
    assert read(store)["analysis_failures"][-1]["error_code"] == "invalid_arguments"
    assert added["input_id"] in read(store)["unprocessed_input_ids"]


@pytest.mark.parametrize("invalid", ["missing-item", "foreign-item", "old-source", "forged-source"])
def test_criterion_links_and_current_sources_are_checked(case, invalid):
    store, original, _first_proposal, first, added, proposal = case
    patch = proposal["criterion_patches"][0]
    if invalid == "missing-item":
        patch["item_ids"] = ["missing"]
    elif invalid == "foreign-item":
        other = ingest(store, "other", "Other logger", project="other")
        other_result = execute(store, {"input_id": other["input_id"], "expected_revision": None,
                                       "goal": {"goal_text": "Other logger", "goal_source": [source(other)]},
                                       "item_patches": [{"operation": "add", "content": "Other recording", "category": "performance",
                                                         "priority": "must", "status": "user_stated", "sources": [source(other)],
                                                         "verification_method": "Inspect log"}]}, project="other")
        patch["item_ids"] = [other_result["current_revision"]["items"][0]["item_id"]]
    elif invalid == "old-source":
        patch["sources"] = [source(original)]
    else:
        patch["sources"][0]["quote"] = "forged"
    before = rows(store)
    result = execute(store, proposal)
    assert result["ok"] is False
    assert rows(store) == before and read(store)["current_revision"] == first
    assert added["input_id"] in read(store)["unprocessed_input_ids"]
    if invalid == "forged-source":
        assert result["error"] == "invalid_source"
        corrected = {**proposal, "criterion_patches": [criterion(added, first["items"][0]["item_id"])]}
        assert execute(store, corrected)["ok"] is True
        assert read(store)["recoverable_errors"] == []


def test_update_criterion_changes_digest_keeps_id_and_history(case):
    store, _original, _first_proposal, _first, _added, proposal = case
    result = execute(store, proposal)
    assert result["ok"] is True
    old = result["current_revision"]
    current_criterion = old["acceptance_criteria"][0]
    changed = ingest(store, "tighten", "Acceptance sampling interval <= 1 s.")
    patch = criterion(changed, old["items"][0]["item_id"], criterion_id=current_criterion["criterion_id"], pass_condition="sampling interval <= 1 s")
    result = execute(store, {"input_id": changed["input_id"], "expected_revision": old["revision_id"], "criterion_patches": [patch]})
    assert result["ok"] is True
    assert result["current_revision"]["content_digest"] != old["content_digest"]
    assert result["current_revision"]["acceptance_criteria"][0]["criterion_id"] == current_criterion["criterion_id"]
    with closing(sqlite3.connect(store.database)) as connection:
        assert json.loads(connection.execute("SELECT snapshot FROM requirement_revisions WHERE revision_id=?", (old["revision_id"],)).fetchone()[0]) == old


def test_item_update_invalidates_old_standard_until_explicit_revalidation(case):
    store, _original, _first_proposal, _first, _added, proposal = case
    first_result = execute(store, proposal)
    assert first_result["ok"] is True
    old = first_result["current_revision"]
    changed = ingest(store, "change-item", "Record once per second instead.")
    result = execute(store, {"input_id": changed["input_id"], "expected_revision": old["revision_id"],
                             "item_patches": [{"operation": "update", "item_id": old["items"][0]["item_id"],
                                               "content": changed["raw_text"], "category": "performance", "priority": "must",
                                               "status": "user_stated", "sources": [source(changed)], "verification_method": "Inspect timestamps"}]})
    assert result["ok"] is True
    assert result["current_revision"]["acceptance_criteria"][0]["status"] == "unverifiable"
    assert result["readiness"]["unverifiable_must_requirements"] == [old["items"][0]["item_id"]]
    assert old["acceptance_criteria"][0]["status"] == "defined"


def test_duplicate_standard_and_noop_update_cannot_consume_input(case):
    store, _original, _first_proposal, _first, _added, proposal = case
    first = execute(store, proposal)
    assert first["ok"] is True
    old = first["current_revision"]
    original = ingest(store, "repeat", "The acceptance standard remains unchanged.")
    for criterion_id in (None, old["acceptance_criteria"][0]["criterion_id"]):
        repeated = {"input_id": original["input_id"], "expected_revision": old["revision_id"],
                    "criterion_patches": [criterion(original, old["items"][0]["item_id"], criterion_id=criterion_id)]}
        before = rows(store)
        result = execute(store, repeated)
        assert result["ok"] is False and result["error"] == "content_change_required"
        assert rows(store) == before
    assert original["input_id"] in read(store)["unprocessed_input_ids"]


def test_criterion_replay_and_old_payload_digest_compatibility(case):
    store, _original, first_proposal, _first, _added, proposal = case
    old = {"goal": None, "domain_suggestions": [], "item_patches": [], "question_suggestions": [],
           "assumption_suggestions": [], **first_proposal}
    assert proposal_digest(RequirementAnalysisProposal.model_validate(first_proposal)) == hashlib.sha256(canonical_json(old).encode()).hexdigest()
    assert execute(store, proposal)["ok"] is True
    before = rows(store, audits=True)
    assert execute(ProjectStore(store.root), proposal)["replayed"] is True
    assert execute(ProjectStore(store.root), first_proposal)["replayed"] is True
    assert rows(store, audits=True) == before


def test_criterion_transaction_failure_rolls_back_every_new_business_row(case):
    store, _original, _first_proposal, first, added, proposal = case
    before = rows(store, audits=True)
    with closing(sqlite3.connect(store.database)) as connection:
        connection.execute("CREATE TRIGGER fail_criterion_processing BEFORE INSERT ON requirement_input_processing "
                           "BEGIN SELECT RAISE(ABORT, 'criterion processing failed'); END")
    result = execute(store, proposal)
    assert result["ok"] is False and result["error"] == "tool_error"
    assert rows(store, audits=True) == before and read(store)["current_revision"] == first
    assert added["input_id"] in read(store)["unprocessed_input_ids"]


def test_criterion_projection_is_real_sorted_and_rejects_link_inconsistency(case):
    store, _original, _first_proposal, _first, _added, proposal = case
    result = execute(store, proposal)
    assert result["ok"] is True
    revision = result["current_revision"]
    inputs = {i["input_id"]: i for i in result["inputs"]}
    projection = content_projection(revision, inputs)
    altered = copy.deepcopy(revision)
    altered["acceptance_criteria"][0]["pass_condition"] = "sampling interval <= 30 s"
    assert content_projection(altered, inputs) != projection
    altered = copy.deepcopy(revision)
    altered["items"][0]["acceptance_criterion_ids"] = []
    with pytest.raises(ValueError):
        content_projection(altered, inputs)


def test_invalid_criterion_update_id_and_duplicate_update_are_rejected(case):
    store, _original, _first_proposal, _first, _added, proposal = case
    first = execute(store, proposal)
    assert first["ok"] is True
    old = first["current_revision"]
    original = ingest(store, "change-criterion", "Change sampling interval acceptance to <= 1 s.")
    patch = criterion(original, old["items"][0]["item_id"], criterion_id=old["acceptance_criteria"][0]["criterion_id"],
                      pass_condition="sampling interval <= 1 s")
    for patches in ([{**patch, "criterion_id": "foreign-or-missing"}], [patch, {**patch, "pass_condition": "sampling interval <= 2 s"}]):
        before = rows(store)
        result = execute(store, {"input_id": original["input_id"], "expected_revision": old["revision_id"], "criterion_patches": patches})
        assert result["ok"] is False
        assert rows(store) == before
        assert read(store)["analysis_failures"][-1]["error_code"] == result["error"]


def test_explicit_revalidation_after_item_change_can_restore_defined_status(case):
    store, _original, _first_proposal, _first, _added, proposal = case
    accepted = execute(store, proposal)
    assert accepted["ok"] is True
    old = accepted["current_revision"]
    changed = ingest(store, "item-change", "Record once per second.")
    updated = execute(store, {"input_id": changed["input_id"], "expected_revision": old["revision_id"],
                              "item_patches": [{"operation": "update", "item_id": old["items"][0]["item_id"], "content": changed["raw_text"],
                                                "category": "performance", "priority": "must", "status": "user_stated",
                                                "sources": [source(changed)], "verification_method": "Inspect timestamp differences"}]})
    assert updated["ok"] is True
    assert updated["current_revision"]["acceptance_criteria"][0]["status"] == "unverifiable"
    clarified = ingest(store, "criterion-recheck", "Use sampling interval <= 1 s as the updated acceptance condition.")
    result = execute(store, {"input_id": clarified["input_id"], "expected_revision": updated["current_revision_id"],
                             "criterion_patches": [criterion(clarified, old["items"][0]["item_id"],
                                                             criterion_id=old["acceptance_criteria"][0]["criterion_id"],
                                                             pass_condition="sampling interval <= 1 s")]})
    assert result["ok"] is True
    assert result["current_revision"]["acceptance_criteria"][0]["status"] == "defined"
    assert result["readiness"]["unverifiable_must_requirements"] == []


def test_criteria_survive_question_and_trusted_answer_revisions(case):
    store, _original, _first_proposal, _first, _added, proposal = case
    first = execute(store, proposal)
    assert first["ok"] is True
    old = first["current_revision"]
    question_input = ingest(store, "ask-export", "Clarify how logs should be exported.")
    asked = execute(store, {"input_id": question_input["input_id"], "expected_revision": old["revision_id"],
                            "question_suggestions": [{"prompt": "What export format is needed?", "reason": "Format is not specified.",
                                                      "affected_item_ids": [old["items"][0]["item_id"]], "sources": [source(question_input)],
                                                      "expected_value_type": "text", "expected_unit": None, "impact": ["export format"]}]})
    assert asked["ok"] is True
    q = asked["current_revision"]["questions"][0]
    answered = RequirementsService(store, PROJECT).record_clarification_answer(
        question_id=q["question_id"], client_message_id="export-answer", raw_text="CSV",
        expected_revision=asked["current_revision_id"], expected_question_digest=asked["question_digests"][q["question_id"]])
    assert answered["ok"] is True, answered
    revision = answered["current_revision"]
    assert revision["acceptance_criteria"] == [{**c, "revision_id": revision["revision_id"]} for c in old["acceptance_criteria"]]
    assert len(revision["questions"]) == len(revision["answers"]) == 1
    assert revision["questions"][0]["status"] == "answered"
    assert answered["readiness"]["unverifiable_must_requirements"] == []


def test_new_optional_criterion_field_does_not_change_old_no_change_digest():
    raw = {"processing_type": "no_change", "input_id": "saved-input", "expected_revision": None,
           "goal": None, "item_patches": [], "domain_suggestions": [], "question_suggestions": [], "assumption_suggestions": [],
           "no_change_category": "ordinary_chat", "no_change_reason": "Pure greeting without hardware conditions.",
           "no_change_sources": [{"kind": "user_text", "input_id": "saved-input", "start": 0, "end": 5, "quote": "hello"}]}
    assert proposal_digest(RequirementAnalysisProposal.model_validate(raw)) == hashlib.sha256(canonical_json(raw).encode()).hexdigest()


@pytest.mark.parametrize("reverse", [False, True], ids=["update-then-add", "add-then-update"])
def test_update_and_add_old_standard_have_order_independent_final_snapshot_and_audit(case, reverse):
    store, _original, _first_proposal, _first, _added, proposal = case
    first = execute(store, proposal)
    assert first["ok"] is True
    old = first["current_revision"]
    old_criterion = old["acceptance_criteria"][0]
    original = ingest(store, "update-add", "Update sampling acceptance to <= 1 s and separately retain <= 60 s.")
    patches = [criterion(original, old["items"][0]["item_id"], criterion_id=old_criterion["criterion_id"],
                         pass_condition="sampling interval <= 1 s"),
               criterion(original, old["items"][0]["item_id"])]
    if reverse:
        patches.reverse()
    submitted = {"input_id": original["input_id"], "expected_revision": old["revision_id"], "criterion_patches": patches}
    result = execute(store, submitted)
    assert result["ok"] is True, result
    revision = result["current_revision"]
    assert len(revision["acceptance_criteria"]) == 2
    by_condition = {c["pass_condition"]: c for c in revision["acceptance_criteria"]}
    assert set(by_condition) == {"sampling interval <= 1 s", "sampling interval <= 60 s"}
    assert by_condition["sampling interval <= 1 s"]["criterion_id"] == old_criterion["criterion_id"]
    assert by_condition["sampling interval <= 60 s"]["criterion_id"] != old_criterion["criterion_id"]
    assert revision["items"][0]["acceptance_criterion_ids"] == sorted(c["criterion_id"] for c in revision["acceptance_criteria"])
    assert all(c["item_ids"] == [old["items"][0]["item_id"]] for c in revision["acceptance_criteria"])
    assert result["readiness"]["unverifiable_must_requirements"] == []
    provenance = store.requirement_events(PROJECT)[-1]["payload"]["criterion_provenance"]
    by_operation = {record["operation"]: record for record in provenance}
    assert by_operation["update"]["criterion_id"] == old_criterion["criterion_id"]
    assert by_operation["add"]["criterion_id"] == by_condition["sampling interval <= 60 s"]["criterion_id"]
    assert all(record["sources"] == [source(original)] for record in provenance)
    before_replay = rows(store, audits=True)
    submitted["criterion_patches"].reverse()
    replay = execute(ProjectStore(store.root), submitted)
    assert replay["ok"] is True and replay["replayed"] is True
    assert rows(store, audits=True) == before_replay
    with closing(sqlite3.connect(store.database)) as connection:
        assert json.loads(connection.execute("SELECT snapshot FROM requirement_revisions WHERE revision_id=?", (old["revision_id"],)).fetchone()[0]) == old


@pytest.mark.parametrize("condition", ["sampling interval ideally <= 60 s", "if possible sampling interval <= 60 s",
                                       "sampling interval preferably <= 60 s", "sampling interval should <= 60 s",
                                       "尽可能采样间隔 <= 60 s", "最好采样间隔 <= 60 s", "如果可以采样间隔 <= 60 s",
                                       "建议采样间隔 <= 60 s", "不要求采样间隔 <= 60 s", "sampling interval not <= 60 s"])
def test_optional_conditional_or_negative_threshold_never_removes_must_blocker(case, condition):
    store, _original, _first_proposal, old, _added, proposal = case
    proposal["criterion_patches"][0]["pass_condition"] = condition
    result = execute(store, proposal)
    assert result["ok"] is True, result
    state = read(store)
    revision = state["current_revision"]
    saved = revision["acceptance_criteria"][0]
    assert saved["status"] == "unverifiable"
    assert state["readiness"]["unverifiable_must_requirements"] == [old["items"][0]["item_id"]]
    assert revision["items"][0]["acceptance_criterion_ids"] == [saved["criterion_id"]]
    assert saved["item_ids"] == [old["items"][0]["item_id"]]
    assert state["readiness"]["design_ready"] is False
    with closing(sqlite3.connect(store.database)) as connection:
        assert json.loads(connection.execute("SELECT snapshot FROM requirement_revisions WHERE revision_id=?", (old["revision_id"],)).fetchone()[0]) == old


def test_snapshot_reference_sets_are_canonical_even_when_reordered_after_readback(case):
    store, _original, _first_proposal, _first, _added, proposal = case
    first = execute(store, proposal)
    assert first["ok"] is True
    original = ingest(store, "second-item", "Also retain recordings for 30 days.")
    second = execute(store, {"input_id": original["input_id"], "expected_revision": first["current_revision_id"],
                             "item_patches": [{"operation": "add", "content": original["raw_text"], "category": "performance",
                                               "priority": "must", "status": "user_stated", "sources": [source(original)],
                                               "verification_method": "Inspect retention log"}]})
    assert second["ok"] is True
    item_ids = sorted(i["item_id"] for i in second["current_revision"]["items"])
    original = ingest(store, "shared-standard", "Define a shared criterion and clarify recording details.")
    patch = criterion(original, item_ids[0], pass_condition="recording duration >= 30 days")
    patch["item_ids"] = item_ids
    last = execute(store, {"input_id": original["input_id"], "expected_revision": second["current_revision_id"],
                           "criterion_patches": [patch],
                           "domain_suggestions": [{"domain_key": "temperature_logger", "sources": [source(original)]}],
                           "question_suggestions": [{"prompt": "What are the recording details?", "reason": "Details remain unspecified.",
                                                     "affected_item_ids": item_ids, "sources": [source(original)],
                                                     "expected_value_type": "text", "expected_unit": None,
                                                     "impact": ["retention", "sampling"]}]})
    assert last["ok"] is True
    revision = read(store)["current_revision"]
    inputs = {i["input_id"]: i for i in read(store)["inputs"]}
    reference_projection = content_projection(revision, inputs)
    reordered = copy.deepcopy(revision)
    assert any(len(i["acceptance_criterion_ids"]) == 2 for i in reordered["items"])
    for item in reordered["items"]:
        item["acceptance_criterion_ids"].reverse()
    for q in reordered["questions"]:
        q["affected_item_ids"].reverse()
        q["impact"].reverse()
    for c in reordered["acceptance_criteria"]:
        c["item_ids"].reverse()
    assert content_projection(reordered, inputs) == reference_projection
    # ID-reference arrays are sets; duplicate references also canonicalize,
    # unlike duplicate logical entity IDs which remain invalid.
    for item in reordered["items"]:
        item["acceptance_criterion_ids"] += item["acceptance_criterion_ids"]
    assert content_projection(reordered, inputs) == reference_projection
    scoped = copy.deepcopy(revision)
    scoped["domain_context"]["domains"][0]["scope_item_ids"] = item_ids
    scoped["items"][0]["impact_scope"] = ["recording", "retention"]
    scoped_projection = content_projection(scoped, inputs)
    scoped["domain_context"]["domains"][0]["scope_item_ids"].reverse()
    scoped["items"][0]["impact_scope"].reverse()
    assert content_projection(scoped, inputs) == scoped_projection
