"""Local command line entry point. The shipped Agent does not need Codex."""

from __future__ import annotations

import argparse
import json
import os
import platform
import sqlite3
import sys
from pathlib import Path

from dotenv import load_dotenv

from comm_board_agent.eda.cli_adapter import EdaCliAdapter, EdaCliInstallation
from comm_board_agent.integrations.lcsc_mcp import LcscMcpClient, LcscMcpError
from comm_board_agent.providers.codex import CodexProvider
from comm_board_agent.providers.codex_session import CodexChoice
from comm_board_agent.providers.openai_responses import OpenAIResponsesProvider, requirements_instructions
from comm_board_agent.reporting.history import history_entries
from comm_board_agent.reporting.requirements import export_report
from comm_board_agent.requirements.guidance import questions
from comm_board_agent.runtime.terminal import ChatSession, display_answer
from comm_board_agent.reporting.projects import deletion_notice, local_time, project_report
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
        "lcsc_mcp_key_configured": bool(os.getenv("LCSC_AGENT_API_KEY")),
        "model_api_base_url": os.getenv("OPENAI_BASE_URL") or "OpenAI default",
        "model": os.getenv("OPENAI_MODEL") or "gpt-4.1-mini",
        "agent_runtime_implemented": True,
        "eda_cli_exists": _eda().installation.executable.is_file(),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="comm-board-agent", description="通用硬件 Agent · 需求分析、器件选型和原理图复核")
    subparsers = parser.add_subparsers(dest="command", required=True)
    web = subparsers.add_parser("web", help="打开本机硬件 Agent 图形界面")
    web.add_argument("--port", type=int, default=0, help="指定本机端口，默认自动分配")
    web.add_argument("--no-open", action="store_true", help="仅打印本机启动链接")
    projects = subparsers.add_parser("projects", help="列出本地项目，查看或删除一个项目", allow_abbrev=False)
    action = projects.add_mutually_exclusive_group()
    action.add_argument("--gui", action="store_true", help="打开项目管理窗口")
    action.add_argument("--view", metavar="ID", help="查看指定项目的需求、对话和验收标准")
    action.add_argument("--delete", metavar="ID", help="确认项目名后永久删除该项目的本地记录")
    subparsers.add_parser("doctor", help="检查 Python、凭据和 EDA CLI 路径")
    subparsers.add_parser("eda-read", help="直接验证 EDA CLI 只读工具")
    project_read = subparsers.add_parser("eda-project-read", help="只读查询当前 EDA 工程中的一个器件")
    project_read.add_argument("--designator", required=True, help="器件位号，例如 U23")
    subparsers.add_parser("eda-connectivity-read", help="只读探测原理图网表和 PCB 摘要")
    search_parser = subparsers.add_parser("lcsc-search", help="通过立创商城 Agent MCP 按型号或编号搜索")
    search_parser.add_argument("--keyword", required=True)
    search_parser.add_argument("--spot-only", action="store_true", help="只看现货")
    detail_parser = subparsers.add_parser("lcsc-detail", help="通过立创商城 Agent MCP 读取商品详情")
    detail_parser.add_argument("--product-code", required=True)
    datasheet_parser = subparsers.add_parser("lcsc-datasheet", help="通过立创商城 Agent MCP 读取规格书信息")
    datasheet_parser.add_argument("--product-code", required=True)
    run_parser = subparsers.add_parser("run", help="通过 Codex 订阅或模型 API 运行 Agent")
    run_parser.add_argument("--project", required=True)
    run_parser.add_argument("--prompt", help="新任务或追加用户输入；恢复已有任务时可省略")
    run_parser.add_argument("--task-id", default="clarify-requirements", help="原始需求输入所属任务")
    run_parser.add_argument("--message-id", help="客户端消息 ID；重试使用同一 ID，省略时生成新 ID")
    run_parser.add_argument("--max-steps", type=int, help="可选：单次运行的模型请求次数上限")
    run_parser.add_argument("--max-seconds", type=float, help="可选：单次运行时长上限")
    run_parser.add_argument("--max-tokens", type=int, help="可选：单次运行的报告 token 用量软上限")
    run_parser.add_argument("--mode", choices=("general", "requirements"),
                            help="新工程默认 requirements；已有工程省略时沿用已保存模式")
    status_parser = subparsers.add_parser("status", help="查看保存的项目状态")
    status_parser.add_argument("--project", required=True)
    history_parser = subparsers.add_parser("history", help="查看用户输入、模型回复与工具调用记录")
    history_parser.add_argument("--project", required=True)
    history_parser.add_argument("--json", action="store_true", help="输出经过过滤的 JSON")
    chat_parser = subparsers.add_parser("chat", help="与独立 Agent 连续对话；输入 /exit 退出")
    chat_parser.add_argument("--project", required=True)
    for subcommand in (chat_parser, run_parser):
        subcommand.add_argument("--provider", choices=("api", "codex"), help="指定模型服务。新终端项目默认 api，已有项目沿用上次服务")
    chat_parser.add_argument("--mode", choices=("general", "requirements"),
                             help="新工程默认 requirements；已有工程省略时沿用已保存模式")
    requirements_parser = subparsers.add_parser("requirements", help="只读查看历史 USB-UART 字段快照；不作为当前设计准入")
    requirements_parser.add_argument("--project", required=True)
    requirement_state_parser = subparsers.add_parser("requirement-state", help="查看当前通用需求版本与门禁状态")
    requirement_state_parser.add_argument("--project", required=True)
    screen = subparsers.add_parser("select-parts", help="按已确认的系统方案查证候选并保存预选报告")
    screen.add_argument("--project", required=True)
    screen.add_argument("--version", type=int, required=True)
    screen.add_argument("--module", required=True)
    screen.add_argument("--keyword", default="")
    screen.add_argument("--strategy",default="balanced")
    screen.add_argument("--output-ma",dest="outputMa",type=float)
    screen.add_argument("--quantity", type=int, default=1)
    screen.add_argument("--location", choices=("onboard", "external"), default="onboard")
    for limit in ("voltage", "budget", "flash", "pins"):
        screen.add_argument("--" + limit, type=float if limit in {"voltage", "budget"} else int)
    report = subparsers.add_parser("requirement-report", help="离线导出当前版本的需求报告")
    report.add_argument("--project", required=True)
    report.add_argument("--format", choices=("html", "md", "pdf"), default="html")
    confirm_parser = subparsers.add_parser("confirm-requirement", help="已停用的旧字段写入口；请使用新版需求动作")
    confirm_parser.add_argument("--project", required=True)
    confirm_parser.add_argument("--field")
    confirm_parser.add_argument("--value", help="JSON 值，例如 3.3、true 或 type_c；不填则确认现有提案")
    answer_parser = subparsers.add_parser("answer-question", help="由本机用户回答当前版本问题，或专门接受具体设计假设")
    answer_parser.add_argument("--project", required=True)
    answer_parser.add_argument("--question-id", required=True)
    answer_parser.add_argument("--message-id", required=True)
    answer_parser.add_argument("--text", required=True, help="回答原话；数值按问题填写明确单位（无量纲除外）；程序领域问题只合并其对应字段")
    answer_parser.add_argument("--expected-revision", required=True, help="当前展示的问题所属版本 ID")
    answer_parser.add_argument("--expected-question-digest", required=True, help="当前展示问题的语义摘要")
    answer_parser.add_argument("--answer-kind", choices=("free_text", "adopt_recommendation"), default="free_text",
                               help="普通回答默认 free_text；接受具体设计假设须明确选择 adopt_recommendation")
    answer_parser.add_argument("--expected-assumption-digest", help="接受假设时必填：当前展示假设的内容摘要；普通回答不使用")
    preview_parser = subparsers.add_parser("preview-revision", help="由本机用户预览当前需求记录并保存展示凭证")
    preview_parser.add_argument("--project", required=True)
    revision_confirm = subparsers.add_parser("confirm-revision", help="由同一位本机用户确认已预览的当前需求记录")
    revision_confirm.add_argument("--project", required=True)
    for option in ("action-id", "preview-id", "revision-id", "revision-no", "digest-algorithm", "content-digest"):
        revision_confirm.add_argument("--" + option, required=True, type=int if option == "revision-no" else str)
    review_parser = subparsers.add_parser("review-completeness", help="由本机审核者单独提交当前版完整性清单")
    review_parser.add_argument("--project", required=True)
    review_parser.add_argument("--action-id", required=True)
    review_parser.add_argument("--revision-id", required=True)
    review_parser.add_argument("--content-digest", required=True)
    review_parser.add_argument("--review-file", required=True, type=Path,
                               help="UTF-8 JSON：reviewed_domains/checklist/unresolved_findings/decision/scope_limits/rationale")
    return parser


