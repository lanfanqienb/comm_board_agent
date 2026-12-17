"""Request-only projection. Never replace the durable conversation or audited tool results."""
from __future__ import annotations

import json
import re

from comm_board_agent.reporting.display import FIELDS
from comm_board_agent.requirements.decisions import plan
from comm_board_agent.requirements.followup import MERGE_REQUEST


_PROPOSAL_HELP = (
    "Patch one pending input. Cite its exact user_text in every object. An update must retain item_id "
    "and restate all fields including value, unit and package scope. Decimal values are strings, counts "
    "integers. For verified functions add domain_suggestions and use package_id, requirement_key and "
    "impact_scope=[domain_key] on its items. Never invent domain coverage. Link criterion_patches to "
    "existing items. Revalidate criteria after changes. Candidate questions are optional, avoid duplicates. "
    "User assumptions must quote explicit assumptions verbatim. No model adoption, confirmation, review "
    "or calculations. When integrating prior free answers, also cite their exact input_id and raw_text. "
    "no_change requires a specific reason and the whole input as evidence."
)


def _omit(row, *keys):
    return {key: value for key, value in row.items() if key not in keys}


def _fields(row, *keys):
    return {key: row[key] for key in keys if key in row and row[key] not in ([], "", None)}


def _rows(rows):
    # Model patches cite actual, unmodified record IDs. Repeated field names
    # and common values cost less when factored out of long tables.
    if len(rows) < 4:
        return rows
    keys = list(dict.fromkeys(k for row in rows for k in row))
    same = {k: rows[0][k] for k in keys if k in rows[0] and all(r.get(k) == rows[0][k] for r in rows)}
    keys = [k for k in keys if k not in same]
    return {"common": same, "columns": keys, "rows": [[row.get(k) for k in keys] for row in rows]}


def _answers(revision):
    # Answering an open-ended question saves evidence, but a structured
    # requirement may not yet exist. Never truncate a batch to its last page.
    questions = {q["question_id"]: q for q in revision["questions"]}
    ordered = sorted(revision["answers"], key=lambda a: a["answered_at"])
    result = []
    for index, answer in enumerate(ordered):
        q = questions.get(answer["question_id"], {})
        if q.get("requirement_key") and index < len(ordered) - 2:
            continue  # bound answers already have typed item values
        row = _fields(answer, "question_id", "input_id", "answer_kind", "selected_option_id", "adopted_assumption_id")
        row["prompt"] = q.get("prompt")
        row["raw_text"] = answer.get("source", {}).get("quote", answer.get("free_text"))
        result.append(row)
    return result


def _reply_facts(current, revision, items, ready):
    # There is no write tool on this step. Group each requirement with
    # its linked tests instead of repeating database IDs and package metadata.
    criteria = {c["criterion_id"]: c for c in revision["acceptance_criteria"]}
    changed = set(revision["changed_item_ids"])
    unresolved = set(ready.pop("unverifiable_must_requirements", []))
    facts = []
    for item in items:
        row = _fields(item, "requirement_key", "content", "value", "unit", "status", "priority", "impact_scope")
        if item["item_id"] in changed:
            row["changed"] = True
        if item["item_id"] in unresolved:
            row["unverifiable"] = True
        row["criteria"] = [_fields(criteria[k], "method", "pass_condition", "evidence_expected", "status", "risk_note")
                           for k in item["acceptance_criterion_ids"] if k in criteria]
        facts.append(row)
    current["items"] = _rows(facts)
    current.update(_fields(revision, "change_reason"))


def _merging(data):
    pending = data.get("unprocessed_input_ids", [])
    return len(pending) == 1 and any(i["input_id"] == pending[0] and i["raw_text"].strip() == MERGE_REQUEST
                                     for i in data.get("inputs", []))


