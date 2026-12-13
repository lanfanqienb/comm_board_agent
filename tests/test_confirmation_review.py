"""Independent offline checks for trusted preview and record confirmation."""

from __future__ import annotations

import json
import socket
import sqlite3

import pytest

from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.requirements.analysis import RequirementAnalysisError
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


PROJECT = "confirmation-review"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Confirmation review must stay offline")
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr("comm_board_agent.requirements.service.local_os_identity", lambda: "S-1-5-21-A")


class ForbiddenEda:
    def __getattr__(self, name):
        pytest.fail(f"Unexpected EDA call: {name}")


def _ingest(store, message, raw):
    record = RequirementsService(store, PROJECT).ingest_input(
        project_id=PROJECT, task_id="requirements", client_message_id=message, raw_text=raw)
    return record, {"kind": "user_text", "input_id": record["input_id"],
                    "start": 0, "end": len(raw), "quote": raw}


def _execute(store, proposal):
    return make_registry(ForbiddenEda(), RequirementsService(store, PROJECT), include_eda=False).execute(
        "propose_requirement_analysis", json.dumps(proposal, ensure_ascii=True))


def _seed_generic(store):
    raw = "制作室内温度记录器，每分钟保存一次环境温度记录。"
    original, source = _ingest(store, "initial", raw)
    result = _execute(store, {"input_id": original["input_id"], "expected_revision": None,
        "goal": {"goal_text": raw, "goal_source": [source]},
        "item_patches": [{"operation": "add", "content": "每分钟保存一次环境温度记录",
            "category": "performance", "priority": "should", "status": "user_stated",
            "sources": [source], "verification_method": "检查保存间隔"}]})
    assert result["ok"] is True, result
    assert result["applied_rule_packages"] == []
    return result


def _confirm_args(state, preview_id, action_id="accept-1"):
    revision = state["current_revision"]
    return {"action_id": action_id, "preview_id": preview_id,
            "revision_id": revision["revision_id"], "revision_no": revision["revision_no"],
            "digest_algorithm": revision["digest_algorithm"], "content_digest": revision["content_digest"]}


def test_partial_generic_record_can_be_confirmed_without_design_permission(tmp_path):
    store = ProjectStore(tmp_path)
    initial = _seed_generic(store)
    service = RequirementsService(store, PROJECT)
    before = service.read_requirement_state(PROJECT)
    assert before["readiness"]["record_confirmation_eligible"] is True
    assert before["readiness"]["record_confirmed"] is False
    assert before["readiness"]["design_ready"] is False
    with sqlite3.connect(store.database) as connection:
        assert connection.execute("SELECT count(*) FROM requirement_previews").fetchone()[0] == 0
    preview = service.preview_revision()
    assert preview["ok"] is True, preview
    assert preview["display"]["items"]
    assert preview["displayed_limitations"]
    accepted = service.confirm_revision(**_confirm_args(initial, preview["preview_id"]))
    assert accepted["ok"] is True, accepted
    assert accepted["confirmation_id"]
    current = service.read_requirement_state(PROJECT)
    assert current["readiness"]["record_confirmed"] is True
    assert current["readiness"]["design_ready"] is False
    assert current["readiness"]["completeness_status"] == "unverified"
    assert current["stage_status"] == "CONFIRMED"
    assert current["unprocessed_input_ids"] == []


def test_preview_identity_and_action_idempotency_are_enforced(tmp_path, monkeypatch):
    store = ProjectStore(tmp_path)
    state = _seed_generic(store)
    service = RequirementsService(store, PROJECT)
    preview = service.preview_revision()
    assert preview["ok"] is True, preview
    args = _confirm_args(state, preview["preview_id"])
    monkeypatch.setattr("comm_board_agent.requirements.service.local_os_identity", lambda: "S-1-5-21-B")
    wrong_actor = service.confirm_revision(**args)
    assert wrong_actor["ok"] is False and wrong_actor["error"] in {"preview_mismatch", "forbidden"}
    monkeypatch.setattr("comm_board_agent.requirements.service.local_os_identity", lambda: "S-1-5-21-A")
    first = service.confirm_revision(**args)
    replay = service.confirm_revision(**args)
    assert first["ok"] is True and replay["ok"] is True
    assert first["confirmation_id"] == replay["confirmation_id"]
    changed_action = service.confirm_revision(**{**args, "content_digest": "0" * 64})
    assert changed_action["ok"] is False and changed_action["error"] == "idempotency_conflict"
    with sqlite3.connect(store.database) as connection:
        assert connection.execute("SELECT count(*) FROM requirement_confirmations").fetchone()[0] == 1


