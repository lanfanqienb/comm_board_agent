"""Electrical and numeric checks shared across device types.

Only explicit measurements from the same scope are comparable. These checks
do not bind a package or establish completeness of a device specification.
"""
from __future__ import annotations

from decimal import Decimal, localcontext
import re
from uuid import uuid4

from comm_board_agent.requirements.rules import MAX_DECIMAL_CHARACTERS, UNIT_NORMALIZERS, _decimal_text, normalize_measurement


POWER = ("input_voltage_v", "input_current_budget_ma", "target_power_voltage_v", "target_power_current_ma")
LEVELS = ("board_logic_v", "target_logic_v")
TEMPERATURE = ("operating_temp_min_c", "operating_temp_max_c")
_ROLES = {
    POWER[0]: ("V", r"(?:总|标称)?输入(?:标称)?电压"),
    POWER[1]: ("mA", r"(?:总输入电流(?:预算|上限)?|输入电流(?:预算|上限)|最大输入电流)"),
    POWER[2]: ("V", r"(?:目标板?供电|(?:目标板?)?输出)电压"),
    POWER[3]: ("mA", r"(?:(?:目标板?|输出)?最大负载电流|最大输出电流|输出电流上限)"),
    LEVELS[0]: ("V", r"(?:板端|主控端|控制器端)(?:IO|逻辑|信号)?电平"),
    LEVELS[1]: ("V", r"(?:目标端|传感器端|外设端)(?:IO|逻辑|信号)?电平"),
    TEMPERATURE[0]: ("°C", r"(?:工作温度下限|最低工作温度)"),
    TEMPERATURE[1]: ("°C", r"(?:工作温度上限|最高工作温度)"),
}
_MEASUREMENT = r"\s*(?:为|是|[:：=]|最多|不超过)?\s*([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*(mV|V|mA|A|°C)"

_VALUE = r"(?:[5-9][NEO](?:1\.5|1|2)|[一二两三四八](?=\s*路)|[+-]?(?:\d+(?:\.\d+)?|\.\d+))"
_UNIT = r"(?:mA|A|mV|V|bps|°C|mm|路)"
_REPLACEMENT = re.compile(
    rf"(?<![A-Za-z0-9_.])(?:(?:从|由|(?i:from))\s*)?{_VALUE}(?:\s*(?P<old>{_UNIT}))?\s*"
    r"(?:改成|改为|改到|调整为|调整到|调整至|更改为|换成|→|->|(?i:\bto)\s+)\s*"
    rf"(?P<new>(?:最多|不超过)?\s*{_VALUE}(?:\s*(?P<unit>{_UNIT}))?)(?![A-Za-z0-9_.])"
)


def current_assertion(clause: str, start: int, end: int) -> str | None:
    """Keep only the new operand of one fully cited, same-dimension change."""
    matches = list(_REPLACEMENT.finditer(clause))
    if not matches:
        return clause[start:end]
    if len(matches) != 1:
        return None
    change = matches[0]
    if (start > change.start() or end < change.end()
            or re.search(r"能否|假设|建议|考虑|计划|比如|例如|是否|如果|未确定|不确定|不要|不把|暂不|不改|[?？]", clause)):
        return None
    old, new = change.group("old", "unit")
    if old and UNIT_NORMALIZERS.get(old, (old,))[0] != UNIT_NORMALIZERS.get(new, (new,))[0]:
        return None
    return clause[start:change.start()] + change.group("new") + clause[change.end():end]


def exceeds(lower, upper):
    return Decimal(lower) > Decimal(upper)


def different_levels(left, right):
    return Decimal(left) != Decimal(right)


def power_balance(revision, rule, version, items):
    """Return exact load minus ideal input in mW, with immutable operands."""
    numbers = [Decimal(items[key]["value"]) for key in POWER]
    with localcontext() as context:
        context.prec = min(4 * MAX_DECIMAL_CHARACTERS + 20, sum(len(n.as_tuple().digits) for n in numbers) + 10)
        difference = numbers[2] * numbers[3] - numbers[0] * numbers[1]
    return {"calculation_id": uuid4().hex, "project_id": revision["project_id"],
            "rule_id": rule + ":power_budget_precheck", "rule_version": version,
            "operands": [{"key": key, "value": items[key]["value"], "unit": items[key]["unit"],
                          "sources": items[key]["sources"]} for key in sorted(POWER)],
            "result": _decimal_text(str(difference)), "result_unit": "mW", "created_at": revision["created_at"]}


def _role(item, inputs, evidence_semantics_version):
    # Match the entire original clause, not a cropped quote that hides a
    # negation, qualifier, conflicting number or an unrelated circuit.
    roles = set()
    for source in item["sources"]:
        if source["kind"] != "user_text":
            continue
        raw = inputs[source["input_id"]]["raw_text"]
        for clause in re.finditer(r"[^，,;；。\n]+", raw):
            text = clause.group().strip()
            start = clause.start() + len(clause.group()) - len(clause.group().lstrip())
            if not text or source["start"] > start or source["end"] < start + len(text):
                continue
            if evidence_semantics_version >= 4:
                text = current_assertion(text, 0, len(text))
                if not text:
                    continue
            for key, (unit, label) in _ROLES.items():
                if item["unit"] != unit:
                    continue
                match = re.fullmatch(label + _MEASUREMENT, text)
                if not match:
                    continue
                try:
                    value, normalized_unit, _ = normalize_measurement(*match.groups())
                except ValueError:
                    continue
                if (normalized_unit == unit and value == str(item["value"])
                        and (unit == "°C" or Decimal(value) > 0)):
                    roles.add(key)
    return next(iter(roles)) if len(roles) == 1 else None


def engineering_groups(revision, inputs):
    groups = {}
    for item in revision["items"]:
        if item["status"] != "user_stated" or item.get("package_id") or not item.get("unit"):
            continue
        scope = item["impact_scope"]
        if len(scope) > 1 or (not scope and len(revision["domain_context"]["domains"]) > 1):
            continue
        key = _role(item, inputs, revision.get("evidence_semantics_version", 1))
        if key:
            group = groups.setdefault(tuple(scope), {})
            group[key] = item if key not in group else None
    for scope, items in sorted(groups.items()):
        yield list(scope), items
