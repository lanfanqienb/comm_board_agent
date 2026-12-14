"""Offline web workflow. Every test gets a separate real SQLite store."""
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Event

import pytest
from fastapi.testclient import TestClient

from comm_board_agent import web
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from test_requirement_chat_and_engineering import PROJECT, propose


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("comm_board_agent.requirements.service.local_os_identity", lambda: "offline-user")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    return ProjectStore(tmp_path / "projects")


def browser(store, factory=web.default_runtime):
    return TestClient(web.create_app(store, "session-test", factory=factory), base_url="http://127.0.0.1",
                      headers={"X-Workspace": "session-test"})


API = "/api/projects"
PROJECT_URL = API + "/" + PROJECT


def test_loopback_session_and_view_privacy(store, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "demo-secret")
    state = store.load(PROJECT)
    state.mode = "general"
    store.save(state, "model_response", {"output": [{"type": "reasoning", "encrypted_content": "opaque"}]})
    with browser(store) as client:
        for headers in ({"x-workspace": "wrong"}, {"origin": "https://unrelated.invalid"}, {"host": "not-local"}):
            assert client.get(API, headers=headers).status_code == 403
        assert "demo-secret" not in client.get(API).text
        data = client.get(PROJECT_URL).json()
        assert "opaque" not in json.dumps(data)
        assert client.post(PROJECT_URL + "/turn", json=dict(stamp=data["stamp"], message_id="1",
                                                            prompt="abc")).status_code == 409


def test_chinese_name_archive_chat_and_deletion(store):
    with browser(store) as client:
        pid = client.post(API, json={"name": "电池记录器"}).json()["id"]
        path = API + "/" + pid
        first = client.get(path).json()
        body = dict(stamp=first["stamp"], prompt="你好", message_id="1")
        assert client.post(path + "/turn", json=body).json()["status"] == "completed"
        assert client.post(path + "/turn", json=body).status_code == 409
        after = client.get(path).json()
        assert len(after["messages"]) == 2 and after["tokens"] == 0
        label = dict(name="新名称", archived=True, stamp=after["stamp"])
        assert client.post(path + "/label", json=label).is_success
        entry, = client.get(API).json()["projects"]
        assert entry["name"] == "新名称" and entry["archived"]
        assert client.post(path + "/delete", json=label).status_code == 409
        label["stamp"] = client.get(path).json()["stamp"]
        assert client.post(path + "/delete", json={**label, "name": "其他项目"}).status_code == 409
        assert client.post(path + "/delete", json=label).is_success
        assert store.list_projects() == []
        assert client.post(path + "/turn", json=body).status_code == 409


def test_question_selection_is_version_bound(store):
    propose(store, "USB 转 TTL UART", usb=True)
    with browser(store) as client:
        data = client.get(PROJECT_URL).json()
        q = next(q for q in data["questions"] if q["field"] == "usb_connector")
        payload = dict(stamp=data["stamp"], question=q["id"], revision=data["revisionId"],
                       digest=q["digest"], text=q["choice"])
        assert client.post(PROJECT_URL+"/answer", json={**payload, "text":"5 V"}).status_code == 409
        assert client.post(PROJECT_URL+"/answer", json=payload).is_success
        assert client.post(PROJECT_URL+"/answer", json=payload).status_code == 409
        new = client.get(PROJECT_URL).json()
        assert not any(x["id"] == q["id"] for x in new["questions"])
        assert new["messages"][-1]["text"] == "Type-C"
        assert not new["confirmed"] and len(new["versions"]) == 2


def test_export_and_explicit_local_confirmation(store):
    propose(store, "本地测试 <b>温度</b>", [("采样周期", "10", "秒")])
    with browser(store) as client:
        stamp = client.get(PROJECT_URL).json()["stamp"]
        report = client.post(PROJECT_URL+"/report/html", json={"stamp":stamp}).json()
        assert "&lt;b&gt;" in report["content"]
        assert store.project_stamp(PROJECT) == stamp
        preview = client.post(PROJECT_URL+"/preview", json={"stamp": stamp}).json()
        assert preview["eligible"] and not client.get(PROJECT_URL).json()["confirmed"]
        receipt = preview["receipt"]
        cli = RequirementsService(store, PROJECT)
        assert not cli.confirm_revision(**receipt)["ok"]
        assert client.post(PROJECT_URL+"/confirm", json={**receipt, "revision_no":5}).status_code == 409
        assert client.post(PROJECT_URL+"/confirm", json=receipt).is_success
        view = client.get(PROJECT_URL).json()
        assert view["confirmed"] and not view["designReady"]
        assert store.read_requirement_view(PROJECT)["confirmations"][-1]["channel"] == "local_web"


def test_runtime_progress_pause_and_resume(store):
    entered, release = Event(), Event()

    class Provider:
        model = "offline"
        def create_response(self, *, input_items, tools):
            if input_items[-1].get("type") == "function_call_output":
                return {"status": "completed", "output_text": "已恢复", "output": []}
            entered.set()
            assert release.wait(8)
            return {"status": "completed", "output": [{"type": "function_call", "call_id": "read",
                    "name": "read_requirement_state", "arguments": json.dumps({"project_id": PROJECT})}]}

    def factory(store, pid, job):
        runtime = web.default_runtime(store, pid, job)
        runtime.provider = Provider()
        return runtime

    propose(store, "温度记录器")
    with browser(store, factory) as client, ThreadPoolExecutor() as pool:
        with client.websocket_connect("ws://127.0.0.1/api/activity", headers={"origin":"http://127.0.0.1"}) as ws:
            ws.send_text("session-test")
            assert ws.receive_json() == {}
            turn = dict(stamp=store.project_stamp(PROJECT), message_id="new", prompt="增加一个显示屏")
            future = pool.submit(client.post, PROJECT_URL+"/turn", json=turn)
            try:
                assert entered.wait(5)
                assert ws.receive_json()[PROJECT]["steps"]
                assert client.post(PROJECT_URL+"/pause", json={}).is_success
            finally:
                release.set()
            assert future.result(timeout=8).json()["status"] == "suspended"
        data = client.get(PROJECT_URL).json()
        assert data["resumable"] and data["issue"]["code"] == "paused"
        assert client.post(PROJECT_URL+"/turn", json=dict(stamp=data["stamp"],
            message_id="resume")).json()["status"] == "completed"
        assert len([e for e in store.events(PROJECT) if e["event_type"] == "tool_result"]) == 1
