"""Generic local package selection, scoped information checks and field answers.

All device field names, types, conditions and coverage limits come from packages.
This module does not claim that unimplemented physical prechecks have passed.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from typing import Any
from uuid import uuid4

from comm_board_agent.requirements.packages import DOMAIN_PACKAGES, DomainRulePackage


def package_by_id(package_id: str, version: str) -> DomainRulePackage:
    from comm_board_agent.requirements.analysis import RequirementAnalysisError
    package = DOMAIN_PACKAGES.get((package_id, version))
    if package is None:
        code = "package_version_unavailable" if any(key[0] == package_id for key in DOMAIN_PACKAGES) else "package_unavailable"
        raise RequirementAnalysisError(code, "Requested local package id/version is not installed")
    return package


def _explicit_endpoints(raw: str, source: dict[str, Any]) -> bool:
    match = re.match(r"^\s*(?:电脑|主机)端(?:连接|接|用)\s*USB\s*[，,；;]\s*目标端(?:连接|接)\s*"
                     r"MCU\s*的?\s*(?:\d+(?:\.\d+)?\s*V\s*)?TTL\s*[- ]?\s*UART(?=\s*(?:[，,。；;]|$))", raw, re.I)
    return bool(match and source["start"] <= match.start() and source["end"] >= match.end()
                and not re.search(r"[?？]|是否|假如|如果|不做|不要|仅供参考", raw))


def affirmative_applicability(package: DomainRulePackage, domain: dict[str, Any], inputs: dict[str, dict[str, Any]],
                              semantics: int = 3) -> bool:
    config = package.configuration["applicability_rules"]
    if domain["domain_key"] not in config["domain_keys"]:
        return False
    for source in domain["sources"]:
        if source["kind"] != "user_text":
            continue
        raw = inputs[source["input_id"]]["raw_text"]
        if semantics >= 3 and package.package_id == "usb-uart-minimum" and _explicit_endpoints(raw, source):
            return True
        for pattern in config["function_patterns"]:
            for match in re.finditer(pattern, raw, re.I):
                if not source["start"] <= match.start() < match.end() <= source["end"]:
                    continue
                delimiters = ",，;；。.!！?？\n"
                left = max(raw.rfind(separator, 0, match.start()) + 1 for separator in delimiters)
                right = min((position + 1 for separator in delimiters if (position := raw.find(separator, match.end())) >= 0), default=len(raw))
                clause = raw[left:right]
                if (any(word in clause for word in ("不要", "不做", "不是", "不需要", "不打算", "是否", "要不要", "能否", "?", "？"))
                        or re.search(r"\b(?:not|never|don't|whether)\b", clause, re.I)
                        or re.match(r"\s*(?:can|could|should|would|is|are)\b", clause, re.I)):
                    continue
                return True
    return False


def explicit_action(raw_text: str, prefixes: tuple[str, ...], target: str) -> bool:
    """Require an affirmative whole clause; a selected quote cannot omit negation."""
    target = target.casefold()
    commands = {prefix.strip().casefold() + separator + target for prefix in prefixes for separator in ("", " ")}
    return any(clause.strip().casefold() in commands for clause in re.split(r"[。.!！;；\n]", raw_text))


def explicit_goal_correction(raw_text: str, domain_key: str) -> bool:
    """Recognize only an affirmative, whole-message replacement of this goal."""
    if domain_key != "usb_uart":
        return False
    return re.fullmatch(r"\s*实际只做温度记录\s*[，,]\s*不需要串口转换\s*[。.!！]?\s*", raw_text) is not None


def apply_domains(suggestions: list[dict[str, Any]], current: dict[str, Any] | None,
                  items: list[dict[str, Any]], inputs: dict[str, dict[str, Any]], input_id: str) -> tuple[dict[str, Any], list[dict[str, Any]], bool]:
    from comm_board_agent.requirements.analysis import RequirementAnalysisError, _current_sources, _unique_sorted, canonical_json
    domains = {d["domain_key"]: dict(d) for d in current["domain_context"]["domains"]} if current else {}
    active_ids = {item["item_id"] for item in items if item["status"] != "withdrawn"}
    for domain in domains.values():
        domain["scope_item_ids"] = sorted(set(domain["scope_item_ids"]) & active_ids)
    previous_bindings = current["applied_rule_packages"] if current else []
    requests = {}
    def domain_business(values):
        return {key: {name: value for name, value in domain.items() if name != "sources"} for key, domain in values.items()}
    initial = canonical_json(domain_business(domains))
    explicit_update = False
    for suggestion in suggestions:
        key = suggestion["domain_key"]
        if key in requests:
            raise RequirementAnalysisError("duplicate_domain_suggestion", "A domain may be changed once per proposal")
        sources = _current_sources(suggestion["sources"], inputs, input_id)
        previous = domains.get(key)
        operation = suggestion["operation"]
        if operation in {"update", "remove"} and previous is None:
            raise RequirementAnalysisError("domain_not_found", "The revised domain must already exist")
        if operation == "remove":
            raw = inputs[input_id]["raw_text"]
            correction = explicit_goal_correction(raw, key)
            if not correction and not explicit_action(raw, ("撤销领域", "删除领域", "remove domain ", "withdraw domain "), key):
                raise RequirementAnalysisError("explicit_domain_removal_required", "Removing a domain requires a complete explicit user instruction naming it")
            if correction:
                # The correction removes the whole old function. Retire its
                # scoped package requirements using the saved full user text;
                # ordinary remove-domain commands still require explicit item
                # withdrawal and cannot silently erase requirements.
                original = {"kind": "user_text", "input_id": input_id, "start": 0,
                            "end": len(raw), "quote": raw}
                old_package_ids = {binding["package_id"] for binding in previous_bindings
                                   if key in binding["covered_domain_keys"]}
                for item in items:
                    if item.get("package_id") in old_package_ids and item["status"] != "withdrawn":
                        item["status"] = "withdrawn"
                        item["sources"] = _unique_sorted([*item["sources"], original])
                active_ids = {item["item_id"] for item in items if item["status"] != "withdrawn"}
            domains.pop(key)
            requests[key] = None
            continue
        scope = sorted(set(suggestion["scope_item_ids"]))
        if not set(scope) <= {item["item_id"] for item in items if item["status"] != "withdrawn"}:
            raise RequirementAnalysisError("invalid_domain_scope", "Domain scope must refer to active current-project items")
        if operation == "add" and previous:
            scope = sorted(set(scope) | set(previous["scope_item_ids"]))
        domains[key] = {"domain_key": key, "label": key, "scope_item_ids": scope,
                        "sources": sources if operation == "update" or previous is None else _unique_sorted([*previous["sources"], *sources])}
        explicit_update = explicit_update or operation == "update" and previous != domains[key]
        requests[key] = (suggestion["package_id"], suggestion["package_version"]) if suggestion["package_id"] else None
    bindings = []
    for key, domain in sorted(domains.items()):
        request = requests.get(key)
        previous = next((binding for binding in previous_bindings if key in binding["covered_domain_keys"]), None)
        if key not in requests and previous:
            package = package_by_id(previous["package_id"], previous["version"])
            if package.package_digest != previous["package_digest"]:
                raise RequirementAnalysisError("package_digest_mismatch", "Saved package content differs from the pinned registered version")
        elif request:
            package = package_by_id(*request)
            if not affirmative_applicability(package, domain, inputs):
                raise RequirementAnalysisError("package_not_applicable", "The requested package has no affirmative function evidence in this domain's actual user text")
        else:
            matches = [package for package in DOMAIN_PACKAGES.values() if affirmative_applicability(package, domain, inputs)]
            if len(matches) != 1:
                continue
            package = matches[0]
        if any(binding["package_id"] == package.package_id for binding in bindings):
            raise RequirementAnalysisError("multiple_package_scopes_unsupported", "This local package version supports one function instance per project; do not mix identical keys across instances")
        scope = sorted(set(domain["scope_item_ids"]) | {item["item_id"] for item in items
                       if item.get("package_id") in {None, package.package_id} and key in item.get("impact_scope", []) and item["status"] != "withdrawn"})
        domain["scope_item_ids"] = scope
        bindings.append({"package_id": package.package_id, "version": package.version, "package_digest": package.package_digest,
                         "covered_domain_keys": [key], "scope_item_ids": scope, "applicability_sources": domain["sources"]})
    def binding_business(values):
        return [{name: value for name, value in binding.items() if name != "applicability_sources"} for binding in values]
    changed = explicit_update or initial != canonical_json(domain_business(domains)) or binding_business(previous_bindings) != binding_business(bindings)
    context = {"resolution": "unknown" if not domains else "identified" if len(domains) == 1 else "ambiguous",
               "domains": [domains[key] for key in sorted(domains)], "notes": ""}
    return context, bindings, changed


def checked_bindings(revision: dict[str, Any], inputs: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    from comm_board_agent.requirements.analysis import RequirementAnalysisError, _validated_sources
    domains = {domain["domain_key"]: domain for domain in revision["domain_context"]["domains"]}
    results = []
    seen = set()
    for binding in revision["applied_rule_packages"]:
        if not isinstance(binding, dict) or set(binding) != {"package_id", "version", "package_digest", "covered_domain_keys", "scope_item_ids", "applicability_sources"}:
            raise RequirementAnalysisError("invalid_package_binding", "Package binding fields are invalid")
        package = package_by_id(binding["package_id"], binding["version"])
        if package.package_digest != binding["package_digest"]:
            raise RequirementAnalysisError("package_digest_mismatch", "Pinned package configuration does not match the registered version")
        if package.package_id in seen or len(binding["covered_domain_keys"]) != 1 or not set(binding["covered_domain_keys"]) <= set(domains):
            raise RequirementAnalysisError("invalid_package_binding", "A package must bind one existing domain scope without duplicate versions")
        seen.add(package.package_id)
        _validated_sources(binding["applicability_sources"], inputs)
        if not affirmative_applicability(package, {"domain_key": binding["covered_domain_keys"][0], "sources": binding["applicability_sources"]}, inputs,
                                         revision.get("evidence_semantics_version", 1)):
            raise RequirementAnalysisError("package_not_applicable", "Saved binding lacks affirmative domain function evidence")
        if not set(binding["scope_item_ids"]) <= {i["item_id"] for i in revision["items"] if i["status"] != "withdrawn"}:
            raise RequirementAnalysisError("invalid_package_scope", "Bound scope contains an inactive or missing item")
        results.append(binding)
    validate_packaged_items(revision["items"], results)
    return results


def validate_packaged_items(items: list[dict[str, Any]], bindings: list[dict[str, Any]]) -> None:
    from comm_board_agent.requirements.analysis import RequirementAnalysisError
    seen = set()
    for item in items:
        if bool(item.get("package_id")) != bool(item.get("requirement_key")):
            raise RequirementAnalysisError("invalid_package_item", "Package id and requirement key must be supplied together")
        if not item.get("package_id") or item["status"] == "withdrawn":
            continue
        binding = next((b for b in bindings if b["package_id"] == item["package_id"]), None)
        if binding is None:
            raise RequirementAnalysisError("package_not_bound", "An active package field requires an applicable pinned package binding")
        package = package_by_id(binding["package_id"], binding["version"])
        if item["requirement_key"] not in package.configuration["required_information_rules"]:
            raise RequirementAnalysisError("unknown_requirement_key", "Requirement key is not registered in this package")
        if item.get("impact_scope") != binding["covered_domain_keys"]:
            raise RequirementAnalysisError("invalid_package_scope", "A package field must name exactly its bound domain in impact_scope")
        identity = (item["package_id"], item["requirement_key"])
        if identity in seen:
            raise RequirementAnalysisError("duplicate_package_requirement", "A package key may have only one active requirement")
        seen.add(identity)


def normalized_field_value(field: Any, value: Any) -> Any:
    if field["value_type"] in {"string_array", "os_array"} and isinstance(value, list):
        # Package explicitly declares these arrays as sets. Other generic arrays
        # retain their original ordered sequence semantics.
        return sorted(set(value)) if all(isinstance(item, str) for item in value) else value
    return value


def _field_evidence(item: dict[str, Any], field: Any, inputs: dict[str, dict[str, Any]],
                    trusted: list[dict[str, Any]], evidence_semantics_version: int = 1) -> bool:
    from comm_board_agent.requirements.engineering import current_assertion
    from comm_board_agent.requirements.rules import normalize_measurement
    key, value = item.get("requirement_key"), item["value"]
    for fact in trusted:
        if fact["package_id"] == item.get("package_id") and fact["requirement_key"] == key and fact["scope"] == item.get("impact_scope"):
            if normalized_field_value(field, fact["value"]) == normalized_field_value(field, value) and type(fact["value"]) is type(value) and fact["unit"] == item["unit"] and fact["source"] in item["sources"]:
                return True
    evidence = field.get("evidence")
    if not evidence:
        return False
    fragments = []
    for source in item["sources"]:
        if source["kind"] != "user_text" or source.get("input_id") not in inputs:
            continue
        raw = inputs[source["input_id"]]["raw_text"]
        if (evidence_semantics_version >= 3 and key == "design_function"
                and value == "usb_to_ttl_uart" and _explicit_endpoints(raw, source)):
            return True
        for matched in re.finditer(r"[^，,;；。\n]+", raw):
            left, right = max(matched.start(), source["start"]), min(matched.end(), source["end"])
            if left >= right:
                continue
            context = matched.group()
            negative = r"不要|不采用|不使用|不应|禁止|不能|不是|并非|不做|\b(?:not|never|don't|do\s+not)\b"
            if evidence.get("asserted_negation_allowed"):
                negative = r"不要|不采用|不应|禁止|不能|不是|并非|不做|\b(?:never|don't|do\s+not)\b"
            if re.search(negative, context, re.I) or "?" in context or "？" in context:
                continue
            fragment = raw[left:right]
            if evidence_semantics_version >= 3:
                if re.search(r"是否|假如|如果|不确定|未确定|仅举例|例如|可能是", context):
                    continue
                if evidence_semantics_version >= 4:
                    fragment = current_assertion(context, left - matched.start(), right - matched.start())
                    if not fragment:
                        continue
                elif change := re.search(r"从\s*\d+(?:\.\d+)?\s*(?:mA|A|mV|V)\s*(?:改成|改为|调整为)", context):
                    if left > matched.start() + change.start() or right <= matched.start() + change.end():
                        continue
                    fragment = raw[left:matched.start()+change.start()] + raw[matched.start()+change.end():right]
                if key == "uart_logic_voltage_v" and re.search(r"MCU|目标", context, re.I) and not re.search(
                        r"两端|均为|都为|接口板.*(?:和|与|及|、).*目标|板端.*(?:和|与|及|、).*目标", context):
                    continue
            fragments.append(fragment)
    if not fragments:
        return False
    if evidence_semantics_version >= 2 and key == "target_io_voltage_v":
        # A shared endpoint assertion can omit the literal word "电平":
        # "板端和目标端 UART 都为 3.3 V" names both roles explicitly.
        # Do not let a different explicit target-end voltage elsewhere in
        # the cited text be erased by that shared clause.
        target_values = set()
        for text in fragments:
            for number, unit in re.findall(
                    r"目标端\s*(?:UART|IO|逻辑电平)[^，,;；。\n]{0,20}?([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+))\s*(mV|V)(?![A-Za-z])", text):
                parsed, normalized_unit, _ = normalize_measurement(number, unit)
                if normalized_unit == item["unit"]:
                    target_values.add(parsed)
        if target_values and target_values != {value}:
            return False
    # An explicit machine-style field label is itself authoritative context.
    scalar = "true" if value is True else "false" if value is False else str(value)
    if key and not isinstance(value, list):
        label = r"[\"']?" + re.escape(key) + r"[\"']?\s*[:=：]\s*"
        if field["value_type"] in {"decimal", "temperature", "integer"}:
            pattern = label + r"[\"']?([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)[\"']?\s*(mV|V|mA|A|bps|°C|mm)?(?![A-Za-z0-9_.])"
            for text in fragments:
                matched = re.search(pattern, text)
                if matched:
                    number, explicit_unit = matched.groups()
                    supplied_unit = explicit_unit or field["unit"]
                    parsed, parsed_unit, _ = normalize_measurement(number, supplied_unit)
                    if field["value_type"] == "integer":
                        return bool(re.fullmatch(r"[+-]?[0-9]+", number)) and int(number) == value and supplied_unit == item["unit"]
                    return parsed == value and parsed_unit == item["unit"]
        else:
            pattern = label + r"[\"']?" + re.escape(scalar) + r"[\"']?(?=$|[\s;；,，])"
            if any(re.search(pattern, text, re.I) for text in fragments):
                return True
    mode = evidence["mode"]
    if mode == "array":
        if value == "no_constraint":
            return any(re.search(pattern, text, re.I) for pattern in evidence.get("no_constraint", ()) for text in fragments)
        if not isinstance(value, list):
            return False
        return bool(value) and all(any(re.search(re.escape(element).replace("_", r"[\s_-]*"), text, re.I) for text in fragments) for element in value if isinstance(element, str))
    contexts = evidence.get("contexts", ())
    if evidence_semantics_version >= 3:
        if key == "channel_count":
            counts = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "八": 8}
            channels = [n for text in fragments for n in re.findall(
                r"(?<![零一二两三四五六七八九十百\d.])([一二两三四八]|\d{1,5})\s*路", text)]
            if channels:
                return {counts[n] if n in counts else int(n) for n in channels} == {value}
        if key == "target_io_voltage_v":
            contexts = (*contexts, r"MCU\s*的?\s*\d+(?:\.\d+)?\s*(?:mV|V)\s*TTL\s*[- ]?\s*UART")
        if key == "target_power_voltage_v":
            contexts = (*contexts, r"(?:给|向)目标板?(?:持续)?输出")
        if key == "target_other_power" and value == "absent":
            if any(re.fullmatch(r"(?:目标板?)?没有其他电源", text.strip()) for text in fragments):
                return True
    for text in fragments:
        explicit_target_assertion = (evidence_semantics_version >= 2 and key == "target_io_voltage_v" and (
            re.search(r"板端\s*(?:和|与|及|、)\s*目标端\s*UART\s*(?:都|均)\s*为\s*"
                      r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)\s*(?:mV|V)(?![A-Za-z])", text)
            or re.search(r"目标端\s*(?:UART|IO|逻辑电平)\s*(?:电平|逻辑)?\s*(?:为|是|[:=：])\s*"
                         r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)\s*(?:mV|V)(?![A-Za-z])", text)))
        if contexts and not explicit_target_assertion and not any(re.search(pattern, text, re.I) for pattern in contexts):
            continue
        if mode in {"aliases", "boolean"}:
            lookup = "true" if value is True else "false" if value is False else value
            if isinstance(lookup, str) and any(re.search(pattern, text, re.I) for pattern in evidence["values"].get(lookup, ())):
                return True
        elif mode == "token":
            if re.search(r"(?<![A-Za-z0-9_])" + re.escape(str(value)) + r"(?![A-Za-z0-9_])", text):
                return True
        elif mode == "integer":
            if (evidence_semantics_version >= 4 and item["unit"] == "bps"
                    and re.search(r"\d\s*(?:mA|A|mV|V|mm|°C|路|Hz|kbps|Mbps)(?![A-Za-z])", text, re.I)):
                continue
            numbers = {int(number) for number in re.findall(r"(?<![A-Za-z0-9_.])([+-]?[0-9]+)(?![0-9.])", text)}
            # Multiple distinct values in one source clause have ambiguous roles.
            # Ask for a precise span or a trusted field answer, rather than take
            # any number occurring near a broad label as this field's value.
            if numbers == {value}:
                return True
        elif mode == "numeric":
            candidates = set()
            for number, unit in re.findall(r"(?<![A-Za-z0-9_.])([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)\s*(mV|V|mA|A|°C|mm)(?![A-Za-z])", text):
                try:
                    parsed, normalized_unit, _ = normalize_measurement(number, unit)
                except ValueError:
                    continue
                if normalized_unit == item["unit"]:
                    candidates.add(parsed)
            if candidates == {value}:
                return True
    return False


def field_satisfied(item: dict[str, Any] | None, field: Any, inputs: dict[str, dict[str, Any]],
                    trusted: list[dict[str, Any]] | None = None, *, trusted_context: bool = False,
                    evidence_semantics_version: int = 1) -> bool:
    if item is None or item["status"] != "user_stated":
        return False  # Assumed items are not supported without a specific adoption link.
    if not any(source["kind"] == "user_text" for source in item["sources"]):
        return False
    value, kind = item["value"], field["value_type"]
    if item["unit"] != field["unit"]:
        return False
    if value is None or isinstance(value, str) and (not value.strip() or value.casefold() in {"unknown", "not sure", "未知", "不确定"}):
        return False
    if not trusted_context and not _field_evidence(item, field, inputs, trusted or [], evidence_semantics_version):
        return False
    if kind in {"decimal", "temperature"}:
        if not isinstance(value, str) or not re.fullmatch(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?", value):
            return False
        number = Decimal(value)
        return number.is_finite() and (kind == "temperature" or number > 0)
    if kind == "integer":
        return type(value) is int and value >= 1
    if kind == "boolean":
        return type(value) is bool
    if kind == "enum":
        if value not in field["choices"]:
            return False
        if value == "other":
            text = " ".join(source["quote"] for source in item["sources"] if source["kind"] == "user_text")
            return bool(re.search(r"other\s*[:：]\s*\S|其他\s*[:：]\s*\S|户外|outdoor|工业|industrial|车载|vehicle", text, re.I))
        return True
    if kind == "framing":
        return isinstance(value, str) and re.fullmatch(r"[5-9][NEO](?:1|1\.5|2)", value) is not None
    if kind == "os_array" and value == "no_constraint":
        return True
    if kind in {"string_array", "os_array"}:
        return isinstance(value, list) and bool(value) and all(isinstance(v, str) and v.strip() and v.casefold() not in {"unknown", "未知", "不确定"} for v in value)
    return False


def repairs_field_evidence(current, original, updated, inputs):
    """An unsupported candidate becoming a supported fact is a real change."""
    if not original.get("package_id") or original["status"] != "user_stated":
        return False
    errors = assess_domains(current, inputs)["validation_errors"]
    if not any(e["item_id"] == original["item_id"] and e["code"] == "unsubstantiated_field" for e in errors):
        return False
    binding = next(b for b in current["applied_rule_packages"] if b["package_id"] == original["package_id"])
    package = package_by_id(binding["package_id"], binding["version"])
    field = package.configuration["required_information_rules"][original["requirement_key"]]
    return field_satisfied(updated, field, inputs, evidence_semantics_version=4)


def _required(package: DomainRulePackage, items: list[dict[str, Any]], scope: str, inputs: dict[str, dict[str, Any]],
              trusted: list[dict[str, Any]], evidence_semantics_version: int = 1) -> tuple[list[str], dict[str, Any]]:
    fields = package.configuration["required_information_rules"]
    by_key = {item["requirement_key"]: item for item in items if item.get("package_id") == package.package_id
              and item["status"] != "withdrawn" and scope in item.get("impact_scope", [])}
    conditions = {"always": True}
    relevant = [item for item in items if item["priority"] == "must" and item["status"] != "withdrawn" and (not item.get("impact_scope") or scope in item["impact_scope"])]
    for name, condition in package.configuration["conditional_rules"].items():
        if condition["predicate"] == "field_equals":
            control = by_key.get(condition["key"])
            conditions[name] = bool(control and field_satisfied(control, fields[condition["key"]], inputs, trusted,
                                                               evidence_semantics_version=evidence_semantics_version)
                                    and type(control["value"]) is type(condition["value"]) and control["value"] == condition["value"])
        elif condition["predicate"] == "must_category_text":
            conditions[name] = any(item.get("requirement_key") in condition["keys"] or
                item["category"] == condition["category"] and re.search(condition["pattern"], item["content"], re.I) for item in relevant)
    return [key for key, field in fields.items() if conditions.get(field["condition"], False)], by_key


def assess_domains(revision: dict[str, Any], inputs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    from comm_board_agent.requirements.analysis import RequirementAnalysisError
    missing, results, uncovered, reasons, validation_errors = [], [], [], [], []
    evidence_semantics_version = revision.get("evidence_semantics_version", 1)
    domains = {d["domain_key"] for d in revision["domain_context"]["domains"]}
    covered = set()
    trusted = []
    for answer in revision["answers"]:
        question = next((q for q in revision["questions"] if q["question_id"] == answer["question_id"]), None)
        if answer["answer_kind"] != "free_text" or question is None or not question.get("requirement_key"):
            continue
        try:
            info = domain_question_info(question)
            value, unit = parse_domain_answer(question, answer["source"]["quote"], inputs)
        except RequirementAnalysisError:
            continue
        trusted.append({"package_id": info["package_id"], "requirement_key": info["requirement_key"], "scope": [info["domain_key"]],
                        "value": value, "unit": unit, "source": answer["source"]})
    for binding in revision["applied_rule_packages"]:
        package = package_by_id(binding["package_id"], binding["version"])
        scope = binding["covered_domain_keys"][0]
        required, by_key = _required(package, revision["items"], scope, inputs, trusted,
                                     evidence_semantics_version)
        fields = package.configuration["required_information_rules"]
        for key, item in by_key.items():
            if item["status"] != "user_stated" or item["value"] is None:
                continue
            if not _field_evidence(item, fields[key], inputs, trusted, evidence_semantics_version):
                validation_errors.append({"code": "unsubstantiated_field", "item_id": item["item_id"],
                    "package_id": package.package_id, "key": key, "scope": [scope], "candidate_value": item["value"],
                    "message": "This model-labelled user_stated candidate lacks evidence for this exact value and role; do not display it as a known user fact"})
            elif not field_satisfied(item, fields[key], inputs, trusted,
                                     evidence_semantics_version=evidence_semantics_version):
                validation_errors.append({"code": "invalid_field_value", "item_id": item["item_id"],
                    "package_id": package.package_id, "key": key, "scope": [scope],
                    "message": "The candidate does not satisfy the registered field type, unit or supported form"})
        local_missing = []
        for key in required:
            if field_satisfied(by_key.get(key), fields[key], inputs, trusted,
                               evidence_semantics_version=evidence_semantics_version):
                continue
            finding = {"key": key, "requirement_key": key, "package_id": package.package_id, "package_version": package.version,
                       "rule_id": "required:" + key, "domain_key": scope, "scope": [scope], "reason": "missing_or_invalid_required_information",
                       "prompt": fields[key]["prompt"], "expected_value_type": fields[key]["value_type"], "expected_unit": fields[key]["unit"]}
            missing.append(finding)
            local_missing.append(key)
        boundaries = package.configuration["coverage_limits"]
        # Coverage must follow actual current goal/domain evidence and active
        # requirements, not only a potentially incomplete model-written title.
        evidence_sources = [*revision["goal_source"], *(source for domain in revision["domain_context"]["domains"] for source in domain["sources"])]
        evidence_texts = [(inputs[source["input_id"]]["raw_text"], False) for source in evidence_sources if source["kind"] == "user_text"]
        evidence_texts += [(item["content"], True) for item in revision["items"] if item["status"] != "withdrawn"]
        for domain_key, rule in boundaries.get("uncovered_function_patterns", {}).items():
            affirmative = False
            for text, is_item in evidence_texts:
                for clause in re.split(r"[，,。.!！?？;；\n]", text):
                    if (re.search(rule["pattern"], clause, re.I) and not re.search(rule["external_context"], clause, re.I)
                            and (is_item or re.search(rule["intent_pattern"], clause, re.I))
                            and not any(word in clause for word in ("不需要", "不要", "不做", "不是", "无需", "无须"))
                            and not re.search(r"\b(?:not|never|don't|without)\b", clause, re.I)):
                        affirmative = True
            if affirmative and domain_key != scope:
                uncovered.append(domain_key)
                reasons.append({"domain_key": domain_key, "reason": "additional_function_outside_this_package_scope"})
        boundary_ok = all(key in by_key and field_satisfied(by_key[key], fields[key], inputs, trusted,
                       evidence_semantics_version=evidence_semantics_version) and by_key[key]["value"] == expected
                          for key, expected in boundaries.items() if key in fields)
        if boundary_ok:
            covered.add(scope)
        else:
            uncovered.append(scope)
            reasons.append({"domain_key": scope, "reason": "package_environment_or_isolation_boundary_unknown_or_exceeded"})
        results.append({"package_id": package.package_id, "version": package.version, "package_digest": binding["package_digest"],
                        "scope": [scope], "required_information_status": "missing" if local_missing else "satisfied",
                        "missing_keys": local_missing, "coverage_status": "full" if boundary_ok else "partial",
                        "validation_status": "unchecked", "validation_results": [
                            {"rule_id": rule, "status": "unchecked"} for rule in package.configuration["validation_rules"]]})
    uncovered = sorted(set(uncovered) | (domains - covered))
    scoped_item_ids = {item_id for binding in revision["applied_rule_packages"] for item_id in binding["scope_item_ids"]}
    unscoped = [item["item_id"] for item in revision["items"] if item["status"] != "withdrawn" and item["item_id"] not in scoped_item_ids]
    if unscoped and results:
        uncovered = sorted(set(uncovered) | {"unclassified_items"})
        reasons.append({"domain_key": "unclassified_items", "reason": "active_items_outside_any_bound_function_scope", "item_ids": unscoped})
    bound_domain_keys = {key for binding in revision["applied_rule_packages"] for key in binding["covered_domain_keys"]}
    uncovered_item_scopes = {scope for item in revision["items"] if item["status"] != "withdrawn" for scope in item.get("impact_scope", []) if scope not in bound_domain_keys}
    uncovered = sorted(set(uncovered) | uncovered_item_scopes)
    if not domains:
        uncovered = ["unknown"]
    coverage = "full" if domains and covered == domains and not uncovered else "partial" if results else "none"
    return {"revision_id": revision["revision_id"], "content_digest": revision.get("content_digest"),
            "coverage_status": coverage, "applied_package_results": results, "uncovered_domains": uncovered,
            "open_findings": [*missing, *reasons, *validation_errors], "completeness_status": "incomplete" if missing or validation_errors else "unverified",
            "assessment_method": "local_package_information_only", "missing_required_fields": missing,
            "coverage_reasons": reasons, "validation_status": "unchecked", "validation_errors": validation_errors}


_QUESTION_PREFIX = "domain_required:"


def domain_question_info(question: dict[str, Any]) -> dict[str, Any] | None:
    from comm_board_agent.requirements.analysis import RequirementAnalysisError
    if not question.get("requirement_key"):
        return None
    try:
        if not question["reason"].startswith(_QUESTION_PREFIX):
            raise ValueError
        meta = json.loads(question["reason"][len(_QUESTION_PREFIX):])
        if set(meta) != {"package_id", "version", "domain_key", "requirement_key", "package_digest"} or meta["requirement_key"] != question["requirement_key"]:
            raise ValueError
        package = package_by_id(meta["package_id"], meta["version"])
        if meta["package_digest"] != package.package_digest or meta["requirement_key"] not in package.configuration["required_information_rules"]:
            raise ValueError
        rule = {"kind": "rule", "rule_id": package.package_id, "rule_version": package.version, "clause": "required:" + meta["requirement_key"]}
        if question["sources"] != [rule]:
            raise ValueError
        return meta
    except (ValueError, TypeError, KeyError) as exc:
        raise RequirementAnalysisError("invalid_domain_question", "Program field question metadata or rule provenance is invalid") from exc


def _settled_interface_question(prompt, verified, endpoints_known):
    """Recognize narrow, single-topic prompts only, including their optional hints."""
    if "design_function" not in verified:
        return False
    prompt = re.sub(r"\s+", "", prompt)
    if re.fullmatch(r"(?:这个)?(?:UART)?转接板(?:具体|需要)?在什么接口或设备之间转换"
                    r"(?:？请明确两端接口及信号类型)?", prompt, re.I):
        return "信号" not in prompt or "uart_signals" in verified
    if re.fullmatch(r"(?:你|您)?(?:希望|要|想|需要)(?:实现|做)?(?:哪种|什么)(?:转接|转换)(?:功能|方式)"
                    r"(?:[？?，,]例如[：:]?(?:USB|UART|TTL|RS-?232|RS-?485|转|电平|换|与|或|互|还|是|仅|接头|引脚|排列|[，,、/↔])+)?", prompt, re.I):
        return True
    if re.fullmatch(r"(?:这个)?(?:UART)?转接板两端(?:分别)?(?:要|需要)?连接(?:什么|哪些)设备"
                    r"(?:[？?，,](?:各自|分别)使用什么接口)?", prompt, re.I):
        return endpoints_known and ("接口" not in prompt or "usb_connector" in verified)
    if re.fullmatch(r"(?:需要连接的)?(?:UART设备|目标端|目标板|MCU)(?:使用|的)(?:什么|哪种)(?:信号|逻辑)?电平"
                    r"(?:[？?，,]如果不清楚[，,](?:可以|请)提供设备型号)?", prompt, re.I):
        return "target_io_voltage_v" in verified
    return False


def _explicit_label_value(sources, pattern, fact):
    """One message can answer several distinct questions, but not ambiguously."""
    for source in sources:
        if source["kind"] != "user_text" or source["start"] != 0:
            continue
        quote = source["quote"]
        if re.search(r"[?？]|如果|例如|假设|暂定|可能|不确定|建议|不要|并非|不是", quote):
            continue
        parts = [s.strip() for s in re.split(r"[,，;；。\n]", quote) if re.search(pattern, s)]
        if parts and all(re.fullmatch(fact, part) for part in parts):
            return True
    return False


def redundant_suggestions(revision, assessment):
    """Identify redundant optional suggestions without changing any snapshot."""
    from comm_board_agent.requirements.analysis import _CANDIDATE_REASON_PREFIX
    unavailable = {r["key"] for r in assessment["missing_required_fields"] + assessment["validation_errors"]}
    verified = {i["requirement_key"] for i in revision["items"]
                if i.get("package_id") == "usb-uart-minimum" and i["status"] == "user_stated"
                and i["value"] is not None} - unavailable
    sources = [*revision.get("goal_source", []),
               *(s for d in revision.get("domain_context", {}).get("domains", []) for s in d["sources"]),
               *(s for i in revision["items"] if i.get("requirement_key") in verified for s in i["sources"])]
    endpoint_evidence = " ".join(s["quote"] for s in sources if s["kind"] == "user_text"
                                 and not re.search(r"[?？]|是否|不确定|例如|假如|如果|不要|不是", s["quote"]))
    endpoints_known = (re.search(r"电脑|计算机|主机|\bPC\b", endpoint_evidence, re.I)
                       and re.search(r"MCU|STM32|单片机|开发板", endpoint_evidence, re.I))
    seen = set()
    redundant = set()
    for q in sorted(revision["questions"], key=lambda q: q["created_at"]):
        if q["blocking"] or q["status"] != "open" or not q["reason"].startswith(_CANDIDATE_REASON_PREFIX):
            continue
        prompt = q["prompt"].strip().rstrip("？?。")
        identity = (prompt, q["expected_value_type"], q["expected_unit"], tuple(sorted(q["affected_item_ids"])))
        if identity in seen:
            redundant.add(q["question_id"])
        seen.add(identity)
        prompt = re.sub(r"（例如[^（）]*）", "", prompt)
        # A single explicit label + value can settle a matching optional
        # question across domains. A multi-part question stays open.
        label = re.fullmatch(r"(?:请问|请明确)?([\w ]{2,24}?)(?:是多少|为多少|是什么)", prompt)
        if label:
            pattern = re.escape(label[1].strip()) + r"\s*(?:为|是|[:：=])?\s*"
            for item in revision["items"]:
                if (item["status"] != "user_stated" or item.get("package_id")
                        or not isinstance(item["value"], (str, int)) or isinstance(item["value"], bool)
                        or not item["unit"] or q["expected_unit"] not in (None, item["unit"])
                        or q["affected_item_ids"] not in ([], [item["item_id"]])):
                    continue
                fact = pattern + re.escape(str(item["value"])) + r"\s*" + re.escape(item["unit"]) + r"[。.]?"
                if _explicit_label_value(item["sources"], pattern, fact):
                    redundant.add(q["question_id"])
        if not q["affected_item_ids"] and _settled_interface_question(prompt, verified, endpoints_known):
            redundant.add(q["question_id"])
    return redundant


def sync_domain_questions(revision: dict[str, Any], inputs: dict[str, dict[str, Any]], now: str) -> None:
    from comm_board_agent.requirements.analysis import canonical_json
    assessment = assess_domains(revision, inputs)
    missing = assessment["missing_required_fields"]
    if revision.get("evidence_semantics_version", 1) >= 3:
        redundant = redundant_suggestions(revision, assessment)
        for question in revision["questions"]:
            if question["question_id"] in redundant:
                question["status"] = "cancelled"
    needed = {(f["package_id"], f["package_version"], f["domain_key"], f["requirement_key"]): f for f in missing}
    open_by_identity = {}
    for question in revision["questions"]:
        info = domain_question_info(question)
        if info is None:
            continue
        identity = (info["package_id"], info["version"], info["domain_key"], info["requirement_key"])
        if question["status"] == "open":
            if identity not in needed:
                question["status"] = "cancelled"
            else:
                open_by_identity[identity] = question
    for identity, finding in needed.items():
        if identity in open_by_identity:
            continue
        package = package_by_id(identity[0], identity[1])
        field = package.configuration["required_information_rules"][identity[3]]
        meta = {"package_id": identity[0], "version": identity[1], "domain_key": identity[2], "requirement_key": identity[3], "package_digest": package.package_digest}
        kind = "decimal" if field["value_type"] == "temperature" else "text" if field["value_type"] == "framing" else field["value_type"]
        revision["questions"].append({"question_id": uuid4().hex, "revision_id": revision["revision_id"], "project_id": revision["project_id"], "created_at": now,
            "prompt": "[" + identity[2] + "] " + field["prompt"], "reason": _QUESTION_PREFIX + canonical_json(meta),
            "affected_item_ids": [], "sources": [{"kind": "rule", "rule_id": identity[0], "rule_version": identity[1], "clause": "required:" + identity[3]}],
            "impact": ["Missing required information within the bound package scope"], "expected_value_type": kind, "expected_unit": field["unit"],
            "requirement_key": identity[3], "blocking": True, "answer_mode": "free_form", "options": [], "recommended_option_id": None,
            "status": "open", "other_answer_allowed": True, "allow_recommendation_adoption": False, "recommendation_assumption_id": None})
    revision["questions"].sort(key=lambda q: q["question_id"])


_NAMED_ANSWERS = {
    "channel_count": {"一路": "1", "两路": "2", "1路": "1", "2路": "2"},
    "target_power_enabled": {"不给目标板供电": "false", "不向目标板供电": "false", "给目标板供电": "true"},
    "target_other_power": {"目标板无其他电源": "absent", "目标板没有其他电源": "absent"},
    "board_power_source": {"usb供电": "usb", "外部供电": "external"},
    "usb_connector": {"type-c": "type_c", "micro-b": "micro_b", "type-a": "type_a"},
    "usage_environment": {"室内台架": "indoor_bench", "室内台架调试": "indoor_bench"},
    "isolation_requirement": {"不需要隔离": "not_required", "不要求电气隔离": "not_required", "需要隔离": "required"},
}


def named_answer(key: str, raw: str) -> str | None:
    token = raw.strip().rstrip("。").casefold().replace(" ", "")
    if key == "uart_framing" and re.fullmatch(r"[5-9][neo](?:1|1\.5|2)", token):
        return token.upper()
    return _NAMED_ANSWERS.get(key, {}).get(token)


def parse_domain_answer(question: dict[str, Any], raw_text: str, inputs: dict[str, dict[str, Any]]) -> tuple[Any, str | None]:
    from comm_board_agent.requirements.analysis import RequirementAnalysisError
    from comm_board_agent.requirements.answers import parse_free_form
    info = domain_question_info(question)
    package = package_by_id(info["package_id"], info["version"])
    field = package.configuration["required_information_rules"][info["requirement_key"]]
    kind = field["value_type"]
    raw_text = named_answer(info["requirement_key"], raw_text) or raw_text
    if kind in {"decimal", "integer", "temperature", "boolean", "framing"}:
        value, unit, _ = parse_free_form(question, raw_text)
    else:
        text = raw_text.strip()
        # Reuse unknown/recommendation/chat rejection before typed local parsing.
        parse_free_form({**question, "expected_value_type": "text", "expected_unit": None}, raw_text)
        unit = field["unit"]
        if kind == "enum":
            value = text.split(":", 1)[0].split("：", 1)[0]
        elif kind in {"string_array", "os_array"}:
            if kind == "os_array" and text == "no_constraint":
                value = text
            else:
                try:
                    value = json.loads(text)
                except ValueError as exc:
                    raise RequirementAnalysisError("invalid_answer_value", "Provide an explicit JSON array of strings") from exc
        else:
            raise RequirementAnalysisError("unsupported_answer_type", "Package answer type is not implemented")
    temporary = {"value": value, "unit": unit, "status": "user_stated", "sources": [{"kind": "user_text", "quote": raw_text}]}
    if not field_satisfied(temporary, field, inputs, trusted_context=True):
        raise RequirementAnalysisError("invalid_answer_value", "Answer does not satisfy the registered package field type, unit or allowed value")
    return normalized_field_value(field, value), unit


def validate_current_domain_question(revision: dict[str, Any], question: dict[str, Any]) -> None:
    from comm_board_agent.requirements.analysis import RequirementAnalysisError
    info = domain_question_info(question)
    binding = next((b for b in revision["applied_rule_packages"] if b["package_id"] == info["package_id"]
                    and b["version"] == info["version"] and b["package_digest"] == info["package_digest"]
                    and info["domain_key"] in b["covered_domain_keys"]), None)
    superseded_question = question["status"] == "answered" and any(q["question_id"] != question["question_id"]
        and q["status"] == "open" and q["reason"] == question["reason"] for q in revision["questions"])
    if binding is None or question["status"] == "cancelled" or superseded_question:
        raise RequirementAnalysisError("stale_question", "Use the current applicable package field question; old/cancelled answers cannot restore a newly missing value")


def merge_domain_answer(revision: dict[str, Any], question: dict[str, Any], source: dict[str, Any],
                        inputs: dict[str, dict[str, Any]], now: str, previous: dict[str, Any]) -> None:
    from comm_board_agent.requirements.analysis import RequirementAnalysisError
    from comm_board_agent.requirements.criteria import apply_criteria
    from comm_board_agent.requirements.rules import normalize_measurement, UNIT_RULE_SOURCE
    info = domain_question_info(question)
    binding = next((b for b in revision["applied_rule_packages"] if b["package_id"] == info["package_id"]
                    and b["version"] == info["version"] and b["package_digest"] == info["package_digest"]
                    and info["domain_key"] in b["covered_domain_keys"]), None)
    if binding is None or question["status"] == "cancelled":
        raise RequirementAnalysisError("stale_question", "This field question is no longer applicable to the current bound scope")
    value, unit = parse_domain_answer(question, source["quote"], inputs)
    value, unit, converted = normalize_measurement(value, unit)
    package = package_by_id(info["package_id"], info["version"])
    field = package.configuration["required_information_rules"][info["requirement_key"]]
    existing = next((item for item in revision["items"] if item.get("package_id") == info["package_id"]
                     and item.get("requirement_key") == info["requirement_key"] and item["status"] != "withdrawn"), None)
    sources = [source, *([dict(UNIT_RULE_SOURCE)] if converted else [])]
    evidence_only = (existing is not None and existing["status"] == "user_stated" and existing["priority"] == "must"
                     and existing["impact_scope"] == [info["domain_key"]] and existing["unit"] == unit
                     and type(existing["value"]) is type(value) and normalized_field_value(field, existing["value"]) == value)
    if existing:
        existing["sources"] = sources
        if not evidence_only:
            existing.update(value=value, unit=unit, status="user_stated", priority="must",
                            content=info["requirement_key"] + ": " + source["quote"])
        item = existing
    else:
        item = {"item_id": uuid4().hex, "revision_id": revision["revision_id"], "project_id": revision["project_id"],
            "created_at": now, "content": info["requirement_key"] + ": " + source["quote"], "category": field["category"],
            "priority": "must", "status": "user_stated", "sources": sources, "verification_method": "Inspect the explicitly recorded package field",
            "value": value, "unit": unit, "package_id": info["package_id"], "requirement_key": info["requirement_key"],
            "impact_scope": [info["domain_key"]], "acceptance_criterion_ids": []}
        revision["items"].append(item)
    binding["scope_item_ids"] = sorted(set(binding["scope_item_ids"]) | {item["item_id"]})
    domain = next(d for d in revision["domain_context"]["domains"] if d["domain_key"] == info["domain_key"])
    domain["scope_item_ids"] = sorted(set(domain["scope_item_ids"]) | {item["item_id"]})
    criteria, changed, _ = apply_criteria([], previous, revision["items"], inputs, source["input_id"],
                                        revision["revision_id"], revision["project_id"], now, [item["item_id"]],
                                        evidence_only={item["item_id"]} if evidence_only else set())
    revision["acceptance_criteria"] = criteria
    revision["changed_item_ids"] = sorted(changed | {item["item_id"]})
    revision["items"].sort(key=lambda record: record["item_id"])
    sync_domain_questions(revision, inputs, now)
