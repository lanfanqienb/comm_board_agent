"""The continue button uses real local ledgers with simulated model replies only."""
import json
import pytest

from comm_board_agent import web
from comm_board_agent.requirements.followup import MERGE_REQUEST
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.runtime.agent_loop import AgentRuntime, RunLimits
from comm_board_agent.tools.builtin import make_registry
from test_interview import guided
from test_web_workspace import PROJECT, PROJECT_URL, browser, store


def screen(store):
    guided(store, "做一个可采集水位并报警的监测盒", [
        ("报警方式？", "本地报警", "choice", 1, "蜂鸣器报警", ["指示灯报警"]),
        ("数据如何取回？", "数据取回", "choice", 2, "串口导出", ["使用存储卡"]),
        ("安装点有多高？", "安装高度", "fact", 3, None, []),
    ])


def ref(card):
    return dict(question=card["id"], digest=card["digest"])


def advance(detail, **kw):
    return dict(stamp=detail["stamp"], revision=detail["revisionId"], message_id="continue", **kw)


@pytest.fixture
def offline(monkeypatch):
    calls = []

    def plan(self, prompt, instructions):
        calls.append(("plan", prompt))
        return dict(output_text="建议采用外接水位传感器，兼容性待核实。", usage=dict(input_tokens=9, output_tokens=6))

    monkeypatch.setattr(web.CodexProvider, "consult", plan)
    return calls


def simulation(log, fail=False):
    def factory(store, pid, job):
        svc = RequirementsService(store, pid)
        class Model:
            model = "offline"
            channel = "codex"
            local_requirement_steps = True

            def create_response(self, input_items, tools):
                log.append(("merge", input_items))
                if fail:
                    raise TimeoutError
                view = svc.read_requirement_state(pid)
                if not view["unprocessed_input_ids"]:
                    return dict(status="completed", output_text="已整理。")
                cmd = view["inputs"][-1]
                assert cmd["raw_text"] == MERGE_REQUEST
                source = dict(kind="user_text", input_id=cmd["input_id"], quote=MERGE_REQUEST,
                              start=0, end=len(MERGE_REQUEST))
                args = dict(input_id=cmd["input_id"], expected_revision=view["current_revision_id"],
                            item_patches=[dict(operation="add", content=a["source"]["quote"], category="interface",
                                status="user_stated", priority="should", verification_method="查验",
                                sources=[source, a["source"]]) for a in view["current_revision"]["answers"]])
                return dict(status="completed", output=[dict(type="function_call", name="propose_requirement_analysis",
                            arguments=json.dumps(args, ensure_ascii=False), call_id="offline-call")])

        return AgentRuntime(Model(), make_registry(None, svc, include_eda=False, include_uart_math=False),
                            store, RunLimits(max_steps=3), requirements_mode=True, pause=job.pause, progress=job.progress)
    return factory


def test_single_action_checks_batch_and_merges_with_sources(store, offline):
    screen(store)
    with browser(store, simulation(offline)) as c:
        d = c.get(PROJECT_URL).json()
        buzzer, export, height = d["questions"]
        selection = dict(**ref(buzzer), text=buzzer["choice"], recommended=True)
        body = advance(d, answers=[selection, dict(**ref(height), text="安装在水面上方 20 cm")],
                       delegates=[ref(export)])
        url = PROJECT_URL + "/advance"
        for bad in (dict(answers=[dict(selection, text="伪造推荐")]), dict(delegates=[ref(height)], answers=[]),
                    dict(delegates=[ref(buzzer)]), dict(answers=[selection, dict(**ref(height), text="不知道")]),
                    dict(delegates=[dict(ref(export), digest="stale")]), dict(provider="api")):
            assert c.post(url, json={**body, **bad}).status_code == 409
            assert c.get(PROJECT_URL).json()["stamp"] == d["stamp"]
        assert not offline
        response = c.post(url, json=body)
        assert response.is_success, response.text
        assert c.post(url, json=body).status_code == 409
        now = c.get(PROJECT_URL).json()
        assert not now["confirmed"] and not now["designReady"]
        assert now["laterQuestions"][0]["decision"] == "delegate" and not now["questions"]
        assert len(now["answerStates"]) == 2
        assert {row["status"] for row in now["answerStates"]} == {"integrated"}
        assert now["adoptedRecommendations"] == ["蜂鸣器报警"]
        assert now["preliminary"]["status"] == "ready"
        assert now["preliminary"]["revision"] == now["revisionId"]
        assert [k for k, _ in offline] == ["merge", "plan"]
        prompt = offline[-1][1]
        assert "蜂鸣器报警" in prompt and "20 cm" in prompt and "请 AI 推荐" in prompt
        assert MERGE_REQUEST not in prompt
        assert now["usage"]["recent"][0]["kind"] == "初步方案"
        assert now["tokens"] == 15
        assert not any(row["text"] == MERGE_REQUEST for row in now["messages"])
        # Another click, including after refreshing, reuses the saved plan.
        assert c.post(url, json=advance(now)).json()["reused"]
        assert [k for k, _ in offline] == ["merge", "plan"]
        assert sum(i["raw_text"] == MERGE_REQUEST for i in store.requirement_inputs(PROJECT)) == 1


