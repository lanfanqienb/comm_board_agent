"""Offline behavior from mixed evidence through the selection handoff."""
import json
import pytest

from comm_board_agent import web
from comm_board_agent.requirements.stages import consultation, unprovided
from comm_board_agent.state.architecture import parse
from test_advance import advance, ref, simulation
from test_interview import guided
from test_web_workspace import browser, store, PROJECT, PROJECT_URL

GOAL = "做一块 STM32F103 小车主控板，接五路循迹和 OLED 屏，用两节锂电池。"
OUTPUT = "五路循迹准备使用什么模块？可以提供型号，也可以说明数字输出还是模拟输出。"


def vehicle(store):
    return guided(store, GOAL, [
        ("驱动如何安装？", "驱动位置", "choice", 1, "主板集成双路驱动", ["预留外接驱动接口"]),
        (OUTPUT, "循迹信号", "fact", 2, None, []),
        ("有没有已经买好或课程指定的电机、OLED 或主控？", "实物", "fact", 3, None, []),
    ])


def graph():
    return dict(summary="主控采集循迹数据，向显示接口发送状态。", modules=[
        dict(id="core", name="主控", role="STM32F103 负责采集和控制。", refs=[1], resources=["五路模拟输入"]),
        dict(id="track", name="循迹", role="接收五路模拟量", checks=["核实传感器输出范围。"]),
        dict(id="display", name="显示", role="展示运行状态。"),
        dict(id="supply", name="供电", role="电池分路供电。")
    ], links=[
        dict(source="track", target="core", kind="signal", label="ADC"),
        dict(source="core", target="display", kind="bus", label="I²C"),
        dict(source="supply", target="core", kind="power", label="逻辑供电"),
    ], assumptions=["屏幕通过外接模块使用。"], validation=["观察屏幕状态变化。"])


@pytest.fixture
def provider(monkeypatch):
    log = []

    def complete(pid, job, prompt, guide):
        log.append((prompt, guide))
        result = "两种接口的比较。" if "用户咨询" in prompt else json.dumps(graph(), ensure_ascii=False)
        return dict(output_text=result, model="mock", usage=dict(input_tokens=23, output_tokens=47))

    monkeypatch.setattr(web, "complete_readonly", complete)
    return log


def create(c):
    d = c.get(PROJECT_URL).json()
    drive, line, inventory = d["questions"]
    assert inventory["optionalFact"] and not inventory["choice"] and not inventory["canDelegate"]
    assert "数字" in line["choice"] and line["raw"] == OUTPUT
    items = [dict(**ref(drive), text=drive["choice"], recommended=True),
             dict(**ref(line), text="循迹全部采用模拟量输入")]
    assert c.post(PROJECT_URL + "/advance", json=advance(d, answers=items)).is_success
    result = c.get(PROJECT_URL).json()
    assert result["preliminary"]["status"] == "ready"
    return result


def change(c, d, action, **fields):
    return c.post(PROJECT_URL + "/architecture", json=dict(stamp=d["stamp"],
                  version=d["preliminary"]["version"], action=action, **fields))


