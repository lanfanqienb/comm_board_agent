"""Bind narrowly worded numeric replacements to their current field and test."""
import re

from comm_board_agent.reporting.display import FIELDS
from comm_board_agent.requirements.domains import field_satisfied, package_by_id
from comm_board_agent.requirements.models import RequirementAnalysisProposal

_CHANGE = re.compile(
    r"(?:请)?(?:把|将)?(?P<label>[\u4e00-\u9fffA-Za-z]{2,16})"
    r"(?:从|由)\s*(?P<old>\d+(?:\.\d+)?)\s*(?P<unit>[A-Za-z%°℃]+)\s*"
    r"(?:改成|改为|调整为|调整到|改到|更改为)\s*(?P<new>\d+(?:\.\d+)?)\s*(?P=unit)"
    r"(?:[，,]\s*(?P<other>[\u4e00-\u9fffA-Za-z]{2,16}?)(?:仍然保持|保持|仍为|仍然为|还是|依然为)"
    r"\s*(?P<same>\d+(?:\.\d+)?)\s*(?P<otherunit>[A-Za-z%°℃]+)(?:不变)?)?[。.]?"
)


def explicit_edit(revision, row, inputs):
    """Exact field, previous value, units and optional unchanged field must all agree."""
    if not revision:
        return None
    raw = row["raw_text"]
    match = _CHANGE.fullmatch(raw.strip())
    if not match or match["old"] == match["new"] or len(match["new"]) > 20:
        return None

    def find(label, value, unit):
        found = [i for i in revision["items"] if i["status"] == "user_stated"
                 and FIELDS.get(i.get("requirement_key")) == label and i["unit"] == unit
                 and str(i["value"]) == value]
        return found[0] if len(found) == 1 else None

    item = find(match["label"], match["old"], match["unit"])
    if not item or not item.get("package_id"):
        return None
    if match["other"]:
        other = find(match["other"], match["same"], match["otherunit"])
        if not other or item is other:
            return None
    source = dict(kind="user_text", input_id=row["input_id"], start=0, end=len(raw), quote=raw)
    value = match["new"]
    if type(item["value"]) is int:
        if not re.fullmatch("[0-9]+", value):
            return None
        value = int(value)
    patch = {key: item[key] for key in ("item_id", "category", "priority", "status", "verification_method",
                                       "package_id", "requirement_key", "impact_scope", "unit")}
    patch.update(operation="update", value=value, sources=[source],
                 content=f"{match['label']}为 {value} {item['unit']}")
    package = next(b for b in revision["applied_rule_packages"] if b["package_id"] == item["package_id"])
    field = package_by_id(package["package_id"], package["version"]).configuration["required_information_rules"][item["requirement_key"]]
    if not field_satisfied(patch, field, inputs, evidence_semantics_version=4):
        return None
    criteria = []
    # Only replace a literal direct threshold. Leave derived tests, different
    # role labels and compound conditions to the ordinary invalidation path.
    pattern = (re.escape(match["label"]) + r"\s*(?:<=|>=|==|=|≤|≥|<|>)\s*"
               + r"(?P<number>" + re.escape(match["old"]) + r")\s*" + re.escape(match["unit"]))
    for c in revision["acceptance_criteria"]:
        if c["item_ids"] != [item["item_id"]] or c["status"] != "defined":
            continue
        text = c["pass_condition"]
        direct = re.fullmatch(pattern, text)
        if not direct or any(match["old"] in (c[k] or "") for k in ("method", "risk_note", "evidence_expected")):
            continue
        criteria.append(dict(operation="update", sources=[source],
            pass_condition=text[:direct.start("number")] + match["new"] + text[direct.end("number"):],
            **{k: c[k] for k in ("criterion_id", "item_ids", "method", "evidence_expected", "risk_note")}))
    return RequirementAnalysisProposal.model_validate(dict(input_id=row["input_id"],
        expected_revision=revision["revision_id"], item_patches=[patch], criterion_patches=criteria))


def complete_edit(proposal, revision, inputs):
    """Expand a cropped but valid new-value citation only after an independent match."""
    row = inputs[proposal.input_id]
    if not revision or len(proposal.item_patches) != 1 or re.search("[，,]", row["raw_text"]):
        return proposal
    item = proposal.item_patches[0]
    if item.operation != "update" or not item.package_id:
        return proposal
    edit = explicit_edit(revision, row, inputs)
    if not edit:
        return proposal
    from comm_board_agent.requirements.analysis import _current_sources, RequirementAnalysisError
    correct = edit.item_patches[0]
    if any(getattr(item, k) != getattr(correct, k) for k in (
            "item_id", "value", "unit", "requirement_key", "package_id", "impact_scope", "priority", "status")):
        raise RequirementAnalysisError("invalid_source", "Update does not match the explicit field replacement")
    original = _current_sources([s.model_dump(mode="json") for s in item.sources], inputs, proposal.input_id)
    raw = row["raw_text"]
    pos = raw.rfind(str(correct.value))
    if pos < 0 or not any(s.get("input_id") == row["input_id"] and s["start"] <= pos
                          and s["end"] >= pos + len(str(correct.value)) for s in original):
        raise RequirementAnalysisError("invalid_source", "Quote the new value of the field replacement")
    return proposal.model_copy(update={"item_patches": edit.item_patches,
                                       "criterion_patches": proposal.criterion_patches or edit.criterion_patches})