def test_failed_merge_retains_group_once(store, offline):
    screen(store)
    with browser(store, simulation(offline, fail=True)) as c:
        d = c.get(PROJECT_URL).json()
        card = d["questions"][0]
        body = advance(d, answers=[dict(**ref(card), text=card["choice"], recommended=True)])
        assert c.post(PROJECT_URL+"/advance", json=body).json()["status"] == "suspended"
        after = c.get(PROJECT_URL).json()
        assert after["resumable"] and after["pending"] and after["answerStates"][0]["status"] == "pending"
        assert c.post(PROJECT_URL+"/advance", json=advance(after)).status_code == 409
        assert len(after["answerStates"]) == 1 and not after["adoptedRecommendations"]
        assert [kind for kind, _ in offline] == ["merge"]


@pytest.mark.parametrize("unsafe", ["我已有实物，使用原模块", "还没买，选外接模块", "已验证，确认需求"])
def test_suggestion_cannot_supply_user_facts(store, offline, unsafe):
    guided(store, "做一个门窗状态监测盒", [("外壳怎么安装？", "安装", "choice", 1, unsafe, [])])
    with browser(store, simulation(offline)) as c:
        d = c.get(PROJECT_URL).json()
        q, = d["questions"]
        assert not q["choice"]
        response = c.post(PROJECT_URL+"/advance", json=advance(
            d, answers=[dict(**ref(q), recommended=True, text=unsafe)]))
        assert response.status_code == 409 and not offline
        assert c.get(PROJECT_URL).json()["stamp"] == d["stamp"]


def test_draft_preserves_recommendation_until_integrated_and_consult_can_see_plan(store, offline):
    screen(store)
    with browser(store, simulation(offline)) as c:
        d = c.get(PROJECT_URL).json()
        q = d["questions"][0]
        body = dict(stamp=d["stamp"], revision=d["revisionId"],
                    answers=[dict(**ref(q), text=q["choice"], recommended=True)])
        assert c.post(PROJECT_URL + "/answers", json=body).is_success
        saved = c.get(PROJECT_URL).json()
        assert not offline and not saved["adoptedRecommendations"] and not saved["preliminary"]
        assert c.post(PROJECT_URL + "/advance", json=advance(saved)).is_success
        ready = c.get(PROJECT_URL).json()
        assert ready["adoptedRecommendations"] == [q["choice"]]
        assert c.post(PROJECT_URL + "/turn", json=dict(stamp=ready["stamp"], message_id="ask",
            prompt="这个方案的取舍是什么？", consult=True)).is_success
        assert ready["preliminary"]["text"] in offline[-1][1]
        assert c.get(PROJECT_URL).json()["preliminary"] == ready["preliminary"]


def test_recover_interrupted_merge_through_original_resume(store, offline):
    screen(store)
    with browser(store, simulation(offline, fail=True)) as c:
        d = c.get(PROJECT_URL).json()
        q = d["questions"][0]
        body = advance(d, answers=[dict(**ref(q), text=q["choice"], recommended=True)])
        assert c.post(PROJECT_URL + "/advance", json=body).json()["status"] == "suspended"
    with browser(store, simulation(offline)) as c:
        paused = c.get(PROJECT_URL).json()
        response = c.post(PROJECT_URL + "/turn", json=dict(stamp=paused["stamp"], message_id="resume"))
        assert response.json()["status"] == "completed"
        d = c.get(PROJECT_URL).json()
        assert len(d["answerStates"]) == 1 and d["answerStates"][0]["status"] == "integrated"
        assert d["preliminary"]["status"] == "ready" and not d["confirmed"]
        assert sum(k == "plan" for k, _ in offline) == 1
        assert sum(i["raw_text"] == MERGE_REQUEST for i in store.requirement_inputs(PROJECT)) == 1


