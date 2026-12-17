"""Revision-scoped engineering review. Never authorises EDA writes."""

import json
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from comm_board_agent.integrations.catalog import records
from comm_board_agent.providers.codex_session import CodexChoice
from comm_board_agent.state import advisor, board, preliminary, selection

EVENT = "design_review"


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal[
        "inspect",
        "plan",
        "review",
        "eda",
        "save",
        "confirm",
        "link",
        "sheet",
        "compile",
        "audit",
        "requote",
        "evidence",
        "create_local",
        "propose",
        "apply_change",
        "undo_change",
    ]
    request: str = Field("", max_length=240)
    token: str = Field("", max_length=80)
    mode: Literal["auto", "led", "manual", "ttl", "f407", "climate"] = "auto"
    drawMode: Literal["background", "live", "demo"] = "background"
    consent: Literal["", "new_local_draft"] = ""
    stamp: str = Field(min_length=1, max_length=100)
    version: int = Field(ge=1)
    quantity: int = Field(5, ge=1, le=100000, strict=True)
    strategy: Literal["balanced", "cost", "contest", "reliable", "power", "compact", "hand", "domestic"] = (
        "balanced"
    )
    provider: Literal["codex", "api"] = "codex"
    selection: CodexChoice = CodexChoice()
    settings: dict = Field(default_factory=dict, max_length=6)
    digest: str = ""
    part: str = Field("", max_length=140)
    code: str = Field("", max_length=20)
    count: int = Field(1, ge=1, le=1000, strict=True)


def latest(store, pid, package, mode="auto"):
    with store._connect() as db:
        result = db.execute(
            """SELECT payload FROM events WHERE id IN (
        SELECT MAX(id) FROM events WHERE project_id=? AND event_type IN (?,?)
        AND json_extract(payload,'$.version')=? AND json_extract(payload,'$.revision')=?
        AND (json_extract(payload,'$.mode') IS NULL OR json_extract(payload,'$.mode')=?)
        AND json_extract(payload,'$.failed') IS NULL GROUP BY json_extract(payload,'$.action'))""",
            (pid, EVENT, advisor.EVENT, package["version"], package["revision"], mode),
        )
        return {v["action"]: v for row in result if (v := json.loads(row[0]))}


def run(store, pid, req, state, complete, progress, catalog=None):
    def check():
        view = state()
        package = (preliminary.latest(store, pid, view) or {}).get("handoff")
        if (
            not package
            or package["version"] != req.version
            or package["revision"] != view["current_revision_id"]
            or preliminary.blocked(view)
            or store.project_stamp(pid) != req.stamp
        ):
            raise ValueError("方案或器件已变化，请刷新后再复核。")
        return package

    with store.project_lock(pid):
        package = check()
        rows = records(store, pid, req.version)
        reports = selection.reports(store, pid, req.version, rows)
        history = latest(store, pid, package, req.mode)
        cfg = board.config(store, pid, package)
    event = {
        "version": req.version,
        "revision": package["revision"],
        "action": req.action,
        "time": datetime.now(UTC).isoformat(),
    }
    from comm_board_agent.state import schematic

    if req.action in schematic.ACTIONS:
        return schematic.run(
            store, pid, req, package, rows, reports, cfg, history, check, complete, progress, catalog, event
        )
    model = req.action in ("plan", "review")
    if model:
        progress("正在规划各模块及配套件" if req.action == "plan" else "正在比对候选、风险和原文依据")
        prompt, guide = advisor.prompt(package, reports, req.strategy, req.action, req.quantity)
        try:
            reply = complete(prompt, guide)
            if not isinstance(reply, dict):
                raise TypeError
        except Exception:  # noqa: BLE001 - provider errors can contain private transport details
            raise ValueError(
                "模型请求未完成，请检查当前登录、额度及连接。已保存的查料结果可以继续使用。"
            ) from None
        event.update(
            usage=reply.get("usage") or {},
            model=reply.get("model"),
            provider=req.provider,
            quantity=req.quantity,
            strategy=req.strategy,
        )
        try:
            event["modules"] = advisor.decode(reply.get("output_text"), package, reports, req.action)
        except ValueError as exc:
            event["failed"] = str(exc)
    elif req.action != "inspect":
        from comm_board_agent.state import drawing

        drawing.prepare(event, req, package, rows, reports, cfg, history, progress, catalog)
    with store.project_lock(pid):
        check()
        if req.action != "inspect":
            current = store.load(pid)
            if model:
                current.input_tokens += event["usage"].get("input_tokens") or 0
                current.output_tokens += event["usage"].get("output_tokens") or 0
            store.save(current, advisor.EVENT if model else EVENT, event)
            if event.get("failed"):
                raise ValueError(event["failed"])
            history[req.action] = event
        stamp = store.project_stamp(pid)
    plan = history.get("plan", {})
    review = history.get("review", {})
    for mid, r in review.get("modules", {}).items():
        r["outdated"] = r["basis"] != advisor.basis(reports, mid)
    response = {"stamp": stamp, "plan": plan, "review": review, "notice": selection.NOTICE}
    if not model:
        from comm_board_agent.state import drawing

        response.update(drawing.build(package, rows, reports, cfg, history))
        if req.mode == "auto" and history.get("create_local"):
            response["draft"] = schematic.verified_overlay(store, pid, response, history)
    return response
