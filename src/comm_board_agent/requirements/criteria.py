"""Conservative acceptance text checks; no domain or hardware feasibility claim."""

from __future__ import annotations

from decimal import Decimal
import re
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from comm_board_agent.requirements.models import AcceptanceCriterionSnapshot
from comm_board_agent.requirements.rules import normalize_measurement


def _matches_target(comparison, item):
    """Reject stale direct thresholds. Do not guess the meaning of derived metrics."""
    label, _, target, unit = comparison.groups()
    key = item.get("requirement_key")
    if key == "uart_framing":
        frames = re.findall(r"(?<![A-Za-z0-9])[5-9][NEO](?:1\.5|1|2)(?![A-Za-z0-9])", label)
        return all(frame == item["value"] for frame in frames)
    if key == "target_power_enabled" and re.search(r"供电启用|target_power_enabled", label):
        return target.lower() == str(item["value"]).lower()
    if target.lower() in {"true", "false"}:
        return True
    if key == "channel_count" and re.search(r"通道数|路数|channel_count", label):
        return type(item["value"]) is int and Decimal(target) == item["value"]
    if key in {"max_baud_rate", "default_baud_rate"}:
        other = r"默认|default" if key == "max_baud_rate" else r"最高|最大|maximum|\bmax\b"
        if re.search(other, label, re.I):
            return False
        if unit == "bps" or (not unit and re.search(r"波特率|速率|baud", label, re.I)):
            return type(item["value"]) is int and Decimal(target) == item["value"]
    if not unit or not item.get("unit") or not isinstance(item["value"], (str, int)) or type(item["value"]) is bool:
        return True
    if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", str(item["value"])):
        return True
    try:
        number, normalized_unit, _ = normalize_measurement(target, unit)
    except ValueError:
        return False
    if normalized_unit != item["unit"]:
        return not (key and unit in {"V", "mV", "A", "mA", "bps", "°C", "mm"})
    return Decimal(number) == Decimal(item["value"])


def criterion_status(criterion: dict[str, Any], items=None) -> str:
    """Only one explicit metric/comparator/finite target clause is recognized.

    On a new write check a single linked scalar for a stale threshold too.
    This does not establish that the method measures the right physical quantity.
    """
    text = criterion["pass_condition"].strip()
    vague = ("良好", "正常", "合适", "尽量", "大概", "左右", "若干", "适当", "差不多",
             "尽可能", "最好", "如果", "若可", "建议", "推荐", "可选", "不要求", "不必", "无需", "无须", "避免", "不要")
    uncertainty = r"\b(good|acceptable|about|roughly|approximately|normal|ideally|preferably|should|if|possible|optional|may|might|could|unless|not|never|avoid|recommend(?:ed)?|suggest(?:ed)?)\b"
    if not text or any(word in text for word in vague) or re.search(uncertainty, text, re.I):
        return "unverifiable"
    comparison = re.fullmatch(
        r"([^<>=≤≥\r\n]{1,120}?)\s*(<=|>=|==|=|<|>|≤|≥|不大于|不小于|不超过|至少|至多|等于)\s*"
        r"([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)|true|false)"
        r"(?:\s*([A-Za-z%°µμ\u4e00-\u9fff][A-Za-z0-9%°µμ/²³\u4e00-\u9fff._-]*))?", text, re.I)
    if comparison is None or not re.search(r"[A-Za-z\u4e00-\u9fff]", comparison.group(1)):
        return "unverifiable"
    if comparison.group(3).lower() in {"true", "false"} and (comparison.group(2) not in {"=", "==", "等于"} or comparison.group(4)):
        return "unverifiable"
    if items is not None and len(criterion["item_ids"]) == 1 and not _matches_target(
            comparison, items[criterion["item_ids"][0]]):
        return "unverifiable"
    return "defined" if criterion["method"].strip() and criterion["evidence_expected"].strip() else "unverifiable"