def _projects(args: argparse.Namespace) -> int:
    if args.gui:
        try:
            from comm_board_agent.project_window import open_project_window
        except ImportError:
            print("当前 Python 缺少 Tk 图形组件，请使用 projects、--view 或 --delete。", file=sys.stderr)
            return 2
        return open_project_window(DATA_ROOT)
    try:
        store = ProjectStore(DATA_ROOT)
        if args.delete is not None:
            stamp = store.project_stamp(args.delete)
            print(deletion_notice(args.delete))
            try:
                answer = input("项目名> ")
            except (EOFError, KeyboardInterrupt):
                answer = ""
            if answer != args.delete:
                print("已取消删除。")
                return 1
            store.delete_project(args.delete, expected_stamp=stamp)
            print(f"已删除本地项目 {args.delete}。")
        elif args.view is not None:
            report = project_report(store, args.view)
            print(f"{report.project_id}\n{report.overview}\n\n对话记录\n{report.dialogue}"
                  f"\n\n验收标准\n{report.criteria}")
        else:
            projects = store.list_projects()
            print(f"本地项目 · {len(projects)}")
            for project_id, updated in projects:
                print(f"{local_time(updated)}    {project_id}")
            print("打开窗口用 projects --gui，查看用 projects --view ID，删除用 projects --delete ID。")
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 0


