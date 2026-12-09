"""Local command line entry point. The shipped Agent does not need Codex."""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
from pathlib import Path

from dotenv import load_dotenv

from comm_board_agent.eda.cli_adapter import EdaCliAdapter, EdaCliInstallation
from comm_board_agent.providers.openai_responses import OpenAIResponsesProvider
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.runtime.agent_loop import AgentRuntime, RunLimits
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


DEFAULT_EDA_CLI = Path(r"D:\嘉立创eda\lceda-pro\lceda-pro.exe")
DATA_ROOT = Path(".agent-data/projects")


def _configure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


def _eda() -> EdaCliAdapter:
    executable = Path(os.getenv("JLCEDA_CLI", str(DEFAULT_EDA_CLI)))
    return EdaCliAdapter(EdaCliInstallation(executable, "JLCEDA Pro", "4.1.126"))


def _doctor() -> int:
    payload = {
        "status": "minimal_agent_implemented",
        "python": sys.version.split()[0],
        "executable": sys.executable,
        "platform": platform.platform(),
        "workspace": str(Path.cwd()),
        "openai_api_key_configured": bool(os.getenv("OPENAI_API_KEY")),
        "model_api_base_url": os.getenv("OPENAI_BASE_URL") or "OpenAI default",
        "model": os.getenv("OPENAI_MODEL") or "gpt-4.1-mini",
        "agent_runtime_implemented": True,
        "eda_cli_exists": _eda().installation.executable.is_file(),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="comm-board-agent", description="通信接口板设计验证与改版 Agent")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("doctor", help="检查 Python、凭据和 EDA CLI 路径")
    subparsers.add_parser("eda-read", help="直接验证 EDA CLI 只读工具")
    project_read = subparsers.add_parser("eda-project-read", help="只读查询当前 EDA 工程中的一个器件")
    project_read.add_argument("--designator", required=True, help="器件位号，例如 U23")
    subparsers.add_parser("eda-connectivity-read", help="只读探测原理图网表和 PCB 摘要")
    run_parser = subparsers.add_parser("run", help="直接调用模型 API 并运行 Agent")
    run_parser.add_argument("--project", required=True)
    run_parser.add_argument("--prompt", help="新任务或追加用户输入；恢复已有任务时可省略")
    run_parser.add_argument("--max-steps", type=int, help="可选：单次运行的模型请求次数上限")
    run_parser.add_argument("--max-seconds", type=float, help="可选：单次运行时长上限")
    run_parser.add_argument("--max-tokens", type=int, help="可选：单次运行的报告 token 用量软上限")
    run_parser.add_argument("--mode", choices=("general", "requirements"), default="general",
                            help="requirements 模式只提供需求与计算工具")
    status_parser = subparsers.add_parser("status", help="查看保存的项目状态")
    status_parser.add_argument("--project", required=True)
    requirements_parser = subparsers.add_parser("requirements", help="查看 USB-UART 需求和待确认参数")
    requirements_parser.add_argument("--project", required=True)
    confirm_parser = subparsers.add_parser("confirm-requirement", help="由用户确认或修改一项需求")
    confirm_parser.add_argument("--project", required=True)
    confirm_parser.add_argument("--field", required=True)
    confirm_parser.add_argument("--value", help="JSON 值，例如 3.3、true 或 type_c；不填则确认现有提案")
    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_utf8_stdio()
    load_dotenv()
    args = build_parser().parse_args(argv)
    if args.command == "doctor":
        return _doctor()
    if args.command == "eda-read":
        result = _eda().read_environment()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    if args.command == "eda-project-read":
        result = _eda().read_open_project_component(args.designator)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    if args.command == "eda-connectivity-read":
        result = _eda().read_open_project_connectivity()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    if args.command == "status":
        state = ProjectStore(DATA_ROOT).load(args.project)
        print(json.dumps(state.model_dump(mode="json", exclude={"conversation"}), ensure_ascii=False, indent=2))
        return 0
    if args.command == "requirements":
        result = RequirementsService(ProjectStore(DATA_ROOT), args.project).show()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.command == "confirm-requirement":
        value = None
        if args.value is not None:
            try:
                value = json.loads(args.value)
            except json.JSONDecodeError:
                value = args.value
        try:
            result = RequirementsService(ProjectStore(DATA_ROOT), args.project).confirm(args.field, value)
        except (ValueError, TypeError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.command == "run":
        if not os.getenv("OPENAI_API_KEY"):
            print("缺少 OPENAI_API_KEY。请在本机环境变量中配置；不要在聊天中发送密钥。", file=sys.stderr)
            return 2
        for option in ("max_steps", "max_seconds", "max_tokens"):
            value = getattr(args, option)
            if value is not None and value <= 0:
                print(f"--{option.replace('_', '-')} 必须大于零", file=sys.stderr)
                return 2
        try:
            project_store = ProjectStore(DATA_ROOT)
            runtime = AgentRuntime(
                OpenAIResponsesProvider(),
                make_registry(_eda(), RequirementsService(project_store, args.project),
                              include_eda=args.mode == "general"),
                project_store,
                RunLimits(max_steps=args.max_steps, max_seconds=args.max_seconds,
                          max_total_tokens=args.max_tokens),
            )
            state = runtime.run(args.project, args.prompt)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps({
            "project_id": state.project_id,
            "status": state.status,
            "response_id": state.response_id,
            "model": state.model,
            "steps": state.steps,
            "tokens": state.input_tokens + state.output_tokens,
            "answer": state.final_text,
        }, ensure_ascii=False, indent=2))
        return 0 if state.status == "completed" else 1
    return 2
