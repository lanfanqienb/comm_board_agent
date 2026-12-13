"""Conservative user-proposed assumptions and program-owned adoption questions."""

from __future__ import annotations

import hashlib
import re
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from comm_board_agent.requirements.models import AssumptionSnapshot
from comm_board_agent.requirements.rules import ASSUMPTION_RULE_SOURCE


def assumption_business(record: dict[str, Any]) -> dict[str, Any]:
    from comm_board_agent.requirements.analysis import RequirementAnalysisError, normalize_text, _unique_sorted
    result = {key: normalize_text(record[key]) for key in ("statement", "risk")}
    impact = [normalize_text(value) for value in record["impact"]]
    if not all(value.strip() for value in (*result.values(), *impact)) or not impact:
        raise RequirementAnalysisError("invalid_assumption", "Statement, impact and risk must be nonblank")
    return {**result, "sources": _unique_sorted(record["sources"]), "impact": _unique_sorted(impact),
            "requires_acknowledgement": True}


def assumption_digest(record: dict[str, Any], inputs: dict[str, dict[str, Any]]) -> str:
    from comm_board_agent.requirements.analysis import canonical_json, resolve_sources
    business = assumption_business(record)
    business["sources"] = resolve_sources(business["sources"], inputs)
    return hashlib.sha256(canonical_json(business).encode("utf-8")).hexdigest()


