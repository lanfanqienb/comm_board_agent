from comm_board_agent.cli import build_parser, main
from comm_board_agent.models import ProjectState, RunStatus


def test_project_state_defaults() -> None:
    state = ProjectState(project_id="usb-ttl-demo")
    assert state.status is RunStatus.NEW


def test_doctor_command_runs(capsys) -> None:
    assert main(["doctor"]) == 0
    assert '"status": "minimal_agent_implemented"' in capsys.readouterr().out


def test_run_has_no_default_limits() -> None:
    args = build_parser().parse_args(["run", "--project", "test", "--prompt", "hello"])
    assert args.max_steps is None
    assert args.max_seconds is None
    assert args.max_tokens is None