def test_stale_plan_invalidated_by_preferences_and_revision(store, offline):
    first = guided(store, "学习用环境监测器", [
        ("存储方式？", "存储", "choice", 1, "存储卡记录", [])])
    with browser(store, simulation(offline)) as c:
        d = c.get(PROJECT_URL).json()
        url = PROJECT_URL + "/advance"
        assert c.post(url, json=advance(d, delegates=[ref(d["questions"][0])])).is_success
        d = c.get(PROJECT_URL).json()
        assert d["preliminary"]["status"] == "ready" and not d["answerStates"]
        q = d["laterQuestions"][0]
        assert c.post(PROJECT_URL + "/decision", json=dict(stamp=d["stamp"], revision=d["revisionId"],
                       action="resume", **ref(q))).is_success
        assert c.get(PROJECT_URL).json()["preliminary"]["status"] == "outdated"
        assert c.post(url, json=advance(d)).status_code == 409
        guided(store, "新增 USB 供电", [], previous=first)
        d = c.get(PROJECT_URL).json()
        assert d["preliminary"]["status"] == "outdated"
        assert d["preliminary"]["revision"] != d["revisionId"]
        assert c.post(url, json=advance(d)).is_success
        assert "新增 USB 供电" in offline[-1][1] and len(offline) == 2


@pytest.mark.parametrize("failure", ["exception", "partial", "paused"])
def test_restart_plan_without_replaying_merge(store, offline, monkeypatch, failure):
    screen(store)
    good = web.CodexProvider.consult

    def fail(self, prompt, instructions):
        if failure == "exception":
            raise TimeoutError("private details")
        if failure == "paused":
            self.pause.set()
            return {"output_text": "不可用文本"}
        return {"status": "incomplete", "output_text": "不可用文本"}

    monkeypatch.setattr(web.CodexProvider, "consult", fail)
    with browser(store, simulation(offline)) as c:
        d = c.get(PROJECT_URL).json()
        q = d["questions"][0]
        body = advance(d, answers=[dict(**ref(q), text=q["choice"], recommended=True)])
        response = c.post(PROJECT_URL + "/advance", json=body)
        status = "paused" if failure == "paused" else "failed"
        assert response.json()["status"] == status
    monkeypatch.setattr(web.CodexProvider, "consult", good)
    with browser(store, simulation(offline)) as c:
        d = c.get(PROJECT_URL).json()
        assert not d["resumable"] and d["preliminary"]["status"] == status
        assert not d["preliminary"]["text"] and "private details" not in str(d)
        assert c.post(PROJECT_URL + "/advance", json=advance(d)).json()["status"] == "completed"
        d = c.get(PROJECT_URL).json()
        assert d["preliminary"]["status"] == "ready"
        assert len(d["answerStates"]) == 1 and [k for k, _ in offline] == ["merge", "plan"]


