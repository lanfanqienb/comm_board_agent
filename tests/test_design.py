"""End-to-end review boundaries and synthetic electrical scenarios. No network required."""

import json
from datetime import UTC, datetime

import pytest
from test_parts_workbench import PROJECT_URL, scenario
from test_parts_workbench import store as store_fixture

store = store_fixture
from comm_board_agent import web
from comm_board_agent.integrations import library, part_evidence
from comm_board_agent.requirements.corners import Override, Port, ports, simulate
from comm_board_agent.requirements.pinplan import PinInput, allocate
from comm_board_agent.state import advisor, board, selection


def test_advisor_is_not_a_part_or_drawing_authority(store, monkeypatch):
    client, detail = scenario(store, monkeypatch)
    url = PROJECT_URL + "/design"

    def call(action, **kw):
        d = client.get(PROJECT_URL).json()
        return client.post(url, json=dict({"stamp": d["stamp"], "version": 2, "action": action}, **kw))

    assert call("inspect").status_code == 409
    assert client.post(
        PROJECT_URL + "/architecture", json={"action": "approve", "version": 1, "stamp": detail["stamp"]}
    ).is_success
    before = client.get(PROJECT_URL).json()
    assert call("inspect").json()["stamp"] == before["stamp"]
    assert call("plan", provider="api").status_code == 409
    out = {
        "modules": [
            {
                "id": "host",
                "terms": ["TEST1", "TEST1", "https://example.org", "TEST2"],
                "parts": [{"query": "R100", "role": "电阻", "qty": 2}],
            },
            {"id": "ghost", "terms": ["BAD"]},
        ]
    }

    def complete(pid, job, prompt, guide):
        assert job.provider == "codex" and "host" in prompt
        return {
            "output_text": json.dumps(out),
            "usage": {"input_tokens": 40, "output_tokens": 8},
            "model": "offline",
        }

    monkeypatch.setattr(web, "complete_readonly", complete)
    first = call("plan").json()
    assert list(first["plan"]["modules"]) == ["host"]
    assert first["plan"]["modules"]["host"]["terms"] == ["TEST1", "TEST2"]
    assert call("plan", stamp=before["stamp"]).status_code == 409
    after = client.get(PROJECT_URL).json()
    assert after["parts"] == before["parts"] and after["tokens"] == before["tokens"] + 48
    assert call("review").status_code == 409
    draft = call("inspect").json()
    assert not draft["confirmed"] and draft["blockers"] and len(draft["parts"]) == 1
    assert call("confirm", digest=draft["digest"]).status_code == 409
    assert call("save", digest=draft["digest"], settings={"nets": {"unknown": "VDD"}}).status_code == 409
    saved = call("save", digest=draft["digest"], settings={"notes": {"host": "已查看手册"}}).json()
    assert saved["settings"] == call("inspect").json()["settings"]
    assert call("confirm", digest=draft["digest"]).status_code == 409
    assert (
        call("save", digest=saved["digest"], settings={"cases": {"hot": {"fake": {"peak": -5}}}}).status_code
        == 409
    )
    out["modules"] = []
    assert call("plan").status_code == 409
    assert call("inspect").json()["plan"] == first["plan"]
    assert client.get(PROJECT_URL).json()["tokens"] == before["tokens"] + 96

    def unavailable(*_):
        raise RuntimeError("private provider details")

    monkeypatch.setattr(web, "complete_readonly", unavailable)
    failed = call("plan")
    assert failed.status_code == 409 and "private provider details" not in failed.text
    assert call("inspect").json()["plan"] == first["plan"]


@pytest.mark.parametrize(
    "code,stale,blocked,ok",
    [
        ("C42", False, False, True),
        ("C99", False, False, False),
        ("C42", True, False, False),
        ("C42", False, True, False),
    ],
)
def test_never_accept_invented_or_stale_choice(code, stale, blocked, ok):
    now = datetime.now(UTC).isoformat()
    reports = [
        {
            "generated": now,
            "module": "m",
            "candidates": [
                {
                    "status": "shortlist",
                    "item": {"code": "C42", "time": now},
                    "stale": stale,
                    "blockers": ["conflict"] if blocked else [],
                }
            ],
        }
    ]
    payload = json.dumps({"modules": [{"id": "m", "code": code}]})
    result = advisor.decode(payload, {"modules": [{"id": "m"}]}, reports, "review")
    assert bool(result["m"]["code"]) == ok


