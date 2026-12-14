"""Trusted free-form answers and specific assumption adoption, as immutable revisions."""

from __future__ import annotations

import copy
import hashlib
import re
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import uuid4

from comm_board_agent.requirements.analysis import (
    RequirementAnalysisError, canonical_json, content_projection, is_ordinary_chat, normalize_text,
)


def question_digest(revision: dict[str, Any], question_id: str,
                    inputs: dict[str, dict[str, Any]]) -> str:
    projection = revision.get("content_projection") or content_projection(revision, inputs)
    question = next(q for q in projection["questions"] if q["question_id"] == question_id)
    # Answering changes status, not the semantic question that the user saw.
    question = {key: value for key, value in question.items() if key != "status"}
    return hashlib.sha256(canonical_json(question).encode("utf-8")).hexdigest()


def parse_free_form(question: dict[str, Any], raw_text: str) -> tuple[Any, str | None, str]:
    text = raw_text.strip()
    token = text.casefold().rstrip("。.!！?？")
    if "按推荐" in text or token in {"use recommendation", "recommended"}:
        raise RequirementAnalysisError("recommendation_unavailable", "This question has no supported recommendation")
    if any(word in text for word in ("不确定", "不知道", "不清楚", "未知")) or token in {"unknown", "not sure", "unsure"}:
        raise RequirementAnalysisError("answer_unknown", "The answer remains unknown; keep the question open")
    if is_ordinary_chat(text) or token in {"继续", "请继续", "继续吧", "continue", "确认", "我确认"}:
        raise RequirementAnalysisError("non_answer_input", "Ordinary chat cannot answer a physical parameter question")
    kind = {"number": "decimal", "string": "text"}.get(question["expected_value_type"], question["expected_value_type"])
    unit = question["expected_unit"]
    if (kind is None and unit is None and question.get("answer_mode") == "free_form"
            and question.get("blocking") is False and not question.get("requirement_key")):
        # Optional, untyped suggestions only store the user's wording. They
        # cannot satisfy a package field or become an assumption approval.
        kind = "text"
    if kind == "text":
        return normalize_text(raw_text), None, normalize_text(raw_text)
    if kind == "boolean":
        values = {"true": True, "false": False, "是": True, "否": False}
        if unit is not None or token not in values:
            raise RequirementAnalysisError("invalid_answer_value", "Use true/false or 是/否 for a unitless boolean")
        return values[token], None, "true" if values[token] else "false"
    if kind not in {"decimal", "integer"}:
        raise RequirementAnalysisError("unsupported_answer_type", "Question must declare text, decimal, integer or boolean")
    # Accept a single explicit value, optionally labelled 峰值 as in H.18.
    # Unit spelling/case must match exactly; no implied unit or conversion.
    pattern = r"(?:峰值\s*)?([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([^\d\s].*)?"
    matched = re.fullmatch(pattern, text)
    if matched is None:
        raise RequirementAnalysisError("invalid_answer_value", "Provide one finite numeric value and its explicit unit")
    number_text, supplied_unit = matched.group(1), matched.group(2)
    supplied_unit = supplied_unit.strip() if supplied_unit else None
    if supplied_unit != unit:
        raise RequirementAnalysisError("invalid_answer_unit", "Answer unit must exactly match the question; no unit is assumed")
    if len(number_text) > 256:
        raise RequirementAnalysisError("invalid_answer_value", "Numeric answer is too long")
    try:
        value = Decimal(number_text)
        if not value.is_finite() or abs(value.adjusted()) > 1000:
            raise InvalidOperation
    except InvalidOperation as exc:
        raise RequirementAnalysisError("invalid_answer_value", "Provide a finite, bounded decimal representation") from exc
    if kind == "integer":
        if not re.fullmatch(r"[+-]?\d+", number_text):
            raise RequirementAnalysisError("invalid_answer_value", "An integer answer must use integer notation")
        numeric = int(number_text)
        display = str(numeric)
    else:
        # format(..., 'f') is exact and does not apply Decimal context rounding.
        numeric = "0" if value.is_zero() else format(value, "f")
        if "." in numeric:
            numeric = numeric.rstrip("0").rstrip(".")
        display = numeric
    return numeric, unit, display + (" " + unit if unit else "")


def build_answer_revision(current: dict[str, Any], input_record: dict[str, Any], question_id: str,
                          inputs: dict[str, dict[str, Any]], now: str, answer_kind: str = "free_text",
                          expected_assumption_digest: str | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    question = next(q for q in current["questions"] if q["question_id"] == question_id)
    adopted = None
    if answer_kind == "adopt_recommendation":
        from comm_board_agent.requirements.assumptions import validate_adoption
        adopted = validate_adoption(current, question, input_record["raw_text"], inputs, expected_assumption_digest)
    elif question.get("requirement_key"):
        from comm_board_agent.requirements.domains import parse_domain_answer
        parse_domain_answer(question, input_record["raw_text"], inputs)
    else:
        parse_free_form(question, input_record["raw_text"])
    source = {"kind": "user_text", "input_id": input_record["input_id"], "start": 0,
              "end": len(input_record["raw_text"]), "quote": input_record["raw_text"]}
    revision = copy.deepcopy(current)
    # The writer re-evaluates current conflicts and calculations in its
    # transaction. Historical conflicts remain in the previous snapshot.
    revision["conflicts"] = []
    revision_id = uuid4().hex
    revision.update(revision_id=revision_id, revision_no=current["revision_no"] + 1,
                    parent_revision_id=current["revision_id"], created_at=now, created_by="program",
                    change_reason="Trusted user clarification answer", changed_item_ids=[])
    for collection in ("items", "questions", "answers", "acceptance_criteria", "assumptions"):
        for record in revision[collection]:
            record["revision_id"] = revision_id
    saved_question = next(q for q in revision["questions"] if q["question_id"] == question_id)
    saved_question["status"] = "answered"
    answer = {"answer_id": uuid4().hex, "project_id": current["project_id"], "revision_id": revision_id,
              "created_at": now, "question_id": question_id, "input_id": input_record["input_id"],
              "source": source, "answer_kind": answer_kind, "answered_at": now, "actor": "user",
              "selected_option_id": None, "free_text": None if adopted else normalize_text(input_record["raw_text"]),
              "adopted_assumption_id": adopted["assumption_id"] if adopted else None}
    if adopted:
        assumption = next(a for a in revision["assumptions"] if a["assumption_id"] == adopted["assumption_id"])
        assumption.update(acknowledgement_answer_id=answer["answer_id"], acknowledgement_source=source,
                          acknowledged_statement_digest=expected_assumption_digest)
    revision["answers"].append(answer)
    revision["answers"].sort(key=lambda a: a["answer_id"])
    if question.get("requirement_key"):
        from comm_board_agent.requirements.domains import merge_domain_answer
        merge_domain_answer(revision, saved_question, source, inputs, now, current)
    # affected_item_ids describe related requirements, never authority to
    # overwrite them. A later explicit update proposal may integrate the answer.
    projection = content_projection(revision, inputs)
    revision["content_projection"] = projection
    revision["content_digest"] = hashlib.sha256(canonical_json(projection).encode("utf-8")).hexdigest()
    return revision, answer
