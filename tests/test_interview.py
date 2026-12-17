"""Offline interviews, real projections and isolated user actions."""
import pytest
from comm_board_agent.requirements.decisions import plan
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.runtime.requirement_context import _compact_state
from comm_board_agent.reporting.requirements import export_report
from test_web_workspace import PROJECT, PROJECT_URL, browser, propose, store

BOARD = "我想设计一块 STM32 最小系统板，用于学习，接 OLED 和温湿度传感器"
BUDGET = "电脑 USB 最大能提供多少 mA 电流？"


def test_existing_devices_before_optional_topics_no_synthetic_controller(store):
    view = propose(store, BOARD, prompts=[BUDGET, "测量精度是多少？", "OLED 已经购买了吗？", "如何供电？"])
    interview = plan(view)
    assert interview.current[0]["prompt"] == "OLED 已经购买了吗？"
    assert "主控" not in str(interview.current)
    assert len(interview.checks) == 2
    assert BUDGET not in str(interview.current)
    with browser(store) as c:
        d = c.get(PROJECT_URL).json()
        assert not d["questions"][0]["canDelegate"]
        assert d["questions"][0]["options"] and not d["questions"][0]["choice"]
        assert d["engineeringChecks"] == interview.checks
        assert not d["confirmed"] and not d["designReady"]


@pytest.mark.parametrize("known", ["使用 STM32F103C8T6", "主控型号暂时待定", "请帮我选主控"])
def test_skip_known_controller(store, known):
    view = propose(store, BOARD + "，" + known, prompts=["主控型号是什么？"])
    assert not any("主控" in q["prompt"] for q in plan(view).current)


@pytest.mark.parametrize("goal,first,rest,later", [
    ("电赛小车，两台电机带编码器，循迹，两节电池", "电机和编码器已经购买了吗？",
     ["循迹输出数字还是模拟？", "启动电流是多少？"], []),
    ("做一块六层高速板", "这块板承担什么功能？", ["有哪些高速接口？"], ["叠层和走线如何设计？"]),
    ("电池温度记录器，连续一个月", "采样间隔是多少？", ["数据如何取回？"], ["平均电流是多少？"]),
    ("USB 转四路 RS-485", "四路独立吗？", ["如何供电？"], []),
    ("温室水泵控制器，电源限流 1 A", "水泵已购买吗？", ["启动电流是多少？"], []),
    ("做一个光纤采集盒，电源受限", "有哪些高速接口？", ["电流预算是多少？"], []),
])
def test_module_dependencies(store, goal, first, rest, later):
    view = propose(store, goal, [("记录目标", goal, None)], prompts=rest + later + [first])
    result = plan(view)
    assert [q["prompt"] for q in result.current] == [first, *rest]
    assert bool(result.checks) == bool(later)
    assert not view["applied_rule_packages"]


@pytest.mark.parametrize("action", ["defer", "delegate"])
def test_decision_persists_without_answer_or_approval(store, action):
    first = propose(store, BOARD, [("用途", "学习", None)], prompts=["如何供电？"])
    with browser(store) as c:
        d = c.get(PROJECT_URL).json()
        q = d["questions"][0]
        payload = dict(question=q["id"], digest=q["digest"], stamp=d["stamp"], revision=d["revisionId"], action=action)
        url = PROJECT_URL + "/decision"
        assert c.post(url, json=dict(payload, digest="wrong")).status_code == 409
        assert c.post(url, json=payload).is_success
        assert c.post(url, json=payload).status_code == 409
    current = RequirementsService(store, PROJECT).read_requirement_state(PROJECT)
    assert current["current_revision"] == first["current_revision"]
    assert _compact_state(current)["current_revision"]["interview_preferences"] == [
        {"prompt": q["prompt"], "action": action}]
    assert "暂缓与后续核对" in export_report(store, PROJECT).read_text(encoding="utf-8")
    propose(store, "使用室内", [("使用", "室内", None)], previous=current)
    with browser(store) as c:
        next_view = c.get(PROJECT_URL).json()
        assert next_view["laterQuestions"][0]["decision"] == action
        assert not next_view["confirmed"] and not next_view["designReady"]
        resumed = c.post(url, json=dict(payload, action="resume", stamp=next_view["stamp"], revision=next_view["revisionId"]))
        assert resumed.json()["questions"][0]["id"] == q["id"]


def test_no_bypass(store):
    propose(store, "USB 转 TTL UART", usb=True)
    with browser(store) as c:
        d = c.get(PROJECT_URL).json()
        q = d["questions"][0]
        assert q["required"] and not q["canDelegate"]
        assert c.post(PROJECT_URL + "/decision", json=dict(question=q["id"], digest=q["digest"],
            revision=d["revisionId"], stamp=d["stamp"], action="delegate")).status_code == 409


def guided(store, raw, questions, previous=None, link=None, value=None):
    from comm_board_agent.requirements.models import RequirementAnalysisProposal
    svc = RequirementsService(store, PROJECT)
    row = svc.ingest_input(project_id=PROJECT, task_id="requirements", client_message_id=raw, raw_text=raw)
    source = dict(kind="user_text", input_id=row["input_id"], quote=raw, start=0, end=len(raw))
    return svc.propose_analysis(RequirementAnalysisProposal.model_validate(dict(
        input_id=row["input_id"], expected_revision=previous and previous["current_revision_id"],
        goal=None if previous else dict(goal_text=raw, goal_source=[source]),
        item_patches=[dict(operation="add", content=raw, category="interface", priority="must",
                           verification_method="查验", status="user_stated", sources=[source],
                           addresses_question=link, value=value)],
        question_suggestions=[dict(prompt=p, reason="会改变接口数量和引脚分配", sources=[source],
                                   decision=dict(topic=t, role=k, rank=n, recommendation=r, alternatives=alts))
                              for p, t, k, n, r, alts in questions])))


def test_dynamic_choices_source_link_and_draft_integrity(store):
    proposal = guided(store, "STM32 学习板，必须兼容手头的屏幕，外接采集器", [
        ("主控型号有要求吗？", "主控", "choice", 3, "使用 STM32F103C8T6", []),
        ("手头屏幕的接口是？", "现有屏幕接口", "fact", 1, None, ["SPI", "I2C"]),
        ("采集器怎样连接？", "采集器通道", "choice", 2, "使用独立串口", ["共用总线"]),
        ("稳压器选什么规格？", "稳压器", "engineering", 4, None, []),
    ])
    assert proposal["ok"]
    with browser(store) as client:
        d = client.get(PROJECT_URL).json()
        screen, port, cpu = d["questions"]
        assert screen["role"] == "fact" and not screen["choice"] and not screen["canDelegate"]
        assert port["choice"] == port["options"][0][1] == "使用独立串口" and cpu["choice"]
        assert d["engineeringChecks"] == ["稳压器选什么规格？"]
        after = guided(store, "现有屏幕接口是 SPI", [], proposal, screen["id"], "SPI")
        assert [q["question_id"] for q in plan(after).current] == [port["id"], cpu["id"]]
        assert "手头屏幕" not in str(after["planning"]["open"])
        assert screen["id"] in after["open_question_ids"]  # raw snapshot is intact
        assert not after["readiness"]["record_confirmed"]
        assert not after["current_revision"]["answers"]
        reread = client.get(PROJECT_URL).json()
        assert reread["questions"][0]["digest"] == port["digest"]
        assert len(reread["questions"]) == 2
