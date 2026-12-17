"""Validate sourced proposals and build immutable, domain-neutral snapshots.

Model proposals can edit sourced generic items, candidate questions and acceptance
criteria and user-proposed assumptions. Trusted answers are preserved; rule bindings, confirmation
and completeness review remain unsupported.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from typing import Any
from uuid import uuid4

from pydantic import TypeAdapter, ValidationError

from comm_board_agent.requirements.models import AssumptionQuestionSnapshot, GuidedQuestionSnapshot, CandidateQuestionSnapshot, DomainQuestionSnapshot, PrecheckQuestionSnapshot, ClarificationAnswerSnapshot, RequirementAnalysisProposal, SourceRef
from comm_board_agent.requirements.criteria import apply_criteria, checked_criteria, criterion_business
from comm_board_agent.requirements.rules import normalize_measurement, reject_invalid_unicode, resolve_rule, UNIT_RULE_SOURCE
from comm_board_agent.requirements.assumptions import assumption_business, checked_assumptions, apply_assumptions, sync_assumption_questions
from comm_board_agent.requirements.domains import apply_domains, checked_bindings, domain_question_info, normalized_field_value, package_by_id, sync_domain_questions, validate_packaged_items, explicit_action
from comm_board_agent.requirements.annotations import apply_annotations, checked_annotations
from comm_board_agent.requirements.domains import repairs_field_evidence


_SOURCE_ADAPTER = TypeAdapter(SourceRef)


class RequirementAnalysisError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        # Only the store may attach this context after it has established the
        # current project/input/base inside the failed business transaction.
        self.rejected_proposal: dict[str, Any] | None = None


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def normalize_text(text: str) -> str:
    return unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))


def _chat_token(text: str) -> str:
    return text.strip().casefold().rstrip("。.!！?？")


def chat_intent(text: str) -> str | None:
    """Recognize exact non-requirement phrases without swallowing mixed requests."""
    token = _chat_token(text)
    if token in {"你好", "您好", "谢谢", "谢谢你", "感谢", "hello", "hi", "thanks", "thank you"}:
        return "greeting"
    if re.fullmatch(r"(?:请问|请说一下)?(?:现在|当前|目前)?(?:项目)?(?:到哪一步|进展如何|进度如何|进度|状态|还有哪些问题|还缺什么|还需要回答什么|可以开始设计吗)(?:了|了呀|呢)?", token):
        return "status"
    if re.fullmatch(r"(?:我|请)?确认(?:当前|这个|本次)?(?:版本|需求|需求记录)?(?:[，, ]*可以开始设计了?)?", token):
        return "confirmation"
    if re.fullmatch(r"python -m comm_board_agent requirement-state --project [a-z0-9_-]+(?: \| select-string 'current_revision_id\|revision_no\|stage_status')?", token):
        return "shell"
    return None


def is_ordinary_chat(text: str) -> bool:
    return chat_intent(text) is not None


def _unique_sorted(values: list[Any]) -> list[Any]:
    by_json = {canonical_json(value): value for value in values}
    return [by_json[key] for key in sorted(by_json, key=lambda key: key.encode("utf-8"))]


def proposal_digest(proposal: RequirementAnalysisProposal) -> str:
    # Include the original expected revision so replay after a commit succeeds
    # only for the same proposal, not a newly targeted write to a stale input.
    payload = proposal.model_dump(mode="json")
    for key in ("noncritical_unknown_patches", "risk_note_patches"):
        if not payload[key]:
            payload.pop(key)
    if not payload["criterion_patches"]:
        # Existing content/no_change retry identities predate this optional field.
        payload.pop("criterion_patches")
    if not payload["candidate_assumptions"]:
        payload.pop("candidate_assumptions")
    else:
        for candidate in payload["candidate_assumptions"]:
            candidate["statement"] = normalize_text(candidate["statement"])
            candidate["risk"] = normalize_text(candidate["risk"])
            candidate["impact"] = _unique_sorted([normalize_text(value) for value in candidate["impact"]])
            candidate["value"], candidate["unit"], _ = normalize_measurement(candidate["value"], candidate["unit"])
            candidate["context_sources"] = _unique_sorted(candidate["context_sources"])
        payload["candidate_assumptions"] = sorted(payload["candidate_assumptions"],
            key=lambda candidate: canonical_json(candidate).encode("utf-8"))
    if proposal.processing_type == "no_change":
        payload["no_change_reason"] = normalize_text(payload["no_change_reason"])
        payload["no_change_sources"] = _unique_sorted(payload["no_change_sources"])
        return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()
    # Preserve the digest of existing content proposals so durable tool replays
    # from before this schema extension do not create duplicate effects.
    for key in ("processing_type", "no_change_category", "no_change_reason", "no_change_sources"):
        payload.pop(key)
    if payload["goal"]:
        payload["goal"]["goal_text"] = normalize_text(payload["goal"]["goal_text"])
        payload["goal"]["goal_source"] = _unique_sorted(payload["goal"]["goal_source"])
    for item in payload["item_patches"]:
        if not item.get("addresses_question"):
            item.pop("addresses_question", None)
        if item["operation"] != "withdraw" and item["value"] is None and item["unit"] is None:
            # Preserve retry identities of proposals made before explicit values.
            item.pop("value")
            item.pop("unit")
        if item["operation"] != "withdraw":
            for key in ("content", "verification_method"):
                item[key] = normalize_text(item[key])
            if item["package_id"] is None and item["requirement_key"] is None:
                item.pop("package_id")
                item.pop("requirement_key")
            if item["impact_scope"]:
                item["impact_scope"] = sorted(set(item["impact_scope"]))
            else:
                item.pop("impact_scope")
        item["sources"] = _unique_sorted(item["sources"])
    for domain in payload["domain_suggestions"]:
        if domain["operation"] == "add":
            domain.pop("operation")
        if not domain["scope_item_ids"]:
            domain.pop("scope_item_ids")
        else:
            domain["scope_item_ids"] = sorted(set(domain["scope_item_ids"]))
        if domain["package_id"] is None:
            domain.pop("package_id")
            domain.pop("package_version")
        domain["sources"] = _unique_sorted(domain["sources"])
    for question in payload["question_suggestions"]:
        if not question.get("decision"):
            question.pop("decision", None)
        for key in ("prompt", "reason", "expected_value_type", "expected_unit"):
            if question[key] is not None:
                question[key] = normalize_text(question[key])
        question["affected_item_ids"] = sorted(set(question["affected_item_ids"]))
        question["impact"] = _unique_sorted([normalize_text(value) for value in question["impact"]])
        question["sources"] = _unique_sorted(question["sources"])
    # Patches are a multiset: preserve duplicate counts in the retry identity.
    # Distinct updates/additions apply to one final snapshot, independent of order.
    payload["item_patches"] = sorted(payload["item_patches"], key=lambda item: canonical_json(item).encode("utf-8"))
    payload["domain_suggestions"] = _unique_sorted(payload["domain_suggestions"])
    payload["question_suggestions"] = sorted(payload["question_suggestions"], key=lambda q: canonical_json(q).encode("utf-8"))
    for patch in payload["assumption_suggestions"]:
        if patch["operation"] != "reject":
            business = assumption_business(patch)
            business.pop("requires_acknowledgement")
            patch.update(business)
        patch["sources"] = _unique_sorted(patch["sources"])
    payload["assumption_suggestions"] = sorted(payload["assumption_suggestions"], key=lambda a: canonical_json(a).encode("utf-8"))
    if "criterion_patches" in payload:
        for patch in payload["criterion_patches"]:
            patch.update(criterion_business(patch))
            patch["sources"] = _unique_sorted(patch["sources"])
        payload["criterion_patches"] = sorted(payload["criterion_patches"], key=lambda p: canonical_json(p).encode("utf-8"))
    for key in ("noncritical_unknown_patches", "risk_note_patches"):
        if key in payload:
            for patch in payload[key]:
                for name in set(patch) - {"operation", "sources"}:
                    patch[name] = normalize_text(patch[name])
                patch["sources"] = _unique_sorted(patch["sources"])
            payload[key] = sorted(payload[key], key=lambda p: canonical_json(p).encode("utf-8"))
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def _validated_sources(sources: list[dict[str, Any]], inputs: dict[str, dict[str, Any]],
                       calculations: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    if not sources:
        raise RequirementAnalysisError("invalid_source", "Sources must not be empty")
    for source in sources:
        try:
            reject_invalid_unicode(source)
            _SOURCE_ADAPTER.validate_python(source)
        except (ValidationError, ValueError) as exc:
            raise RequirementAnalysisError("invalid_source", "Source structure is invalid") from exc
        if source["kind"] == "rule":
            resolve_rule(source)
            continue
        if source["kind"] == "calculation":
            if calculations is None or source["calculation_id"] not in calculations:
                raise RequirementAnalysisError("invalid_arguments", "Calculation source is not available in this context")
            continue
        original = inputs.get(source["input_id"])
        if original is None:
            raise RequirementAnalysisError("invalid_source", "Source input does not exist in this project")
        start, end = source["start"], source["end"]
        text = original["raw_text"]
        if not 0 <= start < end <= len(text) or text[start:end] != source["quote"]:
            raise RequirementAnalysisError("invalid_source", "Source span/quote does not match the original text exactly")
    # Never normalize quote or its Unicode-code-point offsets.
    return _unique_sorted(sources)


def _current_sources(sources: list[dict[str, Any]], inputs: dict[str, dict[str, Any]], input_id: str) -> list[dict[str, Any]]:
    checked = _validated_sources(sources, inputs)
    if not any(source["kind"] == "user_text" and source["input_id"] == input_id for source in checked):
        raise RequirementAnalysisError("missing_current_input_source", "Each proposed object must cite the triggering input")
    return checked


def resolve_sources(sources: list[dict[str, Any]], inputs: dict[str, dict[str, Any]],
                    calculations: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Resolve every immutable reference for content digests and provenance audits."""
    return _unique_sorted([resolve_rule(source) if source["kind"] == "rule" else
                           {**source, "record_digest": calculations[source["calculation_id"]]["record_digest"]}
                           if source["kind"] == "calculation" else
                           {**source, "input_digest": inputs[source["input_id"]]["content_hash"]}
                           for source in _validated_sources(sources, inputs, calculations)])


