"""Reject deterministic chat fabrication and ambiguous/nonstandard tool JSON."""

from __future__ import annotations

import json
import socket
import sqlite3
from contextlib import closing
from typing import Any

import pytest
from pydantic import BaseModel

from comm_board_agent.requirements import analysis
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry
from comm_board_agent.tools.registry import ToolDefinition, ToolRegistry


PROJECT = "proposal-gates"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Proposal gate tests must remain offline")
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)


class ForbiddenEda:
    def __getattr__(self, name):
        pytest.fail(f"Proposal gates must not call EDA: {name}")


def registry(store):
    return make_registry(ForbiddenEda(), RequirementsService(store, PROJECT), include_eda=False)


def execute(store, proposal):
    return registry(store).execute("propose_requirement_analysis", json.dumps(proposal, ensure_ascii=False))


def ingest(store, message_id, text):
    return RequirementsService(store, PROJECT).ingest_input(
        project_id=PROJECT, task_id="requirements", client_message_id=message_id, raw_text=text)


def source(original):
    return {"kind": "user_text", "input_id": original["input_id"], "start": 0,
            "end": len(original["raw_text"]), "quote": original["raw_text"]}


def proposal_for(original, revision_id=None):
    return {"input_id": original["input_id"], "expected_revision": revision_id,
            "goal": {"goal_text": "Temperature logger", "goal_source": [source(original)]},
            "item_patches": [{"operation": "add", "content": "Record once per second.",
                              "category": "performance", "priority": "must", "status": "user_stated",
                              "sources": [source(original)], "verification_method": "Inspect timestamps"}]}


def read(store):
    return RequirementsService(ProjectStore(store.root), PROJECT).read_requirement_state(PROJECT)


def rows(store):
    with closing(sqlite3.connect(store.database)) as connection:
        return {table: connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
                for table in ("requirement_inputs", "requirement_revisions", "requirement_input_processing",
                              "requirement_events")}


@pytest.fixture(params=[False, True], ids=["no-revision", "existing-revision"])
def case(tmp_path, request):
    store = ProjectStore(tmp_path)
    previous = None
    if request.param:
        original = ingest(store, "existing", "Make a temperature logger; record once per second.")
        result = execute(store, proposal_for(original))
        assert result["ok"] is True
        previous = result["current_revision"]
    return store, previous


@pytest.mark.parametrize("text", ["hello", "你好", "谢谢", " Thanks!!! "])
@pytest.mark.parametrize("change", ["goal", "item", "domain", "update"])
def test_pure_chat_cannot_be_used_for_any_content_change(case, text, change):
    store, previous = case
    original = ingest(store, "greeting", text)
    proposal = {"input_id": original["input_id"],
                "expected_revision": previous["revision_id"] if previous else None}
    full = proposal_for(original, proposal["expected_revision"])
    if change == "goal":
        proposal["goal"] = {**full["goal"], "goal_text": "Invented new hardware target"}
    elif change == "domain":
        proposal["domain_suggestions"] = [{"domain_key": "invented_domain", "sources": [source(original)]}]
        if previous is None:
            proposal["goal"] = full["goal"]
    else:
        patch = full["item_patches"][0]
        patch["content"] = "Invented additional condition"
        if change == "update":
            patch.update(operation="update", item_id=previous["items"][0]["item_id"] if previous else "invented")
        proposal["item_patches"] = [patch]
        if previous is None:
            proposal["goal"] = full["goal"]
    before = rows(store)
    rejected = execute(store, proposal)
    assert rejected["ok"] is False
    assert rejected["error"] == "ordinary_chat_requires_no_change"
    assert rows(store) == before
    assert original["input_id"] in read(store)["unprocessed_input_ids"]
    assert read(store)["current_revision"] == previous


