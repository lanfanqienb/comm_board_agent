"""Independent offline checks for trusted completeness review and design gate."""

from __future__ import annotations

import json
import socket
import sqlite3

import pytest

from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


PROJECT = "manual-review-review"
TOPICS = ("goal_and_usage", "interfaces_and_external_objects", "power_and_load",
          "core_performance", "environment_and_safety", "acceptance_methods", "unknowns")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Manual review must stay offline")
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr("comm_board_agent.requirements.service.local_os_identity", lambda: "S-1-5-21-A")


class ForbiddenEda:
    def __getattr__(self, name):
        pytest.fail(f"Unexpected EDA call: {name}")


def _ingest(store, message, raw):
    original = RequirementsService(store, PROJECT).ingest_input(
        project_id=PROJECT, task_id="requirements", client_message_id=message, raw_text=raw)
    return original, {"kind": "user_text", "input_id": original["input_id"],
                      "start": 0, "end": len(raw), "quote": raw}


def _execute(store, proposal):
    return make_registry(ForbiddenEda(), RequirementsService(store, PROJECT), include_eda=False).execute(
        "propose_requirement_analysis", json.dumps(proposal, ensure_ascii=True))


def _seed(store):
    raw = ("制作室内温度记录器，用于每分钟记录一次环境温度并保存在本地；"
           "输入为电池和空气温度，输出为本地记录；不连接其他设备；"
           "电池负载和安全边界已按用户描述记录，验收方法为核对时间戳；暂无其他未知项。")
    original, source = _ingest(store, "initial", raw)
    state = _execute(store, {"input_id": original["input_id"], "expected_revision": None,
        "goal": {"goal_text": raw, "goal_source": [source]},
        "item_patches": [{"operation": "add", "content": "每分钟记录环境温度并保存在本地",
            "category": "performance", "priority": "should", "status": "user_stated",
            "sources": [source], "verification_method": "核对记录时间戳"}]})
    assert state["ok"] is True, state
    return state, source


def _review_args(state, source, **changes):
    revision = state["current_revision"]
    arguments = {"action_id": "review-1", "revision_id": revision["revision_id"],
        "content_digest": revision["content_digest"], "reviewed_domains": ["all_project"],
        "checklist": [{"topic": topic, "applicability": "applicable",
                       "findings": ["已核对当前目标及其记录范围"], "evidence": [source]}
                      for topic in TOPICS],
        "unresolved_findings": [], "decision": "approved", "scope_limits": [],
        "rationale": "七项检查覆盖当前全部目标与已知边界。"}
    return {**arguments, **changes}


def _confirm(service, state):
    preview = service.preview_revision()
    assert preview["ok"] is True, preview
    revision = state["current_revision"]
    confirmed = service.confirm_revision(action_id="confirm-1", preview_id=preview["preview_id"],
        revision_id=revision["revision_id"], revision_no=revision["revision_no"],
        digest_algorithm=revision["digest_algorithm"], content_digest=revision["content_digest"])
    assert confirmed["ok"] is True, confirmed
    return confirmed


def test_review_is_independent_of_confirmation_and_can_complete_uncovered_scope(tmp_path):
    store = ProjectStore(tmp_path)
    state, source = _seed(store)
    service = RequirementsService(store, PROJECT)
    before = service.read_requirement_state(PROJECT)
    assert before["readiness"]["completeness_status"] == "unverified"
    assert before["readiness"]["record_confirmed"] is False
    assert before["readiness"]["design_ready"] is False
    review = service.submit_manual_completeness_review(**_review_args(state, source))
    assert review["ok"] is True, review
    after_review = service.read_requirement_state(PROJECT)
    assert after_review["current_revision"]["content_digest"] == state["current_revision"]["content_digest"]
    assert after_review["readiness"]["completeness_status"] == "verified_by_human"
    assert after_review["readiness"]["record_confirmed"] is False
    assert after_review["readiness"]["design_ready"] is False
    _confirm(service, state)
    ready = service.read_requirement_state(PROJECT)
    assert ready["readiness"]["record_confirmed"] is True
    assert ready["readiness"]["completeness_status"] == "verified_by_human"
    assert ready["readiness"]["design_ready"] is True


def test_review_requires_complete_checklist_and_action_is_idempotent(tmp_path):
    store = ProjectStore(tmp_path)
    state, source = _seed(store)
    service = RequirementsService(store, PROJECT)
    args = _review_args(state, source)
    incomplete = service.submit_manual_completeness_review(**{**args, "checklist": args["checklist"][:-1]})
    assert incomplete["ok"] is False, incomplete
    narrow = service.submit_manual_completeness_review(**{**args,
        "scope_limits": ["仅审输入，未审本地保存行为"]})
    assert narrow["ok"] is False, narrow
    with sqlite3.connect(store.database) as connection:
        assert connection.execute("SELECT count(*) FROM requirement_manual_reviews").fetchone()[0] == 0
    first = service.submit_manual_completeness_review(**args)
    replay = service.submit_manual_completeness_review(**args)
    assert first["ok"] is True and replay["ok"] is True
    assert first["review_id"] == replay["review_id"]
    mismatch = service.submit_manual_completeness_review(**{**args, "rationale": "不同理由"})
    assert mismatch["ok"] is False and mismatch["error"] == "idempotency_conflict"
    with sqlite3.connect(store.database) as connection:
        assert connection.execute("SELECT count(*) FROM requirement_manual_reviews").fetchone()[0] == 1


def test_old_review_and_confirmation_do_not_authorize_changed_revision(tmp_path):
    store = ProjectStore(tmp_path)
    state, source = _seed(store)
    service = RequirementsService(store, PROJECT)
    assert service.submit_manual_completeness_review(**_review_args(state, source))["ok"] is True
    _confirm(service, state)
    original, source2 = _ingest(store, "change", "改为每 30 秒记录一次环境温度。")
    item = state["current_revision"]["items"][0]
    changed = _execute(store, {"input_id": original["input_id"],
        "expected_revision": state["current_revision_id"],
        "item_patches": [{"operation": "update", "item_id": item["item_id"],
            "content": "每 30 秒记录环境温度并保存在本地", "category": "performance",
            "priority": "should", "status": "user_stated", "sources": [source2],
            "verification_method": "核对记录时间戳"}]})
    assert changed["ok"] is True, changed
    current = service.read_requirement_state(PROJECT)
    assert current["readiness"]["record_confirmed"] is False
    assert current["readiness"]["completeness_status"] == "unverified"
    assert current["readiness"]["design_ready"] is False
    stale = service.submit_manual_completeness_review(**{**_review_args(state, source), "action_id": "review-new"})
    assert stale["ok"] is False and stale["error"] == "stale_revision"


def test_later_blocking_review_revokes_prior_approval_for_same_revision(tmp_path):
    store = ProjectStore(tmp_path)
    state, source = _seed(store)
    service = RequirementsService(store, PROJECT)
    assert service.submit_manual_completeness_review(**_review_args(state, source))["ok"] is True
    _confirm(service, state)
    assert service.read_requirement_state(PROJECT)["readiness"]["design_ready"] is True
    later = service.submit_manual_completeness_review(**_review_args(state, source,
        action_id="review-2", decision="needs_clarification",
        unresolved_findings=[{"topic": "power_and_load", "description": "电池负载边界仍需澄清", "blocking": True}],
        rationale="再次审核发现供电负载边界不足。"))
    assert later["ok"] is True, later
    current = service.read_requirement_state(PROJECT)
    assert current["readiness"]["record_confirmed"] is True
    assert current["readiness"]["completeness_status"] == "incomplete"
    assert current["readiness"]["design_ready"] is False