@pytest.mark.parametrize(
    "name,category,wrong",
    [
        ("编码电机", "霍尔开关", True),
        ("电池组", "电池管理", True),
        ("电机", "直流减速电机", False),
        ("电池包", "静电和浪涌保护(TVS/ESD)", True),
    ],
)
def test_components_do_not_count_as_assemblies(name, category, wrong):
    assert bool(selection.incompatible(name, "external", {"category": category})) == wrong
    assert not selection.incompatible(name, "onboard", {"category": category})


def test_car_supply_low_voltage_and_hot_corners_are_independent():
    rails = [
        {
            "kind": "power",
            "key": "bat",
            "values": {
                "voltage": 8,
                "low": 6,
                "high": 9,
                "current": 0,
                "peak": 2,
                "capacity": 900,
                "peakCapacity": 920,
                "mah": 1500,
                "usable": 80,
            },
        },
        {
            "kind": "power",
            "key": "logic",
            "values": {
                "upstream": "bat",
                "mode": "ldo",
                "voltage": 3.3,
                "low": 3,
                "high": 3.6,
                "current": 100,
                "peak": 200,
                "capacity": 260,
                "peakCapacity": 330,
                "theta": 60,
                "ambient": 25,
                "maxTemp": 100,
                "iq": 1,
            },
        },
    ]
    cases = {
        x["id"]: x
        for x in simulate(
            rails,
            {
                "low": {"bat": Override(voltage=5.9)},
                "hot": {"logic": Override(ambient=85)},
                "full": {"logic": Override(current=300, peak=300)},
            },
            0,
        )
    }
    assert cases["run"]["state"] == "pass" and cases["run"]["rails"][0]["current"] == 101
    assert cases["hot"]["failed"] == ["logic"] and cases["low"]["failed"] == ["bat"]
    assert cases["full"]["failed"] == ["logic"]
    assert cases["standby"]["state"] == "pending" and cases["start"]["rails"][0]["current"] == 203
    assert rails[0]["values"]["voltage"] == 8


def signal(k, name):
    return {"key": k, "kind": "bus", "label": name, "source": "host", "target": k, "detail": ""}


@pytest.mark.parametrize(
    "description,kinds",
    [
        ("STM32 最小系统", ["GPIO", "UART"]),
        ("USB 转 TTL", ["USB", "UART"]),
        ("USB 转四路 RS485", ["USB"] + ["RS-485"] * 4),
        ("温湿度显示", ["I²C", "SPI"]),
        ("小车", ["PWM", "ADC", "GPIO", "I²C", "CAN"]),
    ],
)
def test_interface_projects(description, kinds):
    wires = [signal("w" + str(i), s) for i, s in enumerate(kinds)]
    parsed = ports(wires + [signal("w0r", kinds[0])], {})
    assert [r["protocol"] for r in parsed] == kinds
    assert all(r["state"] == "pending" for r in parsed)


def test_display_and_sensor_share_bus_but_not_address():
    wires = [signal("a", "I2C"), signal("b", "IIC")]
    values = {
        "a": Port(bus="I2C1", selector="60", note="test"),
        "b": Port(bus="i2c1", selector="0x3c", note="test"),
    }
    assert all(r["state"] == "fail" for r in ports(wires, values))
    values["b"].selector = "0x3d"
    assert all(r["state"] == "pass" for r in ports(wires, values))
    values["a"].selector = "128"
    assert ports(wires, values)[0]["state"] == "fail"


def test_no_conflation_of_manufacturer_and_listing():
    e = {"source": "p", "target": "cpu", "label": "3.3 V", "kind": "power", "detail": ""}
    pkg = {
        "modules": [
            {"id": "p", "name": "供电", "connections": [e]},
            {"id": "cpu", "name": "主控", "connections": []},
        ]
    }
    item = {"code": "C123", "model": "TEST", "params": {"工作电压": "2V~3.8V"}}
    facts = {"voltage": {"value": [2, 3.6], "page": 5, "quote": "EXAMPLE"}}
    candidate = {
        "item": item,
        "stale": False,
        "blockers": [],
        "evidence": {"source": "原厂手册", "url": "", "digest": "1", "file": "synthetic", "facts": facts},
    }
    row = {"key": "cpu/C123", "module": "cpu", "item": item, "location": "onboard", "blocked": False}
    reports = [{"module": "cpu", "location": "onboard", "candidates": [candidate]}]
    w = board.template(pkg, [row], reports)[0]
    assert w["base"]["high"] == 3.6 and w["reference"]["page"] == 5
    reports[0]["outdated"] = True
    assert "reference" not in board.template(pkg, [row], reports)[0]


