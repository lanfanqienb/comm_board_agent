"""Browser-facing views of the same durable requirement projects as the CLI."""
from __future__ import annotations

import os
from uuid import uuid4

from comm_board_agent.reporting.history import history_entries
from comm_board_agent.reporting.requirements import label
from comm_board_agent.requirements.answers import parse_free_form
from comm_board_agent.requirements.domains import parse_domain_answer
from comm_board_agent.requirements.guidance import advice, question_text, questions
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore


_OPTIONS = {
    "design_function": [("USB 转 TTL UART", "usb_to_ttl_uart")],
    "target_power_enabled": [("需要", "是"), ("不需要", "否")],
    "board_power_source": [("USB 供电", "USB 供电"), ("外部供电", "外部供电")],
    "target_other_power": [("有其他电源", "present"), ("无其他电源", "absent")],
    "usb_connector": [(name, name) for name in ("Type-C", "Micro-B", "Type-A")],
    "uart_framing": [(name, name) for name in ("8N1", "8E1", "8O1")],
    "uart_signals": [("仅 TX、RX", '["TX","RX"]'), ("含 RTS、CTS", '["TX","RX","RTS","CTS"]')],
    "isolation_requirement": [("需要隔离", "需要隔离"), ("不需要隔离", "不需要隔离")],
    "usage_environment": [("室内台架", "室内台架")],
    "host_os_families": [("Windows", '["Windows"]'), ("Linux", '["Linux"]'), ("不限系统", "no_constraint")],
}
_STEPS = {"model": "等待模型响应", "read_requirement_state": "读取需求记录",
          "propose_requirement_analysis": "校验需求变更", "precheck_requirements": "运行工程预检"}


def step_name(key):
    return _STEPS.get(key, "调用工具")


def catalog(store: ProjectStore):
    labels = store.project_labels()
    return [{"id": pid, "name": labels.get(pid, {}).get("name", pid),
             "archived": labels.get(pid, {}).get("archived", False), "updated": updated}
            for pid, updated in store.list_projects()]


def rename(store, pid, name, archived, *, creating=False):
    name = name.strip()
    if not name or any(ord(c) < 32 for c in name):
        raise ValueError("请输入有效的项目名称。")
    if any(os.getenv(key) and os.environ[key] in name for key in ("OPENAI_API_KEY", "LCSC_AGENT_API_KEY")):
        raise ValueError("请勿将密钥写入项目名。")
    state = store.load(pid)
    if creating:
        state.mode = "requirements"
        state.phase = "requirements_clarification"
    store.save(state, "project_label", {"name": name, "archived": archived})


def _question(view, q):
    tip = advice(view, q)
    options = list(_OPTIONS.get(q["requirement_key"], []))
    if tip and tip.choice and not any(v == tip.choice for _, v in options):
        options.append((tip.choice, tip.choice))
    aid = q["recommendation_assumption_id"]
    assumption = next((a for a in view["current_revision"]["assumptions"] if a["assumption_id"] == aid), None)
    return {"id": q["question_id"], "digest": view["question_digests"][q["question_id"]],
            "prompt": question_text(q), "raw": q["prompt"], "required": q["blocking"],
            "unit": q["expected_unit"], "field": q["requirement_key"],
            "advice": tip.text if tip else None, "choice": tip.choice if tip else None,
            "options": options, "assumption": ({"statement": assumption["statement"],
                "risk": assumption["risk"], "impact": assumption["impact"],
                "digest": view["assumption_digests"][aid]} if assumption else None)}


def _messages(store, pid, view):
    rows, steps = [], []
    last_tokens = 0
    for event in history_entries(store, pid):
        kind = event["type"]
        if kind == "user_prompt":
            steps, last_tokens = [], 0
        if kind == "tool_result":
            steps.append(step_name(event["tool"]))
        if kind == "model_response":
            usage = event["usage"]
            last_tokens += (usage.get("input_tokens") or 0) + (usage.get("output_tokens") or 0)
        if kind in {"user_prompt", "model_response", "local_reply"} and event["text"]:
            text = event["text"]
            if kind == "local_reply":
                text = text.split("\n待答 ")[0]
            rows.append(dict(user=kind == "user_prompt", text=text, time=event["time"], steps=steps))
            steps = []
    if view:
        separate = {row["input_id"] for row in view["inputs"] if row["task_id"] == "clarification-answer"}
        rev = view["current_revision"]
        prompts = {q["question_id"]: question_text(q) for q in rev["questions"]} if rev else {}
        for a in rev["answers"] if rev else []:
            if a["input_id"] not in separate:
                continue
            rows.append(dict(user=True, text=a["source"]["quote"], time=a["answered_at"],
                             question=prompts.get(a["question_id"]), steps=[]))
    rows.sort(key=lambda row: row["time"])
    return rows, last_tokens


