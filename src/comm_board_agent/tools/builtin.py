"""First safe tools: deterministic UART math and read-only EDA status."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from comm_board_agent.eda.cli_adapter import EdaCliAdapter
from comm_board_agent.tools.registry import ToolDefinition, ToolRegistry


class UartFrameInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    baud_rate: int = Field(ge=1, le=10_000_000, description="UART baud rate in bits per second")
    data_bits: int = Field(ge=5, le=9)
    parity: str = Field(pattern="^(none|even|odd)$")
    stop_bits: float = Field(description="1, 1.5 or 2 stop bits")
    frames: int = Field(ge=1, le=1_000_000)


class NoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ComponentReadInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    designator: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,31}$", description="Schematic reference designator, e.g. U23")


def calculate_uart_frame(data: UartFrameInput) -> dict[str, Any]:
    if data.stop_bits not in (1, 1.5, 2):
        return {"ok": False, "error": "invalid_stop_bits", "message": "stop_bits must be 1, 1.5 or 2"}
    bits = Decimal(1 + data.data_bits + (data.parity != "none")) + Decimal(str(data.stop_bits))
    seconds = bits * data.frames / data.baud_rate
    return {
        "ok": True,
        "baud_rate": data.baud_rate,
        "bits_per_frame": float(bits),
        "frames": data.frames,
        "duration_seconds": float(seconds),
        "duration_milliseconds": float(seconds * 1000),
        "assumptions": "Ideal continuous UART frames; excludes USB latency, gaps and protocol overhead",
    }


def make_registry(eda: EdaCliAdapter) -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(ToolDefinition(
        name="calculate_uart_frame",
        description="Calculate ideal UART frame transmission time from baud rate and framing",
        parameters=UartFrameInput,
        handler=calculate_uart_frame,
    ))
    registry.register(ToolDefinition(
        name="read_eda_environment",
        description="Read JLCEDA desktop CLI bridge, run mode and open session metadata; makes no edits",
        parameters=NoArguments,
        handler=lambda _args: eda.read_environment(),
    ))
    registry.register(ToolDefinition(
        name="read_eda_project_component",
        description="Read one real component by designator from the sole open JLCEDA schematic project; makes no edits",
        parameters=ComponentReadInput,
        handler=lambda args: eda.read_open_project_component(args.designator),
    ))
    registry.register(ToolDefinition(
        name="read_eda_connectivity",
        description="Read a compact schematic netlist and PCB component/net counts from the sole open JLCEDA project; makes no edits",
        parameters=NoArguments,
        handler=lambda _args: eda.read_open_project_connectivity(),
    ))
    return registry