def test_drawing_always_closes_own_session_on_failure():
    class CLI:
        def __init__(self):
            self.calls = []

        def _read(self, *args):
            self.calls.append(args)
            if args[0] == "open":
                return {"ok": True, "value": {"sessionId": "own", "headless": True}}
            return {"ok": args[0] == "session"}

    cli = CLI()
    with pytest.raises(ValueError):
        library.lookup(["C1"], lambda _: None, cli)
    assert cli.calls[-1] == ("session", "close", "--session", "own", "--destroy")
    assert all("project" not in x for x in cli.calls)
    with pytest.raises(ValueError):
        library.lookup(["not code"], lambda _: None, cli)
    assert len(cli.calls) == 3


def test_stm32_pin_and_pad_crosscheck():
    item = {"code": "C1", "model": "STM32F103C8T6", "package": "LQFP-48"}
    pads = allocate(PinInput(chip=item["model"]), ["ADC"])["pads"]
    pins = [{"number": str(x["number"]), "name": x["pin"]} for x in pads]
    d = dict(
        item,
        pins=pins,
        pads=[{"number": x["number"]} for x in pins],
        device="d",
        symbol="s",
        footprint="f",
        library="l",
    )
    assert library.verify(item, [d], pads)["state"] == "pass"
    assert library.verify(item, [d, d], pads)["state"] == "pending"
    pins[9]["name"] = "PA1"
    assert library.verify(item, [d], pads)["state"] == "fail"
    d["pads"].pop()
    assert "缺焊盘" in str(library.verify(item, [d], pads))


def test_application_requires_figure_and_page(monkeypatch):
    url = part_evidence.TI + "drv8833.pdf"
    monkeypatch.setattr(
        part_evidence, "read_pages", lambda *_: {"pages": [{"text": "Figure 7. Parallel Mode"}]}
    )
    assert part_evidence.application(url, b"test")[0]["page"] == 12
    assert not part_evidence.application(part_evidence.TI + "tps62130.pdf", b"test")


def test_only_invalidate_affected_modules():
    from comm_board_agent.state.drawing import retained

    saved = {
        "scopes": {
            "notes": {"a": "old", "b": "same"},
            "wires": {"w0": "old", "w1": "same"},
            "parts": {"a/C1": "old", "b/C2": "same"},
        },
        "settings": {
            "notes": {"a": "1", "b": "2"},
            "ports": {"w0": {"protocol": "ADC"}},
            "nets": {"a/C1/0/2": "X", "b/C2/0/1": "Y"},
            "cases": {"full": {"w0": {"current": 50}, "w1": {"peak": 99}}},
        },
    }
    result = retained(saved, {"parts": {"b/C2": "same"}, "notes": {"b": "same"}, "wires": {"w1": "same"}})
    assert result.notes == {"b": "2"} and result.ports == {} and result.nets == {"b/C2/0/1": "Y"}
    assert list(result.cases["full"]) == ["w1"]


def test_two_pin_draft_and_conflicting_nets():
    from comm_board_agent.integrations.catalog import _part
    from comm_board_agent.state import drawing

    package = {
        "version": 1,
        "revision": "v1",
        "modules": [
            {"id": s, "role": "测试", "name": "部件" + s, "resources": [], "connections": []}
            for s in ("a", "b")
        ],
    }
    rows = []
    history = {"eda": {"geometry": []}}
    nets = {}
    for i, mid in enumerate(("a", "b")):
        code = "C" + str(123 + i)
        item = _part(
            {"productCode": code, "productModel": "TEST", "encapsulationModel": "TEST2"},
            datetime.now(UTC).isoformat(),
        )
        rows.append(
            {
                "module": mid,
                "code": code,
                "state": "preferred",
                "location": "onboard",
                "item": item,
                "citations": [{"judgment": "consistent"}],
            }
        )
        history["eda"]["geometry"].append(
            {
                "code": code,
                "model": "TEST",
                "package": "TEST2",
                "device": mid,
                "library": "1",
                "symbol": "1",
                "footprint": "2",
                "pins": [{"number": "1", "name": "VCC"}, {"number": "2", "name": "GND"}],
                "pads": [{"number": "1"}, {"number": "2"}],
            }
        )
        for n, net in enumerate(("PWR", "RET")):
            nets[f"{mid}/{code}/0/{n + 1}"] = net

    def draft():
        return drawing.build(package, rows, [], board.Config(), history)

    history["save"] = {
        "settings": {"nets": nets, "notes": {"a": "reviewed", "b": "reviewed"}},
        "basis": draft()["basis"],
    }
    ready = draft()
    assert not ready["blockers"] and not ready["confirmed"]
    history["confirm"] = {"digest": ready["digest"]}
    assert draft()["confirmed"]
    nets["a/C123/0/1"] = "RET"
    bad = draft()
    assert not bad["confirmed"] and "短接" in str(bad["blockers"])
