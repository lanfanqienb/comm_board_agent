"""Stage 2 checks: proposals, confirmation, conflict and restart persistence."""

from __future__ import annotations

import json

from comm_board_agent.requirements.models import UsbUartPatch
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


class NoEda:
    def read_environment(self):
        raise AssertionError("EDA must not be used for requirement extraction")


def test_proposals_require_user_confirmation_and_survive_restart(tmp_path) -> None:
    store = ProjectStore(tmp_path)
    service = RequirementsService(store, "usb-ttl")
    result = service.propose(UsbUartPatch(usb_connector="type_c", board_power_source="usb"))
    assert result["fields"]["usb_connector"]["status"] == "proposed"
    assert "uart_logic_voltage_v" in result["unanswered"]
    assert "target_power_from_usb" in result["unanswered"]
    assert result["stale_artifacts"] == []
    reopened = RequirementsService(ProjectStore(tmp_path), "usb-ttl")
    assert reopened.show()["fields"]["board_power_source"]["value"] == "usb"
    assert reopened.confirm("usb_connector")["fields"]["usb_connector"]["status"] == "confirmed"


def test_model_cannot_replace_confirmed_voltage_and_change_invalidates_evidence(tmp_path) -> None:
    service = RequirementsService(ProjectStore(tmp_path), "voltage")
    service.confirm("uart_logic_voltage_v", 3.3)
    rejected = service.propose(UsbUartPatch(uart_logic_voltage_v=5.0))
    assert rejected["error"] == "confirmed_requirement_conflict"
    assert service.show()["fields"]["uart_logic_voltage_v"]["value"] == 3.3
    changed = service.confirm("uart_logic_voltage_v", 5.0)
    assert changed["fields"]["uart_logic_voltage_v"]["value"] == 5.0
    assert set(changed["stale_artifacts"]) == {"candidate_selection", "schematic", "pcb", "tests"}


def test_voltage_conflict_and_power_requirements_block_design(tmp_path) -> None:
    service = RequirementsService(ProjectStore(tmp_path), "conflict")
    service.confirm("uart_logic_voltage_v", 5.0)
    service.confirm("target_device_voltage_v", 3.3)
    service.confirm("target_power_from_usb", True)
    result = service.show()
    assert result["conflicts"]
    assert "target_power_current_ma" in result["unanswered"]
    assert not result["ready_for_design"]


def test_default_baud_is_not_mistaken_for_maximum(tmp_path) -> None:
    service = RequirementsService(ProjectStore(tmp_path), "baud")
    result = service.confirm("default_baud_rate", 115200)
    assert result["fields"]["default_baud_rate"]["value"] == 115200
    assert "max_baud_rate" in result["unanswered"]
    assert not result["ready_for_design"]
    conflict = service.confirm("max_baud_rate", 9600)
    assert "Default baud rate exceeds requested maximum baud rate" in conflict["conflicts"]


def test_target_description_and_current_proposal_survive_restart(tmp_path) -> None:
    service = RequirementsService(ProjectStore(tmp_path), "stm32")
    service.confirm("target_device_description", "STM32 minimum system board")
    service.confirm("target_power_from_usb", True)
    service.confirm("target_power_voltage_v", 3.3)
    proposal = service.propose(UsbUartPatch(target_power_current_ma=100), source="engineering")
    assert proposal["fields"]["target_power_current_ma"]["status"] == "proposed"
    assert proposal["fields"]["target_power_current_ma"]["source"] == "engineering"
    reopened = RequirementsService(ProjectStore(tmp_path), "stm32").show()
    assert reopened["fields"]["target_device_description"]["value"] == "STM32 minimum system board"
    assert "target_power_current_ma" in reopened["unanswered"]


def test_engineering_proposal_does_not_demote_matching_user_confirmation(tmp_path) -> None:
    service = RequirementsService(ProjectStore(tmp_path), "provenance")
    service.confirm("target_power_voltage_v", 3.3)
    proposal = service.propose(UsbUartPatch(target_power_voltage_v=3.3), source="engineering")
    assert proposal["fields"]["target_power_voltage_v"] == {
        "value": 3.3, "status": "confirmed", "source": "user",
    }


def test_model_tool_writes_proposal_only(tmp_path) -> None:
    service = RequirementsService(ProjectStore(tmp_path), "tool")
    registry = make_registry(NoEda(), service)
    response = registry.execute("propose_usb_uart_requirements", json.dumps({"usb_connector": "type_c", "board_power_source": "usb"}))
    assert response["ok"]
    assert response["fields"]["usb_connector"]["status"] == "proposed"
    assert registry.execute("propose_usb_uart_requirements", '{"uart_logic_voltage_v":12}')["error"] == "invalid_arguments"
    assert service.show()["fields"]["usb_connector"]["source"] == "model"


def test_requirement_mode_exposes_no_eda_tools(tmp_path) -> None:
    service = RequirementsService(ProjectStore(tmp_path), "scoped")
    registry = make_registry(NoEda(), service, include_eda=False)
    names = {schema["name"] for schema in registry.schemas()}
    assert names == {"calculate_uart_frame", "propose_usb_uart_requirements", "read_usb_uart_requirements"}
