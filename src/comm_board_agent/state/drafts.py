"""Local-only editing commands. Each action checks the displayed project and writes atomically."""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from uuid import uuid4

from comm_board_agent.requirements.analysis import canonical_json
from comm_board_agent.requirements.answers import build_answer_revision, question_digest
from comm_board_agent.requirements.domains import validate_current_domain_question
from comm_board_agent.requirements.decisions import allowed, can_delegate, plan
from comm_board_agent.requirements.guidance import advice, questions
from comm_board_agent.requirements.service import RequirementsService


def _editing(store, connection, pid, stamp):
    connection.execute("BEGIN IMMEDIATE")
    if store._project_stamp(connection, pid) != stamp:
        raise ValueError("内容已变更，请刷新后重新核对。")
    raw = store._requirement_view(connection, pid)
    if (not raw["current_revision"] or raw["recoverable_errors"]
            or any(x["processing_status"] == "unprocessed" for x in raw["inputs"])):
        raise ValueError("请先完成当前需求分析或恢复待处理的对话。")
    return raw


def decide(store, pid, body):
    """Interview preferences never change a question, answer, or approval."""
    with store._connect() as db:
        raw = _editing(store, db, pid, body.stamp)
        view = RequirementsService(store, pid)._state_from_view(raw)
        interview = plan(view)
        pool = interview.later if body.action == "resume" else interview.current
        q = next((q for q in pool if q["question_id"] == body.question), None)
        if (not q or not allowed(q)
                or (body.action == "delegate" and not can_delegate(q))
                or body.revision != view["current_revision_id"]
                or view["question_digests"][body.question] != body.digest):
            raise ValueError("该问题已变化或需要明确核对，不能执行这项操作。")
        _preference(store, db, pid, q, body.digest, body.action, raw["current_revision"])


def _preference(store, db, pid, q, digest, action, revision):
    db.execute("INSERT INTO events(project_id,recorded_at,event_type,payload) VALUES (?,?,?,?)",
               (pid, datetime.now(timezone.utc).isoformat(), "question_decision",
                store._encode(dict(question=q["question_id"], action=action, digest=digest,
                                   revision=revision["revision_id"], revision_no=revision["revision_no"]))))


def save_group(store, pid, stamp, revision_id, entries, delegates=()):
    """Bind every answer to the same screen. Recheck applicability after each merge.

    Intermediate models never reach disk. Each independent original input retains
    its own answer, source offsets, processing receipt and audit trail.
    """
    with store._connect() as db:
        raw = _editing(store, db, pid, stamp)
        current = raw["current_revision"]
        view = RequirementsService(store, pid)._state_from_view(raw)
        visible = {q["question_id"]: q for q in questions(view)}
        batch = [*entries, *delegates]
        if len(batch) > 40:
            raise ValueError("一轮最多提交 40 个已展示的问题。")
        if revision_id != current["revision_id"] or len({x.question for x in batch}) != len(batch):
            raise ValueError("版本已更新或存在重复问题，请重新核对。")
        # A browser can submit a displayed candidate, never invent a recommendation
        # or silently turn a delegation into an answer. Verify before any I/O.
        for entry in batch:
            q = visible.get(entry.question)
            if not q or view["question_digests"][entry.question] != entry.digest:
                raise ValueError("问题已变化，请刷新后再继续。")
            if getattr(entry, "recommended", False):
                tip = advice(view, q)
                if (not can_delegate(q) or not tip or not tip.choice or tip.choice != entry.text):
                    raise ValueError("推荐内容已变化，请重新核对。")
        for entry in delegates:
            q = visible[entry.question]
            if not can_delegate(q):
                raise ValueError("这项需要由你核对，不能交给模型决定。")
            _preference(store, db, pid, q, entry.digest, "delegate", current)
        if not entries:
            return {"ok": True, "stored": 0, "pending": 0}
        inputs = {x["input_id"]: x for x in raw["inputs"]}
        changed, receipts = set(), []
        draft = current
        for entry in entries:
            qid = entry.question
            q = next((x for x in draft["questions"] if x["question_id"] == qid), None)
            if (qid not in visible or not q or q["status"] != "open" or q["allow_recommendation_adoption"]
                    or question_digest(draft, qid, inputs) != entry.digest):
                raise ValueError("问题已变化或需要单独核对假设，整组未保存。")
            if q.get("requirement_key"):
                validate_current_domain_question(draft, q)
            original = store._insert_input(db, pid, "clarification-answer", uuid4().hex, entry.text.strip())
            now = datetime.now(timezone.utc).isoformat()
            uid = original["input_id"]
            inputs[uid] = original
            try:
                draft, answer = build_answer_revision(draft, original, qid, inputs, now)
            except ValueError as exc:
                raise ValueError(f"第 {len(receipts)+1} 项格式或单位不匹配，整组未保存。") from exc
            changed.update(draft["changed_item_ids"])
            info = dict(question_id=qid, question_digest=entry.digest, answer_id=answer["answer_id"],
                        batch_size=len(entries))
            if getattr(entry, "recommended", False):
                info["selected_recommendation"] = True
            digest = sha256(canonical_json([revision_id, uid, info]).encode()).hexdigest()
            receipts.append((uid, digest, info))

        draft.update(parent_revision_id=revision_id, revision_no=current["revision_no"] + 1,
                     changed_item_ids=sorted(changed), change_reason="批量回答问题")
        for index, (uid, digest, info) in enumerate(receipts):
            store._commit_requirement_decision(db, pid, uid, inputs, current if not index else draft,
                                               draft, digest, now, "clarification_answer", info,
                                               "clarification_answer_recorded", info)
        stored = sum(bool(visible[entry.question]["requirement_key"]) for entry in entries)
        return {"ok": True, "stored": stored, "pending": len(entries) - stored}


