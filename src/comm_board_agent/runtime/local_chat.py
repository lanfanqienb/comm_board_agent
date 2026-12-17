"""Handle narrow, deterministic requests from the local user, never model output."""
from __future__ import annotations

import re

from comm_board_agent.requirements.analysis import RequirementAnalysisError, chat_intent
from comm_board_agent.requirements.domains import named_answer, parse_domain_answer
from comm_board_agent.requirements.guidance import page
from comm_board_agent.requirements.followup import STATE_LABELS, MERGE_REQUEST
from comm_board_agent.requirements.edits import explicit_edit
from comm_board_agent.requirements.planning import summary
from comm_board_agent.requirements.models import RequirementAnalysisProposal
from comm_board_agent.runtime.requirement_context import single_edit


_START = re.compile(
    r"(?:我)?(?:想要|想|要|准备)?(?:制作|做|设计)(?:一[台个块套])?"
    r"[\u4e00-\u9fffA-Za-z0-9 \-]{1,24}(?:板|记录器|模块|控制器|电源|传感器|仪器|设备)[。.]?"
)


def chosen_patches(view, prompt):
    """Only copy exact, server-validated recommendations. No interpretation of user text."""
    if not view or prompt != MERGE_REQUEST or len(view["unprocessed_input_ids"]) != 1:
        return None
    rows = {i["input_id"]: i for i in view["inputs"]}
    uid = view["unprocessed_input_ids"][0]
    if rows[uid]["task_id"] != "advance-merge" or rows[uid]["raw_text"] != prompt:
        return None
    ready = view["readiness"]
    if (not view["current_revision"] or view["recoverable_errors"] or ready["record_confirmed"]
            or ready["validation_errors"] or ready["blocking_conflicts"]):
        return None
    rev = view["current_revision"]
    answers = {a["input_id"]: a for a in rev["answers"]}
    patches = []
    for state in view["answer_states"]:
        if state["status"] not in {"pending", "verify"}:
            continue
        row = rows[state["id"]]
        text = row["raw_text"]
        ans = answers[row["input_id"]]
        info = row.get("processing_details") or {}
        if (state["status"] != "pending" or not info.get("selected_recommendation")
                or info.get("answer_id") != ans["answer_id"] or ans["source"]["quote"] != text
                or not 4 <= len(text) <= 160 or re.search(
                    r"冲突|取消|不|改为|替换|拒绝|待定|尚未|未知|建议|或者|也许|如果|[?？\n]|按推荐|同上|选项|必须|禁止", text)
                or any(i["content"] == text for i in rev["items"])):
            return None
        category = ("power" if re.search("电源|供电|电池", text) else
                    "interface" if re.search("接|接口|通信|总线|驱动", text) else "other")
        patches.append(dict(operation="add", content=text, category=category, priority="should",
                            status="user_stated", verification_method="核对方案与已采纳的选择是否一致",
                            sources=[dict(kind="user_text", input_id=uid, start=0, end=len(prompt),
                                          quote=prompt), ans["source"]]))
    if patches and len({p["content"] for p in patches}) == len(patches):
        return dict(input_id=uid, expected_revision=view["current_revision_id"], item_patches=patches)


