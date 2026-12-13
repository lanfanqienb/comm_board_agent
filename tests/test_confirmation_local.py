"""Local receipt replay across a substantive requirement revision."""

from __future__ import annotations

import json
import sqlite3

from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


class NoEda:
    def __getattr__(self, name):
        raise AssertionError(name)


def test_replay_keeps_original_receipt_after_new_version(tmp_path, monkeypatch):
    monkeypatch.setattr("comm_board_agent.requirements.service.local_os_identity", lambda: "S-1-5-21-test")
    store = ProjectStore(tmp_path)
    service = RequirementsService(store, "confirmation-local")
    registry = make_registry(NoEda(), service, include_eda=False)
    raw = "记录台架环境温度。"
    original = service.ingest_input(project_id="confirmation-local", task_id="requirements",
                                    client_message_id="first", raw_text=raw)
    source = {"kind": "user_text", "input_id": original["input_id"], "start": 0, "end": len(raw), "quote": raw}
    first = registry.execute("propose_requirement_analysis", json.dumps({
        "input_id": original["input_id"], "expected_revision": None,
        "goal": {"goal_text": raw, "goal_source": [source]},
        "item_patches": [{"operation": "add", "content": "记录环境温度", "category": "environment",
            "priority": "should", "status": "user_stated", "sources": [source],
            "verification_method": "读取记录文件"}]}, ensure_ascii=True))
    assert first["ok"] is True, first
    preview = service.preview_revision()
    assert preview["ok"] is True, preview
    with sqlite3.connect(store.database) as connection:
        row = connection.execute("SELECT project_id,actor_id,revision_id,snapshot FROM requirement_previews WHERE preview_id=?",
                                 (preview["preview_id"],)).fetchone()
    saved = json.loads(row[3])
    assert (row[0], row[1], row[2]) == (saved["project_id"], saved["actor_id"], saved["revision_id"])
    assert saved["content_digest"] == preview["display"]["content_digest"]
    args = {"action_id": "approve-1", "preview_id": preview["preview_id"],
            "revision_id": first["current_revision_id"], "revision_no": 1,
            "digest_algorithm": first["current_revision"]["digest_algorithm"],
            "content_digest": first["current_revision"]["content_digest"]}
    confirmed = service.confirm_revision(**args)
    assert confirmed["ok"] is True and confirmed["readiness"]["record_confirmed"] is True
    updated_raw = "改为每 30 秒记录一次台架环境温度。"
    updated = service.ingest_input(project_id="confirmation-local", task_id="requirements",
                                   client_message_id="second", raw_text=updated_raw)
    newer_source = {"kind": "user_text", "input_id": updated["input_id"], "start": 0,
                    "end": len(updated_raw), "quote": updated_raw}
    item = first["current_revision"]["items"][0]
    changed = registry.execute("propose_requirement_analysis", json.dumps({
        "input_id": updated["input_id"], "expected_revision": first["current_revision_id"],
        "item_patches": [{"operation": "update", "item_id": item["item_id"],
            "content": "每 30 秒记录环境温度", "category": "environment", "priority": "should",
            "status": "user_stated", "sources": [newer_source],
            "verification_method": "读取记录文件"}]}, ensure_ascii=True))
    assert changed["ok"] is True, changed
    replay = service.confirm_revision(**args)
    assert replay["ok"] is True and replay["replayed"] is True
    assert replay["confirmation_id"] == confirmed["confirmation_id"]
    assert replay["readiness"]["record_confirmed"] is False
