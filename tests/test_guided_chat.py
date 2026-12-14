"""Offline acceptance cases for question batches, recovery and local exports."""
import json
from pathlib import Path

import pytest

from comm_board_agent import cli
from comm_board_agent.models import RunStatus
from comm_board_agent.reporting.requirements import export_report
from comm_board_agent.requirements.guidance import questions
from comm_board_agent.runtime.agent_loop import RunLimits
from comm_board_agent.runtime.recovery import model_issue
from comm_board_agent.runtime.terminal import ChatSession, display_answer
from comm_board_agent.state.store import ProjectStore
from test_requirement_chat_and_engineering import PROJECT, POWER, propose, runtime


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "DATA_ROOT", tmp_path / "isolated")
    monkeypatch.setattr(cli, "load_dotenv", lambda: None)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    return ProjectStore(cli.DATA_ROOT)


def session(store):
    return ChatSession(runtime(store), store, PROJECT, True)


def test_every_question_reachable_and_no_revision_on_navigation(store):
    view = propose(store, "做 USB 转 TTL UART 转接板", usb=True, prompts=["次要偏好是什么？"])
    stamp = store.project_stamp(PROJECT)
    chat = session(store)
    seen = []
    for i in range(0, len(questions(view)), 3):
        text = chat.send("/next" if i else "/questions")
        assert "待答" in text and 1 <= len(chat.shown) <= 3
        seen.extend(q["question_id"] for q in chat.shown)
    assert seen == [q["question_id"] for q in questions(view)]
    assert not chat.shown[-1]["blocking"]
    assert "第 1–3 项" in chat.send("下一批")
    assert "不会自动写入" in chat.send("/recommend")
    assert store.project_stamp(PROJECT) == stamp
    state = store.load(PROJECT)
    state.status = RunStatus.COMPLETED
    state.final_text = "\n".join("问题" + str(n) + "？" for n in range(17))
    shown = display_answer(state, view)
    assert "第 1–3 项" in shown and "问题16" not in shown


def test_explicit_use_and_stale_selection(store):
    propose(store, "USB 转 TTL UART", usb=True)
    chat = session(store)
    stale = session(store)
    for current in (chat, stale):
        for i in range(6):
            block = current.send("/next")
            if "Type-C" in block:
                break
        assert "未采纳" in block
    index = next(n for n, q in enumerate(chat.shown, 1) if q["requirement_key"] == "usb_connector")
    assert "已写入对应字段" in chat.send(f"/use {index}")
    assert "版本已更新" in stale.send(f"/use {index}")
    view = chat.view()
    assert len(view["inputs"]) == 2 and view["inputs"][-1]["raw_text"] == "Type-C"
    assert view["current_revision"]["items"][0]["value"] == "type_c"
    assert not view["readiness"]["record_confirmed"] and not view["readiness"]["design_ready"]
    assert not any(q["requirement_key"] == "usb_connector" for q in questions(view))


def test_wrong_units_and_nonselectable_advice_do_not_consume_inputs(store):
    propose(store, "USB 转 TTL UART", usb=True)
    chat = session(store)
    chat.send("/questions")
    assert "没有可直接采纳" in chat.send("/use 2")
    chat.send("/next")
    assert "未写入" in chat.send("/answer 1 42 mA")
    assert len(chat.view()["inputs"]) == 1
    assert "已写入对应字段" in chat.send("/answer 1 5 V")
    assert len(chat.view()["inputs"]) == 2
    assert not chat.view()["unprocessed_input_ids"]


def test_temperature_guidance_and_explicit_answer(store):
    propose(store, "温度记录器", [("电池供电", True, None)], prompts=["采样间隔是多少？", "数据如何保存？"])
    chat = session(store)
    assert "每分钟" in chat.send("/questions")
    assert "非易失存储" in chat.send("/recommend")
    assert "UART" not in chat.send("/recommend")
    assert "已保存问题回答" in chat.send("/answer 1 10 秒")
    assert len(questions(chat.view())) == 1
    assert len(chat.view()["current_revision"]["items"]) == 1


def test_contextual_recommendation_is_not_a_fact_until_user_selects_it(store):
    propose(store, "电池供电的温度记录器", [("记录一个月", "1", "month")], prompts=["温度采样间隔是多少？"])
    chat = session(store)
    assert "43,200" in chat.send("你帮我推荐一下")
    assert len(chat.view()["inputs"]) == 1
    assert "每分钟记录一次" in chat.send("采用推荐1")
    assert chat.view()["current_revision"]["answers"][0]["free_text"] == "每分钟记录一次"
    assert not chat.view()["readiness"]["design_ready"]
    assert "每分钟记录一次" in export_report(store, PROJECT).read_text(encoding="utf-8")


def test_numbered_followup_passes_displayed_order_without_editing_user_text(store):
    propose(store, "USB 转 TTL UART", usb=True)
    chat = session(store)
    chat.send("/questions")
    page_two = chat.send("/next")
    assert chat.send("/questions") == page_two
    numbers = {str(n): q["question_id"] for n, q in enumerate(chat.shown, 1)}
    call = {"status": "completed", "output": [{"type": "function_call", "name": "read_requirement_state",
            "call_id": "ordered", "arguments": json.dumps({"project_id": PROJECT})}]}
    chat.runtime.provider = Scripted(call, final())
    chat.send("第一个选 5 V")
    data = json.loads(chat.runtime.provider.inputs[1][-1]["output"])
    assert data["last_displayed_question_numbers"] == numbers
    assert data["inputs"][-1]["raw_text"] == "第一个选 5 V"


