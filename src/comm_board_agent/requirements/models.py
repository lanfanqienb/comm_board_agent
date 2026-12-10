"""Validated, provenance-aware inputs for the first USB-UART board."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class UsbUartPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    usb_connector: Literal["type_c", "micro_b"] | None = None
    board_power_source: Literal["usb"] | None = None
    uart_logic_voltage_v: Literal[3.3, 5.0] | None = None
    target_device_voltage_v: Literal[3.3, 5.0] | None = None
    target_power_from_usb: bool | None = None
    target_power_voltage_v: Literal[3.3, 5.0] | None = None
    target_power_current_ma: int | None = Field(default=None, ge=1, le=1000)
    target_device_description: str | None = Field(default=None, min_length=2, max_length=120)
    default_baud_rate: int | None = Field(default=None, ge=300, le=12_000_000)
    max_baud_rate: int | None = Field(default=None, ge=300, le=12_000_000)
    channel_count: int | None = Field(default=None, ge=1, le=8)
    uart_connector: str | None = Field(default=None, min_length=2, max_length=80)
    board_width_mm: float | None = Field(default=None, gt=0, le=300)
    board_height_mm: float | None = Field(default=None, gt=0, le=300)
    operating_system: str | None = Field(default=None, min_length=2, max_length=80)
    budget_cny: float | None = Field(default=None, gt=0, le=10000)

    @model_validator(mode="after")
    def require_a_value(self) -> "UsbUartPatch":
        if not self.model_dump(exclude_none=True):
            raise ValueError("At least one known requirement is required")
        return self


class RequirementEntry(BaseModel):
    value: Any
    status: Literal["proposed", "confirmed"]
    source: Literal["model", "user", "engineering"]


class UsbUartRequirements(BaseModel):
    project_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
    revision: int = 0
    fields: dict[str, RequirementEntry] = Field(default_factory=dict)
    stale_artifacts: list[str] = Field(default_factory=list)


CORE_FIELDS = (
    "usb_connector", "board_power_source", "uart_logic_voltage_v", "target_power_from_usb",
    "default_baud_rate", "max_baud_rate", "channel_count",
)


def summarize_requirements(snapshot: UsbUartRequirements) -> dict[str, Any]:
    confirmed = {key: item.value for key, item in snapshot.fields.items() if item.status == "confirmed"}
    unanswered = [key for key in CORE_FIELDS if key not in confirmed]
    if confirmed.get("target_power_from_usb") is True:
        unanswered.extend(key for key in ("target_power_voltage_v", "target_power_current_ma") if key not in confirmed)
    conflicts: list[str] = []
    logic = confirmed.get("uart_logic_voltage_v")
    target = confirmed.get("target_device_voltage_v")
    if logic is not None and target is not None and logic != target:
        conflicts.append("UART logic voltage differs from target device voltage; confirm level shifting or revise the requirement")
    if confirmed.get("target_power_from_usb") is True and confirmed.get("target_power_current_ma", 0) > 500:
        conflicts.append("Requested target current exceeds 500 mA; USB power budget and negotiation need separate review")
    if (confirmed.get("default_baud_rate") is not None and confirmed.get("max_baud_rate") is not None
            and confirmed["default_baud_rate"] > confirmed["max_baud_rate"]):
        conflicts.append("Default baud rate exceeds requested maximum baud rate")
    return {
        "project_id": snapshot.project_id,
        "revision": snapshot.revision,
        "fields": {key: item.model_dump() for key, item in snapshot.fields.items()},
        "unanswered": unanswered,
        "conflicts": conflicts,
        "stale_artifacts": snapshot.stale_artifacts,
        "ready_for_design": not unanswered and not conflicts,
    }