def _compact_state(data):
    result = {k: data[k] for k in ("ok", "project_id", "stage_status", "current_revision_id",
              "last_confirmed_revision_id", "unprocessed_input_ids", "recoverable_errors")}
    result.update(_fields(data, "created_revision", "replayed"))
    if data.get("planning") and not data["unprocessed_input_ids"]:
        result["planning"] = _fields(data["planning"], "ready", "reasons", "checks")
    result["current_revision"] = None
    inputs = data["inputs"]
    pending = data["unprocessed_input_ids"]
    ready = result["readiness"] = {k: v for k, v in data["readiness"].items() if v != [] and k not in {
        "reasons", "unprocessed_inputs", "blocking_questions", "assessment_refs"}}
    missing = ready.get("missing_required_fields", [])
    if missing:
        ready["missing_required_fields"] = [_fields(row, "domain_key", "requirement_key", "reason")
                                             for row in missing]
    result["inputs"] = [{k: row[k] for k in ("input_id", "raw_text", "processing_status", "processing_type") if k in row}
                        for i, row in enumerate(inputs)
                        if i == len(inputs) - 1 or row["input_id"] in pending]
    assessment = data.get("completeness_assessment")
    if assessment:
        summary = result["completeness_assessment"] = _fields(
            assessment, "coverage_reasons", "validation_status", "assessment_method")
        findings = [f for f in assessment.get("open_findings", []) if f not in missing]
        if findings:
            summary["open_findings"] = findings
    edit = single_edit(data)
    if pending and not edit and not _merging(data):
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
        interview = plan(data)
        current = result["current_revision"] = _fields(revision, "revision_no", "goal_text",
            "precheck_validation_results", "precheck_calculation_ids", "assumptions", "risk_notes",
            "noncritical_unknowns")
        if "notes" in data:
            current["risk_notes"] = data["notes"]["risks"]
            if data["notes"]["recommendations"]:
                current["unconfirmed_suggestions"] = data["notes"]["recommendations"]
        items = [i for i in revision["items"] if i["status"] != "withdrawn"]
        domain = data["domain_context"]
        result["domain_context"] = _fields(domain, "resolution", "notes")
        domains = []
        for d in domain["domains"]:
            scope = _fields(d, "domain_key", "label")
            if set(d["scope_item_ids"]) != {i["item_id"] for i in items if d["domain_key"] in i["impact_scope"]}:
                scope["scope_item_ids"] = d["scope_item_ids"]
            domains.append(scope)
        result["domain_context"]["domains"] = domains
        if edit:
            target = edit[0]
            current["edit_target"] = next(_omit(i, "project_id", "revision_id", "created_at", "sources")
                                          for i in items if i["item_id"] == target)
            current["other_items_for_context"] = _rows([_fields(i, "requirement_key", "content", "value",
                "unit", "priority", "status", "impact_scope") for i in items if i["item_id"] != target])
            current["linked_criteria"] = [_fields(c, "criterion_id", "item_ids", "method", "pass_condition",
                "evidence_expected", "status", "risk_note") for c in revision["acceptance_criteria"]
                if target in c["item_ids"]]
        elif pending:
            current["items"] = _rows([_fields(i, "item_id", "requirement_key", "content", "value", "unit",
                "category", "priority", "status", "package_id", "impact_scope", "verification_method") for i in items])
            current["acceptance_criteria"] = _rows([_fields(c, "criterion_id", "item_ids", "method", "pass_condition",
                "evidence_expected", "status", "risk_note") for c in revision["acceptance_criteria"]])
        else:
            _reply_facts(current, revision, items, ready)
        live = []
        if interview.later:
            current["interview_preferences"] = [
                {"prompt": q["prompt"], "action": data["question_decisions"][q["question_id"]]}
                for q in interview.later]
        if interview.checks:
            current["later_checks"] = interview.checks
        for q in interview.current:
            info = _fields(q, "question_id", "prompt", "blocking", "requirement_key", "expected_unit",
                           "expected_value_type", "affected_item_ids", "options", "recommendation_assumption_id")
            if not (q.get("reason") or "").startswith("domain_required:"):
                info.update(_fields(q, "reason", "impact"))
            if q.get("decision"):
                info["decision"] = q["decision"]
            live.append(info)
        current["questions"] = _rows(live)
        current["answers"] = _answers(revision)
        states = {a["id"]: a["status"] for a in data.get("answer_states", [])}
        for a in current["answers"]:
            if a["input_id"] in states:
                a["integration"] = states[a["input_id"]]
        if _merging(data):
            current["answers"] = [a for a in current["answers"] if a.get("integration") in {"pending", "verify"}]
            current["integration_task"] = (
                "Merge pending/verify free answers together. Only item patches, directly related criteria "
                "and unresolved questions. For EVERY item or criterion cite BOTH the current command and "
                "the original answer input_id using exact raw_text, start=0 and end=code point count "
                "for whole answers. Use precise subspans if only partially resolved. Never use a question "
                "or the command as evidence of values. Leave unclear values unresolved. Do not duplicate items.")
        current["conflicts"] = [_omit(c, "created_at", "revision_id", "project_id", "sources")
                                for c in revision["conflicts"] if c["status"] == "open"]
    return result