def test_car_readonly_consultation_edit_approval_and_restore(store, provider):
    vehicle(store)
    with browser(store, simulation([])) as c:
        d = create(c)
        p = d["preliminary"]
        assert p["version"] == 1 and len(p["architecture"]["modules"]) == 4
        assert d["adoptedRecommendations"] == ["主板集成双路驱动"] and len(d["questions"]) == 1
        assert d["usage"]["operations"][0]["count"] == 2 and d["lastTokens"] == 70
        assert "循迹全部采用模拟量输入" in provider[0][0]
        assert "按数字量输入规划" not in provider[0][0] and "第3步" in provider[0][1]
        assert c.post(PROJECT_URL + "/advance", json=advance(d)).json()["reused"]
        assert len(provider) == 1
        ask = "为什么使用这个方案？换成 AHT20 有什么影响？每秒刷新一次是谁提出来的？"
        before = store.requirement_inputs(PROJECT)
        assert c.post(PROJECT_URL + "/turn", json=dict(stamp=d["stamp"], message_id="readonly",
                      auto_plan=True, prompt=ask)).is_success
        after = c.get(PROJECT_URL).json()
        assert after["preliminary"] == p and after["risks"] == d["risks"]
        assert len(provider) == 2 and before == store.requirement_inputs(PROJECT)
        assert after["usage"]["operations"][0]["title"] == "只咨询"
        edited = dict(p["architecture"]["modules"][1], role="接入外部模拟采集信号。")
        assert change(c, d, "edit", module=edited).status_code == 409
        assert change(c, after, "edit", module=edited).is_success
        v2 = c.get(PROJECT_URL).json()
        assert v2["preliminary"]["impact"] == dict(changed=["track"], review=["core"])
        assert v2["preliminary"]["architecture"]["modules"][2:] == p["architecture"]["modules"][2:]
        assert change(c, v2, "approve").is_success
        v3 = c.get(PROJECT_URL).json()
        bundle = v3["preliminary"]["handoff"]
        assert bundle["version"] == 3 and bundle["modules"][1]["connections"][0]["label"] == "ADC"
        assert bundle["modules"][0]["requirementIds"] == [p["sources"][0]["id"]]
        assert bundle["pending"] and not v3["confirmed"] and not v3["designReady"]
        assert change(c, v3, "approve").status_code == 409
        assert change(c, v3, "restore", restore=1).is_success
        v4 = c.get(PROJECT_URL).json()
        assert not v4["preliminary"]["handoff"] and v4["preliminary"]["architecture"] == p["architecture"]
        assert len(v4["preliminary"]["history"]) == 4
        assert v4["revisionId"] == d["revisionId"] and v4["usage"] == after["usage"]
        assert v4["tokens"] == 140 and len(provider) == 2


def test_version_lock_and_invalid_graph_do_not_mutate(store, provider):
    vehicle(store)
    with browser(store, simulation([])) as c:
        d = create(c)
        wires = graph()["links"]
        for links in [wires[:-1], wires + wires[:1], wires+[dict(wires[0], source="ghost")]]:
            assert change(c, d, "edit", links=links).status_code == 409
        assert change(c, d, "edit", summary="主控使用 STM32F103C8T6").status_code == 409
        assert change(c, d, "restore", restore=500).status_code == 409
        assert c.get(PROJECT_URL).json()["stamp"] == d["stamp"]
        q = d["questions"][0]
        assert c.post(PROJECT_URL + "/decision", json=dict(**ref(q), stamp=d["stamp"],
            revision=d["revisionId"], action="defer")).is_success
        stale = c.get(PROJECT_URL).json()
        assert stale["preliminary"]["status"] == "outdated" and not stale["preliminary"].get("handoff")
        assert change(c, stale, "approve").status_code == 409


@pytest.mark.parametrize("value", ["SHT30", "AHT20", "SSD1306", "AP2112K-3.3", "TB6612FNG",
                                   "STM32F103C8T6", "PB6", "GPIO12", "LQFP48", "DRV8848PWPR"])
def test_guard_models_before_sourcing(value):
    assert unprovided(value, GOAL)
    assert not unprovided(value, "课程指定 "+value)
    assert not unprovided("STM32F103，I²C，RS-485，2S，USB 2.0，5 × ADC", GOAL)


def test_model_response_schema_and_rejected_fields(store):
    view = vehicle(store)
    payload = json.dumps(graph(), ensure_ascii=False)
    assert parse(payload, view)["modules"][0]["refs"] == [1]
    for bad in [dict(graph(), handoff=True), dict(graph(), summary="采用 SHT30"),
                dict(graph(), modules=[dict(graph()["modules"][0], refs=[999])], links=[])]:
        with pytest.raises(ValueError):
            parse(json.dumps(bad), view)


@pytest.mark.parametrize("message", ["为什么当时推荐 SHT30", "换成 AHT20 有什么影响？", "只分析，不要修改项目",
    "这是谁的建议？", "可不可以改成 SPI", "请对比一下这两个方案", "我只想了解供电的差别"])
