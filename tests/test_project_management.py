"""Whole-project operations against isolated, temporary SQLite databases."""

import json
import sqlite3
from contextlib import closing

import pytest

from comm_board_agent import cli
from comm_board_agent.reporting.projects import project_report
from comm_board_agent.requirements.models import UsbUartRequirements
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import PROJECT_TABLES, ProjectStore
from comm_board_agent.tools.builtin import make_registry


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(cli, "load_dotenv", lambda: None)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    return ProjectStore(tmp_path)


def test_offline_list_and_view_keep_projects_separate(store, capsys):
    assert cli.main(["projects"]) == 0
    assert "本地项目 · 0" in capsys.readouterr().out
    store.save_requirements(UsbUartRequirements(project_id="old", revision=2, fields={
        "usb_connector": {"value": "type_c", "status": "confirmed", "source": "user"},
    }), "legacy", {})
    state = store.load("demo")
    state.mode = "general"
    store.save(state, "user_prompt", {"prompt": "只读查询"})
    store.save(state, "model_response", {"output": [
        {"type": "reasoning", "encrypted_content": "opaque-internal-data"},
        {"type": "message", "content": [{"type": "output_text", "text": "查询完成"}]},
    ]})
    store.ingest_requirement_input(project_id="demo-2", task_id="clarify-requirements",
                                   client_message_id="m", raw_text="另一个项目")
    assert {name for name, _ in store.list_projects()} == {"demo", "demo-2", "old"}
    assert cli.main(["projects", "--view", "demo"]) == 0
    output = capsys.readouterr().out
    assert "只读查询" in output and "查询完成" in output
    assert "opaque-internal-data" not in output and "另一个项目" not in output
    assert "type_c" in project_report(store, "old").overview
    assert "另一个项目" in project_report(store, "demo-2").overview
    assert cli.main(["projects", "--view", "missing"]) == 2
    assert len(store.list_projects()) == 3


def test_delete_requires_exact_confirmation_and_preserves_neighbor(store, monkeypatch):
    for project in ("demo", "demo-2"):
        store.save(store.load(project), "user_prompt", {"prompt": project})
        store.ingest_requirement_input(project_id=project, task_id="requirements",
                                       client_message_id="message", raw_text=project)
    monkeypatch.setattr("builtins.input", lambda prompt: "demo-2")
    assert cli.main(["projects", "--delete", "demo"]) == 1
    assert len(store.list_projects()) == 2
    monkeypatch.setattr("builtins.input", lambda prompt: "demo")
    assert cli.main(["projects", "--delete", "demo"]) == 0
    assert cli.main(["projects", "--delete", "demo"]) == 2
    assert [name for name, _ in store.list_projects()] == ["demo-2"]
    assert store.events("demo") == [] and store.requirement_inputs("demo") == []
    assert store.events("demo-2")[0]["payload"]["prompt"] == "demo-2"
    with closing(sqlite3.connect(store.database)) as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM requirement_inputs WHERE project_id='demo-2'")
    store.ingest_requirement_input(project_id="demo", task_id="requirements",
                                   client_message_id="message", raw_text="重新开始")
    assert store.requirement_inputs("demo")[0]["raw_text"] == "重新开始"


def test_delete_aborts_on_concurrent_turn_or_stale_confirmation(store):
    state = store.load("busy")
    store.save(state, "user_prompt", {"prompt": "first"})
    other = ProjectStore(store.root)
    stamp = other.project_stamp("busy")
    with store.project_lock("busy"):
        with pytest.raises(ValueError, match="占用"):
            other.delete_project("busy", expected_stamp=stamp)
        store.save(state, "turn_finished", {})
    with pytest.raises(ValueError, match="更新"):
        other.delete_project("busy", expected_stamp=stamp)
    assert len(store.events("busy")) == 2


def test_delete_confirmed_project_clears_receipts_revisions_and_history(store, monkeypatch):
    monkeypatch.setattr("comm_board_agent.requirements.service.local_os_identity", lambda: "test-user")
    project = "confirmed"
    service = RequirementsService(store, project)
    raw = "记录温度"
    original = service.ingest_input(project_id=project, task_id="requirements",
                                    client_message_id="initial", raw_text=raw)
    source = {"kind": "user_text", "input_id": original["input_id"], "start": 0, "end": len(raw), "quote": raw}
    proposal = {
        "input_id": original["input_id"], "expected_revision": None,
        "goal": {"goal_text": raw, "goal_source": [source]},
        "item_patches": [{"operation": "add", "content": raw, "category": "environment",
                          "priority": "should", "status": "user_stated", "sources": [source],
                          "verification_method": "读取记录文件"}],
    }
    tools = make_registry(None, service, include_eda=False)
    assert tools.execute("propose_requirement_analysis", json.dumps(proposal))["ok"]
    preview = service.preview_revision()
    fields = ("preview_id", "revision_id", "revision_no", "digest_algorithm", "content_digest")
    confirmation = service.confirm_revision(action_id="confirm", **{key: preview[key] for key in fields})
    assert confirmation["ok"]
    report = project_report(store, project)
    assert raw in report.overview and "已确认" in report.overview
    store.delete_project(project, expected_stamp=report.stamp)
    assert ProjectStore(store.root).list_projects() == []
    with closing(sqlite3.connect(store.database)) as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        for table in PROJECT_TABLES:
            assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,)


def test_delete_failure_restores_all_rows_and_append_only_guards(store):
    store.ingest_requirement_input(project_id="rollback", task_id="requirements",
                                   client_message_id="message", raw_text="temperature")
    with closing(sqlite3.connect(store.database)) as db:
        db.execute("CREATE TRIGGER fail_last_delete BEFORE DELETE ON projects "
                   "BEGIN SELECT RAISE(ABORT, 'injected failure'); END")
        db.commit()
        with pytest.raises(sqlite3.IntegrityError, match="injected failure"):
            store.delete_project("rollback", expected_stamp=store.project_stamp("rollback"))
        assert store.requirement_inputs("rollback")[0]["raw_text"] == "temperature"
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM requirement_inputs")


def test_delete_covers_all_project_tables(store):
    with closing(sqlite3.connect(store.database)) as db:
        actual = {name for name, in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ) if "project_id" in {column[1] for column in db.execute(f"PRAGMA table_info({name})")}}
        assert actual == set(PROJECT_TABLES)