def main(argv: list[str] | None = None) -> int:
    _configure_utf8_stdio()
    load_dotenv()
    args = build_parser().parse_args(argv)
    if args.command == "web":
        from comm_board_agent.web import serve
        return serve(DATA_ROOT, args.port, args.no_open)
    if args.command == "projects":
        return _projects(args)
    if args.command == "select-parts":
        from comm_board_agent.integrations.catalog import Catalog
        from comm_board_agent.state import selection
        from pydantic import ValidationError
        try:
            store = ProjectStore(DATA_ROOT)
            pid = args.project
            store.resolve_project_mode(pid, "requirements")
            req = selection.Request(stamp=store.project_stamp(pid),
                                    **{k: v for k, v in vars(args).items() if k in selection.Request.model_fields})
            result = selection.run(store, pid, req, Catalog(),
                                   lambda: RequirementsService(store, pid).read_requirement_state(pid))
            report = next(r for r in result["reports"] if r["module"] == req.module and r["location"] == req.location)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        except ValidationError:
            print("请核对版本、数量和筛选条件。", file=sys.stderr)
            return 2
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
    if args.command == "requirement-report":
        try:
            print(export_report(ProjectStore(DATA_ROOT), args.project, args.format))
            return 0
        except (ValueError, OSError, sqlite3.Error) as exc:
            print(f"报告导出失败。{exc}", file=sys.stderr)
            return 2
    if args.command == "preview-revision":
        result = RequirementsService(ProjectStore(DATA_ROOT), args.project).preview_revision()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    if args.command == "confirm-revision":
        result = RequirementsService(ProjectStore(DATA_ROOT), args.project).confirm_revision(
            action_id=args.action_id, preview_id=args.preview_id, revision_id=args.revision_id,
            revision_no=args.revision_no, digest_algorithm=args.digest_algorithm,
            content_digest=args.content_digest)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    if args.command == "review-completeness":
        try:
            request = json.loads(args.review_file.read_text(encoding="utf-8"))
            if not isinstance(request, dict):
                raise ValueError("Review JSON must be an object")
            result = RequirementsService(ProjectStore(DATA_ROOT), args.project).submit_manual_completeness_review(
                action_id=args.action_id, revision_id=args.revision_id,
                content_digest=args.content_digest, **request)
        except (OSError, ValueError, TypeError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    if args.command == "answer-question":
        try:
            store = ProjectStore(DATA_ROOT)
            with store.project_lock(args.project):
                store.resolve_project_mode(args.project, "requirements")
                result = RequirementsService(store, args.project).record_clarification_answer(
                    question_id=args.question_id, client_message_id=args.message_id, raw_text=args.text,
                    expected_revision=args.expected_revision, expected_question_digest=args.expected_question_digest,
                    answer_kind=args.answer_kind, expected_assumption_digest=args.expected_assumption_digest)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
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
    if args.command in {"lcsc-search", "lcsc-detail", "lcsc-datasheet"}:
        if not os.getenv("LCSC_AGENT_API_KEY"):
            print("缺少 LCSC_AGENT_API_KEY", file=sys.stderr)
            return 2
        try:
            lcsc = LcscMcpClient()
            if args.command == "lcsc-search":
                result = lcsc.search(args.keyword, spot_only=args.spot_only)
            elif args.command == "lcsc-detail":
                result = lcsc.detail(args.product_code)
            else:
                result = lcsc.datasheet_info(args.product_code)
        except (ValueError, LcscMcpError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    if args.command == "status":
        project_store = ProjectStore(DATA_ROOT)
        state = project_store.load(args.project)
        state.mode = project_store.resolve_project_mode(args.project)
        if state.mode == "requirements":
            view = RequirementsService(project_store, args.project).read_requirement_state(args.project)
            state.requirement_stage_status = view["stage_status"]
            state.current_requirement_revision_id = view["current_revision_id"]
            state.record_confirmed = view["readiness"]["record_confirmed"]
            state.completeness_status = view["readiness"]["completeness_status"]
            state.design_ready = view["readiness"]["design_ready"]
            state.pending_questions = [q["prompt"] for q in questions(view)]
            state.phase = "requirements_clarification"
        elif state.phase == "requirements_analysis":
            state.phase = "general_assistance"
            state.pending_questions = []
        output = state.model_dump(mode="json", exclude={"conversation"})
        if state.mode == "requirements":
            output["planning"] = view["planning"]
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0
    if args.command == "history":
        entries = history_entries(ProjectStore(DATA_ROOT), args.project)
        if args.json:
            print(json.dumps(entries, ensure_ascii=False, indent=2))
        else:
            for entry in entries:
                kind = entry["type"]
                if kind in {"user_prompt", "local_reply"}:
                    detail = entry["text"]
                elif kind == "model_response":
                    detail = entry["text"] or "[模型请求工具或未返回文本]"
                    for call in entry["tool_calls"]:
                        detail += f"\n  调用工具：{call['tool']} ({call['call_id']})"
                    if entry["usage"]:
                        detail += f"\n  用量：{entry['usage']}"
                elif kind == "tool_result":
                    detail = f"{entry['tool']}: {json.dumps(entry['result'], ensure_ascii=False)}"
                else:
                    detail = json.dumps({key: value for key, value in entry.items()
                                         if key not in {"time", "type"}}, ensure_ascii=False)
                print(f"[{entry['time']}] {kind}: {detail}")
        return 0
    if args.command == "requirements":
        result = ProjectStore(DATA_ROOT).load_requirements(args.project).model_dump(mode="json")
        print(json.dumps({"historical_legacy_usb_uart": result,
                          "notice": "历史字段快照，仅供追溯；不代表当前通用需求或设计准入。请用 requirement-state 查看当前事实。"},
                         ensure_ascii=False, indent=2))
        return 0
    if args.command == "requirement-state":
        result = RequirementsService(ProjectStore(DATA_ROOT), args.project).read_requirement_state(args.project)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.command == "confirm-requirement":
        print("旧 confirm-requirement 写入口已停用。请先用 requirement-state 查看当前版，"
              "用 answer-question 回答问题，或用 preview-revision 与 confirm-revision 确认记录。", file=sys.stderr)
        return 2
    if args.command in {"run", "chat"}:
        for option in ("max_steps", "max_seconds", "max_tokens") if args.command == "run" else ():
            value = getattr(args, option)
            if value is not None and value <= 0:
                print(f"--{option.replace('_', '-')} 必须大于零", file=sys.stderr)
                return 2
        try:
            project_store = ProjectStore(DATA_ROOT)
            mode = project_store.resolve_project_mode(args.project, args.mode)
            channel = args.provider or project_store.load(args.project).last_provider or "api"
            if channel == "codex" and mode != "requirements":
                raise ValueError("Codex 订阅目前仅支持需求分析项目。")
            if channel == "api" and not os.getenv("OPENAI_API_KEY"):
                raise ValueError("缺少 OPENAI_API_KEY。请在本机配置，或使用 --provider codex。")
            runtime = AgentRuntime(
                CodexProvider(args.project, choice=CodexChoice.load(project_store.root)) if channel == "codex" else
                OpenAIResponsesProvider(**({"instructions": requirements_instructions(args.project),
                                           "timeout_seconds": 90.0, "max_retries": 0}
                                          if mode == "requirements" else {})),
                make_registry(_eda(), RequirementsService(project_store, args.project)
                              if mode == "requirements" else None,
                              include_eda=mode == "general",
                              include_legacy_requirements=False,
                              include_uart_math=mode == "general",
                              lcsc_client=(LcscMcpClient() if mode == "general" and os.getenv("LCSC_AGENT_API_KEY") else None)),
                project_store,
                RunLimits(max_steps=getattr(args, "max_steps", None) or (6 if channel == "codex" else None),
                          max_seconds=getattr(args, "max_seconds", None),
                          max_total_tokens=getattr(args, "max_tokens", None)),
                requirements_mode=mode == "requirements",
            )
            if args.command == "chat":
                return ChatSession(runtime, project_store, args.project, mode == "requirements").interact()

            state = runtime.run(args.project, args.prompt,
                                task_id=args.task_id, client_message_id=args.message_id)
            view = (RequirementsService(project_store, args.project).read_requirement_state(args.project)
                    if mode == "requirements" else None)
        except (ValueError, OSError, sqlite3.Error) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps({
            "project_id": state.project_id,
            "status": state.status,
            "response_id": state.response_id,
            "model": state.model,
            "steps": state.steps,
            "tokens": state.input_tokens + state.output_tokens,
            "answer": display_answer(state, view),
            "issue": state.last_issue,
        }, ensure_ascii=False, indent=2))
        return 0 if state.status == "completed" else 1
    return 2