def test_pure_chat_still_uses_auditable_no_change(case):
    store, previous = case
    original = ingest(store, "thanks", "谢谢你！")
    proposal = {"processing_type": "no_change", "input_id": original["input_id"],
                "expected_revision": previous["revision_id"] if previous else None,
                "no_change_category": "ordinary_chat", "no_change_reason": "Only thanks, no new hardware condition.",
                "no_change_sources": [source(original)]}
    result = execute(store, proposal)
    assert result["ok"] is True, result
    assert result["created_revision"] is False
    assert result["current_revision"] == previous
    assert result["unprocessed_input_ids"] == []
    assert result["inputs"][-1]["processing_details"]["sources"] == [source(original)]


def test_greeting_with_real_requirement_is_not_blocked_by_pure_chat_gate(case):
    store, previous = case
    original = ingest(store, "mixed", "你好，记录器要增加低电量告警。")
    proposal = proposal_for(original, previous["revision_id"] if previous else None)
    proposal["item_patches"][0]["content"] = "Add low-battery alert."
    assert execute(store, proposal)["ok"] is True
    assert read(store)["unprocessed_input_ids"] == []


def test_historical_successful_chat_proposal_replay_remains_compatible(tmp_path, monkeypatch):
    store = ProjectStore(tmp_path)
    original = ingest(store, "historical", "hello")
    proposal = proposal_for(original)
    # Reproduce the old permissive classifier only while creating historical
    # records. The new gate is active when the exact saved proposal is replayed.
    with monkeypatch.context() as historic:
        historic.setattr(analysis, "is_ordinary_chat", lambda text: False, raising=False)
        first = execute(store, proposal)
        assert first["ok"] is True
    before = rows(store)
    replay = execute(ProjectStore(store.root), proposal)
    assert replay["ok"] is True and replay["replayed"] is True
    assert replay["accepted_revision_id"] == first["accepted_revision_id"]
    assert rows(store) == before


@pytest.mark.parametrize("location", ["top", "goal", "source", "escaped-key"])
def test_duplicate_json_keys_rejected_before_any_business_or_failure_audit(case, location):
    store, previous = case
    original = ingest(store, "ambiguous", "Add low-battery alert to the temperature logger.")
    proposal = proposal_for(original, previous["revision_id"] if previous else None)
    proposal["item_patches"][0]["content"] = "Add low-battery alert."
    encoded = json.dumps(proposal, ensure_ascii=False)
    if location == "top":
        encoded = encoded.replace('"input_id":', '"input_id":"untrusted", "input_id":', 1)
    elif location == "goal":
        encoded = encoded.replace('"goal_text":', '"goal_text":"forged", "goal_text":', 1)
    elif location == "source":
        encoded = encoded.replace('"quote":', '"quote":"forged", "quote":', 1)
    else:
        encoded = encoded.replace('"goal_text":', '"goal_\\u0074ext":"forged", "goal_text":', 1)
    before = rows(store)
    result = registry(store).execute("propose_requirement_analysis", encoded)
    assert result["ok"] is False and result["error"] == "invalid_arguments"
    assert rows(store) == before
    assert original["input_id"] in read(store)["unprocessed_input_ids"]


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_nonfinite_json_rejected_before_digest_and_failure_audit(case, literal):
    store, previous = case
    original = ingest(store, "nonfinite", "Add timestamp labels.")
    proposal = proposal_for(original, previous["revision_id"] if previous else None)
    encoded = json.dumps(proposal, ensure_ascii=False)[:-1] + ',"question_suggestions":[{"value":' + literal + '}]}'
    before = rows(store)
    result = registry(store).execute("propose_requirement_analysis", encoded)
    assert result["ok"] is False and result["error"] == "invalid_arguments"
    assert rows(store) == before


@pytest.mark.parametrize("payload", ['{"value":{"nested":[{"a":1,"a":2}]}}',
                                     '{"value":[NaN]}', '{"value":{"x":Infinity}}',
                                     '{"value":-Infinity}', '{"value":1e999}'])
def test_strict_decoder_applies_to_permissive_tools_before_handler(payload):
    class Permissive(BaseModel):
        value: Any
    calls = []
    tools = ToolRegistry()
    tools.register(ToolDefinition("echo", "test", Permissive, lambda args: calls.append(args) or {"ok": True}))
    result = tools.execute("echo", payload)
    assert result["ok"] is False and result["error"] == "invalid_arguments"
    assert calls == []