def restore(store, pid, stamp, source_id):
    """Copy immutable evidence within this project, never the approval or a manual review."""
    with store._connect() as db:
        raw = _editing(store, db, pid, stamp)
        current = raw["current_revision"]
        if source_id not in raw["revision_ids"] or current["revision_id"] == source_id:
            raise ValueError("请从本项目选择一个历史版本。")
        inputs = {x["input_id"]: x for x in raw["inputs"]}
        draft = store._saved_revision(db, pid, source_id, inputs)
        reason = f"从第 {draft['revision_no']} 次保存恢复为新草稿"
        message = store._insert_input(db, pid, "restore-draft", uuid4().hex, reason)
        uid = message["input_id"]
        inputs[uid] = message
        now = datetime.now(timezone.utc).isoformat()
        new_id = uuid4().hex
        for name in ("items", "questions", "answers", "acceptance_criteria", "assumptions"):
            for row in draft[name]:
                row["revision_id"] = new_id
        draft.update(revision_no=current["revision_no"] + 1, revision_id=new_id, created_at=now,
                     parent_revision_id=current["revision_id"], change_reason=reason, created_by="program",
                     changed_item_ids=changed_items(current, draft), conflicts=[])
        digest = sha256(canonical_json([uid, source_id, current["revision_id"]]).encode()).hexdigest()
        store._commit_requirement_decision(db, pid, uid, inputs, current, draft, digest, now, "restore",
                                           {"source_revision": source_id}, "draft_restored")
        return new_id


def changed_items(old, new):
    def comparable(rev):
        return {i["item_id"]: {k: v for k, v in i.items() if k != "revision_id"} for i in rev["items"]}
    a, b = comparable(old), comparable(new)
    return sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))


def number_releases(confirmations, stage="requirements"):
    """Each engineering stage has its own sequence. Duplicate receipts do not increment it."""
    major, minor, releases = 0, 0, {}
    for row in confirmations:
        key = row["revision_id"]
        if row.get("stage", "requirements") != stage or key in releases:
            continue
        if not releases or row.get("major"):
            major, minor = major + 1, 0
        else:
            minor += 1
        releases[key] = f"V{major}.{minor}"
    return releases


def timeline(store, pid):
    versions = store.revision_summaries(pid)
    if not versions:
        return versions
    with store._connect() as db:
        import json
        confirmations = [json.loads(row[0]) for row in db.execute(
            "SELECT snapshot FROM requirement_confirmations WHERE project_id=? ORDER BY rowid", (pid,))]
        notes = {}
        for (data,) in db.execute("SELECT payload FROM requirement_events WHERE project_id=? "
                                 "AND event_type='revision_note' ORDER BY id", (pid,)):
            event = json.loads(data)
            notes[event["revision"]] = event
    releases = number_releases(confirmations)
    for row in versions:
        note = notes.get(row["id"], {})
        row.update(release=releases.get(row["id"]), name=note.get("name", ""), note=note.get("note", ""))
    return versions


def annotate(store, pid, body):
    with store._connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if store._project_stamp(db, pid) != body.stamp or not db.execute(
                "SELECT 1 FROM requirement_revisions WHERE project_id=? AND revision_id=?",
                (pid, body.revision)).fetchone():
            raise ValueError("保存记录已变化，请刷新后核对。")
        db.execute("INSERT INTO requirement_events(project_id, recorded_at, event_type, payload) VALUES (?,?,?,?)",
                   (pid, datetime.now(timezone.utc).isoformat(), "revision_note",
                    store._encode(dict(revision=body.revision, name=body.name.strip(), note=body.note.strip()))))