def criterion_business(criterion: dict[str, Any]) -> dict[str, Any]:
    from comm_board_agent.requirements.analysis import RequirementAnalysisError, normalize_text
    result = {key: normalize_text(criterion[key]) for key in ("method", "pass_condition", "evidence_expected")}
    if not result["method"].strip() or not result["evidence_expected"].strip():
        raise RequirementAnalysisError("invalid_criterion", "Acceptance method and expected evidence must not be blank")
    result["item_ids"] = sorted(set(criterion["item_ids"]))
    result["risk_note"] = normalize_text(criterion["risk_note"]) if criterion["risk_note"] is not None else None
    return result


def checked_criteria(revision: dict[str, Any]) -> list[dict[str, Any]]:
    from comm_board_agent.requirements.analysis import RequirementAnalysisError
    items = {i["item_id"]: i for i in revision["items"]}
    expected_links = {key: [] for key in items}
    results = []
    for record in revision["acceptance_criteria"]:
        if not isinstance(record, dict) or set(record) != set(AcceptanceCriterionSnapshot.model_fields):
            raise RequirementAnalysisError("invalid_criterion_snapshot", "Criterion snapshot fields are invalid")
        try:
            criterion = AcceptanceCriterionSnapshot.model_validate(record).model_dump(mode="json")
        except ValidationError as exc:
            raise RequirementAnalysisError("invalid_criterion_snapshot", "Criterion snapshot type is invalid") from exc
        criterion.update(criterion_business(criterion))
        if criterion["project_id"] != revision["project_id"] or criterion["revision_id"] != revision["revision_id"]:
            raise RequirementAnalysisError("invalid_criterion_snapshot", "Criterion belongs to a different project/revision")
        if not set(criterion["item_ids"]) <= set(items) or any(items[key]["status"] == "withdrawn" for key in criterion["item_ids"]):
            raise RequirementAnalysisError("invalid_criterion_item", "Criterion must refer to active items in this revision")
        if criterion["status"] == "defined" and criterion_status(criterion) != "defined":
            raise RequirementAnalysisError("invalid_criterion_status", "A vague criterion cannot be marked defined")
        for item_id in criterion["item_ids"]:
            expected_links[item_id].append(criterion["criterion_id"])
        results.append(criterion)
    if len({c["criterion_id"] for c in results}) != len(results):
        raise RequirementAnalysisError("duplicate_criterion_id", "Criterion IDs must be unique")
    for item_id, item in items.items():
        if set(item["acceptance_criterion_ids"]) != set(expected_links[item_id]):
            raise RequirementAnalysisError("invalid_criterion_link", "Criterion/item references must agree in both directions")
    return results


