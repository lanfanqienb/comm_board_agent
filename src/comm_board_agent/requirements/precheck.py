"""Deterministic package prechecks; never infer absent electrical inputs."""

from __future__ import annotations

from decimal import Decimal
import json
import re
from typing import Any
from uuid import uuid4

from comm_board_agent.requirements.domains import assess_domains, package_by_id
from comm_board_agent.requirements.engineering import (
    LEVELS, POWER, TEMPERATURE, different_levels, engineering_groups, exceeds, power_balance,
)


def _status(rows: list[dict[str, Any]]) -> str:
    states = {row["status"] for row in rows}
    return "failed" if "failed" in states else "cannot_evaluate" if "cannot_evaluate" in states else "passed"


def _explicitly_forbids_level_conversion(raw: str) -> bool:
    phrases = ("不加电平转换", "不要电平转换", "不做电平转换", "不允许电平转换",
               "without level shifting", "no level shifter")
    for phrase in phrases:
        for match in re.finditer(re.escape(phrase), raw, re.I):
            prefix = raw[max(0, match.start() - 12):match.start()].casefold()
            if re.search(r"(?:不要说|不能说|不是说|并不是|并非|否认|不意味着|别说|not\s+say|do\s+not\s+say)\s*$", prefix):
                continue
            clause = raw[max(0, match.start() - 24):min(len(raw), match.end() + 24)]
            if "?" in clause or "？" in clause:
                continue
            return True
    return False


def sync_questions(revision: dict[str, Any], validations: list[dict[str, Any]]) -> None:
    """Keep concrete blocking questions for known interface and power risks."""
    desired = {}
    for package in validations:
        for row in package["validation_results"]:
            rule_id = row["rule_id"]
            if not ((rule_id == "logic_level_consistency" and row.get("reason") == "logic_level_mismatch_needs_clarification")
                    or (rule_id == "simultaneous_power_protection" and row.get("reason") == "verifiable_protection_requirement_missing")):
                continue
            if package["package_id"] == "generic-engineering":
                keys = LEVELS
                scope = "generic:" + json.dumps(package["scope"], ensure_ascii=False)
                by_id = {item["item_id"]: item for item in revision["items"]}
                items = {key: by_id[uid] for key, uid in zip(keys, row["operand_ids"])}
                reason = "precheck:logic_level_consistency:" + scope + ":" + ":".join(str(items[k]["value"]) for k in keys)
                desired[reason] = (package, rule_id, keys, items)
                continue
            scope = package["scope"][0]
            items = {item["requirement_key"]: item for item in revision["items"]
                     if item.get("package_id") == package["package_id"] and item["status"] != "withdrawn"
                     and scope in item["impact_scope"]}
            keys = (("uart_logic_voltage_v", "target_io_voltage_v") if rule_id == "logic_level_consistency"
                    else ("target_power_enabled", "target_other_power"))
            reason = ("precheck:" + rule_id + ":" + scope + ":"
                      + ":".join(str(items[key]["value"]) for key in keys))
            desired[reason] = (package, rule_id, keys, items)
    for question in revision["questions"]:
        if not question["reason"].startswith(("precheck:logic_level_consistency:", "precheck:simultaneous_power_protection:")):
            continue
        wanted = desired.get(question["reason"])
        if wanted is None:
            if question["status"] == "open":
                question["status"] = "cancelled"
            continue
        package, rule_id, keys, items = wanted
        evidence = [{"kind": "rule", "rule_id": package["package_id"], "rule_version": package["version"],
                     "clause": "validation:" + rule_id}]
        evidence += [source for key in keys for source in items[key]["sources"]]
        canonical = lambda values: sorted({json.dumps(value, ensure_ascii=False, sort_keys=True) for value in values})
        same = (question["affected_item_ids"] == sorted(items[key]["item_id"] for key in keys)
                and canonical(question["sources"]) == canonical(evidence))
        if same and question["status"] in {"open", "answered"}:
            desired.pop(question["reason"])
        elif question["status"] == "open":
            question["status"] = "cancelled"
    for reason, (package, rule_id, keys, items) in desired.items():
        sources = [{"kind": "rule", "rule_id": package["package_id"], "rule_version": package["version"],
                    "clause": "validation:" + rule_id}]
        sources += [source for key in keys for source in items[key]["sources"]]
        prompt = ("两端 UART 逻辑电平不同；是否允许电平转换，或哪一端电平需要更正？"
                  if rule_id == "logic_level_consistency" else
                  "目标可能同时由其他电源供电；请明确是否允许同时供电及避免反灌的可验证要求。")
        if package["package_id"] == "generic-engineering":
            prompt = "两端逻辑电平不同，是否允许电平转换，或需要更正哪一端的电平？"
        revision["questions"].append({"question_id": uuid4().hex, "revision_id": revision["revision_id"],
            "project_id": revision["project_id"], "created_at": revision["created_at"],
            "requirement_key": None, "prompt": prompt,
            "reason": reason, "affected_item_ids": sorted(items[key]["item_id"] for key in keys),
            "sources": sources, "expected_value_type": "text", "expected_unit": None,
            "impact": list(keys), "blocking": True,
            "answer_mode": "free_form", "options": [], "recommended_option_id": None,
            "status": "open", "other_answer_allowed": True,
            "allow_recommendation_adoption": False, "recommendation_assumption_id": None})
    revision["questions"].sort(key=lambda q: q["question_id"])


