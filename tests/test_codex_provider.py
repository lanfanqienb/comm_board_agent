"""Offline tests. No real Codex account, API or user projects."""
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from comm_board_agent import cli, web
from comm_board_agent.providers import codex, codex_session
from comm_board_agent.providers.codex import CodexProvider, CodexError
from comm_board_agent.runtime.recovery import model_issue


class Stub:
    def __init__(self, kind="chatgpt", remaining=42):
        self.kind = kind
        self.remaining = remaining
        self.calls = []
        self.events = []
        self.account = codex_session.Session.account.__get__(self)
        self.limits = codex_session.Session.limits.__get__(self)
        self.model_options = codex_session.Session.model_options.__get__(self)
        self.start = codex_session.Session.start.__get__(self)
        self.cwd = "isolated"

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def call(self, method, params):
        self.calls.append(method)
        if method == "account/read":
            return {"account": {"type": self.kind, "email": "private@example.test", "planType": "plus"}}
        if method == "account/rateLimits/read":
            return {"rateLimitsByLimitId": {"codex": {"primary": {
                "usedPercent": 100-self.remaining, "windowDurationMins": 300, "resetsAt": 123}}}}
        if method == "config/read":
            return {"config": {"model": "test", "private": "do not expose"}}
        if method == "model/list":
            assert params["includeHidden"] is False
            second = bool(params["cursor"])
            return {"data": [
                {"model": "other" if second else "test", "defaultReasoningEffort": "medium",
                 "supportedReasoningEfforts": [{"reasoningEffort": x}
                                               for x in (["medium", "high"] if second else ["low"])]},
                {"model": "private", "hidden": True}],
                "nextCursor": None if second else "second"}
        if method == "thread/start":
            self.model = params["model"]
            assert params["sandbox"] == "read-only" and params["ephemeral"]
            assert params["modelProvider"] == "openai" and params["approvalPolicy"] == "never"
            return {"thread": {"id": "thread"}, "modelProvider": "openai",
                    "model": self.model, "sandbox": {"type": "readOnly"}}
        assert method == "turn/start"
        self.effort = params["effort"]
        assert "private-reasoning" not in params["input"][0]["text"]
        self.events = [{"method": name, "params": {"threadId": "thread", **data}} for name, data in (
            ("item/completed", {"item": {"type": "agentMessage", "text": '{"action":"reply","payload":"完成"}'}}),
            ("thread/tokenUsage/updated", {"tokenUsage": {"total": {"inputTokens": 10, "outputTokens": 20}}}),
            ("turn/completed", {"turn": {"id": "id", "status": "completed"}}))]
        return {"turn": {"id": "id"}}

    def receive(self):
        return self.events.pop(0)


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "load_dotenv", lambda: None)
    monkeypatch.setattr(cli, "DATA_ROOT", tmp_path / "projects")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr("comm_board_agent.requirements.service.local_os_identity", lambda: "tester")
    monkeypatch.setattr(web, "OpenAIResponsesProvider", lambda **kwargs: pytest.fail("paid API invoked"))
    stub = Stub()
    monkeypatch.setattr(codex, "Session", lambda **kwargs: stub)
    monkeypatch.setattr(codex_session, "Session", lambda: stub)
    with TestClient(web.create_app(web.ProjectStore(cli.DATA_ROOT), "test"), base_url="http://127.0.0.1",
                    headers={"X-Workspace": "test"}) as client:
        yield client, stub


