"""The user-facing history must omit opaque model internals."""

import json

from comm_board_agent.reporting.history import history_entries
from comm_board_agent.state.store import ProjectStore


def test_history_shows_dialogue_and_tool_result_without_reasoning(tmp_path):
    store = ProjectStore(tmp_path)
    state = store.load("dialogue")
    store.save(state, "user_prompt", {"prompt": "计算 UART 时间"})
    store.save(state, "model_response", {
        "model": "test-model", "usage": {"input_tokens": 2, "output_tokens": 3},
        "output": [
            {"type": "reasoning", "encrypted_content": "opaque-private-token"},
            {"type": "function_call", "name": "calculate_uart_frame", "call_id": "c1", "arguments": "{}"},
            {"type": "message", "content": [{"type": "output_text", "text": "约 1 ms"}]},
        ],
    })
    store.save(state, "tool_result", {"tool": "calculate_uart_frame", "call_id": "c1", "result": {"ok": True}})
    entries = history_entries(store, "dialogue")
    assert entries[0]["text"] == "计算 UART 时间"
    assert entries[1]["text"] == "约 1 ms"
    assert entries[1]["tool_calls"] == [{"tool": "calculate_uart_frame", "call_id": "c1"}]
    assert entries[2]["result"] == {"ok": True}
    assert "opaque-private-token" not in json.dumps(entries)