def detail(store: ProjectStore, pid: str):
    stamp = store.project_stamp(pid)
    state = store.load(pid)
    mode = store.resolve_project_mode(pid)
    view = RequirementsService(store, pid).read_requirement_state(pid) if mode == "requirements" else None
    messages, last = _messages(store, pid, view)
    rev = view and view["current_revision"]
    ready = view["readiness"] if view else {}
    pending = view["unprocessed_input_ids"] if view else []
    invalid = {e["item_id"] for e in ready.get("validation_errors", [])}
    result = dict(id=pid, stamp=stamp, mode=mode, messages=messages, tokens=state.input_tokens + state.output_tokens,
                  lastTokens=last, status=state.status, issue=state.last_issue, pending=len(pending),
                  resumable=bool(state.conversation and (state.status in {"running", "suspended", "failed"} or pending)),
                  revision=rev["revision_no"] if rev else None, revisionId=rev["revision_id"] if rev else None,
                  goal=rev["goal_text"] if rev else "", confirmed=ready.get("record_confirmed", False),
                  eligible=ready.get("record_confirmation_eligible", False), designReady=ready.get("design_ready", False),
                  questions=[_question(view, q) for q in questions(view)] if view else [],
                  blockers=[label(k) for k in ready.get("design_blockers", [])],
                  conflicts=[c["details"] for c in ready.get("blocking_conflicts", [])],
                  items=[], criteria=[], risks=[], versions=store.revision_summaries(pid))
    if rev:
        result["items"] = [{"id": i["item_id"], "content": i["content"], "category": i["category"],
                            "valid": i["item_id"] not in invalid and i["status"] == "user_stated",
                            "method": i["verification_method"], "priority": label(i["priority"])}
                           for i in rev["items"] if i["status"] != "withdrawn"]
        result["criteria"] = [dict(condition=c["pass_condition"], method=c["method"],
                                   evidence=c["evidence_expected"], defined=c["status"] == "defined")
                              for c in rev["acceptance_criteria"]]
        result["risks"] = [*rev["risk_notes"], *(label(row["reason"])
            for p in rev.get("precheck_validation_results", []) for row in p["validation_results"]
            if row["status"] == "cannot_evaluate" and row.get("reason"))]
        result["risks"] = list(dict.fromkeys(result["risks"]))
    if store.project_stamp(pid) != stamp:
        raise ValueError("项目已更新，请刷新。")
    return result


def answer(service, body):
    view = service.read_requirement_state(service.project_id)
    q = next((q for q in questions(view) if q["question_id"] == body.question), None)
    if (not q or view["current_revision_id"] != body.revision or
            view["question_digests"][body.question] != body.digest):
        raise ValueError("该问题已更新，请刷新后核对。")
    if view["unprocessed_input_ids"]:
        raise ValueError("仍有输入未处理，请先恢复上次分析。")
    text = body.text.strip()
    adopt = q["allow_recommendation_adoption"]
    if adopt:
        if (not body.assumption or text != "接受该假设"
                or view["assumption_digests"][q["recommendation_assumption_id"]] != body.assumption):
            raise ValueError("请核对当前假设与风险后单独接受。")
    else:
        if body.assumption or not text:
            raise ValueError("请填写有效答案。")
        try:
            if q["requirement_key"]:
                parse_domain_answer(q, text, {})
            else:
                parse_free_form(q, text)
        except ValueError as exc:
            raise ValueError("格式或单位不匹配。请按原问题填写，或在对话中直接说明。") from exc
    result = service.record_clarification_answer(
        question_id=body.question, client_message_id=uuid4().hex, raw_text=text,
        expected_revision=body.revision, expected_question_digest=body.digest,
        answer_kind="adopt_recommendation" if adopt else "free_text", expected_assumption_digest=body.assumption)
    if not result["ok"]:
        raise ValueError("无法合并回答，请刷新后核对问题和版本。")
    return {"message": "已更新需求字段" if q["requirement_key"] else "已接受当前假设" if adopt else "已记录回答，关联条件仍需核对"}
