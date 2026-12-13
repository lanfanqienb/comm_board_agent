"""Small offline regressions for generic intake and schema error privacy."""

from __future__ import annotations

import json
import sqlite3
import copy
import hashlib

from comm_board_agent.requirements.analysis import canonical_json, content_projection
from comm_board_agent.requirements.models import RequirementAnalysisProposal
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


class NoEda:
    pass


def test_goal_only_record_asks_generic_scope_without_domain_defaults(tmp_path):
    store = ProjectStore(tmp_path)
    service = RequirementsService(store, "generic")
    raw = "做一个设备。"
    original = service.ingest_input(project_id="generic", task_id="clarify-requirements",
                                    client_message_id="goal", raw_text=raw)
    source = {"kind": "user_text", "input_id": original["input_id"], "start": 0,
              "end": len(raw), "quote": raw}
    result = service.propose_analysis(RequirementAnalysisProposal.model_validate({
        "input_id": original["input_id"], "expected_revision": None,
        "goal": {"goal_text": "设备", "goal_source": [source]},
    }))
    assert result["ok"] is True, result
    assert result["readiness"]["record_confirmation_eligible"] is False
    assert result["readiness"]["design_ready"] is False
    assert result["applied_rule_packages"] == []
    questions = [q for q in result["current_revision"]["questions"] if q["status"] == "open"]
    assert len(questions) == 1
    assert "用途" in questions[0]["prompt"] and "边界" in questions[0]["prompt"]
    assert "UART" not in questions[0]["prompt"]


def test_old_failure_table_migrates_without_losing_existing_audit(tmp_path):
    store = ProjectStore(tmp_path)
    service = RequirementsService(store, "generic")
    original = service.ingest_input(project_id="generic", task_id="clarify-requirements",
                                    client_message_id="old-audit", raw_text="记录温度。")
    with sqlite3.connect(store.database) as connection:
        failure_sql = connection.execute("SELECT sql FROM sqlite_master WHERE name='requirement_analysis_failures'").fetchone()[0]
        recovery_sql = connection.execute("SELECT sql FROM sqlite_master WHERE name='requirement_analysis_recoveries'").fetchone()[0]
        connection.execute("INSERT INTO requirement_analysis_failures VALUES (?,?,?,?,?,?,?,?)",
                           ("old-error", "generic", original["input_id"], "old-digest", "invalid_source",
                            None, "The proposed source could not be verified.", "2026-01-01T00:00:00Z"))
    legacy = failure_sql.replace("error_code TEXT NOT NULL", "error_code TEXT NOT NULL CHECK(error_code='invalid_source')")
    with sqlite3.connect(store.database) as connection:
        connection.execute("PRAGMA foreign_keys=OFF")
        row = connection.execute("SELECT * FROM requirement_analysis_failures").fetchone()
        connection.execute("DROP TABLE requirement_analysis_recoveries")
        connection.execute("DROP TABLE requirement_analysis_failures")
        connection.execute(legacy)
        connection.execute(recovery_sql)
        connection.execute("INSERT INTO requirement_analysis_failures VALUES (?,?,?,?,?,?,?,?)", row)
    reopened = ProjectStore(tmp_path)
    with sqlite3.connect(reopened.database) as connection:
        migrated = connection.execute("SELECT * FROM requirement_analysis_failures WHERE error_id='old-error'").fetchone()
        schema = connection.execute("SELECT sql FROM sqlite_master WHERE name='requirement_analysis_failures'").fetchone()[0]
    assert migrated == row
    assert "CHECK(error_code='invalid_source')" not in schema
    registry = make_registry(NoEda(), RequirementsService(reopened, "generic"),
                             include_eda=False, include_legacy_requirements=False)
    rejected = registry.execute("propose_requirement_analysis", json.dumps({
        "input_id": original["input_id"], "expected_revision": None, "extra": "invalid"}))
    assert rejected["error"] == "invalid_arguments"
    assert len(RequirementsService(reopened, "generic").read_requirement_state("generic")["analysis_failures"]) == 2


