"""Helper process for a real termination and resume test. Never calls a model API."""

import sys
import time
from pathlib import Path

from comm_board_agent.runtime.agent_loop import AgentRuntime
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import NoArguments
from comm_board_agent.tools.registry import ToolDefinition, ToolRegistry


class OneCallProvider:
    name = "interrupt-test"
    model = "scripted"

    def create_response(self, *, input_items, tools):
        return {
            "id": "response-before-termination", "model": "scripted", "status": "completed",
            "output": [{"type": "function_call", "call_id": "pending-read", "name": "slow_read", "arguments": "{}"}],
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }


def slow_read(_args):
    Path(sys.argv[2]).write_text("tool_started", encoding="utf-8")
    time.sleep(60)
    return {"ok": True}


tools = ToolRegistry()
tools.register(ToolDefinition("slow_read", "Simulated read-only operation", NoArguments, slow_read))
AgentRuntime(OneCallProvider(), tools, ProjectStore(Path(sys.argv[1]))).run("interrupted", "read something")
