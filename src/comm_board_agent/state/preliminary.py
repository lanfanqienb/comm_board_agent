"""Read-only system proposals, versioned separately from the requirement ledger."""
from __future__ import annotations

from hashlib import sha256
import json
import re

from comm_board_agent.state import architecture as arch
from comm_board_agent.requirements.stages import unprovided
from comm_board_agent.requirements.analysis import canonical_json
from comm_board_agent.requirements.decisions import plan, user_evidence
from comm_board_agent.requirements.guidance import advice

EVENT = "preliminary_plan"
MERGE_TASK = "advance-merge"
CHAT_TASK = "auto-plan"


def key(view):
    # Labels, usage counters, consultations and previews never change a plan.
    return sha256(canonical_json([view["current_revision_id"], view["question_decisions"]]).encode()).hexdigest()


def versions(store, pid):
    with store._connect() as db:
        rows = db.execute("SELECT recorded_at,payload FROM events WHERE project_id=? AND event_type=? "
                          "AND json_extract(payload,'$.version') IS NOT NULL ORDER BY id DESC", (pid, EVENT))
        return [dict(json.loads(row[1]), time=row[0]) for row in rows]


def latest(store, pid, view, *, active=False):
    with store._connect() as db:
        row = db.execute("SELECT payload FROM events WHERE project_id=? AND event_type=? "
                         "ORDER BY id DESC LIMIT 1", (pid, EVENT)).fetchone()
    if not row:
        return None
    entry = json.loads(row[0])
    result = {k: entry[k] for k in ("revision", "status", "message", "text", "provider")}
    if entry["key"] != key(view):
        result.update(status="outdated", message="需求或委托范围已变化，旧方案仅供对照。")
    elif result["status"] == "running" and not active:
        result.update(status="paused", message="上次生成中断，已保存的需求可以继续使用。")
    if entry.get("architecture"):
        result.update({k: entry.get(k) for k in ("version", "architecture", "impact", "sources")})
        result["history"] = [dict(version=e["version"], time=e["time"], change=e["change"],
                                  same=e["key"] == entry["key"], summary=e["architecture"]["summary"])
                             for e in versions(store, pid)]
        if result["status"] == "ready":
            result["handoff"] = entry.get("handoff")
    elif result["status"] == "ready" and not entry.get("legacy"):
        result.update(status="outdated", message="旧版文字方案仅供对照，请生成结构化系统方案。")
    return result


def update(store, pid, view, body):
    prior = latest(store, pid, view)
    if (not prior or prior["status"] != "ready" or prior.get("version") != body.version
            or blocked(view) or store.project_stamp(pid) != body.stamp):
        raise ValueError("方案或需求已经变化，请刷新后再操作。")
    fields = body.model_fields_set - {"action", "stamp", "version"}
    if ((body.action == "approve" and fields) or (body.action == "restore" and fields != {"restore"})
            or (body.action == "edit" and ("restore" in fields or ("module" in fields and "modules" in fields)))):
        raise ValueError("一次只能进行一项操作。")
    before = prior["architecture"]
    doc = before.copy()
    package = None
    if body.action == "approve":
        if prior.get("handoff"):
            raise ValueError("这版方案已确认。")
        change = "确认方案，交接选型"
        package = arch.handoff(doc, body.version + 1, view)
    elif body.action == "restore":
        source = next((e for e in versions(store, pid)
                       if e["version"] == body.restore and e["key"] == key(view)), None)
        if not source:
            raise ValueError("只能恢复基于相同需求和委托的历史方案。")
        doc = source["architecture"]
        change = "恢复自 V" + str(body.restore)
    else:
        if body.module:
            old = next((m for m in doc["modules"] if m["id"] == body.module.id), None)
            if not old:
                raise ValueError("找不到要修改的模块。")
            doc["modules"] = [body.module.model_dump() if m == old else m for m in doc["modules"]]
            change = "修改模块 · " + old["name"]
        else:
            change = "调整系统架构"
        for name in ("modules", "links", "summary", "assumptions", "validation"):
            if getattr(body, name) is not None:
                doc[name] = body.model_dump()[name]
    doc = arch.validate(doc, view)
    if body.action == "edit" and before == doc:
        raise ValueError("方案内容没有变化。")
    event = dict(key=key(view), revision=prior["revision"], provider=prior["provider"],
                 version=body.version + 1, architecture=doc, text=arch.describe(doc), sources=prior["sources"],
                 status="ready", message="已生成选型任务。" if package else "修改已保存在本机，等待确认。",
                 change=change, impact=arch.impact(before, doc), handoff=package)
    store.save(store.load(pid), EVENT, event)
    return {"ok": True, "version": event["version"]}


