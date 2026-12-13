"""Offline mode ownership and retired tool boundaries."""

from __future__ import annotations

import json
import sqlite3

import pytest

from comm_board_agent.models import ProjectState, RunStatus
from comm_board_agent.runtime.agent_loop import AgentRuntime
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.registry import ToolRegistry


class FinalProvider:
    name = "offline"
    model = "offline"

    def __init__(self):
        self.calls = 0

    def create_response(self, *, input_items, tools):
        self.calls += 1
        return {"id": "offline-response", "status": "completed", "model": "offline",
                "output": [], "output_text": "done"}


def test_new_project_mode_claim_is_atomic_across_intake_and_general_save(tmp_path):
    store = ProjectStore(tmp_path)
    assert store.resolve_project_mode("new") == "requirements"
    stale_general = store.load("new")
    stale_general.mode = "general"
    original = store.ingest_requirement_input(project_id="new", task_id="requirements",
        client_message_id="m1", raw_text="A temperature recorder")
    assert original["raw_text"] == "A temperature recorder"
    assert store.load("new").mode == "requirements"
    with pytest.raises(ValueError, match="mode_conflict"):
        store.save(stale_general, "user_prompt", {"prompt": "general"})
    assert store.resolve_project_mode("new") == "requirements"


def test_general_claim_rejects_requirement_intake_and_legacy_pending_call(tmp_path):
    store = ProjectStore(tmp_path)
    state = store.load("general")
    state.mode = "general"
    state.conversation = [{"role": "user", "content": "old chat"},
        {"type": "function_call", "name": "propose_usb_uart_requirements", "call_id": "legacy-1",
         "arguments": json.dumps({"usb_connector": "type_c"})}]
    store.save(state, "simulated_old_pending", {})
    with pytest.raises(ValueError, match="mode_conflict"):
        store.ingest_requirement_input(project_id="general", task_id="clarification-answer",
            client_message_id="answer-1", raw_text="5 V")
    assert store.requirement_inputs("general") == []
    provider = FinalProvider()
    result = AgentRuntime(provider, ToolRegistry(), store).run("general")
    output = next(entry for entry in result.conversation if entry.get("type") == "function_call_output")
    assert json.loads(output["output"])["error"] == "unknown_tool"


def test_general_raw_idempotency_and_no_requirement_ledger(tmp_path):
    store = ProjectStore(tmp_path)
    provider = FinalProvider()
    runtime = AgentRuntime(provider, ToolRegistry(), store)
    runtime.run("general", "café", client_message_id="same")
    runtime.run("general", "café", client_message_id="same")
    assert provider.calls == 1
    assert len([event for event in store.events("general") if event["event_type"] == "user_prompt"]) == 1
    assert store.requirement_inputs("general") == []
    with pytest.raises(ValueError, match="idempotency_conflict"):
        runtime.run("general", "café ", client_message_id="same")
    with pytest.raises(ValueError, match="idempotency_conflict"):
        runtime.run("general", "cafe\u0301", client_message_id="same")


def test_ambiguous_legacy_prompt_can_choose_requirements_without_losing_snapshot(tmp_path):
    store = ProjectStore(tmp_path)
    old = ProjectState(project_id="ambiguous")
    old.conversation = [{"role": "user", "content": "Need a board"}]
    store.save(old, "user_prompt", {"prompt": "Need a board"})
    assert store.resolve_project_mode("ambiguous", "requirements") == "requirements"
    store.ingest_requirement_input(project_id="ambiguous", task_id="requirements",
        client_message_id="new-input", raw_text="Need a board")
    assert store.load("ambiguous").mode == "requirements"
    assert store.load("ambiguous").conversation == old.conversation


def test_old_general_message_id_retry_uses_historical_input_link_read_only(tmp_path):
    store = ProjectStore(tmp_path)
    old_input = store.ingest_requirement_input(project_id="legacy", task_id="old-chat",
        client_message_id="old-id", raw_text="hello")
    old = store.load("legacy")
    old.conversation = [{"role": "user", "content": "hello"}]
    old.status = RunStatus.COMPLETED
    store.save(old, "user_prompt", {"prompt": "hello", "input_id": old_input["input_id"]})
    # Simulate a pre-mode database snapshot; this only touches the temporary test DB.
    with sqlite3.connect(store.database) as connection:
        snapshot = json.loads(connection.execute("SELECT snapshot FROM projects WHERE project_id='legacy'").fetchone()[0])
        snapshot.pop("mode")
        connection.execute("UPDATE projects SET snapshot=? WHERE project_id='legacy'", (json.dumps(snapshot),))
    assert store.resolve_project_mode("legacy") == "general"
    provider = FinalProvider()
    runtime = AgentRuntime(provider, ToolRegistry(), store)
    runtime.run("legacy", "hello", client_message_id="old-id")
    assert provider.calls == 0
    assert len(store.requirement_inputs("legacy")) == 1
    with pytest.raises(ValueError, match="idempotency_conflict"):
        runtime.run("legacy", "hello ", client_message_id="old-id")
