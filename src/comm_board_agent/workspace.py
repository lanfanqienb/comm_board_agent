"""Browser-facing views of the same durable requirement projects as the CLI."""
from __future__ import annotations

import os
from uuid import uuid4

from comm_board_agent.reporting import display
from comm_board_agent.requirements.stages import unprovided
from comm_board_agent.state.drafts import timeline
from comm_board_agent.state import preliminary
from comm_board_agent.requirements.interaction import controls, fixes
from comm_board_agent.reporting.history import history_entries
from comm_board_agent.reporting.requirements import label
from comm_board_agent.requirements.answers import parse_free_form
from comm_board_agent.requirements.domains import parse_domain_answer
from comm_board_agent.requirements import budgets
from comm_board_agent.requirements.decisions import allowed, can_delegate, plan, user_evidence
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
    "host_os_families": [("Windows", '["Windows"]'), ("Linux", '["Linux"]'), ("macOS", '["macOS"]'), ("不限系统", "no_constraint")],
}
_STEPS = {"model": "等待模型响应", "read_requirement_state": "读取需求记录",
          "selected_choices": "本地核对已采纳的建议", "propose_requirement_analysis": "校验需求变更", "precheck_requirements": "运行工程预检"}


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
    aid = q["recommendation_assumption_id"]
    assumption = next((a for a in view["current_revision"]["assumptions"] if a["assumption_id"] == aid), None)
    return {"id": q["question_id"], "digest": view["question_digests"][q["question_id"]],
            "prompt": question_text(q), "raw": q.get("original_prompt", q["prompt"]), "required": q["blocking"],
            "optionalFact": preliminary.optional_fact(q),
            "unit": q["expected_unit"], "field": q["requirement_key"],
            "decision": view.get("question_decisions", {}).get(q["question_id"]),
            "canDefer": allowed(q), "canDelegate": can_delegate(q),
            "role": (q.get("decision") or {}).get("role"),
            **controls(view, q, tip, options), "assumption": ({"statement": assumption["statement"],
                "risk": assumption["risk"], "impact": assumption["impact"],
                "digest": view["assumption_digests"][aid]} if assumption else None)}


def _messages(store, pid, view):
    from comm_board_agent.requirements.followup import MERGE_REQUEST
    rows, steps = [], []
    evidence = user_evidence(view["current_revision"]) if view and view["current_revision"] else ""
    question = ""
    last_tokens = 0
    usage_rows, operations = [], []
    operation = None
    title = "需求分析"
    for event in history_entries(store, pid):
        kind = event["type"]
        if kind=="design_advisor":
            title={"plan":"选型检索规划","audit":"原理图复核"}.get(event["action"],"选型复核")
            u=event["usage"]
            count=u.get("input_tokens",0) or 0
            out=u.get("output_tokens",0) or 0
            last_tokens=count+out
            operations.append(dict(title=title,count=1,input=count,output=out,time=event["time"],unknown=int(not u)))
            usage_rows.append(dict(time=event["time"],kind=title,model=event["model"],input=count,output=out,known=bool(u)))
            operation=None
            continue
        if kind in {"model_response", "consultation", preliminary.EVENT}:
            if (kind == "consultation" or (kind == preliminary.EVENT and not event.get("grouped"))):
                operation = None
                title = "只咨询" if kind == "consultation" else "生成系统方案"
            if operation is None:
                operation = dict(title=title, count=0, input=0, output=0, time=event["time"], unknown=0)
                operations.append(operation)
            u = event["usage"]
            operation["count"] += 1
            operation["unknown"] += int(not u)
            operation["input"] += u.get("input_tokens") or 0
            operation["output"] += u.get("output_tokens") or 0
            if kind == preliminary.EVENT and event.get("grouped"):
                operation["title"] = title + "与系统方案"
            usage_rows.append(dict(time=event["time"], kind={"consultation": "只咨询", preliminary.EVENT: "初步方案"}.get(kind, "需求分析"),
                                   model=event.get("model") or "", input=u.get("input_tokens") or 0,
                                   output=u.get("output_tokens") or 0, known=bool(u)))
        if kind == preliminary.EVENT:
            last_tokens = operation["input"] + operation["output"]
        if kind == "consultation":
            last_tokens = sum(event["usage"].get(k) or 0 for k in ("input_tokens", "output_tokens"))
            rows.extend([dict(user=True, text=event["question"], time=event["time"], question="只咨询", steps=[]),
                         dict(user=False, text=event["text"], time=event["time"], question="知识解答 · 未修改需求", steps=[])])
        if kind == "user_prompt":
            steps, last_tokens = [], 0
            question = event["text"]
            operation = None
            title = "合并回答" if event["text"] == MERGE_REQUEST else "需求分析"
            if event["text"] == MERGE_REQUEST:
                continue  # The actual submitted answers are rendered with their questions.
        if kind == "tool_result":
            steps.append(step_name(event["tool"]))
        if kind == "model_response":
            usage = event["usage"]
            last_tokens += (usage.get("input_tokens") or 0) + (usage.get("output_tokens") or 0)
        if kind in {"user_prompt", "model_response", "local_reply"} and event["text"]:
            text = event["text"]
            if kind == "model_response" and view and unprovided(text, evidence + "\n" + question):
                # Never replace the original event or suppress the user's text.
                # Keep intact paragraphs of the intake receipt without unsolicited parts.
                text = "\n".join(line for line in text.splitlines()
                                 if not unprovided(line, evidence + "\n" + question)).strip()
                text = text or "具体型号将在系统方案确认后比较。"
            if kind == "local_reply":
                text = text.split("\n待答 ")[0]
            row = dict(user=kind == "user_prompt", text=text, time=event["time"], steps=steps)
            if kind == "model_response" and text != event["text"]:
                row["fullText"] = event["text"]
            rows.append(row)
            steps = []
    if view:
        rev = view["current_revision"]
        prompts = {q["question_id"]: question_text(q) for q in rev["questions"]} if rev else {}
        for row in view["inputs"]:
            if row["task_id"] not in ("clarification-answer", "restore-draft") or not row["processed_revision_id"]:
                continue
            qid = (row.get("processing_details") or {}).get("question_id")
            rows.append(dict(user=True, text=display.display(row["raw_text"]), time=row["received_at"],
                             question=prompts.get(qid, "历史回答" if qid else "恢复草稿"), steps=[]))
    rows.sort(key=lambda row: row["time"])
    return rows, last_tokens, usage_rows, operations


