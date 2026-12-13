"""Versioned, deeply immutable local domain rule package configuration."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Mapping


def _freeze(value: Any) -> Any:
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    return value


@dataclass(frozen=True)
class DomainRulePackage:
    package_id: str
    version: str
    configuration: Mapping[str, Any]

    def __post_init__(self) -> None:
        object.__setattr__(self, "configuration", _freeze(dict(self.configuration)))

    def content(self) -> dict[str, Any]:
        return {"package_id": self.package_id, "version": self.version, **_plain(self.configuration)}

    @property
    def package_digest(self) -> str:
        encoded = json.dumps(self.content(), ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def rule_clauses(self) -> dict[str, str]:
        clauses = {"applicability": self.configuration["applicability_rules"], "coverage": self.configuration["coverage_limits"]}
        for key, field in self.configuration["required_information_rules"].items():
            clauses["required:" + key] = field
        for key, rule in self.configuration["validation_rules"].items():
            clauses["validation:" + key] = rule
        return {clause: json.dumps(_plain(content), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                for clause, content in clauses.items()}


def _field(kind: str, prompt: str, unit: str | None = None, choices: tuple[str, ...] = (),
           category: str = "interface", condition: str = "always") -> dict[str, Any]:
    return {"value_type": kind, "unit": unit, "choices": list(choices), "prompt": prompt,
            "category": category, "condition": condition}


_USB_UART_CONFIGURATION = {
    "applicability_rules": {"domain_keys": ["usb_uart"], "function": "usb_to_ttl_uart",
        "requires_explicit_affirmative_function": True,
        "function_patterns": [r"USB\s*(?:转|到|→|->|to|[-/])\s*TTL\s*[- ]?\s*UART", r"USB\s*[- ]TTL\s*[- ]UART"],
        "reject_negated_or_question_clauses": True, "incidental_uart_or_computer_is_insufficient": True},
    "required_information_rules": {
        "design_function": _field("enum", "需要实现什么接口之间的转换？请明确 usb_to_ttl_uart。", choices=("usb_to_ttl_uart",)),
        "usb_connector": _field("enum", "USB 接口形式有要求吗？type_c/micro_b/type_a/other；other 请写描述。", choices=("type_c", "micro_b", "type_a", "other")),
        "board_power_source": _field("enum", "接口板从 USB 还是外部供电？usb/external。", choices=("usb", "external"), category="power"),
        "input_voltage_v": _field("decimal", "输入标称电压是多少 V？", "V", category="power"),
        "input_current_budget_ma": _field("decimal", "接口板及外供负载可使用的总电流预算是多少 mA？USB 不默认 500 mA。", "mA", category="power"),
        "uart_logic_voltage_v": _field("decimal", "接口板 UART 逻辑电平是多少 V？", "V"),
        "target_io_voltage_v": _field("decimal", "目标端 IO 电平是多少 V？", "V"),
        "channel_count": _field("integer", "需要几路独立 UART？请填写整数。"),
        "default_baud_rate": _field("integer", "默认速率是多少 bps？", "bps"),
        "max_baud_rate": _field("integer", "最高需求速率是多少 bps？", "bps"),
        "uart_framing": _field("framing", "帧格式是什么？请写明数据位、校验和停止位，例如 8N1。"),
        "uart_signals": _field("string_array", "需要哪些 UART 信号？填写 JSON 字符串数组，例如 [\"TX\",\"RX\"]。"),
        "target_power_enabled": _field("boolean", "只连接信号，还是还给目标供电？true/false。", category="power"),
        "target_power_voltage_v": _field("decimal", "目标供电电压是多少 V？", "V", category="power", condition="target_power_enabled"),
        "target_power_current_ma": _field("decimal", "目标设计最大负载电流是多少 mA？", "mA", category="power", condition="target_power_enabled"),
        "target_other_power": _field("enum", "目标是否可能同时由其他电源供电？present/absent。", choices=("present", "absent"), category="power", condition="target_power_enabled"),
        "host_os_families": _field("os_array", "需要哪些主机系统？填写字符串数组，或明确 no_constraint。"),
        "usage_environment": _field("enum", "使用场景是普通室内台架 indoor_bench，还是 other（请描述）？", choices=("indoor_bench", "other"), category="environment"),
        "isolation_requirement": _field("enum", "是否需要电气隔离？required/not_required。", choices=("required", "not_required")),
        "operating_temp_min_c": _field("temperature", "明确要求的工作温度下限是多少 °C？", "°C", category="environment", condition="temperature_must"),
        "operating_temp_max_c": _field("temperature", "明确要求的工作温度上限是多少 °C？", "°C", category="environment", condition="temperature_must"),
        "board_width_mm": _field("decimal", "硬性板宽约束是多少 mm？", "mm", category="mechanical", condition="width_must"),
        "board_height_mm": _field("decimal", "硬性板高约束是多少 mm？", "mm", category="mechanical", condition="height_must"),
    },
    "conditional_rules": {
        "target_power_enabled": {"predicate": "field_equals", "key": "target_power_enabled", "value": True},
        "temperature_must": {"predicate": "must_category_text", "category": "environment", "pattern": r"温度|temperature|°C",
                             "keys": ["operating_temp_min_c", "operating_temp_max_c"]},
        "width_must": {"predicate": "must_category_text", "category": "mechanical", "pattern": r"板宽|\bwidth\b",
                       "keys": ["board_width_mm"]},
        "height_must": {"predicate": "must_category_text", "category": "mechanical", "pattern": r"板高|板长|\bheight\b|\blength\b",
                        "keys": ["board_height_mm"]},
    },
    "question_templates": {"mode": "free_form", "numeric_unit_required": True, "scope_in_reason": True,
        "missing_identity": ["package_id", "version", "rule_id", "requirement_key", "domain_key"],
        "source": "registered required:key clause only"},
    "validation_rules": {
        "baud_order": {"operands": ["default_baud_rate", "max_baud_rate"], "constraint": "default_baud_rate <= max_baud_rate", "missing_operand": "cannot_evaluate"},
        "logic_level_consistency": {"operands": ["uart_logic_voltage_v", "target_io_voltage_v"],
            "constraint": "Unequal logic voltages require clarification; do not silently choose a level converter"},
        "power_budget_precheck": {"when": "target_power_enabled=true", "operands": ["input_voltage_v", "input_current_budget_ma", "target_power_voltage_v", "target_power_current_ma"],
            "constraint": "Vout*Iout > Vin*Ibudget is necessarily over budget even with ideal efficiency; otherwise unknown efficiency/internal consumption prevent an exact feasibility conclusion"},
        "simultaneous_power_protection": {"when": "target_power_enabled=true and target_other_power=present",
            "constraint": "Require a verifiable simultaneous-power/backfeed protection requirement; do not decide the circuit here"},
    },
    "coverage_limits": {"usage_environment": "indoor_bench", "isolation_requirement": "not_required",
        "uncovered_function_patterns": {
            "temperature_logger": {"pattern": r"温度记录|temperature\s+(?:record|log)",
                "intent_pattern": r"同时做|还要实现|还要做|另做|并且做|\b(?:also\s+(?:build|implement)|build|implement|design|make)\b",
                "external_context": r"用于|调试|连接|接入|目标|外部|\b(?:debug|debugging|connect|target|external)\b"},
            "motor_driver": {"pattern": r"电机驱动|motor\s+(?:driv|control)",
                "intent_pattern": r"同时做|还要实现|还要做|另做|并且做|\b(?:also\s+(?:build|implement)|build|implement|design|make)\b",
                "external_context": r"用于|调试|连接|接入|目标|外部|\b(?:debug|debugging|connect|target|external)\b"},
        },
        "scope": "USB to TTL UART function only; other domains and physical feasibility are not covered"},
    "field_normalizers": {"ordered_values": [], "set_values": ["uart_signals", "host_os_families"],
        "voltage_unit": "V", "current_unit": "mA", "baud_unit": "bps", "count_type": "integer",
        "framing_pattern": r"[5-9][NEO](?:1|1\.5|2)", "unknowns_never_supply_defaults": True},
}

# Evidence rules are definitions, not execution status. A trusted field answer
# supplies its label through the saved program question; ordinary model items
# must ground both the value and its role in the cited user text.
_EVIDENCE = {
    "design_function": {"mode": "aliases", "values": {"usb_to_ttl_uart": list(_USB_UART_CONFIGURATION["applicability_rules"]["function_patterns"])}},
    "usb_connector": {"mode": "aliases", "values": {"type_c": [r"Type\s*[-_]?\s*C"], "micro_b": [r"micro\s*[-_]?\s*(?:USB\s*)?B"], "type_a": [r"Type\s*[-_]?\s*A"], "other": [r"other\s*[:：]|其他\s*[:：]"]}},
    "board_power_source": {"mode": "aliases", "contexts": [r"供电|电源|power"], "values": {"usb": [r"USB"], "external": [r"外部|外接|external"]}},
    "input_voltage_v": {"mode": "numeric", "contexts": [r"输入|标称|input|nominal"]},
    "input_current_budget_ma": {"mode": "numeric", "contexts": [r"(?:总|输入).*?(?:电流|预算)|总预算|总电流|current\s*budget|input\s*(?:current|budget)|total\s*(?:current|budget)"]},
    "uart_logic_voltage_v": {"mode": "numeric", "contexts": [r"两端|板端|UART|逻辑|logic|both\s*(?:ends|sides)"]},
    "target_io_voltage_v": {"mode": "numeric", "contexts": [r"两端|目标.*?(?:IO|电平)|target\s*(?:IO|logic)|both\s*(?:ends|sides)"]},
    "channel_count": {"mode": "integer", "contexts": [r"路|通道|channel"]},
    "default_baud_rate": {"mode": "integer", "contexts": [r"默认|default"]},
    "max_baud_rate": {"mode": "integer", "contexts": [r"最高|最大|maximum|\bmax\b"]},
    "uart_framing": {"mode": "token"},
    "uart_signals": {"mode": "array"},
    "target_power_enabled": {"mode": "boolean", "values": {
        "true": [r"(?<!不)(?:给|向)目标(?:板)?供电|还要给目标供电|power\s+(?:the\s+)?target"],
        "false": [r"不给目标(?:板)?供电|不向目标(?:板)?供电|只连(?:接)?信号|(?:no|without)\s+target\s+power"]}},
    "target_power_voltage_v": {"mode": "numeric", "contexts": [r"目标.*?(?:供电|电压)|外供.*?电压|target\s*(?:power|voltage)"]},
    "target_power_current_ma": {"mode": "numeric", "contexts": [r"目标.*?(?:电流|负载)|最大负载|target.*?(?:load|current)"]},
    "target_other_power": {"mode": "aliases", "values": {"present": [r"同时.*?(?:其他|外部).*?供电|other\s+power\s+(?:present|exists)"], "absent": [r"无其他电源|没有其他供电|other\s+power\s+(?:absent|none)"]}},
    "host_os_families": {"mode": "array", "no_constraint": [r"不限系统|系统不限|no_constraint|no\s+OS\s+constraint"]},
    "usage_environment": {"mode": "aliases", "values": {"indoor_bench": [r"室内台架|indoor\s+bench"], "other": [r"other\s*[:：]|其他\s*[:：]|户外|outdoor|工业|industrial|车载|vehicle"]}},
    "isolation_requirement": {"mode": "aliases", "asserted_negation_allowed": True,
        "values": {"required": [r"(?<!不)(?<!无)(?:要求|需要)隔离|isolation\s+required"], "not_required": [r"不要求隔离|不需要隔离|无隔离|允许共地|(?:no\s+isolation|isolation\s+not\s+required)"]}},
    "operating_temp_min_c": {"mode": "numeric", "contexts": [r"温度.*?(?:下限|最低)|minimum.*?temperature|temperature.*?min"]},
    "operating_temp_max_c": {"mode": "numeric", "contexts": [r"温度.*?(?:上限|最高)|maximum.*?temperature|temperature.*?max"]},
    "board_width_mm": {"mode": "numeric", "contexts": [r"板宽|width"]},
    "board_height_mm": {"mode": "numeric", "contexts": [r"板高|板长|height|length"]},
}
for _key, _definition in _USB_UART_CONFIGURATION["required_information_rules"].items():
    _definition["evidence"] = _EVIDENCE[_key]
USB_UART_MINIMUM = DomainRulePackage("usb-uart-minimum", "1", _USB_UART_CONFIGURATION)

DOMAIN_PACKAGES = MappingProxyType({(USB_UART_MINIMUM.package_id, USB_UART_MINIMUM.version): USB_UART_MINIMUM})
