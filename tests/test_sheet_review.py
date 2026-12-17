"""Counterexamples for independent engineering checks. No GUI, network or credentials."""

from copy import deepcopy

import pytest
from test_draft_pages import build, geometry, project

from comm_board_agent.integrations import design_sources
from comm_board_agent.state import (
    circuit,
    draft_review,
    electrical_review,
    fragments,
    layout,
    synthesis,
)


@pytest.mark.parametrize("key", ["pull/150/300/0.4/3", "rc/1500", "sense/5/3.1", "light/1.6/3"])
def test_change_preserves_user_choice_and_can_be_reproduced(key):
    a = project()
    orig = build(a)
    opts = draft_review.propose(orig, "试算/" + key)
    a["draftOptions"] = opts
    lib = geometry(a, "auto")
    for d in lib:
        if d["code"] == "C2286":
            for pin in d["pins"]:
                pin["name"] = "A" if pin["number"] == "1" else "K"
    new = circuit.compile_sheet(a, "auto", lib)
    assert not new["errors"] and new["calculations"][0]["formula"]
    assert new["digest"] != orig["digest"]
    assert new == circuit.compile_sheet(a, "auto", lib)
    assert not electrical_review.check(new)["conflicts"]
    changes = draft_review.changes(orig, new)["rows"]
    assert changes
    if key.startswith("pull/"):
        row = next(item for item in changes if item["ref"] == "R5")
        assert "4.7 kΩ" in row["before"] and "1 kΩ" in row["after"]
    if key.startswith("light/"):
        diode = next(item for item in new["parts"] if item["ref"] == "D80")
        for pin in diode["pins"]:
            pin["net"] = "GND" if pin["number"] == "1" else "LED_PWR"
        assert "LED" in {x["rule"] for x in electrical_review.check(new)["findings"]}
    assert "draftOptions" not in project()


@pytest.mark.parametrize(
    "key",
    [
        "pull/0/200/0.4/3",
        "rc/NaN",
        "light/3.3/2",
        "rc/1",
        "sense/5/4",
        "pull/500/30/0.4/3",
        "light/1.6/0.0001",
        "unknown/2",
        "sense/2/3",
    ],
)
def test_no_invention(key):
    with pytest.raises(ValueError):
        synthesis.plan(key)


def test_branch_and_pull_selection():
    assert synthesis.plan("pull/150/300/0.4/3")["codes"] == ["C21190"]
    s = build(dict(project(), draftOptions=["test", "filters"]))
    assert synthesis.update(s, "sense/5/3") == ["sense/5/3", "test"]
    assert "上臂" in synthesis.plan("sense/5/3")["detail"]
    assert "1591" in synthesis.plan("rc/1500")["detail"]


def test_bus_repair_is_additive_and_reviewed_once():
    a = project()
    dev = a["devices"][0]
    from comm_board_agent.state.circuit import PARTS

    model, pkg, _ = PARTS["C124378"]

    def device(ref):
        return dict(
            dev,
            ref=ref,
            code="C124378",
            model=model,
            package=pkg,
            name=model,
            pins=[
                {"ref": ref, "number": str(j), "net": n}
                for j, n in enumerate(["V3V3", "GND", "I2C1_SCL", "I2C1_SDA"], 1)
            ],
        )

    a["devices"] = [device("J1"), device("J2")]
    orig = build(a)
    assert not orig["errors"] and len(electrical_review.check(orig)["missingPulls"]) == 2
    updated = build(dict(a, draftOptions=draft_review.propose(orig, "试算/pull/150/300/0.4/3")))
    assert not updated["errors"]
    assert not electrical_review.check(updated)["missingPulls"]
    diff = draft_review.changes(orig, updated)
    assert {row["ref"] for row in diff["rows"]} == {"R501", "R502"}
    assert len(updated["pages"]) == 2
    assert all(not row["before"] for row in diff["rows"])