def apply_criteria(patches: list[dict[str, Any]], current: dict[str, Any] | None, items: list[dict[str, Any]],
                   inputs: dict[str, dict[str, Any]], input_id: str, revision_id: str,
                   project_id: str, now: str, updated_item_ids: list[str], *,
                   evidence_only: frozenset[str] | set[str] = frozenset()) -> tuple[list[dict[str, Any]], set[str], bool]:
    from comm_board_agent.requirements.analysis import RequirementAnalysisError, _current_sources, _unique_sorted, canonical_json
    by_item = {i["item_id"]: i for i in items}
    criteria = {c["criterion_id"]: {**c, "revision_id": revision_id} for c in current["acceptance_criteria"]} if current else {}
    changed_items = set()
    changed = False
    active_ids = {key for key, item in by_item.items() if item["status"] != "withdrawn"}
    for key, criterion in list(criteria.items()):
        retained = sorted(set(criterion["item_ids"]) & active_ids)
        if retained != criterion["item_ids"]:
            changed_items.update(criterion["item_ids"])
            changed = True
            if retained:
                criterion.update(item_ids=retained, status="unverifiable")
            else:
                del criteria[key]
    invalidated = set(updated_item_ids) - evidence_only
    for criterion in criteria.values():
        if criterion["status"] != "defined":
            continue
        # Verifying the source of an unchanged candidate keeps an existing
        # matching threshold, but never revives an obsolete or invalid one.
        if invalidated.intersection(criterion["item_ids"]) or (
                evidence_only.intersection(criterion["item_ids"]) and criterion_status(criterion, by_item) != "defined"):
            criterion["status"] = "unverifiable"
            changed_items.update(criterion["item_ids"])
            changed = True
    update_ids = [p["criterion_id"] for p in patches if p["operation"] == "update"]
    if len(update_ids) != len(set(update_ids)):
        raise RequirementAnalysisError("duplicate_criterion_update", "A criterion can only be updated once per proposal")
    if any(key not in criteria for key in update_ids):
        raise RequirementAnalysisError("criterion_not_found", "Updated criterion must exist in the current project revision")
    # The retry digest treats patches as a multiset. Apply all updates before
    # deciding whether an add is redundant in the FINAL updated state, then
    # process each group in the same canonical order used for semantic identity.
    normalized = [{**patch, **criterion_business(patch), "sources": _unique_sorted(patch["sources"])} for patch in patches]
    ordered = sorted(normalized, key=lambda p: (p["operation"] != "update", canonical_json(p).encode("utf-8")))
    proposed = set()
    for patch in ordered:
        _current_sources(patch["sources"], inputs, input_id)
        business = criterion_business(patch)
        if not set(business["item_ids"]) <= set(by_item) or any(by_item[key]["status"] == "withdrawn" for key in business["item_ids"]):
            raise RequirementAnalysisError("invalid_criterion_item", "Criterion must refer to active items in this project revision")
        signature = canonical_json(business)
        if signature in proposed:
            raise RequirementAnalysisError("duplicate_criterion_patch", "Repeated criterion patches are not allowed")
        proposed.add(signature)
        status = criterion_status(business, by_item)
        if patch["operation"] == "update":
            key = patch["criterion_id"]
            previous = criteria[key]
            if (criterion_business(previous) == business and previous["status"] == status
                    and not invalidated.intersection(previous["item_ids"])):
                raise RequirementAnalysisError("content_change_required", "An unchanged criterion cannot consume an input")
            changed_items.update(previous["item_ids"])
            criteria[key] = {**previous, **business, "status": status}
        else:
            if any(criterion_business(existing) == business for existing in criteria.values()):
                continue
            key = uuid4().hex
            criteria[key] = {**business, "criterion_id": key, "revision_id": revision_id,
                             "project_id": project_id, "created_at": now, "status": status}
        changed_items.update(business["item_ids"])
        changed = True
    signatures = [canonical_json(criterion_business(c)) for c in criteria.values()]
    if len(signatures) != len(set(signatures)):
        raise RequirementAnalysisError("duplicate_criterion", "The resulting revision cannot contain identical criteria")
    for item in items:
        links = sorted(c["criterion_id"] for c in criteria.values() if item["item_id"] in c["item_ids"])
        if item["acceptance_criterion_ids"] != links:
            changed_items.add(item["item_id"])
            item["acceptance_criterion_ids"] = links
    return sorted(criteria.values(), key=lambda c: c["criterion_id"]), changed_items, changed


def criterion_provenance(proposal: Any, revision: dict[str, Any]) -> list[dict[str, Any]]:
    """Criterion provenance is audited; rule references include their clause digest.

    Preserve the existing user-text audit envelope for replay compatibility.
    """
    from comm_board_agent.requirements.analysis import RequirementAnalysisError, _unique_sorted
    from comm_board_agent.requirements.rules import resolve_rule
    records = []
    for patch in proposal.model_dump(mode="json")["criterion_patches"]:
        if patch["operation"] == "update":
            matches = [c for c in revision["acceptance_criteria"] if c["criterion_id"] == patch["criterion_id"]
                       and criterion_business(c) == criterion_business(patch)]
        else:
            matches = [c for c in revision["acceptance_criteria"] if criterion_business(c) == criterion_business(patch)]
        if len(matches) != 1:
            raise RequirementAnalysisError("invalid_criterion_provenance", "Criterion audit does not identify exactly one saved criterion")
        criterion = matches[0]
        records.append({"criterion_id": criterion["criterion_id"], "operation": patch["operation"],
                        "input_id": proposal.input_id,
                        "sources": _unique_sorted([resolve_rule(source) if source["kind"] == "rule" else source
                                                   for source in patch["sources"]])})
    return _unique_sorted(records)
