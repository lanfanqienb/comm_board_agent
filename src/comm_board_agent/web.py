"""Loopback-only server for the local hardware workspace."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import os
from pathlib import Path
import secrets
import socket
import sqlite3
from threading import Event, Lock
from typing import Literal
from uuid import uuid4
import webbrowser

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import uvicorn

from comm_board_agent import workspace
from comm_board_agent.providers.openai_responses import OpenAIResponsesProvider, requirements_instructions
from comm_board_agent.reporting.requirements import export_report, render
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.runtime.agent_loop import AgentRuntime
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry

DIST = Path(__file__).resolve().parents[2] / "web" / "dist"


class Name(BaseModel):
    name: str = Field(min_length=1, max_length=70)
    archived: bool = False


class Stamped(BaseModel):
    stamp: str = Field(min_length=1, max_length=100)


class Label(Name, Stamped):
    pass


class Turn(Stamped):
    prompt: str | None = Field(default=None, min_length=1, max_length=60000)
    message_id: str = Field(min_length=1, max_length=64)
    shown: list[str] = Field(default_factory=list, max_length=3)


class Answer(Stamped):
    question: str
    digest: str
    revision: str
    text: str = Field(min_length=1, max_length=8000)
    assumption: str | None = None


class Confirm(BaseModel):
    action_id: str
    preview_id: str
    revision_id: str
    revision_no: int
    digest_algorithm: str
    content_digest: str


@dataclass
class Job:
    pause: Event = field(default_factory=Event)
    steps: list[str] = field(default_factory=lambda: ["整理输入"])

    def progress(self, key):
        self.steps.append(workspace.step_name(key))


def default_runtime(store, pid, job):
    class Provider:
        model = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
        client = None

        def create_response(self, **kwargs):
            if not os.getenv("OPENAI_API_KEY"):
                raise PermissionError("Missing model configuration")
            if not self.client:
                self.client = OpenAIResponsesProvider(instructions=requirements_instructions(pid),
                                                      timeout_seconds=90, max_retries=0)
            return self.client.create_response(**kwargs)

    tools = make_registry(None, RequirementsService(store, pid), include_eda=False, include_uart_math=False)
    return AgentRuntime(Provider(), tools, store, requirements_mode=True, progress=job.progress, pause=job.pause)


def create_app(store, token, *, factory=default_runtime, dist=DIST):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    jobs = {}
    mutex = Lock()

    def valid_origin(conn):
        host = conn.headers.get("host")
        origin = conn.headers.get("origin")
        return host == conn.url.netloc and host.split(":")[0] == "127.0.0.1" and (
            not origin or origin == f"http://{host}")

    @app.middleware("http")
    async def protect(request: Request, call_next):
        if not valid_origin(request) or (request.url.path.startswith("/api/") and
                not secrets.compare_digest(request.headers.get("x-workspace", "").encode(), token.encode())):
            return JSONResponse({"detail": "请使用本次启动的本机链接打开工作台。"}, status_code=403)
        response = await call_next(request)
        response.headers.update({"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                                 "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
                                 "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                 "img-src 'self' data:; connect-src 'self' ws://127.0.0.1:*; "
                                 "frame-src 'self' blob:; base-uri 'none'; frame-ancestors 'none'"})
        return response

    @app.exception_handler(ValueError)
    def invalid(request, error):
        return JSONResponse({"detail": str(error)[:300]}, status_code=409)

    @app.exception_handler(sqlite3.Error)
    @app.exception_handler(OSError)
    def inaccessible(request, error):
        return JSONResponse({"detail": "本地文件或数据库暂时不可用，请检查权限后刷新。"}, status_code=503)

    @app.websocket("/api/activity")
    async def activity(ws: WebSocket):
        if not valid_origin(ws):
            return await ws.close(code=1008)
        await ws.accept()
        try:
            supplied = await asyncio.wait_for(ws.receive_text(), timeout=5)
            if not secrets.compare_digest(supplied.encode(), token.encode()):
                return await ws.close(code=1008)
            previous = None
            while True:
                with mutex:
                    current = {k: {"steps": list(j.steps), "pausing": j.pause.is_set()} for k, j in jobs.items()}
                if previous != current:
                    await ws.send_json(current)
                    previous = current
                try:
                    await asyncio.wait_for(ws.receive_text(), timeout=.35)
                except TimeoutError:
                    pass
        except (WebSocketDisconnect, TimeoutError):
            pass

    def check(pid, stamp=None):
        actual = store.project_stamp(pid)
        if stamp and stamp != actual:
            raise ValueError("项目内容已变化，请刷新后重新核对。")

    def requirements(pid, stamp=None):
        check(pid, stamp)
        store.resolve_project_mode(pid, "requirements")
        return RequirementsService(store, pid)

    @app.get("/api/projects")
    def catalog():
        return dict(projects=workspace.catalog(store), configured=bool(os.getenv("OPENAI_API_KEY")),
                    model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"))

    @app.post("/api/projects")
    def create(body: Name):
        pid = "hw-" + uuid4().hex[:16]
        with store.project_lock(pid):
            workspace.rename(store, pid, body.name, False, creating=True)
        return {"id": pid}

    @app.get("/api/projects/{pid}")
    def read(pid: str):
        return workspace.detail(store, pid)

    @app.post("/api/projects/{pid}/label")
    def rename(pid: str, body: Label):
        with store.project_lock(pid):
            check(pid, body.stamp)
            workspace.rename(store, pid, body.name, body.archived)
        return {"ok": True}

    @app.post("/api/projects/{pid}/delete")
    def delete(pid: str, body: Label):
        name = store.project_labels().get(pid, {}).get("name", pid)
        if body.name != name:
            raise ValueError("项目名称不符，删除已取消。")
        store.delete_project(pid, expected_stamp=body.stamp)
        return {"ok": True}

    @app.post("/api/projects/{pid}/turn")
    def run(pid: str, body: Turn):
        requirements(pid, body.stamp)
        if body.prompt is not None and not body.prompt.strip():
            raise ValueError("请输入需求。")
        if body.prompt is None:
            state = store.load(pid)
            if not state.conversation or (state.status == "completed" and not any(
                    i["processing_status"] == "unprocessed" for i in store.requirement_inputs(pid))):
                raise ValueError("当前没有需要恢复的任务。")
        job = Job()
        with mutex:
            if pid in jobs:
                raise ValueError("当前项目正在运行。")
            jobs[pid] = job
        try:
            state = factory(store, pid, job).run(pid, body.prompt, client_message_id=body.message_id,
                        shown_question_ids=body.shown, expected_stamp=body.stamp)
            return {"status": state.status}
        finally:
            with mutex:
                jobs.pop(pid, None)

    @app.post("/api/projects/{pid}/pause")
    def pause(pid: str):
        with mutex:
            if pid not in jobs:
                raise ValueError("任务已结束。")
            jobs[pid].pause.set()
        return {"ok": True}

    @app.post("/api/projects/{pid}/answer")
    def answer(pid: str, body: Answer):
        with store.project_lock(pid):
            return workspace.answer(requirements(pid, body.stamp), body)

    @app.post("/api/projects/{pid}/preview")
    def preview(pid: str, body: Stamped):
        with store.project_lock(pid):
            svc = requirements(pid, body.stamp)
            result = svc.preview_revision(channel="local_web")
            if not result["ok"]:
                raise ValueError("无法创建预览，请核对当前需求和本机用户。")
            view = svc.read_requirement_state(pid)
            checks = svc.precheck_requirements(result["revision_id"])
            if not checks["ok"] or view["current_revision_id"] != result["revision_id"]:
                raise ValueError("项目已更新，请重新预览。")
            receipt = {key: result[key] for key in Confirm.model_fields if key != "action_id"}
            return {"receipt": dict(receipt, action_id=uuid4().hex), "html": render(view, checks, "html"),
                    "eligible": result["readiness"]["record_confirmation_eligible"],
                    "limitations": result["displayed_limitations"], "stamp": store.project_stamp(pid)}

    @app.post("/api/projects/{pid}/confirm")
    def confirm(pid: str, body: Confirm):
        with store.project_lock(pid):
            result = requirements(pid).confirm_revision(**body.model_dump(), channel="local_web")
            if not result["ok"]:
                raise ValueError("当前版本已变化或存在阻塞项，请刷新后重新核对。")
        return {"ok": True}

    @app.post("/api/projects/{pid}/report/{fmt}")
    def report(pid: str, fmt: Literal["html", "md"], body: Stamped):
        path = export_report(store, pid, fmt, expected_stamp=body.stamp)
        return {"path": str(path), "name": path.name, "content": path.read_text(encoding="utf-8")}

    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="assets")
    return app


def serve(root: Path, port: int, no_open: bool):
    if not (DIST / "index.html").is_file():
        print("请先运行 web 目录里的 npm ci 和 npm run build，或双击「硬件工作台.cmd」。")
        return 2
    token = secrets.token_urlsafe(32)
    app = create_app(ProjectStore(root), token)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", port))
        sock.listen(128)
        link = f"http://127.0.0.1:{sock.getsockname()[1]}/#{token}"
        print("硬件工作台已启动。请保留此窗口，按 Ctrl+C 结束服务。", flush=True)
        if no_open:
            print(link, flush=True)
        else:
            if not webbrowser.open(link):
                print(link, flush=True)
        server = uvicorn.Server(uvicorn.Config(app, proxy_headers=False, access_log=False,
                                log_level="warning", ws="websockets-sansio", timeout_graceful_shutdown=5))
        # The local UI only needs network sockets. Avoid stale Proactor
        # transports when a Windows browser closes a WebSocket abruptly.
        try:
            with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
                runner.run(server.serve(sockets=[sock]))
        except KeyboardInterrupt:
            pass
    return 0