def _compact_precheck(data):
    """Share repeated source quotes across operands without changing any values."""
    if not data.get("ok") or not data.get("calculation_records"):
        return data
    result = _omit(data, "stale_calculation_ids")
    result["stale_calculation_count"] = len(data.get("stale_calculation_ids", []))
    sources, calculations = [], []
    for record in data["calculation_records"]:
        calculation = _omit(record, "created_at", "record_digest", "project_id")
        operands = []
        for operand in record.get("operands", []):
            refs = []
            for source in operand.get("sources", []):
                if source not in sources:
                    sources.append(source)
                refs.append(sources.index(source))
            operands.append(dict(_omit(operand, "sources"), source_indices=refs))
        calculation["operands"] = operands
        calculations.append(calculation)
    return dict(result, calculation_records=calculations, sources=sources)


def _schema(node):
    if isinstance(node, list):
        return [_schema(value) for value in node]
    if isinstance(node, dict):
        return {key: _schema(value) for key, value in node.items()
                if key not in {"title", "discriminator", "description"}}
    return node


# Route only an explicit, self-contained single-value replacement. Extra clauses
# (including an explanation or separate task) must retain the full workflow.
_EDIT = re.compile(
    r"(?:请)?(?:把|将)?(?P<label>[\u4e00-\u9fffA-Za-z]{2,16})"
    r"(?:从|由)\s*(?P<old>\d+(?:\.\d+)?)\s*(?P<unit>[A-Za-z%°℃]+)\s*"
    r"(?:改成|改为|调整为|修改为|变更为)\s*(?P<new>\d+(?:\.\d+)?)\s*(?P=unit)[。.]?"
)


def single_edit(data):
    if not data.get("current_revision") or data.get("recoverable_errors"):
        return None
    pending = data["unprocessed_input_ids"]
    if len(pending) != 1:
        return None
    prompt = next(i["raw_text"] for i in data["inputs"] if i["input_id"] == pending[0])
    match = _EDIT.fullmatch(prompt.strip())
    if not match:
        return None
    # Display labels select the request size only. The full original text,
    # evidence checks and saved revision stay authoritative for every write.
    matching = [i for i in data["current_revision"]["items"] if i["status"] == "user_stated"
                and FIELDS.get(i.get("requirement_key")) == match["label"]
                and i["unit"] == match["unit"] and str(i["value"]) == match["old"]]
    if len(matching) == 1:
        return matching[0]["item_id"], match["new"], match["unit"]
    return None


