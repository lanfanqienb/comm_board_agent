"""Typed noncritical unknowns and risk notes, with sources retained in audits."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from comm_board_agent.requirements.models import NoncriticalUnknownFields


def checked_annotations(revision: dict[str, Any]) -> tuple[list[dict[str, str]], list[str]]:
    from comm_board_agent.requirements.analysis import RequirementAnalysisError, normalize_text, _unique_sorted
    unknowns = []
    for record in revision["noncritical_unknowns"]:
        try:
            parsed = NoncriticalUnknownFields.model_validate(record).model_dump(mode="json")
        except ValidationError as exc:
            raise RequirementAnalysisError("invalid_unknown_snapshot", "Noncritical unknown fields are invalid") from exc
        parsed = {key: normalize_text(value) for key, value in parsed.items()}
        if not all(value.strip() for value in parsed.values()):
            raise RequirementAnalysisError("invalid_unknown_snapshot", "Unknown fields must be nonblank")
        unknowns.append(parsed)
    if len({value["key"] for value in unknowns}) != len(unknowns):
        raise RequirementAnalysisError("duplicate_unknown_key", "Noncritical unknown keys must be unique")
    if any(not isinstance(value, str) or not value.strip() for value in revision["risk_notes"]):
        raise RequirementAnalysisError("invalid_risk_snapshot", "Risk notes must be nonblank strings")
    return sorted(unknowns, key=lambda value: value["key"]), _unique_sorted([normalize_text(value) for value in revision["risk_notes"]])


def apply_annotations(proposal: Any, revision: dict[str, Any], inputs: dict[str, dict[str, Any]]) -> bool:
    from comm_board_agent.requirements.analysis import RequirementAnalysisError, _current_sources, canonical_json, normalize_text
    from comm_board_agent.requirements.domains import assess_domains
    unknowns = {record["key"]: dict(record) for record in revision["noncritical_unknowns"]}
    risks = set(revision["risk_notes"])
    before = canonical_json([unknowns, sorted(risks)])
    protected = {entry["key"] for entry in assess_domains(revision, inputs)["missing_required_fields"]}
    # Known necessary fields stay necessary even if already supplied. A risk or
    # unknown entry never deletes/downgrades a must item or package condition.
    protected.update(item["requirement_key"] for item in revision["items"] if item.get("requirement_key") and item["priority"] == "must" and item["status"] != "withdrawn")
    payload = proposal.model_dump(mode="json")
    touched = set()
    for patch in payload["noncritical_unknown_patches"]:
        _current_sources(patch["sources"], inputs, proposal.input_id)
        key = normalize_text(patch["key"])
        if key in touched:
            raise RequirementAnalysisError("duplicate_unknown_patch", "An unknown key can be changed only once")
        touched.add(key)
        if key in protected and patch["operation"] != "remove":
            raise RequirementAnalysisError("critical_requirement_cannot_be_unknown", "A necessary or must requirement cannot be relabelled as noncritical")
        if patch["operation"] in {"update", "remove"} and key not in unknowns:
            raise RequirementAnalysisError("unknown_not_found", "The revised unknown key must exist")
        if patch["operation"] == "remove":
            unknowns.pop(key)
        else:
            if patch["operation"] == "add" and key in unknowns:
                raise RequirementAnalysisError("duplicate_unknown_key", "Use update for an existing noncritical unknown")
            unknowns[key] = {field: normalize_text(patch[field]) for field in NoncriticalUnknownFields.model_fields}
    for patch in payload["risk_note_patches"]:
        _current_sources(patch["sources"], inputs, proposal.input_id)
        text = normalize_text(patch["text"])
        if not text.strip():
            raise RequirementAnalysisError("invalid_risk_note", "Risk note must not be blank")
        if patch["operation"] == "remove":
            if text not in risks:
                raise RequirementAnalysisError("risk_note_not_found", "The removed risk note must exist")
            risks.remove(text)
        else:
            risks.add(text)
    if set(unknowns) & protected:
        raise RequirementAnalysisError("critical_unknown_reclassification_required", "Remove newly critical unknown keys in the same sourced proposal; they cannot remain noncritical")
    revision["noncritical_unknowns"] = sorted(unknowns.values(), key=lambda value: value["key"])
    revision["risk_notes"] = sorted(risks)
    checked_annotations(revision)
    return before != canonical_json([unknowns, sorted(risks)])


def annotation_provenance(proposal: Any) -> list[dict[str, Any]]:
    from comm_board_agent.requirements.analysis import _unique_sorted
    from comm_board_agent.requirements.rules import resolve_rule
    records = []
    payload = proposal.model_dump(mode="json")
    for field in ("noncritical_unknown_patches", "risk_note_patches"):
        for patch in payload[field]:
            records.append({"collection": field, "operation": patch["operation"], "key": patch.get("key", patch.get("text")),
                "input_id": proposal.input_id, "sources": _unique_sorted([resolve_rule(source) if source["kind"] == "rule" else source for source in patch["sources"]])})
    return _unique_sorted(records)