def evaluate(revision: dict[str, Any], inputs: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Return runtime validation rows, new calculation proposals and open conflicts."""
    assessment = assess_domains(revision, inputs)
    missing = {(row["package_id"], row["domain_key"], row["key"]) for row in assessment["missing_required_fields"]}
    validations: list[dict[str, Any]] = []
    calculations: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    for binding in revision["applied_rule_packages"]:
        package = package_by_id(binding["package_id"], binding["version"])
        scope = binding["covered_domain_keys"][0]
        items = {item["requirement_key"]: item for item in revision["items"]
                 if item.get("package_id") == package.package_id and item["status"] != "withdrawn"
                 and scope in item["impact_scope"]}
        def known(*keys: str) -> bool:
            return all(key in items and (package.package_id, scope, key) not in missing
                       and not any(e["key"] == key and e["package_id"] == package.package_id for e in assessment["validation_errors"])
                       for key in keys)
        def rule_source(name: str) -> dict[str, str]:
            return {"kind": "rule", "rule_id": package.package_id, "rule_version": package.version,
                    "clause": "validation:" + name}
        def add_conflict(name: str, kind: str, keys: tuple[str, ...], evidence: list[dict[str, Any]], details: str) -> None:
            conflicts.append({"conflict_id": uuid4().hex, "revision_id": revision["revision_id"],
                              "kind": kind, "affected_item_ids": sorted(items[key]["item_id"] for key in keys),
                              "rule_id": package.package_id, "rule_version": package.version,
                              "blocking": True, "evidence": evidence, "status": "open",
                              "resolution_sources": [], "details": details})
        rows: list[dict[str, Any]] = []
        baud = ("default_baud_rate", "max_baud_rate")
        if known(*baud):
            bad = exceeds(items[baud[0]]["value"], items[baud[1]]["value"])
            rows.append({"rule_id": "baud_order", "status": "failed" if bad else "passed"})
            if bad:
                add_conflict("baud_order", "baud_order", baud,
                             [rule_source("baud_order"), *items[baud[0]]["sources"], *items[baud[1]]["sources"]],
                             "Default baud rate exceeds the recorded maximum")
        else:
            rows.append({"rule_id": "baud_order", "status": "cannot_evaluate", "reason": "missing_or_invalid_operand"})
        logic = ("uart_logic_voltage_v", "target_io_voltage_v")
        if known(*logic):
            mismatch = different_levels(items[logic[0]]["value"], items[logic[1]]["value"])
            if mismatch:
                raw = " ".join(source["quote"] for source in revision["goal_source"]
                               if source["kind"] == "user_text")
                raw += " " + " ".join(source["quote"] for key in logic for source in items[key]["sources"]
                                       if source["kind"] == "user_text")
                explicit_no_conversion = _explicitly_forbids_level_conversion(raw)
                rows.append({"rule_id": "logic_level_consistency", "status": "failed" if explicit_no_conversion else "cannot_evaluate",
                             "reason": "explicit_no_level_conversion_conflict" if explicit_no_conversion else "logic_level_mismatch_needs_clarification"})
                if explicit_no_conversion:
                    add_conflict("logic_level_consistency", "logic_level_consistency", logic,
                                 [rule_source("logic_level_consistency"), *items[logic[0]]["sources"], *items[logic[1]]["sources"]],
                                 "Different logic voltages and explicit rejection of level conversion")
            else:
                rows.append({"rule_id": "logic_level_consistency", "status": "passed"})
        else:
            rows.append({"rule_id": "logic_level_consistency", "status": "cannot_evaluate", "reason": "missing_or_invalid_operand"})
        power = POWER
        if not known("target_power_enabled"):
            rows.append({"rule_id": "power_budget_precheck", "status": "cannot_evaluate", "reason": "target_power_condition_unknown"})
            rows.append({"rule_id": "simultaneous_power_protection", "status": "cannot_evaluate", "reason": "target_power_condition_unknown"})
        elif items["target_power_enabled"]["value"] is False:
            rows.append({"rule_id": "power_budget_precheck", "status": "not_applicable"})
            rows.append({"rule_id": "simultaneous_power_protection", "status": "not_applicable"})
        else:
            if known(*power):
                try:
                    calculation = power_balance(revision, package.package_id, package.version, items)
                except (ArithmeticError, ValueError):
                    rows.append({"rule_id": "power_budget_precheck", "status": "cannot_evaluate", "reason": "calculation_unrepresentable"})
                else:
                    calculations.append(calculation)
                    bad = Decimal(calculation["result"]) > 0
                    rows.append({"rule_id": "power_budget_precheck", "status": "failed" if bad else "cannot_evaluate",
                                 "reason": "necessarily_over_budget" if bad else "efficiency_and_board_consumption_unknown",
                                 "calculation_id": calculation["calculation_id"]})
                    if bad:
                        add_conflict("power_budget_precheck", "power_budget_precheck", power,
                                     [rule_source("power_budget_precheck"), {"kind": "calculation", "calculation_id": calculation["calculation_id"]}],
                                     "Recorded target load exceeds the ideal input power budget")
            else:
                rows.append({"rule_id": "power_budget_precheck", "status": "cannot_evaluate", "reason": "missing_or_invalid_operand"})
            if not known("target_other_power"):
                rows.append({"rule_id": "simultaneous_power_protection", "status": "cannot_evaluate", "reason": "other_power_unknown"})
            elif items["target_other_power"]["value"] == "absent":
                rows.append({"rule_id": "simultaneous_power_protection", "status": "not_applicable"})
            else:
                protected = any(c["status"] == "defined" and any(token in c["method"] + c["pass_condition"]
                                for token in ("反灌", "同时供电", "backfeed", "simultaneous power"))
                                for c in revision["acceptance_criteria"])
                rows.append({"rule_id": "simultaneous_power_protection", "status": "passed" if protected else "cannot_evaluate",
                             **({"reason": "verifiable_protection_requirement_missing"} if not protected else {})})
        validations.append({"package_id": package.package_id, "version": package.version, "scope": [scope],
                            "validation_status": _status(rows), "validation_results": rows})
    if revision.get("evidence_semantics_version", 1) >= 3:
        for scope, operands in engineering_groups(revision, inputs):
            rows = _generic_checks(revision, operands, calculations, conflicts)
            if rows:
                validations.append({"package_id": "generic-engineering", "version": "1", "scope": scope,
                                    "validation_status": _status(rows), "validation_results": rows})
    return validations, calculations, conflicts


def _generic_checks(revision, items, calculations, conflicts):
    rows = []
    for rule, keys in (("temperature_order", TEMPERATURE), ("logic_level_consistency", LEVELS),
                       ("power_budget_precheck", POWER)):
        if not any(key in items for key in keys):
            continue
        row = {"rule_id": rule, "status": "cannot_evaluate"}
        rows.append(row)
        if not all(items.get(key) for key in keys):
            row["reason"] = "missing_or_ambiguous_operand"
            continue
        row["operand_ids"] = [items[key]["item_id"] for key in keys]
        values = [items[key]["value"] for key in keys]
        sources = [s for key in keys for s in items[key]["sources"]]
        evidence = [{"kind": "rule", "rule_id": "generic-engineering", "rule_version": "1",
                     "clause": "validation:" + rule}]
        if keys == POWER:
            try:
                record = power_balance(revision, "generic-engineering", "1", items)
            except (ArithmeticError, ValueError):
                row["reason"] = "calculation_unrepresentable"
                continue
            calculations.append(record)
            row["calculation_id"] = record["calculation_id"]
            if Decimal(record["result"]) <= 0:
                row["reason"] = "efficiency_and_board_consumption_unknown"
                continue
            row["reason"] = "necessarily_over_budget"
            evidence.append({"kind": "calculation", "calculation_id": record["calculation_id"]})
            details = "最大输出功率超过理想输入功率预算。"
        elif keys == LEVELS:
            if not different_levels(*values):
                row["status"] = "passed"
                continue
            raw = " ".join(s["quote"] for s in [*revision["goal_source"], *sources] if s["kind"] == "user_text")
            if not _explicitly_forbids_level_conversion(raw):
                row["reason"] = "logic_level_mismatch_needs_clarification"
                continue
            row["reason"] = "explicit_no_level_conversion_conflict"
            details = "两端逻辑电平不同，且明确禁止电平转换。"
            evidence.extend([*revision["goal_source"], *sources])
        else:
            if not exceeds(*values):
                row["status"] = "passed"
                continue
            details = "工作温度下限高于上限。"
            evidence.extend(sources)
        row["status"] = "failed"
        conflicts.append({"conflict_id": uuid4().hex, "revision_id": revision["revision_id"],
                          "kind": rule, "affected_item_ids": sorted(row["operand_ids"]),
                          "rule_id": "generic-engineering", "rule_version": "1",
                          "blocking": True, "evidence": evidence, "status": "open",
                          "resolution_sources": [], "details": details})
    return rows
