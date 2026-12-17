"""Immutable local rules and exact, bounded decimal measurement normalization.

These are provenance rules, not domain completeness or hardware feasibility rules.
Old versions must remain registered when future versions are added.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from types import MappingProxyType
from typing import Any, Mapping

from comm_board_agent.requirements.packages import DOMAIN_PACKAGES


@dataclass(frozen=True)
class LocalRule:
    rule_id: str
    version: str
    clauses: Mapping[str, str]

    def __post_init__(self) -> None:
        object.__setattr__(self, "clauses", MappingProxyType(dict(self.clauses)))


LOCAL_RULES = MappingProxyType({
    ("generic-engineering", "1"): LocalRule("generic-engineering", "1", {
        "validation:power_budget_precheck": "Maximum output power cannot exceed ideal available input power.",
        "validation:logic_level_consistency": "Different endpoint levels require explicit conversion or clarification.",
        "validation:temperature_order": "The minimum operating temperature cannot exceed the maximum.",
    }),
    **{(package.package_id, package.version): LocalRule(package.package_id, package.version, package.rule_clauses())
       for package in DOMAIN_PACKAGES.values()},
    ("generic-clarification", "1"): LocalRule("generic-clarification", "1", {
        "candidate-question": "A model candidate question has unverified necessity; it does not establish blocking or completeness.",
    }),
    ("generic-unit-normalization", "1"): LocalRule("generic-unit-normalization", "1", {
        "explicit-electrical-units": "Explicit mV/V normalize to V by decimal powers -3/0; explicit A/mA normalize to mA by powers 3/0. Preserve source text. Unknown units are not converted.",
    }),
    ("generic-user-assumption", "1"): LocalRule("generic-user-assumption", "1", {
        "user-proposed-design-boundary": "A user explicitly proposed this design assumption in the quoted source. Preserve its identity as an assumption, disclose impact/risk, and require a separate trusted user acceptance bound to its content; this is not an engineering default, measurement, or design approval.",
    }),
})
ASSUMPTION_RULE_SOURCE = MappingProxyType({"kind": "rule", "rule_id": "generic-user-assumption",
    "rule_version": "1", "clause": "user-proposed-design-boundary"})
UNIT_RULE_SOURCE = MappingProxyType({"kind": "rule", "rule_id": "generic-unit-normalization",
                                     "rule_version": "1", "clause": "explicit-electrical-units"})
UNIT_NORMALIZERS = MappingProxyType({"mV": ("V", -3), "V": ("V", 0), "A": ("mA", 3), "mA": ("mA", 0)})
MAX_DECIMAL_CHARACTERS = 10_000
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")
_NONFINITE = re.compile(r"[+-]?(?:s?nan[0-9]*|inf(?:inity)?)\Z", re.I)
_IDENTIFIER = re.compile(r"(?:0[0-9]+|[0-9]+[Ee][0-9]+)")


def reject_invalid_unicode(value: Any) -> Any:
    """Validate raw strings, including quotes/keys, without normalizing originals."""
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValueError("Isolated Unicode surrogate code points are not allowed") from exc
    elif isinstance(value, dict):
        for key, item in value.items():
            reject_invalid_unicode(key)
            reject_invalid_unicode(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            reject_invalid_unicode(item)
    return value


def resolve_rule(source: dict[str, Any]) -> dict[str, Any]:
    from comm_board_agent.requirements.analysis import RequirementAnalysisError
    rule = LOCAL_RULES.get((source["rule_id"], source["rule_version"]))
    if rule is None or source["clause"] not in rule.clauses:
        raise RequirementAnalysisError("invalid_rule", "Rule id, version or clause is not registered")
    payload = {"rule_id": rule.rule_id, "rule_version": rule.version,
               "clause": source["clause"], "content": rule.clauses[source["clause"]]}
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return {**source, "rule_digest": hashlib.sha256(encoded.encode("utf-8")).hexdigest()}


def _decimal_text(text: str, power: int = 0) -> str:
    if len(text) > MAX_DECIMAL_CHARACTERS:
        raise ValueError("Decimal input exceeds the 10000-character limit")
    try:
        number = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError("Decimal exponent or coefficient is unsupported") from exc
    sign, digits, exponent = number.as_tuple()
    if not number.is_finite():
        raise ValueError("Measurements must be finite")
    if not any(digits):
        return "0"
    exponent += power
    coefficient = "".join(str(digit) for digit in digits).lstrip("0")
    while coefficient.endswith("0"):
        coefficient = coefficient[:-1]
        exponent += 1
    point = len(coefficient) + exponent
    length = ((point if point >= len(coefficient) else len(coefficient) + 1)
              if point > 0 else 2 - point + len(coefficient)) + sign
    if length > MAX_DECIMAL_CHARACTERS:
        raise ValueError("Expanded decimal exceeds the 10000-character limit")
    if point <= 0:
        result = "0." + "0" * (-point) + coefficient
    elif point >= len(coefficient):
        result = coefficient + "0" * (point - len(coefficient))
    else:
        result = coefficient[:point] + "." + coefficient[point:]
    return ("-" if sign else "") + result


def normalize_measurement(value: Any, unit: str | None) -> tuple[Any, str | None, bool]:
    """Support JSON scalars/ordered one-dimensional scalar arrays; never floats.

    Integer counts and booleans remain typed with no unit. A known measurement
    unit requires explicit numeric operands; unknown units retain their spelling.
    Unitless integer strings with leading zeroes and exponent-like identifiers
    (0603, 8E1, 1E12) retain their spelling. An explicit unit denotes a
    measurement and still permits scientific notation.
    Array order is meaningful; domain-specific set semantics do not exist here.
    """
    reject_invalid_unicode(value)
    reject_invalid_unicode(unit)
    if unit is not None:
        if not isinstance(unit, str) or not unit.strip():
            raise ValueError("A specified measurement unit must be nonblank text")
        unit = unicodedata.normalize("NFC", unit.replace("\r\n", "\n").replace("\r", "\n"))
    normalizer = UNIT_NORMALIZERS.get(unit)
    values = value if isinstance(value, list) else [value]
    result = []
    converted = False
    for item in values:
        if isinstance(item, (dict, list, tuple, float)):
            raise ValueError("Values must be JSON scalars or one-dimensional scalar arrays; floats are forbidden")
        if item is None or isinstance(item, bool):
            if item is not None and normalizer:
                raise ValueError("A physical measurement cannot be boolean")
            result.append(item)
        elif isinstance(item, int):
            if normalizer:
                result.append(_decimal_text(str(item), normalizer[1]))
                converted = True
            else:
                result.append(item)
        elif isinstance(item, str):
            if _NONFINITE.fullmatch(item.strip()):
                raise ValueError("Measurements must be finite")
            if unit is None and _IDENTIFIER.fullmatch(item):
                result.append(item)
            elif _NUMBER.fullmatch(item):
                result.append(_decimal_text(item, normalizer[1] if normalizer else 0))
                converted = converted or bool(normalizer)
            else:
                if normalizer:
                    raise ValueError("A known physical unit requires an explicit numeric value")
                result.append(unicodedata.normalize("NFC", item.replace("\r\n", "\n").replace("\r", "\n")))
        else:
            raise ValueError("Value is not a supported JSON scalar")
    return (result if isinstance(value, list) else result[0], normalizer[0] if converted else unit, converted)