def detail(store: ProjectStore, pid: str, *, active=False):
    stamp = store.project_stamp(pid)
    state = store.load(pid)
    mode = store.resolve_project_mode(pid)
    view = RequirementsService(store, pid).read_requirement_state(pid) if mode == "requirements" else None
    messages, last, usage, operations = _messages(store, pid, view)
    rev = view and view["current_revision"]
    interview = plan(view) if view else None
    ready = view["readiness"] if view else {}
    pending = view["unprocessed_input_ids"] if view else []
    invalid = {e["item_id"] for e in ready.get("validation_errors", [])}
    result = dict(id=pid, stamp=stamp, mode=mode, messages=messages, tokens=state.input_tokens + state.output_tokens,
                  lastTokens=last, usage=dict(count=len(usage), input=state.input_tokens, output=state.output_tokens,
                  operations=operations[-12:][::-1], recent=usage[-12:][::-1]), status=state.status, issue=state.last_issue, pending=len(pending),
                  lastProvider=state.last_provider or ("api" if state.last_issue else None),
                  resumable=bool(state.conversation and (state.status in {"running", "suspended", "failed"} or pending)),
                  revision=rev["revision_no"] if rev else None, revisionId=rev["revision_id"] if rev else None,
                  goal=rev["goal_text"] if rev else "", confirmed=ready.get("record_confirmed", False),
                  eligible=ready.get("record_confirmation_eligible", False), designReady=ready.get("design_ready", False),
                  questions=[_question(view, q) for q in interview.current] if interview else [],
                  laterQuestions=[_question(view, q) for q in interview.later] if interview else [],
                  engineeringChecks=interview.checks if interview else [],
                  answerStates=view["answer_states"] if view else [],
                  planning=view["planning"] if view else None,
                  blockers=[label(k) for k in ready.get("design_blockers", [])],
                  stage=view["stage_status"] if view else "EMPTY",
                  verified=ready.get("completeness_status") in ("verified_by_rules", "verified_by_human"),
                  needsCriteria=bool(ready.get("unverifiable_must_requirements")),
                  conflicts=[display.conflict(c, rev) for c in ready.get("blocking_conflicts", [])],
                  fixes=fixes(ready.get("blocking_conflicts", []), rev) if rev else [],
                  items=[], criteria=[], risks=[], recommendations=[], adoptedRecommendations=[], versions=timeline(store, pid))
    if rev:
        result["preliminary"] = preliminary.latest(store, pid, view, active=active)
        if (result["preliminary"] or {}).get("handoff"):
            from comm_board_agent.integrations.catalog import records
            from comm_board_agent.state.selection import reports
            version = result["preliminary"]["version"]
            result["parts"] = records(store, pid, version)
            result["selections"] = reports(store, pid, version, result["parts"])
            from comm_board_agent.state.board import config
            result["boardConfig"] = config(store,pid,result["preliminary"]["handoff"]).model_dump(exclude_unset=True)
        result["engineering"] = dict(**budgets.catalog(view), saved=budgets.saved(store, pid, rev["revision_id"]))
        result["items"] = [{"id": i["item_id"], "content": display.statement(i), "sources": [a["quote"] for a in i["sources"] if a.get("quote")], "category": i["category"],
                            "valid": i["item_id"] not in invalid and i["status"] == "user_stated",
                            "method": display.method(i["verification_method"]), "priority": label(i["priority"])}
                           for i in rev["items"] if i["status"] != "withdrawn"]
        result["criteria"] = [dict(condition=display.condition(c["pass_condition"]), method=display.method(c["method"]),
                                   evidence=c["evidence_expected"], defined=c["status"] == "defined")
                              for c in rev["acceptance_criteria"]]
        notes = view["notes"]
        result["recommendations"] = [t for t in notes["recommendations"]
                                     if not unprovided(t, user_evidence(rev))]
        selected = {row["input_id"] for row in view["inputs"]
                    if (row.get("processing_details") or {}).get("selected_recommendation")}
        for item in result["items"]:
            item["adopted"] = any(src.get("input_id") in selected for raw in rev["items"]
                                  if raw["item_id"] == item["id"] for src in raw["sources"])
        result["adoptedRecommendations"] = [a["text"] for a in view["answer_states"]
            if a["id"] in selected and a["status"] == "integrated"]
        result["engineeringChecks"] = list(dict.fromkeys([*result["engineeringChecks"], *notes["checks"]]))
        result["risks"] = [*notes["risks"], *(label(row["reason"])
            for p in rev.get("precheck_validation_results", []) for row in p["validation_results"]
            if row["status"] == "cannot_evaluate" and row.get("reason"))]
        result["risks"] = list(dict.fromkeys(result["risks"]))
        if any(q["required"] for q in result["questions"]):
            result["risks"] = [risk for risk in result["risks"] if risk != label("missing_or_invalid_operand")]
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