@pytest.mark.parametrize("status,code", [(400, "request"), (401, "authorization"), (402, "quota"),
                                          (404, "endpoint"), (429, "rate_limit"), (503, "server")])
def test_failure_classification(status, code):
    error = RuntimeError("key should never be shown")
    error.status_code = status
    assert model_issue(error)["code"] == code
    error.code = "insufficient_quota"
    assert model_issue(error)["code"] == "quota"


class Scripted:
    model = "local"
    def __init__(self, *responses):
        self.responses = list(responses)
        self.inputs = []

    def create_response(self, *, input_items, tools):
        self.inputs.append(input_items)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def final():
    return {"status": "completed", "output_text": "分析完毕", "output": [
        {"role": "assistant", "type": "message", "content": [{"type": "output_text", "text": "分析完毕"}]}]}


def test_resume_after_network_failure_and_restart_never_replays_tool(store):
    chat = session(store)
    call = {"status": "completed", "output": [{"type": "function_call", "name": "read_requirement_state",
            "call_id": "read1", "arguments": json.dumps({"project_id": PROJECT})}]}
    chat.runtime.provider = Scripted(call, TimeoutError("sensitive-key-in-error"))
    answer = chat.send("做一个温度记录器")
    assert "超时" in answer and "/retry" in answer
    assert "sensitive-key" not in str(store.events(PROJECT))
    assert store.load(PROJECT).last_issue["code"] == "timeout"
    resumed = session(ProjectStore(store.root))
    resumed.runtime.provider = Scripted(final())
    assert "待处理" in resumed.send("/status")
    assert "超时" in resumed.send("现在到哪一步了？")
    resumed.send("/retry")
    assert store.load(PROJECT).last_issue is None
    assert len(store.requirement_inputs(PROJECT)) == 1
    assert len([e for e in store.events(PROJECT) if e["event_type"] == "tool_result"]) == 1
    assert resumed.runtime.provider.inputs[0][-1]["type"] == "function_call_output"


def test_cli_run_diagnoses_and_resumes_without_duplicate_prompts(store, monkeypatch, capsys):
    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    provider = Scripted(ConnectionError("secret"), final())
    monkeypatch.setattr(cli, "OpenAIResponsesProvider", lambda **kwargs: provider)
    args = ["run", "--project", "offline", "--mode", "general"]
    assert cli.main([*args, "--prompt", "test"]) == 1
    failure = json.loads(capsys.readouterr().out)
    assert failure["issue"]["code"] == "connection" and "--project offline" in failure["answer"]
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out)["issue"] is None
    assert len([e for e in store.events("offline") if e["event_type"] == "user_prompt"]) == 1
    assert ChatSession(runtime(store), store, "offline", False).send("/retry") == "当前没有需要恢复的任务。"


def test_step_limit_and_completed_retry(store):
    chat = session(store)
    chat.runtime.limits = RunLimits(max_steps=0)
    assert "步骤上限" in chat.send("温度记录器")
    assert store.load(PROJECT).last_issue["code"] == "limit_reached"
    done = session(store)
    done.runtime.provider = Scripted(final())
    done.send("/retry")
    assert len(store.requirement_inputs(PROJECT)) == 1
    assert session(store).send("/help").count("/retry") == 1


def test_report_offline_escaping_conflicts_version_and_isolation(store, capsys):
    view = propose(store, "<script>alert(1)</script>，输入电压 5 V，输入电流预算 300 mA，输出电压 3.3 V，最大输出电流 1 A",
                   POWER, prompts=["防护等级是多少？"])
    stamp = store.project_stamp(PROJECT)
    store.ingest_requirement_input(project_id="other", task_id="example", client_message_id="2", raw_text="邻居项目")
    assert cli.main(["requirement-report", "--project", PROJECT]) == 0
    output = Path(capsys.readouterr().out.strip())
    html = output.read_text(encoding="utf-8")
    assert "<script>" not in html and "&lt;script&gt;" in html and "邻居项目" not in html
    assert "1800 mW" in html and "阻塞冲突" in html and "防护等级" in html
    assert "尚不可进入设计" in html and view["current_revision_id"] in html
    markdown = Path(session(store).send("/report md").splitlines()[-1])
    assert markdown.suffix == ".md" and "验收标准" in markdown.read_text(encoding="utf-8")
    assert store.project_stamp(PROJECT) == stamp
    assert export_report(store, PROJECT) != output
    assert html == output.read_text(encoding="utf-8")
    assert cli.main(["requirement-report", "--project", "other"]) == 2
    assert cli.main(["requirement-report", "--project", "unknown"]) == 2


def test_updated_revision_excludes_stale_calculations(store):
    old = propose(store, "输入电压 5 V，输入电流预算 300 mA，输出电压 3.3 V，最大输出电流 1 A", POWER)
    stamp = store.project_stamp(PROJECT)
    propose(store, "最大输出电流 200 mA", [("最大输出电流", "200", "mA")], previous=old)
    with pytest.raises(ValueError, match="已更新"):
        export_report(store, PROJECT, expected_stamp=stamp)
    report = export_report(store, PROJECT, "md").read_text(encoding="utf-8")
    assert "-840 mW" in report and "1800 mW" not in report
    assert "还缺转换效率" in report and "第 2 版" in report
