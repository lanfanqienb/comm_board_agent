"""Local Codex App Server over private stdio. Never read or copy sign-in tokens."""
from __future__ import annotations

import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import shutil
import subprocess
import tempfile
from threading import Thread
import time
import tomllib
from urllib.parse import urlsplit
import webbrowser
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class CodexError(Exception):
    """Only a fixed diagnostic code may leave the transport."""


class CodexChoice(BaseModel):
    """Empty values retain the original Codex model and low-effort behavior."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    model: str = Field(default="", max_length=128)
    effort: str = Field(default="", max_length=40)

    @classmethod
    def load(cls, root):
        path = root / ".codex-model.json"
        if not path.exists():
            return cls()
        try:
            return cls.model_validate_json(path.read_bytes())
        except ValidationError:
            raise ValueError("工作台模型设置损坏，请检查 .codex-model.json。") from None

    def save(self, root):
        path = root / ".codex-model.json"
        tmp = path.with_suffix("." + uuid4().hex)
        tmp.write_text(self.model_dump_json(), encoding="utf-8")
        tmp.replace(path)

    def resolve(self, models, default):
        item = next((m for m in models if m["id"] == (self.model or default)), None)
        if not item or (self.effort and self.effort not in item["efforts"]):
            raise CodexError("selection")
        return item["id"], self.effort or item["preferred"]


def executable():
    if os.name != "nt":
        path = shutil.which("codex")
        if path:
            return path
    else:
        # Prefer the native binary behind npm's .cmd shim. Do not invoke a shell.
        shim = shutil.which("codex.cmd")
        if shim:
            root = Path(shim).parent / "node_modules/@openai/codex"
            for arch in ("x64", "arm64"):
                vendor = root / f"node_modules/@openai/codex-win32-{arch}/vendor"
                for binary in vendor.glob("*/bin/codex.exe"):
                    return str(binary)
        path = shutil.which("codex.exe")
        if path:
            return path
    raise CodexError("missing")


def environment():
    return {k: v for k, v in os.environ.items()
            if not k.upper().startswith(("OPENAI_", "LCSC_", "CODEX_API_", "CODEX_THREAD_"))
            and k.upper() not in {"CODEX_ACCESS_TOKEN", "CODEX_AUTH_TOKEN", "CODEX_BASE_URL"}}


def _command():
    cmd = [executable(), "app-server", "--stdio"]
    for feature in ("apps", "plugins", "hooks", "shell_tool", "unified_exec", "multi_agent",
                    "image_generation", "memories", "in_app_browser"):
        cmd.extend(["--disable", feature])
    for value in ('model_provider="openai"', 'web_search="disabled"', "project_doc_max_bytes=0",
                  "notify=[]", 'service_tier="default"', 'sandbox_mode="read-only"',
                  'approval_policy="never"', 'history.persistence="none"'):
        cmd.extend(["-c", value])
    # Disable user-defined MCP services only for this child, without editing personal settings.
    config = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
    if config.is_file():
        try:
            settings = tomllib.loads(config.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            raise CodexError("config") from None
        for key in settings.get("mcp_servers", {}):
            if not re.fullmatch(r"[a-zA-Z0-9_-]+", key):
                raise CodexError("config")
            cmd.extend(["-c", f"mcp_servers.{key}.enabled=false"])
        if settings.get("openai_base_url") or settings.get("chatgpt_base_url"):
            raise CodexError("config")
    return cmd


def _read(stream, queue):
    try:
        for line in stream:
            queue.put(json.loads(line))
    except (ValueError, OSError):
        pass
    finally:
        queue.put(None)


def failure(error):
    # Never expose raw RPC messages, which can include user content or a local path.
    text = json.dumps(error, ensure_ascii=False).lower()
    if any(x in text for x in ("usagelimit", "usage limit", "quota", "out of credits", "rate limit", "429")):
        return CodexError("limit")
    if any(x in text for x in ("unauthorized", "authentication", "login", "sign in", "401")):
        return CodexError("login")
    return CodexError("service")


class Session:
    def __init__(self, timeout=20, pause=None):
        self.timeout = timeout
        self.pause = pause
        self.inbox = Queue()
        self.seq = 0
        self.process = None

    def __enter__(self):
        self.deadline = time.monotonic() + self.timeout
        self.folder = tempfile.TemporaryDirectory(prefix="hw-codex-", ignore_cleanup_errors=True)
        self.cwd = self.folder.name
        try:
            self.process = subprocess.Popen(
                _command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                cwd=self.cwd, env=environment(), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.reader = Thread(target=_read, args=(self.process.stdout, self.inbox), daemon=True)
            self.reader.start()
            self.call("initialize", {"clientInfo": {"name": "hardware_workbench", "version": "1.0.0"}})
            self.write({"method": "initialized"})
            return self
        except BaseException:
            self.close()
            raise

    def close(self):
        p = self.process
        if p:
            try:
                p.stdin.close()
            except OSError:
                pass
            try:
                p.wait(timeout=1)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(timeout=3)
            self.reader.join(timeout=1)
            p.stdout.close()
        self.folder.cleanup()

    def __exit__(self, *_):
        self.close()

    def write(self, data):
        self.process.stdin.write(json.dumps(data, ensure_ascii=False).encode("utf-8") + b"\n")
        self.process.stdin.flush()

    def receive(self):
        while True:
            if self.pause and self.pause.is_set():
                raise CodexError("paused")
            if time.monotonic() >= self.deadline:
                raise CodexError("timeout")
            try:
                msg = self.inbox.get(timeout=.2)
            except Empty:
                continue
            if not isinstance(msg, dict):
                raise CodexError("service")
            if "id" in msg and "method" in msg:
                raise CodexError("permission")
            return msg

    def call(self, method, params):
        self.seq += 1
        self.write({"method": method, "params": params, "id": self.seq})
        while True:
            msg = self.receive()
            if msg.get("id") == self.seq:
                if "error" in msg:
                    raise failure(msg["error"])
                return msg["result"]

    def account(self):
        account = self.call("account/read", {"refreshToken": False}).get("account") or {}
        if account.get("type") != "chatgpt":
            raise CodexError("login")
        plan = account.get("planType") or ""
        return plan if re.fullmatch("[a-zA-Z0-9_-]{1,32}", plan) else ""

    def limits(self):
        data = self.call("account/rateLimits/read", {})
        bucket = (data.get("rateLimitsByLimitId") or {}).get("codex") or data.get("rateLimits") or {}
        windows = []
        for name in ("primary", "secondary"):
            w = bucket.get(name)
            if w and isinstance(w.get("usedPercent"), (int, float)):
                windows.append(dict(remaining=max(0, min(100, 100 - w["usedPercent"])),
                                    minutes=w.get("windowDurationMins"), reset=w.get("resetsAt")))
        return windows

    def model_options(self):
        models = {}
        default = None
        cursors = set()
        cursor = None
        while True:
            page = self.call("model/list", {"limit": 100, "includeHidden": False, "cursor": cursor})
            for item in page["data"]:
                name = item["model"]
                if item.get("hidden") or not re.fullmatch(r"[\w.:-]{1,128}", name):
                    continue
                efforts = list(dict.fromkeys(e["reasoningEffort"] for e in item["supportedReasoningEfforts"]
                                             if re.fullmatch(r"[\w-]{1,40}", e["reasoningEffort"])))
                if not efforts:
                    continue
                preferred = "low" if "low" in efforts else item.get("defaultReasoningEffort")
                models[name] = dict(id=name, label=item.get("displayName") or name, efforts=efforts,
                                    preferred=preferred if preferred in efforts else efforts[0])
                if item.get("isDefault"):
                    default = name
            cursor = page.get("nextCursor")
            if not cursor:
                break
            if cursor in cursors:
                raise CodexError("service")
            cursors.add(cursor)
        configured = self.call("config/read", {})["config"].get("model") or default
        return list(models.values()), configured if configured in models else None

    def start(self, instructions, model):
        data = self.call("thread/start", {
            "cwd": self.cwd, "ephemeral": True, "sandbox": "read-only", "approvalPolicy": "never",
            "modelProvider": "openai", "model": model, "baseInstructions": instructions,
        })
        if data.get("modelProvider") != "openai" or data.get("sandbox", {}).get("type") != "readOnly":
            raise CodexError("config")
        if data["model"] != model:
            raise CodexError("selection")
        return data["thread"]["id"], data["model"]


def status():
    result = {"signedIn": False, "plan": "", "windows": [], "issue": "", "models": [], "defaultModel": None}
    try:
        with Session() as session:
            result.update(plan=session.account(), signedIn=True)
            result["models"], result["defaultModel"] = session.model_options()
            result["windows"] = session.limits()
    except CodexError as exc:
        result["issue"] = str(exc)
    except (OSError, KeyError, TypeError, ValueError, AttributeError, subprocess.SubprocessError):
        result["issue"] = "service"
    return result


def login():
    """Run the official managed flow. The browser never sends tokens to our UI."""
    try:
        with Session(timeout=180) as session:
            account = session.call("account/read", {"refreshToken": False}).get("account")
            if account:
                if account.get("type") != "chatgpt":
                    raise ValueError("Codex 当前使用其他登录方式，请在 Codex 中切换为 ChatGPT 登录。")
                return
            auth = session.call("account/login/start", {"type": "chatgpt"})
            url = urlsplit(auth["authUrl"])
            if (url.scheme != "https" or url.netloc not in {"auth.openai.com", "chatgpt.com"}
                    or not webbrowser.open(auth["authUrl"])):
                raise CodexError("login")
            while True:
                msg = session.receive()
                params = msg.get("params") or {}
                if msg.get("method") == "account/login/completed" and params.get("loginId") == auth["loginId"]:
                    if not params.get("success"):
                        raise CodexError("login")
                    session.account()
                    return
    except (OSError, CodexError, KeyError, TypeError, subprocess.SubprocessError):
        raise ValueError("登录未完成。请在 Codex 中登录 ChatGPT 后刷新。") from None
