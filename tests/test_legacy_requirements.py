"""Keep old USB-UART records readable through the CLI without granting approval."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing

from comm_board_agent import cli
from comm_board_agent.state.store import ProjectStore


def test_legacy_snapshot_is_read_only_and_does_not_confirm_generic_requirements(
    tmp_path, monkeypatch, capsys,
):
    monkeypatch.setattr(cli, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(cli, "load_dotenv", lambda: None)
    database = ProjectStore(tmp_path).database
    project = "legacy-usb-uart"
    historical = {
        "project_id": project,
        "revision": 7,
        "fields": {
            "usb_connector": {"value": "type_c", "status": "confirmed", "source": "user"},
            "target_power_current_ma": {
                "value": 100, "status": "proposed", "source": "engineering",
            },
        },
        "stale_artifacts": ["candidate_selection"],
    }
    stored = json.dumps(historical)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            "INSERT INTO requirements(project_id, snapshot) VALUES (?, ?)", (project, stored),
        )

    assert cli.main(["requirements", "--project", project]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["historical_legacy_usb_uart"] == historical
    assert "requirement-state" in output["notice"]

    assert cli.main([
        "confirm-requirement", "--project", project, "--field", "target_power_current_ma",
        "--value", "100",
    ]) == 2
    assert "confirm-revision" in capsys.readouterr().err

    assert cli.main(["requirement-state", "--project", project]) == 0
    state = json.loads(capsys.readouterr().out)
    assert state["current_revision"] is None
    assert state["readiness"]["record_confirmed"] is False
    assert state["readiness"]["design_ready"] is False

    with closing(sqlite3.connect(database)) as connection:
        actual = connection.execute(
            "SELECT snapshot FROM requirements WHERE project_id=?", (project,),
        ).fetchone()
        assert actual == (stored,)
        assert connection.execute(
            "SELECT COUNT(*) FROM requirement_events WHERE project_id=?", (project,),
        ).fetchone() == (0,)
