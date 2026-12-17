"""Old free-form questions, no provider, storage, or mutable test data."""
from copy import deepcopy

import pytest

from comm_board_agent.requirements.reconciliation import remaining_question, classify_notes

CONTROL = "STM32 有没有必须使用的具体型号，例如课程指定或手头已有的芯片？如果没有，可以交给我后续推荐。"
PARTS = ("你手头已有 OLED 屏和温湿度传感器吗？如果有，请提供型号或接口标识；"
         "如果还没买，希望用外接模块还是直接装在板上？")
PROBE = "学习时打算怎样给 STM32 下载程序？已有 ST-Link 等下载器，还是希望只用一根 Type-C 线连接电脑就能下载程序？"
DISPLAY = "观察温湿度时，你希望屏幕多久更新一次？例如每秒一次、每几秒一次，或只要能自动更新就行。"
NOTES = [
    "实时显示尚未指定刷新时限，后续需结合实际观察需求和传感器更新能力明确验收标准。",
    "显示屏和传感器的具体型号与接口尚未明确，后续需核对供电和通信兼容性。",
    "主控暂推荐 STM32F103C8T6，入门教程和实验案例较多，便于学习。相比更新的系列，部分教程采用较旧的工具和软件库，"
    "需核对开发环境、现有 ST-Link 及外接模块的兼容性。此建议尚未采纳，不限定最终型号。",
]


def snapshot(*rows, notes=()):
    items, inputs = [], []
    for index, (text, description, value, unit) in enumerate(rows):
        uid = str(index)
        inputs.append(dict(input_id=uid, raw_text=text))
        source = dict(kind="user_text", input_id=uid, quote=text, start=0, end=len(text))
        items.append(dict(item_id=uid, status="user_stated", content=description,
                          value=value, unit=unit, sources=[source]))
    return dict(current_revision=dict(items=items, risk_notes=list(notes)),
                inputs=inputs, readiness=dict(validation_errors=[]))


def sample():
    return snapshot(
        ("主控没有指定型号，你帮我推荐一个适合学习的。", "主控型号", "未指定，帮我推荐", None),
        ("OLED 和温湿度传感器都还没买，希望使用外接模块。", "OLED 和温湿度传感器", "未购，外接模块", None),
        ("我有 ST-Link 下载器。", "已有下载器", "ST-Link", None),
        ("每2秒采集一次温湿度，并同步刷新OLED显示屏。", "温湿度采集并刷新显示屏", "2", "s"),
        notes=NOTES)


def left(view, prompt, **kw):
    return remaining_question(view, dict(prompt=prompt, **kw))


def test_read_only_reconciliation_of_legacy_cards_and_notes():
    view = sample()
    before = deepcopy(view)
    for question in [CONTROL, PARTS, DISPLAY, "温湿度采集间隔是多少秒？多久刷新一次？"]:
        assert left(view, question) == ""
        assert left(view, question + "需要防水吗？") == "需要防水吗？"
    assert left(view, PROBE) == "还需要只用一根 Type-C 线连接电脑就能下载程序吗？"
    for q in ("需要预留 SWD 吗？", "采用哪种调试方式？", "需要 SWD 还是 JTAG？"):
        assert left(view, q) == q
    assert classify_notes(view) == dict(risks=[], recommendations=[NOTES[2]], checks=[NOTES[1]], resolved=[NOTES[0]])
    assert view == before


def test_each_peripheral_retains_unanswered_choices():
    view = snapshot(("OLED 还没买，希望使用外接模块。", "OLED 外接模块", "未购买", None))
    assert left(view, PARTS).startswith("你手头已有温湿度传感器吗？")
    assert "型号或接口" in left(view, PARTS)
    view = snapshot(("OLED 和温湿度传感器都还没买。", "OLED 和温湿度传感器", "未购", None))
    assert left(view, PARTS) == "如果还没买，希望用外接模块还是直接装在板上？"
    view = snapshot(("电机和编码器已经购买。", "电机和编码器", "已购", None))
    assert left(view, "电机和编码器已经购买了吗？请提供型号。") == "请提供型号。"
    assert left(view, "循迹模块已经购买了吗？") == "循迹模块已经购买了吗？"


@pytest.mark.parametrize("kw", [
    {"blocking": True}, {"allow_recommendation_adoption": True},
    {"requirement_key": "usb_connector"}, {"reason": "precheck:other"},
])
def test_program_controls_unchanged(kw):
    assert left(sample(), DISPLAY, **kw) == DISPLAY


@pytest.mark.parametrize("status", ["withdrawn", "proposed", "needs_clarification", "conflicted"])
def test_no_trust_in_proposals_or_withdrawals(status):
    view = sample()
    for row in view["current_revision"]["items"]:
        row["status"] = status
    for q in (CONTROL, PARTS, PROBE, DISPLAY):
        assert left(view, q) == q
    assert not classify_notes(view)["resolved"]


def test_matching_uses_verified_evidence_and_unambiguous_values():
    view = sample()
    view["readiness"]["validation_errors"] = [{"item_id": "3"}]
    assert left(view, DISPLAY) == DISPLAY
    view = sample()
    view["readiness"]["blocking_conflicts"] = [{"affected_item_ids": ["2"]}]
    assert left(view, PROBE) == PROBE
    view = sample()
    view["inputs"][3]["raw_text"] = "输入已变更"
    assert left(view, DISPLAY) == DISPLAY
    view = snapshot(("每2秒刷新显示屏", "刷新", 2, "s"), ("每5秒刷新显示屏", "刷新", 5, "s"))
    assert left(view, DISPLAY) == DISPLAY
    view = snapshot(("每2秒采样", "刷新周期", 2, "s"))
    assert left(view, DISPLAY) == DISPLAY
    view = snapshot(("如果每2秒刷新一次呢？", "刷新周期", 2, "s"))
    view["current_revision"]["items"][0]["sources"][0].update(start=2, end=7, quote="每2秒刷新")
    assert left(view, DISPLAY) == DISPLAY


def test_hazards_even_with_recommendation_language_and_empty_project():
    risks = ["电压超限，建议采用其他器件", "供电不足，后续需核对电池", "刷新周期未明确，精度也待定。"]
    assert classify_notes(snapshot(notes=risks))["risks"] == risks
    assert classify_notes({"current_revision": None}) == dict(risks=[], checks=[], recommendations=[], resolved=[])
