"""Local project summaries shared by the terminal and desktop viewer."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from comm_board_agent.reporting.history import history_entries
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.requirements.guidance import questions as pending_questions
from comm_board_agent.state.store import ProjectStore


@dataclass(frozen=True)
class ProjectReport:
    project_id: str
    stamp: str
    overview: str
    dialogue: str
    criteria: str
    can_export: bool = False


def local_time(timestamp: str | None) -> str:
    if not timestamp:
        return "时间未知"
    try:
        return datetime.fromisoformat(timestamp).astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return timestamp


def project_report(store: ProjectStore, project_id: str) -> ProjectReport:
    stamp = store.project_stamp(project_id)
    state = store.load(project_id)
    mode = store.resolve_project_mode(project_id)
    mode_label = "需求澄清" if mode == "requirements" else "工具对话"
    status = {
        "new": "尚未运行", "running": "运行中或中断", "completed": "本轮完成",
        "suspended": "已暂停", "failed": "运行失败",
        "waiting_user": "等待回答", "waiting_hardware": "等待硬件",
    }
    lines = [f"{mode_label}    {status[state.status]}    累计 {state.input_tokens + state.output_tokens:,} tokens"]
    if state.last_issue:
        lines.append(state.last_issue["message"] + state.last_issue["hint"] + "  在聊天中输入 /retry 可继续。")
    criteria = []
    messages = []
    revision = None
    for entry in history_entries(store, project_id):
        if entry["type"] in {"user_prompt", "model_response", "local_reply"} and entry.get("text"):
            role = "你" if entry["type"] == "user_prompt" else "Agent"
            messages.append((entry["time"], role, entry["text"]))

    if mode == "requirements":
        view = RequirementsService(store, project_id).read_requirement_state(project_id)
        for item in view["inputs"]:
            if item["task_id"] == "clarification-answer":
                messages.append((item["received_at"], "你的回答", item["raw_text"]))
        revision = view["current_revision"]
        readiness = view["readiness"]
        if revision:
            confirmed = "已确认" if readiness["record_confirmed"] else "未确认"
            ready = "可进入设计" if readiness["design_ready"] else "尚未进入设计"
            lines.extend([f"第 {revision['revision_no']} 版    {confirmed}    {ready}", "", revision["goal_text"]])
            items = [item["content"] for item in revision["items"] if item["status"] != "withdrawn"]
            questions = [
                ("必答" if question["blocking"] else "可选") + " · " + question["prompt"]
                for question in pending_questions(view)
            ]
            conflicts = [c["details"] for c in readiness["blocking_conflicts"]]
            for title, rows in (("当前需求", items), ("阻塞冲突", conflicts), ("待答问题", questions)):
                if rows:
                    lines.extend(["", f"{title}（{len(rows)}）"])
                    lines.extend(f"•  {row}" for row in rows)
            for criterion in revision["acceptance_criteria"]:
                label = "已定义" if criterion["status"] == "defined" else "待完善"
                criteria.append(
                    f"【{label}】{criterion['pass_condition']}\n检查方法　{criterion['method']}\n"
                    f"预期证据　{criterion['evidence_expected']}"
                )
        else:
            lines.append("尚未生成需求版本")
        pending = [item["raw_text"] for item in view["inputs"] if item["processing_status"] == "unprocessed"]
        if pending:
            lines.extend(["", "待处理输入", *pending])

    legacy = store.load_requirements(project_id)
    if legacy.fields:
        lines.extend(["", f"早期 USB-UART 快照 · 第 {legacy.revision} 版"])
        lines.extend(f"{key}　{field.value}" for key, field in legacy.fields.items())
    if state.final_text:
        lines.extend(["", "上次回复", state.final_text])
    if store.project_stamp(project_id) != stamp:
        raise ValueError("读取时项目发生变化，请刷新。")
    messages.sort(key=lambda message: message[0])
    dialogue = "\n\n".join(f"{role}    {local_time(time)}\n{text}" for time, role, text in messages)
    return ProjectReport(project_id, stamp, "\n".join(lines), dialogue or "暂无对话记录",
                         "\n\n".join(criteria) or "暂无验收标准", bool(revision))


def deletion_notice(project_id: str) -> str:
    return (f"将永久删除项目「{project_id}」的全部本地记录，包括对话、需求版本、"
            "确认、审核及工具历史。已导出的报告将保留。此操作无法撤销。\n\n请输入完整项目名确认删除。")
