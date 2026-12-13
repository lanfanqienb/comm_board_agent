"""Unadopted model suggestions kept outside requirement revisions."""

from __future__ import annotations

import hashlib
import re
from typing import Any
from uuid import uuid4

from comm_board_agent.requirements.analysis import (
    RequirementAnalysisError, _current_sources, _validated_sources, _unique_sorted,
    canonical_json, normalize_text, resolve_sources,
)
from comm_board_agent.requirements.models import RequirementAnalysisProposal
from comm_board_agent.requirements.rules import normalize_measurement


_NUMBER = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
_NOTICE = "未采纳的模型候选及风险；不是用户陈述，也不满足必需字段。"


def _statement_matches_value(statement: str, value: str, unit: str) -> bool:
    tokens = []
    known_units = ("mA", "mV", "A", "V")
    unit_pattern = "|".join(re.escape(name) for name in
                            (*known_units, unit) if name) if unit not in known_units else "|".join(known_units)
    for match in re.finditer(rf"(?<![\w.])({_NUMBER})\s*({unit_pattern})(?![A-Za-z])", statement):
        try:
            candidate_value, candidate_unit, _ = normalize_measurement(match.group(1), match.group(2))
        except ValueError:
            continue
        if candidate_unit == unit:
            tokens.append(candidate_value)
    return bool(tokens) and all(token == value for token in tokens)


def prepare_candidates(proposal: RequirementAnalysisProposal, inputs: dict[str, dict[str, Any]],
                       project_id: str, proposal_digest: str, base_revision_id: str | None,
                       accepted_revision_id: str, created_at: str) -> list[dict[str, Any]]:
    records = []
    seen = set()
    for suggested in proposal.candidate_assumptions:
        item = suggested.model_dump(mode="json")
        sources = _current_sources(item["context_sources"], inputs, proposal.input_id)
        if any(source["input_id"] != proposal.input_id for source in sources):
            raise RequirementAnalysisError("invalid_candidate_context", "Candidate context must use only the current user input")
        value, unit, _ = normalize_measurement(item["value"], item["unit"])
        if not _statement_matches_value(item["statement"], value, unit):
            raise RequirementAnalysisError("candidate_value_mismatch", "Candidate statement must show its exact value and unit without contradictory alternatives")
        business = {"statement": normalize_text(item["statement"]), "value": value, "unit": unit,
                    "impact": _unique_sorted([normalize_text(text) for text in item["impact"]]),
                    "risk": normalize_text(item["risk"]), "context_sources": sources}
        if len(business["statement"].strip()) < 4 or len(business["risk"].strip()) < 4:
            raise RequirementAnalysisError("invalid_candidate_assumption", "Candidate statement and risk need concrete detail")
        resolved = {**business, "context_sources": resolve_sources(sources, inputs)}
        candidate_digest = hashlib.sha256(canonical_json(resolved).encode("utf-8")).hexdigest()
        if candidate_digest in seen:
            raise RequirementAnalysisError("duplicate_candidate_assumption", "Duplicate candidate suggestion")
        seen.add(candidate_digest)
        records.append({"candidate_id": uuid4().hex, "project_id": project_id,
                        "input_id": proposal.input_id, "proposal_digest": proposal_digest,
                        "candidate_digest": candidate_digest, "base_revision_id": base_revision_id,
                        "accepted_revision_id": accepted_revision_id, "created_at": created_at,
                        "status": "unadopted_model_candidate", "source_role": "context_only",
                        "display_notice": _NOTICE,
                        **business})
    return records


def verify_candidate(record: dict[str, Any], inputs: dict[str, dict[str, Any]]) -> None:
    expected = {"candidate_id", "project_id", "input_id", "proposal_digest", "candidate_digest",
                "base_revision_id", "accepted_revision_id", "created_at", "status", "source_role",
                "display_notice", "statement", "value", "unit", "impact", "risk", "context_sources"}
    if (set(record) != expected or record["status"] != "unadopted_model_candidate"
            or record["source_role"] != "context_only" or record["display_notice"] != _NOTICE):
        raise RequirementAnalysisError("readback_mismatch", "Candidate record fields or status changed")
    try:
        sources = _validated_sources(record["context_sources"], inputs)
        if any(source["input_id"] != record["input_id"] for source in sources):
            raise RequirementAnalysisError("readback_mismatch", "Candidate context has a foreign input")
        value, unit, _ = normalize_measurement(record["value"], record["unit"])
        if value != record["value"] or unit != record["unit"]:
            raise RequirementAnalysisError("readback_mismatch", "Candidate value is not canonical")
        if not _statement_matches_value(record["statement"], value, unit):
            raise RequirementAnalysisError("readback_mismatch", "Candidate statement contradicts its numeric value")
        content = {"statement": record["statement"], "value": value, "unit": unit,
                   "impact": record["impact"], "risk": record["risk"],
                   "context_sources": resolve_sources(sources, inputs)}
        digest = hashlib.sha256(canonical_json(content).encode("utf-8")).hexdigest()
        if digest != record["candidate_digest"]:
            raise RequirementAnalysisError("readback_mismatch", "Candidate record digest changed")
    except (KeyError, TypeError, ValueError) as exc:
        raise RequirementAnalysisError("readback_mismatch", "Candidate record is malformed") from exc