def test_selection_saved_status_private_and_stale_tab_blocked(isolated, monkeypatch):
    client, _ = isolated
    assert client.get("/api/projects").json()["provider"] == "codex"
    assert client.get("/api/codex", headers={"X-Workspace": "bad"}).status_code == 403
    assert client.get("/api/codex").json() == {
        "models": [{"id": "test", "label": "test", "efforts": ["low"], "preferred": "low"},
                   {"id": "other", "label": "other", "efforts": ["medium", "high"], "preferred": "medium"}],
        "defaultModel": "test",
        "signedIn": True, "plan": "plus", "windows": [{"remaining": 42, "minutes": 300, "reset": 123}], "issue": ""}
    assert client.post("/api/provider/api").status_code == 409
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    assert client.post("/api/provider/api").is_success
    path = "/api/projects/" + client.post("/api/projects", json={"name": "切换测试"}).json()["id"]
    stamp = client.get(path).json()["stamp"]
    body = {"prompt": "电压测量板", "stamp": stamp, "message_id": "1", "provider": "codex"}
    assert client.post(path + "/turn", json=body).status_code == 409
    assert not client.get(path).json()["messages"]
    assert client.get("/api/projects").json()["provider"] == "api"
    assert client.post("/api/provider/codex").is_success
    assert client.post(path + "/turn", json=dict(body, provider="api")).status_code == 409


@pytest.mark.parametrize("kind,remaining,code", [("apiKey", 50, "codex_login"), ("chatgpt", 0, "codex_limit")])
def test_no_paid_fallback_retry_keeps_one_message(isolated, monkeypatch, kind, remaining, code):
    client, stub = isolated
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    stub.kind, stub.remaining = kind, remaining
    path = "/api/projects/" + client.post("/api/projects", json={"name": "验收"}).json()["id"]
    for prompt in ["我想做一个 UART 转接板", None]:
        stamp = client.get(path).json()["stamp"]
        body = dict(prompt=prompt, stamp=stamp, message_id="msg", provider="codex")
        assert client.post(path + "/turn", json=body).json()["status"] == "suspended"
        state = client.get(path).json()
        assert state["issue"]["code"] == code and state["lastProvider"] == "codex"
        assert len(state["messages"]) == state["pending"] == 1 and state["tokens"] == 0
    assert "thread/start" not in stub.calls


def test_protocol_usage_and_allowlist(isolated):
    result = CodexProvider("project").create_response(
        input_items=[{"type": "reasoning", "text": "private-reasoning"}, {"type": "function_call_output"}],
        tools=[{"name": "read_requirement_state"}, {"name": "precheck_requirements"}])
    assert result["output_text"] == "完成" and result["model"] == "test"
    assert isolated[1].effort == "low"
    assert result["usage"] == {"input_tokens": 10, "output_tokens": 20}
    with pytest.raises(CodexError):
        codex._decision('{"action":"confirm_revision","payload":"{}"}', ["reply"])
    with pytest.raises(CodexError):
        codex._decision('{"action":"read_requirement_state","payload":"bad"}', ["read_requirement_state"])
    payload = json.dumps({"project_id": "project"})
    call = codex._decision(json.dumps({"action": "read_requirement_state", "payload": payload}),
                           ["read_requirement_state"])
    assert call["arguments"] == payload and call["call_id"]


def test_model_settings_persist_and_reach_turn(isolated):
    client, stub = isolated
    old = client.get("/api/projects").json()["selection"]
    choice = {"model": "other", "effort": "high"}
    payload = {"choice": choice, "previous": old}
    assert client.post("/api/codex/selection", json=payload).json() == choice
    assert client.post("/api/codex/selection", json=payload).status_code == 409
    store = web.ProjectStore(cli.DATA_ROOT)
    assert codex_session.CodexChoice.load(store.root).model_dump() == choice
    assert client.get("/api/projects").json()["selection"] == choice
    path = "/api/projects/" + client.post("/api/projects", json={"name": "验收"}).json()["id"]
    body = dict(prompt="我想做一个 UART 转接板", stamp=client.get(path).json()["stamp"], message_id="one")
    assert client.post(path+"/turn", json=body).status_code == 409
    assert client.post(path+"/turn", json=dict(body, selection=choice)).is_success
    assert (stub.model, stub.effort) == ("other", "high")
    before = client.get(path).json()
    assert client.post("/api/codex/selection", json=dict(previous=choice, choice=old)).is_success
    assert client.get(path).json() == before
    assert client.get("/api/projects").json()["selection"] == old