def _proposal_schema(parameters, data):
    # Only the request copy is pruned. Registry validation still uses the
    # complete, strict schema. An absent saved object cannot be updated.
    props = parameters["properties"]
    defs = parameters.get("$defs", {})
    revision = data.get("current_revision") or {}
    if not revision.get("items"):
        props.pop("criterion_patches", None)
    for key, collection, definition in (("item_patches", "items", "RequirementItemProposal"),
            ("criterion_patches", "acceptance_criteria", "CriterionAddProposal"),
            ("assumption_suggestions", "assumptions", "AssumptionAddProposal"),
            ("noncritical_unknown_patches", "noncritical_unknowns", "NoncriticalUnknownProposal")):
        if key in props and not revision.get(collection):
            props[key]["items"] = {"$ref": "#/$defs/" + definition}
    if _merging(data):
        for name in ("goal", "domain_suggestions", "candidate_assumptions", "assumption_suggestions",
                     "noncritical_unknown_patches", "risk_note_patches"):
            props.pop(name, None)
    if single_edit(data):
        # A targeted replacement may also require updating linked criteria
        # and raising risks or questions. Preserve those actions.
        for name in ("goal", "domain_suggestions", "candidate_assumptions", "assumption_suggestions",
                     "noncritical_unknown_patches"):
            props.pop(name, None)
        if "item_patches" in props:
            props["item_patches"]["items"] = {"$ref": "#/$defs/RequirementItemUpdateProposal"}
    # Identical arrays recur in most patch definitions. Share one reference.
    for definition in list(defs.values()):
        fields = definition.get("properties", {})
        sources = fields.get("sources")
        if sources and defs.setdefault("Evidence", sources) == sources:
            fields["sources"] = {"$ref": "#/$defs/Evidence"}
    reachable = set()
    def visit(node):
        if isinstance(node, dict):
            ref = node.get("$ref", "").removeprefix("#/$defs/")
            if ref in defs and ref not in reachable:
                reachable.add(ref)
                visit(defs[ref])
            for child in node.values():
                visit(child)
        elif isinstance(node, list):
            for child in node:
                visit(child)
    visit(props)
    for name in set(defs) - reachable:
        del defs[name]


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
            if role == "assistant" and isinstance(content, str):
                # The local CLI appends the current batch, already available
                # in saved questions and the last displayed number mapping.
                content = content.split("\n待答 ", 1)[0]
            history.append({"role": role, "content": content if len(content) <= 1200 else content[:1200] + "…[节选]"})
        if role == "user":
            break
    turn = conversation[start:].copy()
    if turn and turn[0].get("content") == MERGE_REQUEST:
        history.clear()
    names = {item["call_id"]: item.get("name") for item in turn if item.get("type") == "function_call"}
    latest = None
    for i, item in enumerate(turn):
        if (item.get("type") == "function_call_output"
                and names.get(item["call_id"]) == "precheck_requirements"):
            projected = _compact_precheck(json.loads(item["output"]))
            turn[i] = dict(item, output=json.dumps(projected, ensure_ascii=False, separators=(",", ":")))
            continue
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
    if latest:
        i, data = latest
        compact = _compact_state(data)
        if shown_question_ids and data["unprocessed_input_ids"]:
            compact["last_displayed_question_numbers"] = {
                str(n): qid for n, qid in enumerate(shown_question_ids, 1) if qid in data["open_question_ids"]}
        turn[i] = dict(turn[i], output=json.dumps(compact, ensure_ascii=False, separators=(",", ":")))
    allowed = {"read_requirement_state"}
    if latest is not None:
        allowed.add("precheck_requirements")
        if latest[1]["unprocessed_input_ids"]:
            allowed.add("propose_requirement_analysis")
    schemas = [dict(t, parameters=_schema(t["parameters"])) for t in tools if t["name"] in allowed]
    for tool in schemas:
        if tool["name"] == "propose_requirement_analysis":
            tool["description"] = _PROPOSAL_HELP
            _proposal_schema(tool["parameters"], latest[1])
            if single_edit(latest[1]):
                tool["description"] += " Update only edit_target and its linked criteria. Preserve all other facts."
    return history[::-1] + _without_obsolete_read(turn), schemas
