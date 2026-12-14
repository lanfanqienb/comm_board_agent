"""Request-only projection. Never replace the durable conversation or audited tool results."""
from __future__ import annotations

import json

from comm_board_agent.requirements.domains import redundant_suggestions


_PROPOSAL_HELP = (
    "Patch one pending input. Cite its exact user_text in every object. An update must retain item_id "
    "and restate all fields including value, unit and package scope. Decimal values are strings, counts "
    "integers. For verified functions add domain_suggestions and use package_id, requirement_key and "
    "impact_scope=[domain_key] on its items. Never invent domain coverage. Link criterion_patches to "
    "existing items. Revalidate criteria after changes. Candidate questions are optional, avoid duplicates. "
    "User assumptions must quote explicit assumptions verbatim. No model adoption, confirmation, review "
    "or calculations. no_change requires a specific reason and the whole input as evidence."
)


def _omit(row, *keys):
    return {key: value for key, value in row.items() if key not in keys}


def _compact_state(data):
    result = _omit(data, "analysis_failures", "analysis_recoveries", "question_digests",
                   "assumption_digests", "candidate_assumptions", "computed_at", "allowed_actions",
                   "available_rule_packages", "completeness_assessment", "applied_rule_packages")
    inputs = data["inputs"]
    result["readiness"] = {k: v for k, v in data["readiness"].items() if v != [] and k != "reasons"}
    result["inputs"] = [{k: row[k] for k in ("input_id", "raw_text", "processing_status", "processing_type") if k in row}
                        for i, row in enumerate(inputs)
                        if i >= len(inputs) - 2 or row["input_id"] in data["unprocessed_input_ids"]]
    assessment = data.get("completeness_assessment")
    if assessment:
        result["completeness_assessment"] = {k: assessment[k] for k in
            ("coverage_reasons", "open_findings", "validation_status", "assessment_method") if k in assessment}
    if data["unprocessed_input_ids"]:
        result["available_rule_packages"] = [{
            "package_id": p["package_id"], "version": p["version"],
            "domains": p["applicability_rules"]["domain_keys"],
            "function": p["applicability_rules"]["function"],
            "fields": {key: [field["value_type"], field["unit"], field.get("choices"), field["condition"]]
                       for key, field in p["required_information_rules"].items()},
            "field_format": ["type", "unit", "choices", "condition"],
        } for p in data.get("available_rule_packages", [])]
    revision = data.get("current_revision")
    if revision:
        redundant = redundant_suggestions(revision, assessment)
        result["open_question_ids"] = [qid for qid in data["open_question_ids"] if qid not in redundant]
        current = result["current_revision"] = _omit(revision, "content_projection", "domain_context",
            "content_digest", "digest_algorithm", "created_at", "applied_rule_packages", "project_id")
        for name, skip in (("items", "withdrawn"), ("questions", None), ("acceptance_criteria", None)):
            current[name] = [_omit(row, "created_at", "revision_id", "project_id", "sources")
                             for row in revision[name] if (not skip or row["status"] != skip)
                             and (name != "questions" or row["status"] == "open" and row["question_id"] not in redundant)]
        current["answers"] = sorted(revision["answers"], key=lambda a: a["answered_at"])[-2:]
        current["conflicts"] = [c for c in revision["conflicts"] if c["status"] == "open"]
    return result


def _schema(node):
    if isinstance(node, list):
        return [_schema(value) for value in node]
    if isinstance(node, dict):
        return {key: _schema(value) for key, value in node.items() if key not in {"title", "discriminator"}}
    return node


def _initial_schema(parameters):
    # A new project has no saved IDs to update, withdraw or link criteria to.
    props = parameters["properties"]
    props.pop("criterion_patches", None)
    for key, definition in (("item_patches", "RequirementItemProposal"),
                            ("assumption_suggestions", "AssumptionAddProposal"),
                            ("noncritical_unknown_patches", "NoncriticalUnknownProposal")):
        if key in props:
            props[key]["items"] = {"$ref": "#/$defs/" + definition}
    for name in ("RequirementItemUpdateProposal", "RequirementItemWithdrawProposal",
                 "CriterionAddProposal", "CriterionUpdateProposal", "AssumptionRejectProposal",
                 "AssumptionUpdateProposal", "NoncriticalUnknownRemove"):
        parameters.get("$defs", {}).pop(name, None)


def _without_obsolete_read(turn):
    # Drop a standalone initial read response and its paired output together,
    # including opaque reasoning. Never separate calls in a parallel batch.
    i = 1
    while i < len(turn) and turn[i].get("type") == "reasoning":
        i += 1
    if (i + 1 < len(turn) and turn[i].get("name") == "read_requirement_state"
            and turn[i+1].get("type") == "function_call_output"
            and turn[i].get("call_id") == turn[i+1].get("call_id")
            and json.loads(turn[i+1]["output"]).get("superseded_by_later_state")):
        return turn[:1] + turn[i+2:]
    return turn


def requirement_request(conversation, tools, shown_question_ids=None):
    """Keep current tool pairs intact. Only a fresh state read unlocks the proposal schema."""
    if not any(t.get("name") == "read_requirement_state" for t in tools):
        return conversation, tools
    start = next((i for i in range(len(conversation)-1, -1, -1)
                  if conversation[i].get("role") == "user"), 0)
    history = []
    for i in range(start-1, -1, -1):
        item = conversation[i]
        role = item.get("role")
        if role not in ("user", "assistant"):
            continue
        content = item.get("content", "")
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content)
        if content:
            history.append({"role": role, "content": content if len(content) <= 1200 else content[:1200] + "…[节选]"})
        if role == "user":
            break
    turn = conversation[start:].copy()
    names = {item["call_id"]: item.get("name") for item in turn if item.get("type") == "function_call"}
    latest = None
    for i, item in enumerate(turn):
        if item.get("type") != "function_call_output" or names.get(item["call_id"]) not in {
                "read_requirement_state", "propose_requirement_analysis"}:
            continue
        data = json.loads(item["output"])
        if not (data.get("ok") and "unprocessed_input_ids" in data):
            continue
        if latest is not None:
            index, previous = latest
            turn[index] = dict(turn[index], output=json.dumps({
                "ok": True, "current_revision_id": previous["current_revision_id"],
                "superseded_by_later_state": True}))
        latest = i, data
        compact = _compact_state(data)
        if shown_question_ids and data["unprocessed_input_ids"]:
            compact["last_displayed_question_numbers"] = {
                str(n): qid for n, qid in enumerate(shown_question_ids, 1) if qid in data["open_question_ids"]}
        turn[i] = dict(item, output=json.dumps(compact, ensure_ascii=False, separators=(",", ":")))
    allowed = {"read_requirement_state"}
    if latest is not None:
        allowed.add("precheck_requirements")
        if latest[1]["unprocessed_input_ids"]:
            allowed.add("propose_requirement_analysis")
    schemas = [_schema(t) for t in tools if t["name"] in allowed]
    for tool in schemas:
        if tool["name"] == "propose_requirement_analysis":
            tool["description"] = _PROPOSAL_HELP
            if latest[1].get("current_revision") is None:
                _initial_schema(tool["parameters"])
    return history[::-1] + _without_obsolete_read(turn), schemas