def checked_assumptions(revision: dict[str, Any], inputs: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    from comm_board_agent.requirements.analysis import RequirementAnalysisError, _validated_sources
    results = []
    answers = {answer["answer_id"]: answer for answer in revision["answers"]
               if isinstance(answer, dict) and "answer_id" in answer}
    for record in revision["assumptions"]:
        try:
            if set(record) != set(AssumptionSnapshot.model_fields):
                raise ValueError("Unexpected assumption fields")
            assumption = AssumptionSnapshot.model_validate(record).model_dump(mode="json")
        except (ValidationError, ValueError, TypeError) as exc:
            raise RequirementAnalysisError("invalid_assumption_snapshot", "Assumption snapshot structure is invalid") from exc
        if assumption["project_id"] != revision["project_id"] or assumption["revision_id"] != revision["revision_id"]:
            raise RequirementAnalysisError("invalid_assumption_snapshot", "Assumption belongs to a different project/revision")
        assumption.update(assumption_business(assumption))
        sources = _validated_sources(assumption["sources"], inputs)
        if dict(ASSUMPTION_RULE_SOURCE) not in sources or not any(source["kind"] == "user_text" for source in sources):
            raise RequirementAnalysisError("invalid_assumption_snapshot", "User assumption must retain its actual user source and rule")
        ack_fields = [assumption[key] for key in ("acknowledgement_answer_id", "acknowledgement_source", "acknowledged_statement_digest")]
        if any(value is not None for value in ack_fields):
            answer = answers.get(assumption["acknowledgement_answer_id"])
            if (not all(value is not None for value in ack_fields) or assumption["status"] != "active"
                    or assumption["acknowledged_statement_digest"] != assumption_digest(assumption, inputs)
                    or answer is None or answer["answer_kind"] != "adopt_recommendation"
                    or answer["adopted_assumption_id"] != assumption["assumption_id"]
                    or answer["source"] != assumption["acknowledgement_source"]):
                raise RequirementAnalysisError("invalid_assumption_acknowledgement", "Acceptance must bind this assumption's exact content and trusted answer")
            _validated_sources([assumption["acknowledgement_source"]], inputs)
        results.append(assumption)
    if len({a["assumption_id"] for a in results}) != len(results):
        raise RequirementAnalysisError("duplicate_assumption_id", "Assumption IDs must be unique")
    return results


def _clear_ack(assumption: dict[str, Any]) -> None:
    assumption.update(acknowledgement_answer_id=None, acknowledgement_source=None, acknowledged_statement_digest=None)


def _explicit_boundary_source(source: dict[str, Any], raw_text: str, statement: str) -> bool:
    """Recognize a narrow affirmative boundary, including its surrounding clause.

    Matching the quote alone is insufficient: a cropped quote can omit a user's
    negation or question. Unknown phrasing stays pending rather than being guessed.
    """
    from comm_board_agent.requirements.analysis import normalize_text
    if normalize_text(source["quote"]) != statement:
        return False
    marker = (any(token in statement for token in ("假设", "设计边界", "设计上限", "暂按", "暂定", "先按"))
              or re.search(r"\b(?:assume|assumption)\b|\bdesign (?:limit|boundary)\b", statement, re.I))
    if not marker:
        return False
    start, end = source["start"], source["end"]
    delimiters = ".!?。！？；;\n"
    left = max(raw_text.rfind(separator, 0, start) + 1 for separator in delimiters)
    right = min((position + 1 for separator in delimiters
                 if (position := raw_text.find(separator, end)) >= 0), default=len(raw_text))
    context = raw_text[left:right]
    if any(token in context for token in ("不要", "不应", "不得", "不接受", "不允许", "不是", "是否", "要不要", "能否", "？", "?")):
        return False
    if re.search(r"\b(?:not|never|don't|cannot|can't)\b", context, re.I):
        return False
    if re.match(r"\s*(?:is|are|should|would|could|can|shall|whether)\b", context, re.I):
        return False
    return True


def apply_assumptions(patches: list[dict[str, Any]], current: dict[str, Any] | None,
                      inputs: dict[str, dict[str, Any]], input_id: str, revision_id: str,
                      project_id: str, now: str) -> tuple[list[dict[str, Any]], bool]:
    from comm_board_agent.requirements.analysis import (
        RequirementAnalysisError, canonical_json, _current_sources, _unique_sorted,
    )
    by_id = {a["assumption_id"]: {**a, "revision_id": revision_id} for a in current["assumptions"]} if current else {}
    touched = [patch["assumption_id"] for patch in patches if patch["operation"] != "add"]
    if len(touched) != len(set(touched)):
        raise RequirementAnalysisError("duplicate_assumption_update", "Only one operation may target an assumption")
    if any(key not in by_id for key in touched):
        raise RequirementAnalysisError("assumption_not_found", "Assumption must exist in the current project revision")
    changed = False
    for patch in sorted(patches, key=lambda value: canonical_json(value).encode("utf-8")):
        sources = _current_sources(patch["sources"], inputs, input_id)
        operation = patch["operation"]
        previous = by_id.get(patch.get("assumption_id"))
        if previous and previous["status"] != "active":
            raise RequirementAnalysisError("inactive_assumption", "A rejected or superseded assumption cannot be modified")
        if operation == "reject":
            rejection = inputs[input_id]["raw_text"].strip().casefold().rstrip("。.!！")
            if rejection not in {"拒绝该假设", "拒绝此假设", "拒绝这个假设", "拒绝当前假设", "我拒绝该假设", "我拒绝这个假设",
                                 "不接受该假设", "不接受此假设", "不接受这个假设", "不接受当前假设",
                                 "取消该假设", "取消此假设", "取消这个假设", "取消当前假设",
                                 "reject this assumption", "reject the current assumption", "i reject this assumption",
                                 "do not accept this assumption"}:
                raise RequirementAnalysisError("explicit_rejection_required", "Rejecting an assumption requires explicit user rejection text")
            previous.update(status="rejected", sources=_unique_sorted([*previous["sources"], *sources]))
            _clear_ack(previous)
            changed = True
            continue
        business = assumption_business({**patch, "sources": _unique_sorted([*sources, dict(ASSUMPTION_RULE_SOURCE)])})
        if not any(source["kind"] == "user_text" and source["input_id"] == input_id
                   and _explicit_boundary_source(source, inputs[input_id]["raw_text"], business["statement"]) for source in sources):
            raise RequirementAnalysisError("unsubstantiated_assumption", "Assumption must quote an explicit affirmative user design boundary; negated, question, factual or unsupported phrasing stays pending")
        if operation == "update":
            if assumption_business(previous) == business:
                raise RequirementAnalysisError("content_change_required", "An unchanged assumption cannot consume an input")
            previous.update(business)
            _clear_ack(previous)
        else:
            if operation == "supersede":
                previous.update(status="superseded")
                _clear_ack(previous)
            key = uuid4().hex
            assumption = {**business, "assumption_id": key, "revision_id": revision_id,
                          "project_id": project_id, "created_at": now, "status": "active"}
            _clear_ack(assumption)
            by_id[key] = assumption
        changed = True
    signatures = [canonical_json(assumption_business(record)) for record in by_id.values() if record["status"] == "active"]
    if len(signatures) != len(set(signatures)):
        raise RequirementAnalysisError("duplicate_assumption", "The revision cannot repeat the same active assumption")
    return sorted(by_id.values(), key=lambda value: value["assumption_id"]), changed


def sync_assumption_questions(assumptions: list[dict[str, Any]], questions: list[dict[str, Any]],
                             inputs: dict[str, dict[str, Any]], revision_id: str,
                             project_id: str, now: str) -> list[dict[str, Any]]:
    """Reuse unchanged semantics; cancel stale questions so old answers stay linked."""
    for assumption in assumptions:
        prior = [q for q in questions if q["recommendation_assumption_id"] == assumption["assumption_id"]]
        fingerprint = assumption_digest(assumption, inputs)
        reason = "需要针对这一具体假设知情接受；assumption_digest=" + fingerprint
        current = next((q for q in prior if q["reason"] == reason and q["status"] != "cancelled"), None)
        for question in prior:
            if question is not current or assumption["status"] != "active":
                question["status"] = "cancelled"
        if assumption["status"] != "active":
            continue
        if current:
            current["status"] = "answered" if assumption["acknowledgement_answer_id"] else "open"
            continue
        prompt = ("请核对并明确接受这一设计假设（不会作为实测事实）：\n" + assumption["statement"]
                  + "\n影响：" + "；".join(assumption["impact"]) + "\n风险：" + assumption["risk"])
        questions.append({"question_id": uuid4().hex, "revision_id": revision_id, "project_id": project_id,
            "created_at": now, "prompt": prompt, "reason": reason, "affected_item_ids": [],
            "sources": assumption["sources"], "impact": assumption["impact"], "expected_value_type": "assumption_acknowledgement",
            "expected_unit": None, "requirement_key": None, "blocking": True, "answer_mode": "free_form",
            "options": [], "recommended_option_id": None, "status": "open", "other_answer_allowed": True,
            "allow_recommendation_adoption": True, "recommendation_assumption_id": assumption["assumption_id"]})
    return sorted(questions, key=lambda value: value["question_id"])


def validate_adoption(current: dict[str, Any], question: dict[str, Any], raw_text: str,
                      inputs: dict[str, dict[str, Any]], expected_assumption_digest: str | None) -> dict[str, Any]:
    from comm_board_agent.requirements.analysis import RequirementAnalysisError
    assumption = next((a for a in current["assumptions"] if a["assumption_id"] == question["recommendation_assumption_id"]), None)
    if not question["allow_recommendation_adoption"] or assumption is None or assumption["status"] != "active" or question["status"] == "cancelled":
        raise RequirementAnalysisError("recommendation_unavailable", "There is no currently active, concrete assumption for this question")
    actual = assumption_digest(assumption, inputs)
    if not expected_assumption_digest or expected_assumption_digest != actual or question["reason"] != "需要针对这一具体假设知情接受；assumption_digest=" + actual:
        raise RequirementAnalysisError("stale_assumption", "Acceptance must bind the currently displayed assumption content digest")
    text = raw_text.strip().casefold().rstrip("。.!！")
    if text not in {"按推荐", "接受该假设", "接受此假设", "接受这个假设", "我接受该假设", "不确定，按推荐", "不确定,按推荐", "accept assumption", "adopt recommendation"}:
        raise RequirementAnalysisError("explicit_acceptance_required", "Use an explicit acceptance phrase; unknown, negative or general confirmation text does not accept an assumption")
    return assumption