def test_content_projection_ignores_order_normalized_text_and_runtime_metadata(tmp_path):
    store = ProjectStore(tmp_path)
    service = RequirementsService(store, "generic")
    raw = "Café logger records two channels."
    original = service.ingest_input(project_id="generic", task_id="clarify-requirements",
                                    client_message_id="projection", raw_text=raw)
    source = {"kind": "user_text", "input_id": original["input_id"],
              "start": 0, "end": len(raw), "quote": raw}
    accepted = service.propose_analysis(RequirementAnalysisProposal.model_validate({
        "input_id": original["input_id"], "expected_revision": None,
        "goal": {"goal_text": "Café logger", "goal_source": [source]},
        "item_patches": [
            {"operation": "add", "content": "Read\nchannel A", "category": "performance",
             "priority": "should", "status": "user_stated", "sources": [source],
             "verification_method": "Inspect channel A"},
            {"operation": "add", "content": "Read channel B", "category": "performance",
             "priority": "should", "status": "user_stated", "sources": [source],
             "verification_method": "Inspect channel B"},
        ],
    }))
    assert accepted["ok"] is True, accepted
    revision = accepted["current_revision"]
    equivalent = copy.deepcopy(revision)
    equivalent["items"].reverse()
    equivalent["goal_text"] = "Cafe\u0301 logger"
    for item in equivalent["items"]:
        if item["content"] == "Read\nchannel A":
            item["content"] = "Read\r\nchannel A"
    projection = content_projection(equivalent, {original["input_id"]: original})
    assert projection == revision["content_projection"]
    assert hashlib.sha256(canonical_json(projection).encode()).hexdigest() == revision["content_digest"]
    state = store.load("generic")
    state.input_tokens += 99
    store.save(state, "model_usage", {"tokens": 99})
    preview = service.preview_revision()
    assert preview["ok"] is True
    assert service.read_requirement_state("generic")["current_revision"]["content_digest"] == revision["content_digest"]


def test_stale_confirmation_shows_each_intervening_revision(tmp_path):
    store = ProjectStore(tmp_path)
    service = RequirementsService(store, "generic")
    raw = "记录温度。"
    first_input = service.ingest_input(project_id="generic", task_id="clarify-requirements",
                                       client_message_id="first", raw_text=raw)
    first_source = {"kind": "user_text", "input_id": first_input["input_id"],
                    "start": 0, "end": len(raw), "quote": raw}
    first = service.propose_analysis(RequirementAnalysisProposal.model_validate({
        "input_id": first_input["input_id"], "expected_revision": None,
        "goal": {"goal_text": "温度记录", "goal_source": [first_source]},
        "item_patches": [{"operation": "add", "content": "记录温度", "category": "performance",
                          "priority": "should", "status": "user_stated", "sources": [first_source],
                          "verification_method": "检查记录"}],
    }))
    assert first["ok"] is True
    preview = service.preview_revision()
    assert preview["ok"] is True
    current = first["current_revision"]
    later_ids = []
    for number in (2, 3):
        new_raw = f"每 {number} 秒记录一次。"
        new_input = service.ingest_input(project_id="generic", task_id="clarify-requirements",
                                         client_message_id=f"later-{number}", raw_text=new_raw)
        source = {"kind": "user_text", "input_id": new_input["input_id"],
                  "start": 0, "end": len(new_raw), "quote": new_raw}
        result = service.propose_analysis(RequirementAnalysisProposal.model_validate({
            "input_id": new_input["input_id"], "expected_revision": current["revision_id"],
            "item_patches": [{"operation": "add", "content": new_raw,
                              "category": "performance", "priority": "should",
                              "status": "user_stated", "sources": [source],
                              "verification_method": "核对保存时间戳"}],
        }))
        assert result["ok"] is True, result
        current = result["current_revision"]
        later_ids.append(current["revision_id"])
    stale = service.confirm_revision(action_id="stale-action", preview_id=preview["preview_id"],
        revision_id=first["current_revision_id"], revision_no=first["current_revision"]["revision_no"],
        digest_algorithm=first["current_revision"]["digest_algorithm"],
        content_digest=first["current_revision"]["content_digest"])
    assert stale["ok"] is False and stale["error"] == "stale_revision"
    assert stale["latest_revision"]["revision_id"] == current["revision_id"]
    assert [change["revision_id"] for change in stale["changes_since_requested"]] == later_ids
    assert all(change["item_changes"][0]["change"] == "added" for change in stale["changes_since_requested"])
    assert all("content" in change["item_changes"][0]["fields"] for change in stale["changes_since_requested"])
    assert "每 2 秒" not in json.dumps(stale, ensure_ascii=False)
