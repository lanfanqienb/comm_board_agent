"""Versioned evidence semantics for explicit shared UART endpoints."""

from __future__ import annotations

from comm_board_agent.requirements.domains import _field_evidence
from comm_board_agent.requirements.packages import DOMAIN_PACKAGES


FIELD = DOMAIN_PACKAGES[("usb-uart-minimum", "1")].configuration["required_information_rules"]["target_io_voltage_v"]


def _evidence(raw: str, value: str, semantics: int) -> bool:
    source = {"kind": "user_text", "input_id": "original", "start": 0,
              "end": len(raw), "quote": raw}
    item = {"requirement_key": "target_io_voltage_v", "package_id": "usb-uart-minimum",
            "impact_scope": ["usb_uart"], "value": value, "unit": "V", "sources": [source]}
    return _field_evidence(item, FIELD, {"original": {"raw_text": raw}}, [], semantics)


def test_shared_board_and_target_endpoint_statement_only_in_new_semantics():
    raw = ("做 USB 转 TTL UART 板，Type-C，接口板从 USB 标称 5 V 供电；"
           "板端和目标端 UART 都为 3.3 V，1 路。")
    assert _evidence(raw, "3.3", 1) is False
    assert _evidence(raw, "3.3", 2) is True


def test_board_only_or_distinct_endpoint_voltages_cannot_support_target_value():
    assert _evidence("板端 UART 为 3.3 V", "3.3", 2) is False
    assert _evidence("板端 UART 为 3.3 V，目标端 UART 为 5 V", "3.3", 2) is False
    assert _evidence("板端和目标端 UART 都为 3.3 V；目标端 UART 实际为 5 V", "3.3", 2) is False
    assert _evidence("板端 UART 为 3.3 V，目标端 UART 为 5 V", "5", 2) is True