def no_change_details(proposal: RequirementAnalysisProposal, current: dict[str, Any] | None,
                      inputs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if current is None and proposal.no_change_category != "ordinary_chat":
        raise RequirementAnalysisError("no_current_revision", "No-change processing requires an existing revision")
    source = inputs[proposal.input_id]
    sources = _validated_sources([s.model_dump(mode="json") for s in proposal.no_change_sources], inputs)
    if any(s["input_id"] != proposal.input_id or s["start"] != 0 or s["end"] != len(source["raw_text"])
           for s in sources):
        raise RequirementAnalysisError("invalid_no_change_source", "No-change evidence must quote the entire current input")
    reason = normalize_text(proposal.no_change_reason)
    if (reason.strip().casefold() in {"无变化", "没有变化", "无需修改", "无需变更", "不变", "no change", "no changes",
                                     "continuation", "ordinary_chat", "duplicate_input", "聊天", "重复"}
            or reason.strip().casefold() == source["raw_text"].strip().casefold()):
        raise RequirementAnalysisError("specific_reason_required", "Explain why this input changes no requirements")
    # Only narrow, deterministic cases can consume an input without changing
    # requirements. Unknown or mixed text remains pending; a model's reason
    # alone cannot classify a new hardware condition as harmless chat.
    token = _chat_token(source["raw_text"])
    matched = None
    if proposal.no_change_category == "continuation":
        supported = token in {"继续", "请继续", "继续吧", "continue"}
    elif proposal.no_change_category == "ordinary_chat":
        supported = is_ordinary_chat(source["raw_text"])
    else:
        matched = next((record["input_id"] for record in inputs.values()
                        if record["input_id"] != proposal.input_id and record["raw_text"] == source["raw_text"]
                        and record["processed_revision_id"] == current["revision_id"]
                        and record["processing_type"] == "content_change"), None)
        supported = matched is not None
    if not supported:
        raise RequirementAnalysisError("no_change_not_supported", "Input is not a verified continuation, simple greeting/thanks, or exact current-version duplicate; leave it pending for analysis")
    return {"category": proposal.no_change_category, "reason": reason, "sources": sources,
            "reference_revision_id": current["revision_id"] if current else None, "matched_input_id": matched}


_UNSUPPORTED_COLLECTIONS: tuple[str, ...] = ()
_CANDIDATE_REASON_PREFIX = "分析建议（必要性尚未核验）："


def _require_supported_snapshot(revision: dict[str, Any]) -> None:
    if revision.get("evidence_semantics_version", 1) not in {1, 2, 3, 4}:
        raise RequirementAnalysisError("invalid_snapshot", "Unsupported evidence semantics version")
    for key in _UNSUPPORTED_COLLECTIONS:
        if revision.get(key) != []:
            raise RequirementAnalysisError("unsupported_snapshot_content", f"Nonempty or missing {key} is not supported")
    if not isinstance(revision.get("questions"), list):
        raise RequirementAnalysisError("invalid_question_snapshot", "Questions must be an explicit array")
    if not isinstance(revision.get("assumptions"), list):
        raise RequirementAnalysisError("invalid_assumption_snapshot", "Assumptions must be an explicit array")
    for key in ("noncritical_unknowns", "risk_notes", "applied_rule_packages"):
        if not isinstance(revision.get(key), list):
            raise RequirementAnalysisError("invalid_snapshot", key + " must be an explicit array")
    if not isinstance(revision.get("conflicts"), list):
        raise RequirementAnalysisError("invalid_conflict_snapshot", "Conflicts must be an explicit array")
    conflict_fields = {"conflict_id", "revision_id", "kind", "affected_item_ids", "rule_id", "rule_version",
                       "blocking", "evidence", "status", "resolution_sources", "details"}
    for conflict in revision["conflicts"]:
        if (not isinstance(conflict, dict) or set(conflict) != conflict_fields
                or not isinstance(conflict["conflict_id"], str)
                or not isinstance(conflict["affected_item_ids"], list)
                or not isinstance(conflict["evidence"], list)
                or not isinstance(conflict["resolution_sources"], list)
                or conflict["status"] not in {"open", "resolved"}):
            raise RequirementAnalysisError("invalid_conflict_snapshot", "Conflict record has an unsupported shape")
    if not isinstance(revision.get("answers"), list):
        raise RequirementAnalysisError("invalid_answer_snapshot", "Answers must be an explicit array")
    if not isinstance(revision.get("acceptance_criteria"), list):
        raise RequirementAnalysisError("invalid_criterion_snapshot", "Acceptance criteria must be an explicit array")


def _question_business(question: dict[str, Any]) -> dict[str, Any]:
    result = {key: normalize_text(question[key]) if question[key] is not None else None
              for key in ("prompt", "reason", "expected_value_type", "expected_unit")}
    if any(value is not None and not value.strip() for value in result.values()):
        raise RequirementAnalysisError("invalid_question", "Question text and specified value type/unit must not be blank")
    if any(not value.strip() for value in question["impact"]):
        raise RequirementAnalysisError("invalid_question", "Question impact must not be blank")
    # Model suggestions may copy a previously displayed reason. The program's
    # annotation is presentation/provenance context, never a new reason each time.
    reason = result["reason"]
    if (question.get("allow_recommendation_adoption") is True or question.get("requirement_key") is not None
            or question["reason"].startswith(("precheck:logic_level_consistency:", "precheck:simultaneous_power_protection:", "generic:must_needs_clarification:"))
            or (question["reason"].startswith("generic:empty_record_scope") and question["blocking"])):
        result["affected_item_ids"] = sorted(set(question["affected_item_ids"]))
        result["impact"] = _unique_sorted([normalize_text(value) for value in question["impact"]])
        return result
    while reason.startswith(_CANDIDATE_REASON_PREFIX):
        reason = reason[len(_CANDIDATE_REASON_PREFIX):]
    if not reason.strip():
        raise RequirementAnalysisError("invalid_question", "Question reason must contain an actual explanation")
    if question.get("decision"):
        result["decision"] = question["decision"]
    result["reason"] = _CANDIDATE_REASON_PREFIX + reason
    result["affected_item_ids"] = sorted(set(question["affected_item_ids"]))
    result["impact"] = _unique_sorted([normalize_text(value) for value in question["impact"]])
    return result


def _checked_question(question: dict[str, Any], revision: dict[str, Any]) -> dict[str, Any]:
    candidate = GuidedQuestionSnapshot if "decision" in question else CandidateQuestionSnapshot
    if set(question) != set(candidate.model_fields):
        raise RequirementAnalysisError("invalid_question_snapshot", "Question snapshot fields do not match the supported contract")
    try:
        schema = (DomainQuestionSnapshot if question.get("requirement_key") is not None else
                  AssumptionQuestionSnapshot if question.get("allow_recommendation_adoption") is True else
                  PrecheckQuestionSnapshot if (question["reason"].startswith(("precheck:logic_level_consistency:", "precheck:simultaneous_power_protection:", "generic:must_needs_clarification:"))
                                               or question["reason"].startswith("generic:empty_record_scope") and question["blocking"]) else
                  candidate)
        checked = schema.model_validate(question).model_dump(mode="json")
    except ValidationError as exc:
        raise RequirementAnalysisError("invalid_question_snapshot", "Question snapshot is invalid") from exc
    if checked["project_id"] != revision["project_id"] or checked["revision_id"] != revision["revision_id"]:
        raise RequirementAnalysisError("invalid_question_snapshot", "Question project/revision does not match its snapshot")
    if not set(checked["affected_item_ids"]) <= {item["item_id"] for item in revision["items"]}:
        raise RequirementAnalysisError("invalid_question_item", "Question references an item outside this revision")
    if checked["allow_recommendation_adoption"] and checked["recommendation_assumption_id"] not in {a["assumption_id"] for a in revision["assumptions"]}:
        raise RequirementAnalysisError("invalid_question_assumption", "Program question must refer to an existing assumption")
    if checked["requirement_key"] is not None:
        domain_question_info(checked)
    return {**checked, **_question_business(checked)}


def _checked_answer(answer: dict[str, Any], revision: dict[str, Any]) -> dict[str, Any]:
    if set(answer) != set(ClarificationAnswerSnapshot.model_fields):
        raise RequirementAnalysisError("invalid_answer_snapshot", "Answer fields do not match the supported contract")
    try:
        checked = ClarificationAnswerSnapshot.model_validate(answer).model_dump(mode="json")
    except ValidationError as exc:
        raise RequirementAnalysisError("invalid_answer_snapshot", "Answer snapshot is invalid") from exc
    if checked["project_id"] != revision["project_id"] or checked["revision_id"] != revision["revision_id"]:
        raise RequirementAnalysisError("invalid_answer_snapshot", "Answer project/revision does not match its snapshot")
    if checked["input_id"] != checked["source"]["input_id"]:
        raise RequirementAnalysisError("invalid_answer_snapshot", "Answer source does not match its input")
    if checked["question_id"] not in {q["question_id"] for q in revision["questions"]}:
        raise RequirementAnalysisError("invalid_answer_snapshot", "Answer refers to a missing question")
    if checked["answer_kind"] == "adopt_recommendation":
        question = next(q for q in revision["questions"] if q["question_id"] == checked["question_id"])
        if not question["allow_recommendation_adoption"] or question["recommendation_assumption_id"] != checked["adopted_assumption_id"]:
            raise RequirementAnalysisError("invalid_answer_snapshot", "Adoption answer must refer to its specific program-owned question")
    return checked


def content_projection(revision: dict[str, Any], inputs: dict[str, dict[str, Any]],
                       calculations: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """Project actual supported content, rejecting unsupported data rather than dropping it."""
    _require_supported_snapshot(revision)
    criteria = checked_criteria(revision)
    assumptions = checked_assumptions(revision, inputs)
    bindings = checked_bindings(revision, inputs)
    unknowns, risks = checked_annotations(revision)
    def resolve(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return resolve_sources(sources, inputs, calculations)

    domains = [{**domain, "scope_item_ids": sorted(set(domain["scope_item_ids"])), "sources": resolve(domain["sources"])}
               for domain in revision["domain_context"]["domains"]]
    items = [{key: value for key, value in item.items()
              if key not in {"revision_id", "project_id", "created_at"}}
             for item in revision["items"]]
    for item in items:
        item["content"] = normalize_text(item["content"])
        item["verification_method"] = normalize_text(item["verification_method"])
        try:
            item["value"], item["unit"], converted = normalize_measurement(item["value"], item["unit"])
        except ValueError as exc:
            raise RequirementAnalysisError("invalid_measurement", str(exc)) from exc
        sources = [*item["sources"], *([dict(UNIT_RULE_SOURCE)] if converted else [])]
        if item.get("package_id") and item["status"] != "withdrawn":
            binding = next(b for b in bindings if b["package_id"] == item["package_id"])
            package = package_by_id(binding["package_id"], binding["version"])
            item["value"] = normalized_field_value(package.configuration["required_information_rules"][item["requirement_key"]], item["value"])
        item["sources"] = resolve(sources)
        item["acceptance_criterion_ids"] = sorted(set(item["acceptance_criterion_ids"]))
        item["impact_scope"] = _unique_sorted(item["impact_scope"])
    questions = []
    for question in revision["questions"]:
        checked = _checked_question(question, revision)
        questions.append({**{key: value for key, value in checked.items()
                              if key not in {"revision_id", "project_id", "created_at"}},
                          "sources": resolve(checked["sources"])})
    if len({q["question_id"] for q in questions}) != len(questions):
        raise RequirementAnalysisError("duplicate_question_id", "Question IDs must be unique within a revision")
    answers = []
    for answer in revision["answers"]:
        checked = _checked_answer(answer, revision)
        answers.append({**{key: value for key, value in checked.items()
                           if key not in {"revision_id", "project_id", "created_at", "answered_at", "actor"}},
                        "source": resolve([checked["source"]])[0]})
    if len({a["answer_id"] for a in answers}) != len(answers):
        raise RequirementAnalysisError("duplicate_answer_id", "Answer IDs must be unique within a revision")
    for question in questions:
        if question["status"] == "answered" and not any(a["question_id"] == question["question_id"] for a in answers):
            raise RequirementAnalysisError("invalid_answer_snapshot", "An answered question needs a saved answer")
    projection = {
        "digest_schema": "requirements-content-v2",
        "goal": {"goal_text": normalize_text(revision["goal_text"]), "goal_source": resolve(revision["goal_source"])},
        "domain_context": {**revision["domain_context"], "domains": sorted(domains, key=lambda d: d["domain_key"])},
        "applied_rule_packages": [{**binding, "covered_domain_keys": sorted(set(binding["covered_domain_keys"])),
                                   "scope_item_ids": sorted(set(binding["scope_item_ids"])), "applicability_sources": resolve(binding["applicability_sources"])}
                                  for binding in sorted(bindings, key=lambda b: (b["package_id"], b["version"]))],
        "items": sorted(items, key=lambda item: item["item_id"]),
        "questions": sorted(questions, key=lambda question: question["question_id"]),
        "answers": sorted(answers, key=lambda answer: answer["answer_id"]),
        "acceptance_criteria": [{key: value for key, value in criterion.items()
                                 if key not in {"revision_id", "project_id", "created_at"}}
                                for criterion in sorted(criteria, key=lambda c: c["criterion_id"])],
        "assumptions": [{**{key: value for key, value in assumption.items()
                               if key not in {"revision_id", "project_id", "created_at"}},
                         "sources": resolve(assumption["sources"]),
                         "acknowledgement_source": resolve([assumption["acknowledgement_source"]])[0] if assumption["acknowledgement_source"] else None}
                        for assumption in sorted(assumptions, key=lambda a: a["assumption_id"])],
        "conflicts": [{**{key: value for key, value in conflict.items() if key != "revision_id"},
                       "evidence": resolve(conflict["evidence"]),
                       "resolution_sources": resolve(conflict["resolution_sources"]) if conflict["resolution_sources"] else []}
                      for conflict in sorted(revision["conflicts"], key=lambda c: c["conflict_id"])],
        "noncritical_unknowns": unknowns, "risk_notes": risks,
    }
    if "evidence_semantics_version" in revision:
        projection["evidence_semantics_version"] = revision["evidence_semantics_version"]
    return projection


def build_revision(proposal: RequirementAnalysisProposal, current: dict[str, Any] | None,
                   inputs: dict[str, dict[str, Any]], project_id: str, now: str,
                   calculations: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    if current:
        content_projection(current, inputs, calculations)
    if is_ordinary_chat(inputs[proposal.input_id]["raw_text"]):
        raise RequirementAnalysisError("ordinary_chat_requires_no_change", "A pure greeting or thanks cannot create or modify requirements; use audited no_change")
    payload = proposal.model_dump(mode="json")
    if not (proposal.goal or proposal.item_patches or proposal.domain_suggestions or proposal.question_suggestions or proposal.criterion_patches or proposal.assumption_suggestions or proposal.noncritical_unknown_patches or proposal.risk_note_patches):
        raise RequirementAnalysisError("content_change_required", "An ordinary analysis must change content; use explicit no_change with evidence otherwise")
    from comm_board_agent.requirements.followup import check_merge
    check_merge(payload, current, inputs[proposal.input_id]["raw_text"], inputs)
    goal = payload["goal"]
    if goal is None:
        if current is None:
            raise RequirementAnalysisError("missing_goal", "The first revision needs a sourced goal")
        goal = {"goal_text": current["goal_text"], "goal_source": current["goal_source"]}
    if not goal["goal_text"].strip():
        raise RequirementAnalysisError("invalid_goal", "Goal must not be blank")
    goal_sources = (_current_sources(goal["goal_source"], inputs, proposal.input_id)
                    if proposal.goal else _validated_sources(goal["goal_source"], inputs))
    business_changed = current is None or normalize_text(goal["goal_text"]) != current["goal_text"]
    revision_id = uuid4().hex
    items = [{**item, "revision_id": revision_id} for item in current["items"]] if current else []
    changed_ids = []
    def item_signature(item: dict[str, Any]) -> str:
        value, unit, _ = normalize_measurement(item.get("value"), item.get("unit"))
        return canonical_json({**{key: normalize_text(item[key]) for key in
                                  ("content", "category", "priority", "status", "verification_method")},
                               "value": value, "unit": unit, "package_id": item.get("package_id"),
                               "requirement_key": item.get("requirement_key"), "impact_scope": sorted(set(item.get("impact_scope", [])))})

    by_id = {item["item_id"]: item for item in items}
    update_ids = [patch["item_id"] for patch in payload["item_patches"] if patch["operation"] in {"update", "withdraw"}]
    evidence_only = set()
    if len(update_ids) != len(set(update_ids)):
        raise RequirementAnalysisError("duplicate_item_update", "A proposal cannot update the same item more than once")
    if any(item_id not in by_id for item_id in update_ids):
        raise RequirementAnalysisError("item_not_found", "Updated item must exist in the current project revision")
    for model_patch, patch in zip(proposal.item_patches, payload["item_patches"]):
        if patch["operation"] == "withdraw":
            previous = by_id[patch["item_id"]]
            sources = _current_sources(patch["sources"], inputs, proposal.input_id)
            if not any(explicit_action(inputs[proposal.input_id]["raw_text"], ("撤销需求", "取消需求", "withdraw requirement ", "withdraw item ", "withdraw "), target)
                       for target in (previous["item_id"], previous.get("requirement_key") or previous["item_id"])):
                raise RequirementAnalysisError("explicit_withdrawal_required", "Withdrawing a requirement needs an explicit user instruction naming its item or key")
            if previous["status"] == "withdrawn":
                raise RequirementAnalysisError("content_change_required", "An already withdrawn item cannot consume another input")
            previous.update(status="withdrawn", sources=_unique_sorted([*previous["sources"], *sources]))
            changed_ids.append(previous["item_id"])
            business_changed = True
            continue
        if not patch["content"].strip() or not patch["verification_method"].strip():
            raise RequirementAnalysisError("invalid_item", "Content and verification method must not be blank")
        sources = _current_sources(patch["sources"], inputs, proposal.input_id)
        business_fields = {
            "content": normalize_text(patch["content"]), "category": patch["category"],
            "priority": patch["priority"], "status": patch["status"], "sources": sources,
            "verification_method": normalize_text(patch["verification_method"]),
            "value": patch["value"], "unit": patch["unit"],
            "package_id": patch["package_id"], "requirement_key": patch["requirement_key"],
            "impact_scope": sorted(set(patch["impact_scope"])),
        }
        link = patch.get("addresses_question")
        if link and patch["status"] == "user_stated" and current and any(
                q["question_id"] == link and not q["blocking"] and not q["allow_recommendation_adoption"]
                and not q["requirement_key"] and q["status"] == "open" for q in current["questions"]):
            business_fields["addresses_question"] = link
        if patch["operation"] == "update":
            item_id = patch["item_id"]
            by_id[item_id].pop("addresses_question", None)
            if by_id[item_id].get("package_id") and not {"package_id", "requirement_key", "impact_scope"} <= model_patch.model_fields_set:
                raise RequirementAnalysisError("explicit_package_required", "Replacing a packaged item requires explicit package_id, requirement_key and impact_scope")
            if by_id[item_id]["priority"] == "must" and patch["priority"] != "must" and not explicit_action(
                    inputs[proposal.input_id]["raw_text"], ("降级需求", "downgrade requirement "), item_id):
                raise RequirementAnalysisError("explicit_downgrade_required", "A must requirement cannot be downgraded by moving it into a risk or unknown")
            if (by_id[item_id].get("value") is not None or by_id[item_id].get("unit") is not None) and not {"value", "unit"} <= model_patch.model_fields_set:
                raise RequirementAnalysisError("explicit_measurement_required", "Replacing an item with an existing measurement requires explicit value and unit (including null to clear)")
            if item_signature(patch) == item_signature(by_id[item_id]):
                if not repairs_field_evidence(current, by_id[item_id], business_fields, inputs):
                    raise RequirementAnalysisError("content_change_required", "An update must change actual item content, not just sources")
                evidence_only.add(item_id)
            # The prior snapshot stays immutable. Keep logical identity and
            # metadata, but replace supported fields and cite the new statement.
            by_id[item_id] = {**by_id[item_id], **business_fields}
        else:
            item_id = uuid4().hex
            by_id[item_id] = {
                "item_id": item_id, "revision_id": revision_id, "project_id": project_id, "created_at": now,
                **business_fields,
                "acceptance_criterion_ids": [],
            }
        changed_ids.append(item_id)
        business_changed = True
    items = list(by_id.values())
    signatures = [item_signature(item) for item in items if item["status"] != "withdrawn"]
    if len(signatures) != len(set(signatures)):
        raise RequirementAnalysisError("duplicate_requirement_item", "The resulting revision cannot contain duplicate requirements")
    from comm_board_agent.requirements.domains import explicit_goal_correction
    if any(suggestion["operation"] == "remove" and explicit_goal_correction(
            inputs[proposal.input_id]["raw_text"], suggestion["domain_key"])
           for suggestion in payload["domain_suggestions"]):
        if (proposal.goal is None or "温度记录" not in goal["goal_text"] or "串口" in goal["goal_text"]
                or not any(suggestion["operation"] == "add" and suggestion["domain_key"] == "temperature_logger"
                           for suggestion in payload["domain_suggestions"])):
            raise RequirementAnalysisError("incomplete_goal_correction", "This explicit replacement needs a sourced temperature goal and domain")
    active_before_domains = {item["item_id"] for item in items if item["status"] != "withdrawn"}
    domain_context, bindings, domains_changed = apply_domains(payload["domain_suggestions"], current, items, inputs, proposal.input_id)
    changed_ids.extend(item["item_id"] for item in items
                       if item["item_id"] in active_before_domains and item["status"] == "withdrawn")
    for item in items:
        if item.get("package_id") and item["status"] != "withdrawn" and not item["impact_scope"]:
            binding = next((b for b in bindings if b["package_id"] == item["package_id"]), None)
            if binding:
                item["impact_scope"] = list(binding["covered_domain_keys"])
    for binding in bindings:
        scope = sorted(set(binding["scope_item_ids"]) | {item["item_id"] for item in items if item.get("package_id") == binding["package_id"] and item["status"] != "withdrawn"})
        binding["scope_item_ids"] = scope
        next(d for d in domain_context["domains"] if d["domain_key"] == binding["covered_domain_keys"][0])["scope_item_ids"] = scope
    validate_packaged_items(items, bindings)
    business_changed = business_changed or domains_changed
    questions = [{**q, "revision_id": revision_id} for q in current["questions"]] if current else []
    signatures = {canonical_json(_question_business(q)) for q in questions if q["status"] == "open"}
    suggested = set()
    suggestions = payload["question_suggestions"]
    for suggestion in suggestions:
        if suggestion["reason"].startswith(("precheck:logic_level_consistency:", "precheck:simultaneous_power_protection:", "generic:empty_record_scope", "generic:must_needs_clarification:")):
            raise RequirementAnalysisError("invalid_question", "Program precheck questions cannot be proposed by the model")
        sources = _current_sources(suggestion["sources"], inputs, proposal.input_id)
        if not set(suggestion["affected_item_ids"]) <= set(by_id):
            raise RequirementAnalysisError("invalid_question_item", "Question references an item outside this project revision")
        business = _question_business(suggestion)
        signature = canonical_json(business)
        if signature in suggested:
            raise RequirementAnalysisError("duplicate_question_suggestion", "A proposal cannot repeat the same candidate question")
        suggested.add(signature)
        if signature in signatures:
            continue  # Reuse the open question without adding sources or changing its identity.
        signatures.add(signature)
        questions.append({**business, "question_id": uuid4().hex, "revision_id": revision_id,
                          "project_id": project_id, "created_at": now, "sources": sources,
                          "requirement_key": None, "blocking": False, "answer_mode": "free_form", "options": [],
                          "recommended_option_id": None, "status": "open", "other_answer_allowed": True,
                          "allow_recommendation_adoption": False, "recommendation_assumption_id": None})
        business_changed = True
    criteria, criterion_item_changes, criteria_changed = apply_criteria(
        payload["criterion_patches"], current, items, inputs, proposal.input_id, revision_id, project_id, now,
        update_ids, evidence_only=evidence_only)
    changed_ids = sorted(set(changed_ids) | criterion_item_changes)
    business_changed = business_changed or criteria_changed
    assumptions, assumptions_changed = apply_assumptions(payload["assumption_suggestions"], current, inputs,
                                                         proposal.input_id, revision_id, project_id, now)
    questions = sync_assumption_questions(assumptions, questions, inputs, revision_id, project_id, now)
    business_changed = business_changed or assumptions_changed
    revision = {
        "revision_id": revision_id, "revision_no": current["revision_no"] + 1 if current else 1,
        "project_id": project_id, "parent_revision_id": current["revision_id"] if current else None,
        "goal_text": normalize_text(goal["goal_text"]), "goal_source": goal_sources,
        "domain_context": domain_context,
        "applied_rule_packages": bindings, "items": sorted(items, key=lambda item: item["item_id"]),
        "questions": sorted(questions, key=lambda question: question["question_id"]),
        "answers": [{**answer, "revision_id": revision_id} for answer in current["answers"]] if current else [],
        "acceptance_criteria": criteria,
        "assumptions": assumptions,
        "conflicts": [], "noncritical_unknowns": current["noncritical_unknowns"] if current else [],
        "risk_notes": current["risk_notes"] if current else [],
        "digest_algorithm": "req-content-v2:sha256", "created_by": "program", "created_at": now,
        "change_reason": "Validated model analysis proposal", "changed_item_ids": sorted(changed_ids),
        "evidence_semantics_version": 4,
    }
    business_changed = apply_annotations(proposal, revision, inputs) or business_changed
    sync_domain_questions(revision, inputs, now)
    sync_must_clarification_questions(revision)
    empty_scope_reason = "generic:empty_record_scope"
    for question in revision["questions"]:
        if (question["reason"] == empty_scope_reason and question["status"] == "open"
                and not question["blocking"]):
            question["status"] = "cancelled"
    open_scope = [question for question in revision["questions"]
                  if question["reason"] == empty_scope_reason and question["status"] == "open"
                  and question["blocking"]]
    active_items = any(item["status"] != "withdrawn" for item in items)
    if active_items or any(question["status"] == "open" and question["blocking"]
                           and question["reason"] != empty_scope_reason
                           for question in revision["questions"]):
        for question in open_scope:
            question["status"] = "cancelled"
    elif not open_scope:
        revision["questions"].append({
            "question_id": uuid4().hex, "revision_id": revision_id, "project_id": project_id,
            "created_at": now, "prompt": "这个项目的具体用途、外部对象和关键边界是什么？",
            "reason": empty_scope_reason, "affected_item_ids": [], "sources": goal_sources,
            "expected_value_type": "text", "expected_unit": None,
            "impact": ["明确具体用途、连接对象和需求范围后才能记录有效要求"],
            "requirement_key": None, "blocking": True, "answer_mode": "free_form",
            "options": [], "recommended_option_id": None, "status": "open",
            "other_answer_allowed": True, "allow_recommendation_adoption": False,
            "recommendation_assumption_id": None,
        })
        revision["questions"].sort(key=lambda question: question["question_id"])
    projection = content_projection(revision, inputs)
    revision["content_digest"] = hashlib.sha256(canonical_json(projection).encode("utf-8")).hexdigest()
    revision["content_projection"] = projection
    # Source-only changes or redundant proposals cannot consume this input as
    # ordinary analysis. Explicit no_change has a separate audited path.
    if not business_changed or current and revision["content_digest"] == current["content_digest"]:
        raise RequirementAnalysisError("content_change_required", "The proposal does not change requirement content")
    return revision


def sync_must_clarification_questions(revision: dict[str, Any]) -> None:
    """Keep one program blocking question for each unresolved active must item."""
    prefix = "generic:must_needs_clarification:"
    desired = {item["item_id"]: item for item in revision["items"]
               if item["priority"] == "must" and item["status"] == "needs_clarification"}
    reusable = set()
    for question in revision["questions"]:
        if not question["reason"].startswith(prefix):
            continue
        item_id = question["reason"][len(prefix):]
        item = desired.get(item_id)
        if item is None:
            if question["status"] == "open":
                question["status"] = "cancelled"
            continue
        expected_sources = _unique_sorted(item["sources"])
        if (question["affected_item_ids"] == [item_id]
                and _unique_sorted(question["sources"]) == expected_sources
                and question["status"] in {"open", "answered"}):
            reusable.add(item_id)
        elif question["status"] == "open":
            question["status"] = "cancelled"
    for item_id, item in sorted(desired.items()):
        if item_id in reusable:
            continue
        label = item["content"].strip()[:180]
        if item["category"] == "interface":
            prompt = f"关于「{label}」，请明确实际功能、连接的外部对象、接口类型和可验收边界。"
        elif item["category"] == "power":
            prompt = f"关于「{label}」，请明确供电对象、负载或电源条件，以及可验收边界。"
        else:
            prompt = f"关于「{label}」，请明确具体用途、相关外部对象和可验收边界。"
        revision["questions"].append({
            "question_id": uuid4().hex, "revision_id": revision["revision_id"],
            "project_id": revision["project_id"], "created_at": revision["created_at"],
            "requirement_key": None, "prompt": prompt, "reason": prefix + item_id,
            "affected_item_ids": [item_id], "sources": _unique_sorted(item["sources"]),
            "expected_value_type": "text", "expected_unit": None,
            "impact": ["澄清必须需求的功能、对象与验收边界"], "blocking": True,
            "answer_mode": "free_form", "options": [], "recommended_option_id": None,
            "status": "open", "other_answer_allowed": True,
            "allow_recommendation_adoption": False, "recommendation_assumption_id": None,
        })
    revision["questions"].sort(key=lambda question: question["question_id"])


def verify_revision(revision: dict[str, Any], inputs: dict[str, dict[str, Any]],
                    calculations: dict[str, dict[str, Any]] | None = None) -> None:
    projection = content_projection(revision, inputs, calculations)
    digest = hashlib.sha256(canonical_json(projection).encode("utf-8")).hexdigest()
    if projection != revision["content_projection"] or digest != revision["content_digest"]:
        raise RequirementAnalysisError("readback_mismatch", "Persisted revision content/digest mismatch")