def test_new_input_and_new_revision_invalidate_displayed_confirmation(tmp_path):
    store = ProjectStore(tmp_path)
    state = _seed_generic(store)
    service = RequirementsService(store, PROJECT)
    preview = service.preview_revision()
    args = _confirm_args(state, preview["preview_id"])
    pending, source = _ingest(store, "changed", "保存间隔改为每 30 秒一次。")
    blocked = service.confirm_revision(**args)
    assert blocked["ok"] is False and blocked["error"] == "not_eligible_for_record_confirmation"
    old_item = state["current_revision"]["items"][0]
    changed = _execute(store, {"input_id": pending["input_id"],
        "expected_revision": state["current_revision_id"],
        "item_patches": [{"operation": "update", "item_id": old_item["item_id"],
            "content": "每 30 秒保存一次环境温度记录", "category": "performance",
            "priority": "should", "status": "user_stated", "sources": [source],
            "verification_method": "检查保存间隔"}]})
    assert changed["ok"] is True, changed
    stale = service.confirm_revision(**args)
    assert stale["ok"] is False and stale["error"] == "stale_revision"
    assert stale["latest_revision"]["revision_id"] == changed["current_revision_id"]
    assert any(change["item_id"] == old_item["item_id"]
               for revision_change in stale["changes_since_requested"]
               for change in revision_change["item_changes"])
    assert service.read_requirement_state(PROJECT)["readiness"]["record_confirmed"] is False


def test_exact_status_question_is_audited_without_changing_requirements(tmp_path):
    store = ProjectStore(tmp_path)
    initial = _seed_generic(store)
    original, source = _ingest(store, "status-question", "现在到哪一步？")
    result = _execute(store, {"input_id": original["input_id"],
        "expected_revision": initial["current_revision_id"], "processing_type": "no_change",
        "no_change_category": "ordinary_chat",
        "no_change_reason": "用户仅询问当前进度，没有新增或修改硬件条件。",
        "no_change_sources": [source]})
    assert result["ok"] is True, result
    state = RequirementsService(store, PROJECT).read_requirement_state(PROJECT)
    assert state["current_revision_id"] == initial["current_revision_id"]
    assert state["current_revision"]["content_digest"] == initial["current_revision"]["content_digest"]
    saved = next(item for item in state["inputs"] if item["input_id"] == original["input_id"])
    assert saved["processing_status"] == "processed"
    mixed, mixed_source = _ingest(store, "status-plus-change", "现在到哪一步？输入电压改成 5 V。")
    rejected = _execute(store, {"input_id": mixed["input_id"],
        "expected_revision": state["current_revision_id"], "processing_type": "no_change",
        "no_change_category": "ordinary_chat", "no_change_reason": "用户仅询问进度，没有新条件。",
        "no_change_sources": [mixed_source]})
    assert rejected["ok"] is False
    assert mixed["input_id"] in RequirementsService(store, PROJECT).read_requirement_state(PROJECT)["unprocessed_input_ids"]


def test_confirmation_readback_failure_rolls_back_receipt(tmp_path, monkeypatch):
    store = ProjectStore(tmp_path)
    state = _seed_generic(store)
    service = RequirementsService(store, PROJECT)
    preview = service.preview_revision()
    actual_view = store._requirement_view
    calls = 0

    def fail_second_read(connection, project_id):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RequirementAnalysisError("readback_mismatch", "Injected confirmation readback failure")
        return actual_view(connection, project_id)

    monkeypatch.setattr(store, "_requirement_view", fail_second_read)
    failed = service.confirm_revision(**_confirm_args(state, preview["preview_id"]))
    assert failed["ok"] is False and failed["error"] == "readback_mismatch"
    monkeypatch.setattr(store, "_requirement_view", actual_view)
    with sqlite3.connect(store.database) as connection:
        assert connection.execute("SELECT count(*) FROM requirement_confirmations").fetchone()[0] == 0
    assert service.read_requirement_state(PROJECT)["readiness"]["record_confirmed"] is False
