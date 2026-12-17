"""A discussion is neither a revision confirmation nor engineering approval."""
from copy import deepcopy
import pytest

from comm_board_agent import web
from comm_board_agent.requirements.models import RequirementAnalysisProposal
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.runtime.local_chat import status_text
from comm_board_agent.runtime.requirement_context import _compact_state
from test_web_workspace import PROJECT, PROJECT_URL, browser, propose, store
from test_requirement_chat_and_engineering import POWER
from test_interview import BOARD, BUDGET
from test_domain_packages import bind, COMPLETE, PROJECT as UART


def test_discussion_with_deferred_controller_and_readonly_consult(store, monkeypatch):
    view = propose(store, BOARD, [("学习", True, None)], prompts=[BUDGET, "主控芯片有指定型号吗？"])
    assert view["planning"]["ready"] and view["planning"]["checks"]
    assert not view["readiness"]["record_confirmed"] and not view["readiness"]["design_ready"]
    assert "可以讨论初步方案" in status_text(view)
    assert _compact_state(view)["planning"]["ready"]
    def consult(self, prompt, instructions):
        assert "暂时待定" in prompt and "主控" in prompt and "假设" in instructions
        return {"output_text": "可以比较两种备选", "usage": {}}
    monkeypatch.setattr(web.CodexProvider, "consult", consult)
    with browser(store) as c:
        d = c.get(PROJECT_URL).json()
        q = d["questions"][0]
        result = c.post(PROJECT_URL + "/decision", json=dict(stamp=d["stamp"], revision=d["revisionId"],
                         question=q["id"], digest=q["digest"], action="defer")).json()
        assert result["planning"]["ready"] and "暂时待定" in str(result["planning"]["open"])
        assert c.post(PROJECT_URL + "/turn", json=dict(stamp=result["stamp"], message_id="consult",
                      consult=True, prompt="初步讨论")).is_success
        after = c.get(PROJECT_URL).json()
        assert after["planning"] == result["planning"] and after["revisionId"] == d["revisionId"]
        preview = c.post(PROJECT_URL + "/preview", json=dict(stamp=after["stamp"])).json()
        assert "可以讨论初步方案" in preview["html"] and "尚不可进入设计" in preview["html"]
        assert "暂不可进入方案设计" not in str(preview["limitations"])
        assert preview["eligible"]
        assert c.post(PROJECT_URL + "/confirm", json=preview["receipt"]).is_success
        confirmed = c.get(PROJECT_URL).json()
        assert confirmed["confirmed"] and confirmed["planning"]["ready"] and not confirmed["designReady"]
        new = propose(store, "连接上位机", [("上位机", True, None)], previous=view)
        assert not new["readiness"]["record_confirmed"] and new["last_confirmed_revision_id"] == d["revisionId"]
        assert not new["readiness"]["design_ready"]


@pytest.mark.parametrize("goal,facts", [
    ("做一块六层高速板", [("层数", 6, None)]),
    ("做一块电路板", [("输入电压", "5", "V")]),
    ("数据采集仪", []),
    ("电源模块，输入电压 5 V，输入电流预算 300 mA，输出电压 3.3 V，最大输出电流 1 A", POWER),
])
def test_no_false_direction(store, goal, facts):
    view = propose(store, goal, facts)
    assert not view["planning"]["ready"] and view["planning"]["reasons"]


def test_preliminary_progress_without_all_package_fields(store):
    result = propose(store, "USB 转 TTL UART，电脑连接 MCU", [("design_function", "usb_to_ttl_uart", None)], usb=True)
    base = deepcopy(result["readiness"])
    assert result["planning"]["ready"] and result["planning"]["open"]
    assert base["missing_required_fields"] and not base["record_confirmation_eligible"]
    assert not base["design_ready"] and "电流预算" in str(result["planning"]["checks"])
    svc = RequirementsService(store, PROJECT)
    assert svc.read_requirement_state(PROJECT)["readiness"] == base
    svc.ingest_input(project_id=PROJECT, task_id="requirements", client_message_id="x", raw_text="请改一下")
    assert not svc.read_requirement_state(PROJECT)["planning"]["ready"]


@pytest.mark.parametrize("limit,expected", [("", True), ("，供电有严格限流", False)])
def test_unrequested_calculation_keeps_formal_gate(store, limit, expected):
    svc = RequirementsService(store, PROJECT)
    text = "做一块学习板，USB 供电，显示温度" + limit
    row = svc.ingest_input(project_id=PROJECT, task_id="requirements", client_message_id="x", raw_text=text)
    src = dict(kind="user_text", input_id=row["input_id"], start=0, end=len(text), quote=text)
    base = dict(operation="add", category="power", priority="must", verification_method="核实", sources=[src])
    view = svc.propose_analysis(RequirementAnalysisProposal.model_validate(dict(input_id=row["input_id"],
        expected_revision=None, goal=dict(goal_text=text, goal_source=[src]), item_patches=[
            dict(base, content="显示温度", status="user_stated"),
            dict(base, content="输入电流预算待核对", status="needs_clarification")])))
    assert view["planning"]["ready"] is expected
    assert view["readiness"]["blocking_questions"] and not view["readiness"]["record_confirmation_eligible"]
    assert not view["readiness"]["design_ready"]


def test_formal_readiness_still_requires_receipt(store):
    _, result = bind(store, items=[dict(f, priority="should") for f in COMPLETE])
    svc = RequirementsService(store, UART)
    assert result["planning"]["ready"] and not result["readiness"]["design_ready"]
    preview = svc.preview_revision()
    assert preview["display"]["planning"]["ready"]
    confirmed = svc.confirm_revision(action_id="formal", **{k: preview[k] for k in (
        "preview_id", "revision_id", "revision_no", "digest_algorithm", "content_digest")})
    assert confirmed["readiness"]["design_ready"] and confirmed["readiness"]["record_confirmed"]