@pytest.mark.parametrize(
    "ref,n,net,rule",
    [
        ("U2", "1", "VM", "WAKE"),
        ("U2", "2", "M1B", "DRIVERS"),
        ("U2", "2", "GND", "OUTPUT_RAIL"),
        ("U2", "11", "VM", "MOTOR_RAIL"),
        ("C9", "1", "GND", "MOTOR_CAP"),
        ("R5", "1", "VM", "PULL_RAIL"),
        ("U90", "5", "BST", "BUCK_PINS"),
        ("U90", "1", "VM", "BUCK_FB"),
        ("R1", "2", "VM", "BOOT"),
        ("C1", "2", "V3V3", "DECOUPLE"),
        ("D1", "2", "VM", "POLARITY"),
        ("C21", "1", "GND", "BUCK"),
        ("R5", "2", "GND", "PULL"),
        ("U1", "1", "5V", "MCU_SUPPLY"),
    ],
)
def test_fault_injection(ref, n, net, rule):
    s = build(dict(project(), draftOptions=["power", "filters"]))
    d = next(x for x in s["parts"] if x["ref"] == ref)
    next(x for x in d["pins"] if x["number"] == n)["net"] = net
    assert rule in {x["rule"] for x in electrical_review.check(s)["findings"]}


def test_label_and_crossing_detection():
    p = {
        "parts": [],
        "lines": [{"line": [[0, 0], [20, 0]], "net": "A"}, {"line": [[8, 10], [8, -10]], "net": "B"}],
        "pages": [{"captions": [{"x": 0, "y": 0, "text": "被遮挡"}]}],
    }
    assert len(layout.measure(p, 1)["warnings"]) == 2
    p["lines"].pop()
    p["pages"][0]["captions"][0]["y"] = 35
    assert not layout.measure(p, 1)["warnings"]


def test_reject_other_buck_and_changed_page():
    row = "AP63203 Output Voltage (V) L (µH) C1 (µF) C2 (µF) C3 (nF) 3.3 3.9 10 2 x 22 100 Table 2. Recommended Component Selections for AP63203"
    assert design_sources.parse("buck", row)
    assert not design_sources.parse("buck", row.replace("AP63203", "AP63201"))
    assert not design_sources.parse("buck", row.replace("3.9", "6.8"))
    with pytest.raises(ValueError):
        design_sources.download("https://example.org/other.pdf")


def test_lost_network_and_multiplex_fail():
    a = fragments.example("f407")
    s = build(a)
    assert not s["errors"]
    modified = deepcopy(s)
    modified["nets"]["VCAP1"].append("J1.1")
    assert electrical_review.check(modified)["conflicts"]
    assert s["nets"]["VCAP1"] != modified["nets"]["VCAP1"]


@pytest.mark.parametrize("other", ["VM", "GND", "UNKNOWN"])
def test_unverified_bias_cannot_be_repaired_blindly(other):
    rows = [
        {"ref": "J1", "links": {"1": "I2C1_SDA", "2": "I2C1_SCL", "3": "V3V3"}, "code": "C124378"},
        {"ref": "R8", "links": {"1": "I2C1_SDA", "2": other}, "code": "C25900"},
    ]
    initial = deepcopy(rows)
    errors = []
    synthesis.repair_bus(
        rows, lambda *args: pytest.fail("unexpected repair"), "pull/150/300/0.4/3", [], [], errors
    )
    assert errors and rows == initial


def test_unavailable_manual_does_not_mark_other_pages_verified(monkeypatch):
    calls = []

    def download(url):
        calls.append(url)
        if url == design_sources.DOCS["motor"][2]:
            return b"stub"
        raise OSError("unavailable")

    monkeypatch.setattr(design_sources, "download", download)
    monkeypatch.setattr(
        design_sources,
        "read_pages",
        lambda pdf, a, b: {
            "pages": [
                {
                    "text": "DRV8833 0 1 L H Reverse 1 0 H L Forward"
                    if a == design_sources.DOCS["motor"][1]
                    else ""
                }
            ]
        },
    )
    s = {"parts": [{"code": "C50506"}, {"code": "C8734"}], "nets": []}
    results = design_sources.fetch(s, lambda _: None)
    assert [r["key"] for r in results if r["checked"]] == ["motor"]
    assert len(calls) == 2
    assert all("time" in r and "result" in r for r in results)
    assert "sha256" not in next(r for r in results if r["key"] == "cpu")


def test_simultaneous_start_is_reviewed_with_incomplete_supply(monkeypatch):
    from comm_board_agent.state import board, drawing

    package = {
        "version": 1,
        "revision": "v1",
        "modules": [{"id": "a", "role": "测试", "name": "部件", "resources": [], "connections": []}],
    }
    case = {"id": "start", "title": "同时启动", "state": "pending", "rails": [{}], "failed": []}
    monkeypatch.setattr(drawing.corners, "simulate", lambda *args: [case])
    d = drawing.build(package, [], [], board.Config(), {})
    assert any(x["text"] == "同时启动工况数据不完整" for x in d["blockers"])
