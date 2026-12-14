"""Handle narrow, deterministic requests from the local user, never model output."""
from __future__ import annotations

from comm_board_agent.requirements.analysis import RequirementAnalysisError, chat_intent
from comm_board_agent.requirements.domains import named_answer, parse_domain_answer
from comm_board_agent.requirements.guidance import page
from comm_board_agent.requirements.models import RequirementAnalysisProposal


def status_text(view):
    revision = view["current_revision"]
    ready = view["readiness"]
    lines = [f"第 {revision['revision_no']} 版，{revision['goal_text']}" if revision else "还没有需求版本。",
             "当前版本" + ("已确认" if ready["record_confirmed"] else "未确认")
             + ("，已达到设计就绪条件。" if ready["design_ready"] else "，还不能进入设计。")]
    if view["unprocessed_input_ids"]:
        lines.append(f"还有 {len(view['unprocessed_input_ids'])} 条输入待处理。")
    if view["recoverable_errors"]:
        lines.append("上次分析出错，仍需处理。")
    if revision:
        lines.extend(c["details"] for c in ready["blocking_conflicts"])
        _, batch, text = page(view)
        if ready["unverifiable_must_requirements"]:
            lines.append(f"还有 {len(ready['unverifiable_must_requirements'])} 条必须项缺少可验证的验收标准。")
        if any(row.get("reason") == "efficiency_and_board_consumption_unknown"
               for package in revision.get("precheck_validation_results", []) for row in package["validation_results"]):
            lines.append("还缺转换效率和板子自身功耗，实际功率预算待核实。")
        if ready["completeness_status"] not in {"verified_by_rules", "verified_by_human"}:
            lines.append("需求完整性尚未通过。")
        if batch:
            lines.append(text)
    return "\n".join(lines)


def local_reply(service, input_id):
    view = service.read_requirement_state(service.project_id)
    pending = [row for row in view["inputs"] if row["processing_status"] == "unprocessed"]
    prefix = None
    for row in pending:
        text = row["raw_text"]
        intent = chat_intent(text)
        if not intent or row["task_id"] == "clarification-answer":
            continue
        # Also resolve earlier failed pure status queries (never substantive changes).
        result = service.propose_analysis(RequirementAnalysisProposal.model_validate({
            "input_id": row["input_id"], "expected_revision": view["current_revision_id"],
            "processing_type": "no_change", "no_change_category": "ordinary_chat",
            "no_change_reason": "本地识别为纯对话或状态操作，没有提供新的工程条件。",
            "no_change_sources": [{"kind": "user_text", "input_id": row["input_id"],
                                   "start": 0, "end": len(text), "quote": text}]}))
        if not result["ok"]:
            return None
        view = result
        if row["input_id"] == input_id:
            prefix = {"shell": "这是终端查询命令，请在 PowerShell 运行。这里显示当前项目的状态。",
                      "confirmation": "聊天不会确认版本。正式确认请使用 preview-revision 和 confirm-revision。",
                      "greeting": "你好，可以直接告诉我你的需求。", "status": ""}[intent]
    if prefix is not None:
        return (prefix + "\n" + status_text(view)).strip()
    if view["unprocessed_input_ids"] != [input_id] or not view["current_revision"]:
        return None
    raw = next(row["raw_text"] for row in pending if row["input_id"] == input_id)
    # Exact self-identifying answers only. Bare numbers, yes/no, adoption and
    # answers that could refer to several fields must never be guessed.
    matches = []
    for question in view["current_revision"]["questions"]:
        if question["status"] != "open" or not question["requirement_key"]:
            continue
        if named_answer(question["requirement_key"], raw) is None:
            continue
        try:
            parse_domain_answer(question, raw, {})
        except RequirementAnalysisError:
            continue
        matches.append(question)
    if len(matches) != 1:
        return None
    qid = matches[0]["question_id"]
    service.store.commit_clarification_answer(service.project_id, input_id, qid,
        view["current_revision_id"], view["question_digests"][qid])
    return f"已记录「{raw.strip()}」。\n" + status_text(service.read_requirement_state(service.project_id))