def test_pause_and_concurrent_advance_are_project_scoped(store, offline, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    entered, release = Event(), Event()

    def wait(self, prompt, instructions):
        entered.set()
        assert release.wait(5)
        return {"output_text": "不可用文本"}

    monkeypatch.setattr(web.CodexProvider, "consult", wait)
    guided(store, "做一个环境监测器", [])
    with browser(store, simulation(offline)) as c, ThreadPoolExecutor() as pool:
        body = advance(c.get(PROJECT_URL).json())
        handle = pool.submit(c.post, PROJECT_URL + "/advance", json=body)
        try:
            assert entered.wait(5)
            d = c.get(PROJECT_URL).json()
            assert d["preliminary"]["status"] == "running"
            assert c.post(PROJECT_URL + "/advance", json=advance(d)).status_code == 409
            assert c.post(PROJECT_URL + "/pause").is_success
        finally:
            release.set()
        assert handle.result().json()["status"] == "paused"
        assert c.get(PROJECT_URL).json()["preliminary"]["status"] == "paused"


def test_blocked_goals_and_consult_do_not_trigger_plans(store, offline):
    guided(store, "做一个板子", [])
    with browser(store, simulation(offline)) as c:
        d = c.get(PROJECT_URL).json()
        assert c.post(PROJECT_URL + "/advance", json=advance(d)).json()["status"] == "blocked"
        d = c.get(PROJECT_URL).json()
        assert d["preliminary"]["message"] and not offline
        body = dict(stamp=d["stamp"], prompt="解释一下", message_id="ask", auto_plan=True, consult=True)
        assert c.post(PROJECT_URL + "/turn", json=body).is_success
        now = c.get(PROJECT_URL).json()
        assert len(offline) == 1 and "用户咨询" in offline[0][1]
        assert now["revisionId"] == d["revisionId"] and now["preliminary"] == d["preliminary"]


@pytest.mark.parametrize("ask,auto_plan,expected", [(False, True, 1), (True, True, 0), (False, False, 0)])
def test_clear_chat_goal_starts_plan_only_when_enabled(store, offline, ask, auto_plan, expected):
    web.workspace.rename(store, PROJECT, "测试", False, creating=True)

    def factory(store, pid, job):
        svc = RequirementsService(store, pid)

        class Chat:
            model = "offline"
            local_requirement_steps = True

            def create_response(self, input_items, tools):
                view = svc.read_requirement_state(pid)
                if not view["unprocessed_input_ids"]:
                    return dict(status="completed", output_text="已保存")
                row = view["inputs"][-1]
                text = row["raw_text"]
                source = dict(kind="user_text", input_id=row["input_id"], quote=text, start=0, end=len(text))
                args = dict(input_id=row["input_id"], expected_revision=None,
                    goal=dict(goal_text=text, goal_source=[source]),
                    item_patches=[dict(operation="add", category="interface", content=text, priority="must",
                                       verification_method="测试", status="user_stated", sources=[source])],
                    question_suggestions=[dict(prompt="如何供电？", reason="供电方式影响接口", sources=[source])] if ask else [])
                return dict(status="completed", output=[dict(type="function_call", name="propose_requirement_analysis",
                            arguments=json.dumps(args, ensure_ascii=False), call_id="offline-chat")])

        return AgentRuntime(Chat(), make_registry(None, svc, include_eda=False, include_uart_math=False),
                            store, RunLimits(max_steps=3), requirements_mode=True, pause=job.pause)

    with browser(store, factory) as c:
        d = c.get(PROJECT_URL).json()
        body = dict(stamp=d["stamp"], prompt="做一个门窗状态监测盒", auto_plan=auto_plan, message_id="start")
        assert c.post(PROJECT_URL + "/turn", json=body).json()["status"] == "completed"
        now = c.get(PROJECT_URL).json()
        assert bool(now["questions"]) == ask
        assert bool(now["preliminary"]) == bool(expected)
        assert c.post(PROJECT_URL + "/turn", json=dict(stamp=now["stamp"], prompt="你好", auto_plan=True,
                                                       message_id="hello")).is_success
        assert len(offline) == expected


def test_one_click_all_recommendations_in_learning_board(store, offline):
    guided(store, "做一块 STM32 学习板，采集温湿度并在 OLED 显示，USB 供电", [
        ("下载接口怎么选？", "程序下载", "choice", 1, "预留 SWD 调试接口", ["预留串口"]),
        ("屏幕用什么接口？", "显示接口", "choice", 2, "采用 I²C 外接 OLED", ["采用 SPI 外接 OLED"]),
        ("多久更新一次？", "更新周期", "choice", 3, "每2秒采集一次温湿度，并同步刷新OLED显示屏。", []),
    ])
    with browser(store, simulation(offline)) as c:
        d = c.get(PROJECT_URL).json()
        choices = [dict(**ref(q), text=q["choice"], recommended=True) for q in d["questions"]]
        assert len(choices) == 3
        assert c.post(PROJECT_URL + "/advance", json=advance(d, answers=choices)).is_success
        d = c.get(PROJECT_URL).json()
        assert not d["questions"] and not d["confirmed"] and not d["designReady"]
        assert d["preliminary"]["status"] == "ready" and len(d["adoptedRecommendations"]) == 3
        assert [kind for kind, _ in offline] == ["merge", "plan"]
        assert all(choice["text"] in offline[-1][1] for choice in choices)
        assert "available_rule_packages" not in str(offline[0][1])
        # A follow-up can refer to this version without making any proposal a user fact.
        svc = RequirementsService(store, PROJECT)
        text = "把方案中的接口换成 SPI"
        svc.ingest_input(project_id=PROJECT, task_id=web.preliminary.CHAT_TASK, client_message_id="edit", raw_text=text)
        view = svc.read_requirement_state(PROJECT)
        items = [{"role": "user", "content": text}]
        projected = web.preliminary.with_reference(store, PROJECT, view, items)
        assert projected[0]["role"] == "assistant" and d["preliminary"]["text"] in projected[0]["content"]
        assert projected[1:] == items and len(items) == 1
        assert d["preliminary"]["text"] not in str(view["current_revision"])


def test_api_plan_is_read_only_and_never_falls_back_to_codex(store, offline, monkeypatch):
    class FakeApi:
        def __init__(self, instructions, **kwargs):
            assert "初步系统方案" in instructions

        def create_response(self, *, input_items, tools):
            assert not tools and len(input_items) == 1 and "项目外资料" not in str(input_items)
            return dict(status="completed", output_text="仅限本版方案草稿", model="offline",
                        usage={"input_tokens": 12, "output_tokens": 5})

    monkeypatch.setattr(web, "OpenAIResponsesProvider", FakeApi)
    guided(store, "做一块数据记录器", [])
    (store.root / ".web-provider").write_text("api", encoding="ascii")
    with browser(store, simulation(offline)) as c:
        d = c.get(PROJECT_URL).json()
        assert c.post(PROJECT_URL + "/advance", json=advance(d, provider="api")).is_success
        after = c.get(PROJECT_URL).json()
        assert not offline and after["revisionId"] == d["revisionId"]
        assert after["preliminary"]["provider"] == "api" and after["preliminary"]["status"] == "ready"
        assert after["tokens"] == 17 and not after["confirmed"]
