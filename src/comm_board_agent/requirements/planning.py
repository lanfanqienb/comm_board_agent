"""Advisory readiness for discussing alternatives. Never grants design approval."""
from __future__ import annotations

import re

from comm_board_agent.requirements.decisions import plan, inferred_check, user_evidence
from comm_board_agent.requirements.guidance import question_text

# Look for a named function or use case in the user's own evidence. Electrical
# limits, board dimensions and layer count by themselves do not state a goal.
_PURPOSE = re.compile(
    r"用于|用来|实现|学习|教学|调试|实验|最小系统|开发板|转接|转换|桥接|转\s*(?:\d|[A-Z]|[一二三四八])"
    r"|采集|采样|记录|检测|测量|监测|监控|控制|驱动|调速|循迹|跟踪|显示|照明|传输|通信|报警|定位"
    r"|供电模块|稳压|充电器|电源模块|逆变|放大|滤波|发射|接收|计时|计数|时钟|播放|识别|数据处理"
    r"|\b(?:bridge|convert(?:er)?|logger|recorder|sensor|controller|driver|measure|monitor|display|adapter)\b", re.I)
_UNKNOWN = re.compile(r"功能未定|功能待定|用途未定|用途待定|还没想好|不知道做什么|用途不明|(?:功能|用途)不确定")
_VAGUE = re.compile(r"^(?:我想|想|请|帮我|要|做|设计|开发|制作|一块|一个|[四六八\d]+层|高速|通用|多层|的|硬件|电子|电路板|线路板|板子?|PCB|项目|设备|模块|产品|方案|[。！.\s])+$", re.I)


def _has_purpose(revision, facts):
    goal = revision["goal_text"].strip()
    if not facts or not goal:
        return False
    sources = [s["quote"] for s in revision["goal_source"] if s["kind"] == "user_text"]
    sources += [s["quote"] for item in facts for s in item["sources"] if s["kind"] == "user_text"]
    if any(_PURPOSE.search(text) and not _UNKNOWN.search(text) for text in sources):
        return True
    # Unfamiliar hardware can be identified by a named, sourced target and
    # explicit interface/function data without adding a dedicated rule package.
    return bool(not _VAGUE.fullmatch(goal) and not _UNKNOWN.search(goal)
                and any(i["category"] in {"interface", "performance", "other"}
                        and not _VAGUE.fullmatch(i["content"].strip()) for i in facts))


def assess_planning(view):
    revision, ready = view["current_revision"], view["readiness"]
    reasons, open_items, checks = [], [], []
    if view["recoverable_errors"] or view["unprocessed_input_ids"]:
        reasons.append("先完成或恢复正在处理的需求。")
    if not revision:
        return dict(ready=False, reasons=reasons or ["请先描述希望实现的功能。"], open=[], checks=[])
    invalid = {e["item_id"] for e in ready["validation_errors"]}
    facts = [i for i in revision["items"] if i["status"] == "user_stated" and i["item_id"] not in invalid
             and any(s["kind"] == "user_text" for s in i["sources"])]
    if not ready["design_ready"] and not _has_purpose(revision, facts):
        reasons.append("请先明确要实现的功能或连接对象，并将关键条件写入需求。")
    if ready["blocking_conflicts"] or any(i["status"] == "conflicted" for i in revision["items"]):
        reasons.append("请先解决冲突，或明确按哪种条件分别讨论。")
    if invalid:
        reasons.append("有参数与原话或字段不符，请先核对。")
    evidence = user_evidence(revision)
    deferred = {uid for q in revision["questions"] if q["status"] == "open" and inferred_check(q, revision, evidence)
                for uid in q["affected_item_ids"]}
    for i in revision["items"]:
        if i["item_id"] in deferred:
            continue
        if i["item_id"] in ready["must_needs_clarification"]:
            reasons.append("关键条件待澄清 · " + i["content"])
        elif i["status"] in ("proposed", "needs_clarification"):
            open_items.append("尚未确定 · " + i["content"])
    interview = plan(view)
    for q in interview.current:
        reason = q["reason"]
        if reason.startswith("precheck:") or reason == "generic:empty_record_scope":
            reasons.append(question_text(q))
        elif q["requirement_key"] == "design_function":
            reasons.append("请先核对接口两端及转换方向。")
        elif not q["allow_recommendation_adoption"] and not reason.startswith("generic:must_needs_clarification:"):
            if q["requirement_key"] == "input_current_budget_ma":
                checks.append("正式设计前核对输入电流预算和负载余量。")
            else:
                open_items.append(("正式设计前需明确 · " if q["blocking"] else "待讨论 · ") + question_text(q))
    for q in interview.later:
        delegated = view["question_decisions"][q["question_id"]] == "delegate"
        open_items.append(("请 AI 推荐 · " if delegated else "暂时待定 · ") + question_text(q))
    open_items.extend("待核实 · " + a["prompt"] for a in view["answer_states"] if a["status"] in ("pending", "verify"))
    open_items.extend("假设未采纳 · " + a["statement"] for a in revision["assumptions"]
                      if a["status"] == "active" and not a["acknowledgement_answer_id"])
    open_items.extend("候选未采纳 · " + c["statement"] for c in view["candidate_assumptions"] if c["current_revision"])
    open_items.extend("暂未明确 · " + u["impact"] for u in revision["noncritical_unknowns"])
    checks.extend(interview.checks)
    checks.extend(view.get("notes", {}).get("checks", []))
    if ready["unverifiable_must_requirements"]:
        checks.append("随方案补齐必须项的验收方法与通过条件。")
    if ready["completeness_status"] not in {"verified_by_rules", "verified_by_human"}:
        checks.append("正式设计前完成需求完整性核对。")
    return dict(ready=not reasons, reasons=list(dict.fromkeys(reasons)),
                open=list(dict.fromkeys(open_items)), checks=list(dict.fromkeys(checks)))


def summary(planning):
    if planning["ready"]:
        return "可以讨论初步方案。" + ("未决条件需标为假设或备选。" if planning["open"] else "")
    return "暂缓讨论初步方案。" + " ".join(planning["reasons"])