@pytest.mark.parametrize("model,effort", [("unknown", "low"), ("other", "low"), ("test", "high"), ("private", "")])
def test_invalid_model_or_effort_never_runs(isolated, model, effort):
    client, stub = isolated
    choice = codex_session.CodexChoice(model=model, effort=effort)
    assert client.post("/api/codex/selection", json={"choice": choice.model_dump(), "previous": {}}).status_code == 409
    with pytest.raises(CodexError, match="selection"):
        CodexProvider("test", choice=choice).create_response(
            input_items=[{"type": "function_call_output"}], tools=[{"name": "read_requirement_state"}])
    assert "turn/start" not in stub.calls


def test_cli_subscription_recovery_no_key(isolated, capsys):
    _, stub = isolated
    stub.remaining = 0
    args = ["run", "--project", "offline"]
    assert cli.main(args + ["--provider", "codex", "--prompt", "做温度记录器"]) == 1
    assert json.loads(capsys.readouterr().out)["issue"]["code"] == "codex_limit"
    assert cli.main(args) == 1
    assert json.loads(capsys.readouterr().out)["issue"]["code"] == "codex_limit"


def test_no_credentials_or_raw_errors(monkeypatch):
    for key in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "LCSC_AGENT_API_KEY", "CODEX_API_KEY"):
        monkeypatch.setenv(key, "test-only")
        assert key not in codex_session.environment()
    issue = model_issue(SimpleNamespace(status_code=403, body={"message": "用户额度不足，test-only"}))
    assert issue["code"] == "quota" and "test-only" not in str(issue)
    assert "test-only" not in str(model_issue(CodexError("test-only")))


def test_resume_original_api_input_in_codex(isolated, monkeypatch):
    client, stub = isolated
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    class Quota(Exception):
        status_code = 403
        body = {"message": "用户额度不足"}

    class Unavailable:
        def __init__(self, **kwargs):
            pass

        def create_response(self, **kwargs):
            raise Quota()

    monkeypatch.setattr(web, "OpenAIResponsesProvider", Unavailable)
    assert client.post("/api/provider/api").is_success
    path = "/api/projects/" + client.post("/api/projects", json={"name": "原项目"}).json()["id"]
    payload = {"provider": "api", "prompt": "温度记录器", "stamp": client.get(path).json()["stamp"],
               "message_id": "1"}
    assert client.post(path+"/turn", json=payload).json()["status"] == "suspended"
    first = client.get(path).json()
    assert first["issue"]["code"] == "quota" and first["lastProvider"] == "api"
    assert client.post("/api/provider/codex").is_success
    stub.remaining = 0
    payload.update(provider="codex", prompt=None, stamp=first["stamp"])
    assert client.post(path+"/turn", json=payload).json()["status"] == "suspended"
    state = client.get(path).json()
    assert state["lastProvider"] == "codex" and state["issue"]["code"] == "codex_limit"
    assert state["pending"] == 1 and state["messages"] == first["messages"]


def test_login_uses_official_browser_and_never_returns_callback(monkeypatch):
    answers = iter([{"account": None}, {"authUrl": "https://auth.openai.com/authorize?state=private",
                                        "loginId": "abc"}])
    stub = Stub()
    stub.call = lambda *_: next(answers)
    stub.receive = lambda: {"method": "account/login/completed", "params": {"success": True, "loginId": "abc"}}
    stub.account = lambda: "plus"
    opened = []
    monkeypatch.setattr(codex_session.webbrowser, "open", lambda url: opened.append(url) or True)
    monkeypatch.setattr(codex_session, "Session", lambda **kwargs: stub)
    assert codex_session.login() is None and len(opened) == 1
    answers = iter([{"account": None}, {"authUrl": "https://unrelated.invalid", "loginId": "abc"}])
    with pytest.raises(ValueError):
        codex_session.login()
    assert len(opened) == 1