def saved_reply(before, result, after, prompt):
    """Render a receipt only for a narrow, successful write in the same turn."""
    if (not before or not after or not result.get("ok") or not result.get("created_revision")
            or result.get("replayed") or result.get("accepted_revision_id") != after["current_revision_id"]
            or before["recoverable_errors"] or after["recoverable_errors"] or after["unprocessed_input_ids"]
            or len(before["unprocessed_input_ids"]) != 1 or not after["current_revision"]):
        return None
    input_id = before["unprocessed_input_ids"][0]
    row = next(i for i in after["inputs"] if i["input_id"] == input_id)
    if row["raw_text"] != prompt or row["processed_revision_id"] != after["current_revision_id"]:
        return None
    rev, ready = after["current_revision"], after["readiness"]
    if (prompt == MERGE_REQUEST and not ready["validation_errors"] and not ready["blocking_conflicts"]
            and not ready["record_confirmed"] and not any(a["status"] in {"pending", "verify"}
                                                         for a in after["answer_states"])):
        return "已按原话整理补充回答，并保留来源。当前需求仍是草稿。"
    if (row["task_id"] == "auto-plan" and not before["current_revision"]
            and not ready["validation_errors"] and not ready["blocking_conflicts"] and not ready["record_confirmed"]
            and not re.search(r"咨询|告诉|为什么|如何|请问|帮我分析|解释|比较|建议|推荐|怎么看|[?？]|是否|能否|吗", prompt)):
        count = sum(i["status"] == "user_stated" for i in rev["items"])
        if count:
            receipt = f"已记录 {count} 项需求，保留了原话。{summary(after['planning'])}"
            if rev["assumptions"] or rev["risk_notes"] or after.get("candidate_assumptions"):
                receipt += " 假设和风险可在工作台核对。"
            return receipt + " 当前仍为草稿。"
    if (ready["validation_errors"] or ready["blocking_conflicts"] or ready["record_confirmed"]
            or rev["assumptions"] or rev["risk_notes"] or after.get("candidate_assumptions")):
        return None
    edit = single_edit(before)
    if edit:
        item_id, value, unit = edit
        item = next((i for i in rev["items"] if i["item_id"] == item_id), None)
        if (not item or item["status"] != "user_stated" or str(item["value"]) != value or item["unit"] != unit
                or set(rev["changed_item_ids"]) != {item_id}):
            return None
        label = re.split("从|由", re.sub("^(?:请)?(?:把|将)?", "", prompt.strip()), maxsplit=1)[0]
        line = f"已将{label}改为 {value} {unit}。"
    elif (not before["current_revision"] and _START.fullmatch(prompt.strip())
          and not re.search("吗|呢|建议|再|推荐|告诉|解释|如何|是否|能否|分析|比较|并|帮我|然后|还是|不|方案|以及|另外", prompt)):
        line = f"已记录目标「{rev['goal_text']}」。"
    else:
        return None
    lines = [line, summary(after["planning"]), "当前需求尚未确认，暂不能进入正式设计。"]
    if ready["unverifiable_must_requirements"]:
        lines.append(f"还有 {len(ready['unverifiable_must_requirements'])} 项必须需求缺少可验证的验收标准。")
    _, batch, text = page(after)
    if batch:
        lines.append(text)
    return "\n".join(lines)


def status_text(view):
    revision = view["current_revision"]
    ready = view["readiness"]
    lines = [f"第 {revision['revision_no']} 版，{revision['goal_text']}" if revision else "还没有需求版本。",
             "当前版本" + ("已确认" if ready["record_confirmed"] else "未确认")
             + ("，已达到设计就绪条件。" if ready["design_ready"] else "，还不能进入设计。")]
    lines.append(summary(view["planning"]))
    if view["unprocessed_input_ids"]:
        lines.append(f"还有 {len(view['unprocessed_input_ids'])} 条输入待处理。")
    if view["recoverable_errors"]:
        lines.append("上次分析出错，仍需处理。")
    if revision:
        lines.extend(c["details"] for c in ready["blocking_conflicts"])
        for a in view.get("answer_states", []):
            if a["status"] in ("pending", "verify"):
                lines.append(STATE_LABELS[a["status"]] + " · " + a["prompt"])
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
    record = next(row for row in pending if row["input_id"] == input_id)
    raw = record["raw_text"]
    # For a change accompanied by an explicit unchanged value, verify both.
    # Standalone replacements still use the compact, single-field model request.
    if re.search("[，,]", raw) and not view["recoverable_errors"] and not view["readiness"]["validation_errors"]:
        edit = explicit_edit(view["current_revision"], record, {i["input_id"]: i for i in view["inputs"]})
        if edit:
            result = service.propose_analysis(edit)
            if result["ok"]:
                return "已修改草稿，保留其他字段。\n" + status_text(result)
            return None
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