def test_question_intent(message):
    assert consultation(message)


@pytest.mark.parametrize("message", ["把供电改成 USB。", "请把采样周期改为 2 秒", "我想做一个记录器，能帮我吗？",
    "新增屏幕，使用 SPI", "把方案的屏幕接口改为 SPI 并更新需求"])
def test_edit_intent(message):
    assert not consultation(message)

def test_legacy_draft_can_be_rebuilt_and_cannot_be_approved(store, provider):
    view = vehicle(store)
    store.save(store.load(PROJECT), "preliminary_plan", dict(key=web.preliminary.key(view),
        revision=view["current_revision_id"], text="旧版推荐 SHT30", status="ready", provider="codex", message="旧版"))
    with browser(store, simulation([])) as c:
        d = c.get(PROJECT_URL).json()
        assert d["preliminary"]["status"] == "outdated"
        body = dict(stamp=d["stamp"], action="approve", version=1)
        assert c.post(PROJECT_URL + "/architecture", json=body).status_code == 409
        assert c.post(PROJECT_URL + "/advance", json=advance(d)).is_success
        updated = c.get(PROJECT_URL).json()
        assert updated["preliminary"]["version"] == 1
        assert "SHT30" not in provider[0][0] and "SHT30" not in str(updated["preliminary"])


def test_unusable_response_is_recoverable_without_losing_evidence(store, monkeypatch):
    vehicle(store)
    def malformed(pid, job, prompt, guide):
        return {"output_text":json.dumps(dict(graph(), summary="采用 SHT30")), "usage":{"input_tokens":32}}
    monkeypatch.setattr(web,"complete_readonly",malformed)
    with browser(store, simulation([])) as c:
        d = c.get(PROJECT_URL).json()
        assert c.post(PROJECT_URL + "/advance", json=advance(d)).json()["status"] == "failed"
        after = c.get(PROJECT_URL).json()
        assert after["revisionId"] == d["revisionId"] and after["tokens"] == 32
        assert "SHT30" not in str(after["preliminary"]) and not after["confirmed"]


def test_changes_do_not_approve_or_charge_for_local_steps(store, provider):
    vehicle(store)
    with browser(store, simulation([])) as c:
        d = create(c)
        assert any(s["origin"] == "采纳建议" for s in d["preliminary"]["sources"])
        assert change(c,d,"approve",summary="同时修改").status_code == 409
        doc = d["preliminary"]["architecture"]
        new = dict(id="test",name="测试",role="预留调试信号。")
        link = dict(source="core",target="test",kind="bus",label="调试")
        assert change(c,d,"edit",modules=doc["modules"]+[new],links=doc["links"]+[link]).is_success
        fresh = c.get(PROJECT_URL).json()
        assert len(fresh["preliminary"]["architecture"]["modules"]) == 5
        assert change(c,fresh,"edit",modules=doc["modules"],links=doc["links"]).is_success
        fresh = c.get(PROJECT_URL).json()
        assert fresh["preliminary"]["impact"]["removed"] == ["测试"]
        assert fresh["usage"] == d["usage"] and fresh["revisionId"] == d["revisionId"]


def test_no_automatic_substitution_for_existing_sensor(store):
    guided(store, "做一块小车板，已有五路循迹传感器，必须兼容", [(OUTPUT, "循迹信号", "fact", 1, None, [])])
    d = web.workspace.detail(store,PROJECT)
    q, = d["questions"]
    assert not q["canDelegate"] and not q["choice"] and q["role"] == "fact"


def test_legacy_specific_parts_deferred_and_explicit_models_preserved(store):
    guided(store, "做一块 STM32 温湿度学习板，课程指定 AHT20", [
        ("主控型号有要求吗？", "主控", "choice", 1, "使用 STM32F103C8T6", ["使用 STM32F407VET6"]),
    ])
    d = web.workspace.detail(store,PROJECT)
    assert "AHT20" in d["goal"]
    assert not unprovided(str(d["questions"][0]["options"]),d["goal"])
    assert "具体型号" in d["questions"][0]["choice"]
