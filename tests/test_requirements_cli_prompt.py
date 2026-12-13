"""CLI instruction and tool wiring with no model or external requests."""

from __future__ import annotations

import pytest

from comm_board_agent import cli
from comm_board_agent.models import ProjectState, RunStatus
from comm_board_agent.providers.openai_responses import requirements_instructions


@pytest.mark.parametrize("mode", ["requirements", "general"])
def test_cli_selects_mode_specific_instructions_and_tools(tmp_path, monkeypatch, capsys, mode):
    monkeypatch.setenv("OPENAI_API_KEY", "offline-test-token")
    monkeypatch.delenv("LCSC_AGENT_API_KEY", raising=False)
    monkeypatch.setattr(cli, "DATA_ROOT", tmp_path)
    observed = {}

    class FakeProvider:
        def __init__(self, *, instructions=None, timeout_seconds=30.0, max_retries=2):
            observed["instructions"] = instructions
            observed["timeout_seconds"] = timeout_seconds
            observed["max_retries"] = max_retries

    class FakeRuntime:
        def __init__(self, provider, tools, store, limits, *, requirements_mode=False):
            observed["tools"] = {schema["name"] for schema in tools.schemas()}
            observed["requirements_mode"] = requirements_mode

        def run(self, project_id, prompt, **kwargs):
            return ProjectState(project_id=project_id, status=RunStatus.COMPLETED,
                                final_text="offline stub")

    monkeypatch.setattr(cli, "OpenAIResponsesProvider", FakeProvider)
    monkeypatch.setattr(cli, "AgentRuntime", FakeRuntime)
    assert cli.main(["run", "--project", "temperature-project", "--mode", mode,
                     "--prompt", "继续"]) == 0
    capsys.readouterr()
    if mode == "requirements":
        assert observed["instructions"] == requirements_instructions("temperature-project")
        assert (observed["timeout_seconds"], observed["max_retries"]) == (90.0, 0)
        assert observed["requirements_mode"] is True
        assert observed["tools"] == {"read_requirement_state", "propose_requirement_analysis", "precheck_requirements"}
    else:
        assert observed["instructions"] is None
        assert (observed["timeout_seconds"], observed["max_retries"]) == (30.0, 2)
        assert observed["requirements_mode"] is False
        assert observed["tools"] == {"calculate_uart_frame", "read_eda_environment",
                                     "read_eda_project_component", "read_eda_connectivity"}
