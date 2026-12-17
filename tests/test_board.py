"""Offline regression tests for board review. Example supply and shop values are synthetic."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError
from test_parts_workbench import (
    PROJECT_URL,
    scenario,
    store,  # noqa: F401 - pytest fixture used via request
)

from comm_board_agent.integrations import catalog, part_evidence
from comm_board_agent.requirements.electrical import Values, signal, solve_power
from comm_board_agent.requirements.pinplan import PinInput, allocate
from comm_board_agent.state import board, selection

CAR = ["模拟采集 × 5 路", "AB 编码器计数接口 × 2 组", "PWM × 2 路", "方向控制 × 2 路", "I²C × 1 组", "SWD"]
MCU = "STM32F103C8T6"


@pytest.mark.parametrize(
    "part,size,pin",
    [(MCU, 48, 10), ("STM32F103CBT6TR", 48, 10), ("STM32F103RBT6", 64, 14), ("STM32F103RCT6", 64, 14)],
)
def test_top_view_and_joint_routing(part, size, pin):
    p = allocate(PinInput(chip=part, locks={"ENC1_A": "PA0"}), CAR)
    assert len(p["pads"]) == size and p["pads"][pin - 1]["pin"] == "PA0"
    assert p["pads"][0]["pin"] == "VBAT"
    table = {r["id"]: r for r in p["assignments"]}
    assert len(table) == len({a["pin"] for a in table.values()}) == 15
    assert table["ENC1_B"]["pin"] == "PA1"
    assert len({table[x]["unit"] for x in ("ENC1_A", "ENC2_A", "PWM1")}) == 3
    assert all(not p["pads"][r["number"] - 1]["fixed"] for r in table.values())
    assert not {"PA13", "PA14", "PB2", "PA15", "PB3", "PB4"}.intersection(v["pin"] for v in table.values())
    assert "共用周期" in str(p["notes"])


@pytest.mark.parametrize(
    "patch",
    [
        {"locks": {"ADC1": "PA0", "ADC2": "PA0"}},
        {"reserve": ["PA13"]},
        {"locks": {"ADC1": "PA4"}, "reserve": ["PA4"]},
        {"locks": {"ADC1": "PB5"}},
        {"locks": {"ENC1_A": "PA0", "ENC1_B": "PA7"}},
        {"need": {"adc": 11}},
        {"need": {"encoder": 5}},
        {"need": {"uart": 4}},
        {"need": {"usb": 1, "can": 1}},
        {"need": {"pwm": 20}},
        {"locks": {"ADC30": "PA1"}},
    ],
)
def test_conflicts_do_not_give_partial_pinouts(patch):
    result = allocate(PinInput(chip=MCU, **patch), CAR)
    assert result["state"] == "fail" and not result["assignments"] and result["reason"]


def test_remap_only_when_debug_release_is_explicit():
    data = {"chip": MCU, "need": {"encoder": 1}, "locks": {"ENC1_A": "PA15"}}
    assert allocate(PinInput(**data), [])["state"] == "fail"
    result = allocate(PinInput(**data, swdOnly=True), [])
    assert [x["pin"] for x in result["assignments"]] == ["PA15", "PB3"]
    assert "AFIO" in str(result["notes"])
    assert allocate(PinInput(chip="STM32F103"), CAR)["profile"] is None
    assert allocate(PinInput(chip=MCU, need={"adc": 0}), ["ADC × 2 路", "未知外设"])["state"] == "pending"
    with pytest.raises(ValueError):
        allocate(PinInput(chip=MCU, need={"uart": -1}), [])


def power(**kw):
    return Values(
        **dict(
            {
                "voltage": 5,
                "low": 3,
                "high": 10,
                "current": 20,
                "peak": 50,
                "capacity": 250,
                "peakCapacity": 300,
            },
            **kw,
        )
    )


def test_current_conservation_heat_battery_and_simultaneous_peak():
    a = power(voltage=10, mah=1000, usable=80)
    b = power(
        upstream="a",
        mode="buck",
        efficiency=80,
        iq=1,
        current=100,
        peak=150,
        ambient=25,
        maxTemp=80,
        theta=60,
    )
    c = power(upstream="b", mode="ldo", iq=2, voltage=3.3, theta=100, ambient=30, maxTemp=100)
    r = solve_power({"a": a, "b": b, "c": c}, 20)
    assert r["b"]["current"] == 122 and r["b"]["peak"] == 202
    assert r["c"]["loss"] == pytest.approx(0.044) and r["c"]["junction"] == pytest.approx(34.4)
    assert r["a"]["current"] == pytest.approx(97.25) and r["a"]["peak"] == pytest.approx(177.25)
    assert r["a"]["hours"] == pytest.approx(800 / 97.25)
    assert r["a"]["currentFree"] == pytest.approx(102.75)
    assert r["a"]["state"] == "pass"
    r = solve_power({"a": a, "b": b, "c": c.model_copy(update={"maxTemp": 34})})
    assert r["c"]["state"] == "fail" and r["a"]["state"] == "pending"


def test_power_never_counts_unknown_as_zero():
    a = power(mah=500, usable=90)
    b = power(upstream="a", mode="buck", voltage=3.3, iq=0)
    r = solve_power({"a": a, "b": b})
    assert r["a"]["current"] is None and "hours" not in r["a"] and r["a"]["state"] == "pending"
    assert solve_power({"a": power(capacity=21)}, 20)["a"]["state"] == "fail"
    assert solve_power({"a": power(voltage=12)})["a"]["state"] == "fail"
    assert solve_power({"a": power(current=60)})["a"]["state"] == "fail"
    with pytest.raises(ValueError, match="环路"):
        solve_power({"a": power(upstream="b"), "b": b})
    with pytest.raises(ValueError, match="上级"):
        solve_power({"a": b})
    with pytest.raises(ValidationError):
        Values(efficiency=101)


def test_logic_margins_and_analog_limits():
    x = Values(voh=2.4, vih=2.64, vol=0.3, vil=0.8, maximum=3.3, limit=3.6)
    assert "0.24 V" in signal(x)["errors"][0]
    x = x.model_copy(update={"voh": 3})
    assert signal(x)["state"] == "pass" and signal(x, open_drain=True)["state"] == "pending"
    assert signal(x.model_copy(update={"pullup": 5}), open_drain=True)["state"] == "fail"
    assert signal(Values(minimum=0.2, maximum=4, low=0, high=3.3, limit=5), True)["state"] == "fail"
    assert signal(Values(minimum=0, maximum=3, low=0, high=3.3, limit=5), True)["state"] == "pending"
    assert signal(Values(minimum=0.1, maximum=3, low=0, high=3.3, limit=5), True)["state"] == "pass"


def goods(mid, age=0):
    item = {
        "code": "C123",
        "model": "EXAMPLE",
        "moq": 5,
        "step": 5,
        "stock": "充足",
        "unit": "个",
        "params": {},
        "tiers": [{"start": 1, "end": 9, "price": 2}, {"start": 10, "end": None, "price": 1.2}],
        "time": (datetime.now(UTC) - timedelta(seconds=age)).isoformat(),
    }
    return {"item": item, "key": mid + "/C123", "name": mid, "module": mid, "blocked": False}


def test_grouped_lots_and_partial_estimates():
    items = [goods("x"), goods("y")]
    cfg = board.Config(counts={"x/C123": 2}, extras={"y": 0.1}, inventory={"C123": 4}, budget=18)
    est = board.estimate(items, cfg, 5)
    (line,) = est["lines"]
    assert (line["need"], line["buy"], line["subtotal"]) == (11, 15, 18)
    assert est["over"] and est["per"] == 3.7 and est["extra"] == 0.5
    assert board.estimate(items, cfg, 1)["known"] == 0.1
    assert board.estimate([goods("x", 960)], cfg, 10)["missing"] == 1
    items[1]["item"]["tiers"] = []
    assert board.estimate(items[1:], cfg, 10)["lines"][0]["subtotal"] is None
    assert selection.quote(items[0]["item"], 7) is None


def test_bidirectional_bus_and_preferred_not_replaced():
    pkg = {
        "version": 1,
        "revision": "r",
        "modules": [
            {
                "id": "x",
                "name": "主控",
                "role": MCU,
                "resources": CAR,
                "connections": [{"source": "x", "target": "y", "kind": "bus", "label": "I²C", "detail": ""}],
            },
            {"id": "y", "name": "屏", "role": "", "resources": [], "connections": []},
        ],
    }
    item = goods("x")["item"]
    reports = [
        {
            "module": "x",
            "location": "onboard",
            "generated": item["time"],
            "recommendation": item["code"],
            "candidates": [{"item": item, "stale": False, "blockers": []}],
        }
    ]
    out = board.build(pkg, [], reports, board.Config())
    assert out["items"][0]["source"] == "预选" and out["unpriced"] == ["屏"]
    first, second = out["wires"]
    assert first["source"] == second["target"] and second["pull"]
    manual = {
        "module": "x",
        "location": "onboard",
        "state": "preferred",
        "code": "C999",
        "item": {**item, "code": "C999"},
    }
    assert board.chosen(pkg, [manual], reports)[0]["item"]["code"] == "C999"
    assert not board.chosen(pkg, [], [dict(reports[0], outdated=True)])
    with pytest.raises(ValueError, match="连接已变化"):
        board.build(pkg, [], reports, board.Config(values={"bad": {}}))


def test_review_version_stamp_and_no_side_effects(request, monkeypatch):
    workspace = request.getfixturevalue("store")
    c, d = scenario(workspace, monkeypatch)
    path = PROJECT_URL + "/board"
    args = {
        "stamp": d["stamp"],
        "version": 2,
        "config": {"lots": 10, "pins": {"chip": MCU, "need": {"adc": 2}}},
    }
    assert c.post(path, json=args).status_code == 409
    assert c.post(
        PROJECT_URL + "/architecture", json={"action": "approve", "version": 1, "stamp": d["stamp"]}
    ).is_success
    before = c.get(PROJECT_URL).json()
    args["stamp"] = before["stamp"]
    assert c.post(path, json=dict(args, version=1)).status_code == 409
    assert c.post(path, json=dict(args, config={"lots": 0})).status_code == 422
    preview = c.post(path, json=args)
    assert preview.is_success and preview.json()["stamp"] == before["stamp"]
    assert not c.get(PROJECT_URL).json()["boardConfig"]
    saved = c.post(path, json=dict(args, action="save"))
    assert saved.is_success and saved.json()["stamp"] != before["stamp"]
    after = c.get(PROJECT_URL).json()
    assert after["boardConfig"] == args["config"]
    for key in ("tokens", "parts", "preliminary", "selections"):
        assert after[key] == before[key]
    assert c.post(path, json=args).status_code == 409


def test_strategy_never_guesses_and_preserves_purchase_steps():
    item = catalog._part(
        {"productCode": "C123", "productModel": "EXAMPLE", "theRatio": 5, "minBuyNumber": 3}, "now"
    )
    assert item["step"] == 5 and item["moq"] == 5
    item.update(params={"静态电流(Iq)": "0.5mA"}, package="QFN(2×3mm)", days=3, lifecycle="Active")
    row = {"item": item}
    for strategy, expected in {
        "hand": 2,
        "contest": 3,
        "power": 500,
        "compact": 6,
        "reliable": -1,
        "domestic": None,
    }.items():
        assert selection.preference(row, strategy)[0] == expected
    assert selection.value_of("1.5A", "mA") == 1500


def test_passages_are_not_manufacturer_ratings():
    doc = {
        "pages": [{"page": 3, "text": "EXAMPLE\nRecommended operating conditions\nOutput current 1A"}],
        "file": "x",
        "time": "now",
        "digest": "a",
    }
    result = part_evidence.evidence({"brand": "test", "model": "EXAMPLE", "code": "C123"}, lambda *_: doc, {})
    assert result["passages"][0]["page"] == 3 and not result["facts"]


def test_replaced_sensor_cannot_reuse_approved_electrical_values():
    pkg = {
        "version": 1,
        "revision": "r",
        "modules": [
            {
                "id": "x",
                "name": "输入",
                "role": "",
                "resources": [],
                "connections": [
                    {"source": "x", "target": "y", "kind": "signal", "label": "数据", "detail": ""}
                ],
            },
            {"id": "y", "name": "屏", "role": "", "resources": [], "connections": []},
        ],
    }
    cfg = board.Config(
        values={
            "w0": {
                "signalType": "analog",
                "minimum": 0.2,
                "maximum": 2.8,
                "limit": 5,
                "low": 0.1,
                "high": 3.3,
            }
        }
    )
    initial = board.build(pkg, [], [], cfg)
    assert initial["wires"][0]["state"] == "pass"
    row = goods("x")
    saved = {"module": "x", "location": "onboard", "state": "preferred", "code": "C123", "item": row["item"]}
    wire = board.build(pkg, [saved], [], board.Config(**initial["config"]))["wires"][0]
    assert wire["recheck"] and wire["state"] == "pending"
    assert "器件已变化" in wire["missing"][0]


@pytest.mark.parametrize("part,expected", [("TPS62130RGTR", 3000), ("TPS62160DSGR", 1000)])
def test_power_candidate_current_is_not_an_unconditional_thermal_approval(part, expected):
    item = {"brand": "TI", "model": part, "params": {}}
    text = part[:8] + f"\nInput Voltage Range from 3 V to 17 V\nUp to {expected // 1000}-A Output Current"
    ref = part_evidence.extract(
        item, part_evidence.document(item), {"first": text, "time": "now", "digest": "demo"}
    )
    assert ref["facts"]["amps"]["value"] == expected
    checks = selection.check_parameters(item, [("amps", 1500, "test"), ("vin", 20, "test")], ref)
    assert checks[0]["status"] == ("fail" if expected < 1500 else "verified")
    assert checks[1]["status"] == "fail"


def test_stale_or_conflicting_recommendations_are_never_used_in_auto_cost():
    item = goods("x")["item"]
    pkg = {"modules": [{"id": "x", "name": "试验"}]}
    for obsolete, blocks in [(True, []), (False, ["参数冲突"])]:
        reports = [
            {
                "module": "x",
                "location": "onboard",
                "generated": item["time"],
                "recommendation": item["code"],
                "candidates": [{"item": item, "stale": obsolete, "blockers": blocks}],
            }
        ]
        assert not board.chosen(pkg, [], reports)
    cfg = board.Config(lots=3)
    line = board.estimate([goods("x")], cfg, 3)["lines"][0]
    assert line["nextQty"] == 10 and line["nextTotal"] == 12