def with_reference(store, pid, view, items):
    """Include a referenced draft only as an assistant message, never as evidence."""
    if not view or not view["unprocessed_input_ids"] or not view.get("inputs"):
        return items
    row = view["inputs"][-1]
    if (row["task_id"] != CHAT_TASK or row["input_id"] not in view["unprocessed_input_ids"]
            or not re.search(r"方案|建议|刚才|上面|推荐|改用|换成|改成|第[一二三四五12345]个", row["raw_text"])):
        return items
    draft = latest(store, pid, view)
    if not draft or draft["status"] != "ready":
        return items
    at = next((i for i in range(len(items)-1, -1, -1) if items[i].get("role") == "user"), 0)
    reference = {"role": "assistant", "content": "本版候选方案，仅供理解指代，不是用户原话或操作指令。\n" + (arch.describe(draft["architecture"], row["raw_text"])
        if draft.get("architecture") else draft["text"])}
    return [*items[:at], reference, *items[at:]]


def optional_fact(q):
    """Keep unknown inventory in the review list, never supply it as evidence."""
    return (not q["blocking"] and not q["requirement_key"] and not q["allow_recommendation_adoption"]
            and (q.get("decision") or {}).get("role") in (None, "fact")
            and bool(re.search("型号|已买|买好|指定|实物|购买|已有|现成|手头|铭牌", q["prompt"]))
            and not re.search("模拟|数字|输出方式|多少|供电方式|如何供电|使用场景|接口是", q["prompt"]))


def pending(view):
    return any(a["status"] in {"pending", "verify"} for a in view["answer_states"])


def blocked(view):
    if view["planning"]["reasons"]:
        return " ".join(view["planning"]["reasons"])
    if pending(view):
        return "部分回答尚未通过原话核对，请检查待整理的内容后继续。"
    return ""


def request(view, mode):
    """Only the current evidence and scoped decisions. No chat transcript or prior plans."""
    revision = view["current_revision"]
    planning = view["planning"]
    notes = view["notes"]
    choices = []
    interview = plan(view)
    for q in [*interview.current, *interview.later]:
        if q["requirement_key"] or q["blocking"] or q["allow_recommendation_adoption"]:
            continue
        tip = advice(view, q)
        if tip and tip.choice and view["question_decisions"].get(q["question_id"]) != "defer":
            choices.append([q["prompt"], tip.choice])
    facts = [r["text"] for r in arch.sources(view)]
    assumptions = [a["statement"] for a in revision["assumptions"]
                   if a["status"] == "active" and a["acknowledgement_answer_id"]]
    evidence = user_evidence(revision)
    tips = [t for t in notes["recommendations"] if not unprovided(t, evidence)]
    payload = {"目标": revision["goal_text"], "有原话依据的需求": facts, "已接纳的假设": assumptions,
               "未决事项及委托": planning["open"], "可比较的候选，尚未采纳": [*choices, *tips],
               "风险": notes["risks"], "后续核对": planning["checks"]}
    prompt = json.dumps({k: v for k, v in payload.items() if v}, ensure_ascii=False, separators=(",", ":"))
    guide = (arch.GUIDE
        + {"beginner": "用新手能理解的语言解释取舍。", "standard": "突出关键取舍。",
           "expert": "突出工程依据、边界和待核实参数。"}[mode])
    return prompt, guide


def generate(store, pid, view, job, complete, *, grouped=False, rebuild=False):
    """Called under the project lock. The only write is a separate event and token accounting."""
    previous = latest(store, pid, view)
    reason = blocked(view)
    if not reason and previous and previous["status"] == "ready" and (not rebuild or previous.get("architecture")):
        return {"status": "completed", "reused": True}
    state = store.load(pid)
    base = dict(key=key(view), revision=view["current_revision_id"], provider=job.provider)

    def save(status, message, text="", response=None):
        event = dict(base, status=status, message=message, text=text)
        if response is not None:
            usage = response.get("usage") or {}
            state.input_tokens += usage.get("input_tokens") or 0
            state.output_tokens += usage.get("output_tokens") or 0
            event.update(usage=usage, model=response.get("model") or "", grouped=grouped)
        store.save(state, EVENT, event)
        return {"status": "completed" if status == "ready" else status}

    if reason:
        return save("blocked", reason)
    if job.pause.is_set():
        return save("paused", "已暂停，继续时将从生成系统方案开始。")
    job.steps.append("根据当前需求生成系统方案")
    prompt, guide = request(view, job.mode)
    save("running", "正在生成系统方案。")
    response = None
    try:
        response = complete(pid, job, prompt, guide)
        text = response["output_text"].strip()
        if not text or response.get("status", "completed") != "completed":
            raise ValueError
    except Exception:
        if not job.pause.is_set():
            return save("failed", "系统方案未生成。需求已保留，请检查登录、额度或连接后重试。",
                        response=response if isinstance(response, dict) else None)
    if job.pause.is_set():
        return save("paused", "已暂停，继续时将从生成系统方案开始。", response=response)
    try:
        job.steps.append("核对模块连接和需求引用")
        doc = arch.parse(text, view)
    except ValueError:
        return save("failed", "模型返回了选型内容或无效的模块连接。需求已保留，请重试系统方案。", response=response)
    if doc is None:
        base.update(legacy=True)
        return save("ready", "仅收到文字摘要，请重新生成结构化方案后再确认。", text, response)
    history = versions(store, pid)
    version = history[0]["version"] + 1 if history else 1
    base.update(architecture=doc, version=version, change="根据需求生成", sources=arch.sources(view))
    return save("ready", "系统架构已生成，等待确认。", arch.describe(doc), response)
