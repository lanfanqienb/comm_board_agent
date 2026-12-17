"""Regression tests for the boundary between previews and new local EDA projects."""

import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

import pytest
from test_parts_workbench import PROJECT_URL, scenario
from test_parts_workbench import store as store_fixture

from comm_board_agent.eda import writer
from comm_board_agent.requirements.pinplan import PinInput, allocate
from comm_board_agent.state import board, circuit, schematic

store = store_fixture


def geometry():
    out = []
    for code, names in [("C124375", ["1", "2"]), ("C21190", ["1", "2"]), ("C2286", ["A", "K"])]:
        model, pkg, _ = circuit.PARTS[code]
        out.append(
            {
                "code": code,
                "model": model,
                "name": model,
                "library": "lib",
                "device": "id",
                "footprint": "f",
                "symbol": "s",
                "package": pkg,
                "pins": [
                    {
                        "name": n,
                        "number": str(i + 1),
                        "x": -20 if code == "C124375" else (20 if (code == "C2286") == (i == 0) else -20),
                        "y": 5 - 10 * i if code == "C124375" else 0,
                        "side": "left",
                    }
                    for i, n in enumerate(names)
                ],
                "pads": [{"number": "1"}, {"number": "2"}],
            }
        )
    return out


def led():
    return circuit.compile_sheet({}, "led", geometry())


def netlist(d):
    return {
        "components": {
            p["ref"]: {
                "props": {
                    "Designator": p["ref"],
                    "Supplier Part": p["code"],
                    "Manufacturer Part": p["model"],
                    "Supplier Footprint": p["package"],
                },
                "pinInfoMap": {
                    n["number"]: {"number": n["number"], "net": n["net"], "name": n["name"]}
                    for n in p["pins"]
                },
            }
            for p in d["parts"]
        }
    }


def test_led_consistency_and_mirror():
    x = led()
    assert not x["errors"]
    assert x["nets"] == {"V3V3": ["J1.2", "R1.1"], "GND": ["J1.1", "D1.2"], "LED_A": ["R1.2", "D1.1"]}
    assert writer.compare(x["parts"], netlist(x)) == []
    assert len(x["lines"]) == 3


@pytest.mark.parametrize("bad", ["polarity", "pad", "move", "model", "duplicate", "edit"])
def test_bad_placement_stops_before_writing(tmp_path, bad):
    found = geometry()
    if bad == "polarity":
        found[2]["pins"][1]["name"] = "A"
    if bad == "pad":
        found[0]["pads"].pop()
    if bad == "move":
        found[1]["pins"][1]["x"] += 1
    if bad == "model":
        found[0]["model"] = "different"
    if bad == "duplicate":
        found.append(found[1])
    s = circuit.compile_sheet({}, "led", found, {"D1.1": "NC"} if bad == "edit" else None)
    assert s["errors"]
    with pytest.raises(ValueError):
        writer.write(tmp_path, s, print, object())
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "bad", ["missing", "extra", "cross", "code", "mpn", "package", "pin_name", "duplicate", "pins"]
)
def test_disagreeing_netlist(bad):
    x = led()
    actual = netlist(x)
    c = actual["components"]
    if bad == "missing":
        del c["R1"]
    if bad == "extra":
        c["D2"] = deepcopy(c["D1"])
        c["D2"]["props"]["Designator"] = "D2"
    if bad == "cross":
        c["D1"]["pinInfoMap"]["1"]["net"] = "GND"
    if bad == "code":
        c["R1"]["props"]["Supplier Part"] = "C123"
    if bad == "mpn":
        c["D1"]["props"]["Manufacturer Part"] = "KT-0603G"
    if bad == "duplicate":
        c["bad"] = c["D1"]
    if bad == "package":
        c["D1"]["props"]["Supplier Footprint"] = "1206"
    if bad == "pin_name":
        c["D1"]["pinInfoMap"]["1"]["name"] = "K"
    if bad == "pins":
        c["J1"]["pinInfoMap"].pop("1")
    assert writer.compare(x["parts"], actual)


class Editor:
    def __init__(self, fail=""):
        self.opened = []
        self.closed = []
        self.fail = fail
        self.paths = []
        self.hidden = []
        self.frames = []

    def _read(self, *args):
        def arg(k):
            return args[args.index(k) + 1]

        value = None
        if args[0] == "open":
            self.paths.append(Path(arg("--path")))
            self.hidden.append(arg("--headless") == "true")
            sid = "sid" + str(len(self.opened))
            self.opened.append(sid)
            value = {"sessionId": sid, "headless": self.hidden[-1], "path": arg("--path")}
        if args[0] == "format":
            value = {"ok": self.fail != "format", "summary": {}}
        if args[0] == "session":
            assert args[1] == "close" and ("--destroy" in args) == self.hidden[-1]
            self.closed.append(arg("--session"))
        if args[0] == "invoke":
            assert arg("--session") == self.opened[-1]
            program = arg("--code")
            data = json.loads(arg("--args"))
            if program == writer.OPEN:
                value = {"version": "4.1"}
            if program in (writer.PLACE, writer.SAVE, writer.CONNECT):
                assert data["show"] != self.hidden[-1]
                if data["show"]:
                    self.frames.append(program)
            if program == writer.PLACE:
                value = [
                    {"ref": p["ref"], "pins": [[n["number"], n["x"], n["y"]] for n in p["pins"]]}
                    for p in led()["parts"]
                    if any(d["designator"] == p["ref"] for d in data["items"])
                ]
                if self.fail == "place":
                    value[0]["pins"][0][2] += 1
            if program == writer.CONNECT:
                value = len(data["items"])
            if program == writer.SAVE:
                value = {"persisted": self.fail != "disk"}
            if program == writer.READ:
                if self.fail == "edit":
                    next(self.paths[0].parent.rglob("*.esch2")).write_text("user change", "utf8")
                assert len(self.closed) % 2 == 1 and arg("--session") not in self.closed
                value = {
                    "layout": {
                        "checkedCount": 3,
                        "overlaps": [] if self.fail != "layout" else ["bad"],
                        "uncheckedComponents": [],
                    },
                    "net": netlist(led()),
                    "drc": self.fail != "drc",
                }
            if program == writer.PREVIEW:
                value = "not a picture"
        return {"ok": True, "value": value}


@pytest.mark.parametrize("failure", ["", "format", "place", "disk", "drc", "layout"])
def test_two_sessions_and_nested_validation(tmp_path, failure):
    editor = Editor(failure)
    if failure in {"format", "place", "disk"}:
        with pytest.raises(ValueError):
            writer.write(tmp_path, led(), lambda x: None, editor)
        assert len(editor.opened) == int(failure != "format")
    else:
        result = writer.write(tmp_path, led(), lambda x: None, editor)
        assert bool(result["errors"]) == bool(failure)
        assert len(editor.opened) == 2
        assert result["fileDigest"] == writer.fingerprint(result["path"])
    assert editor.opened == editor.closed


def test_stale_preview_consent_and_duplicate(store, monkeypatch):
    client, d = scenario(store, monkeypatch)

    def call(action, **opts):
        req = {
            "stamp": client.get(PROJECT_URL).json()["stamp"],
            "version": 2,
            "mode": "led",
            "action": action,
        }
        return client.post(PROJECT_URL + "/design", json={**req, **opts})

    assert call("sheet").status_code == 409
    assert client.post(
        PROJECT_URL + "/architecture", json={"action": "approve", "version": 1, "stamp": d["stamp"]}
    ).is_success
    editor = Editor()
    monkeypatch.setattr(schematic.library, "lookup", lambda *a: geometry())
    from comm_board_agent import cli

    monkeypatch.setattr(cli, "_eda", lambda: editor)
    before = call("sheet").json()
    x = call("compile").json()
    assert x["sheet"] == led() and not editor.opened
    assert not call("sheet", mode="auto").json()["sheet"]
    assert call("create_local", digest=x["digest"]).status_code == 409
    args = {"consent": "new_local_draft", "digest": x["digest"]}
    assert call("create_local", **args, stamp=before["stamp"]).status_code == 409
    assert call("create_local", **{**args, "digest": "stale"}).status_code == 409
    assert not editor.opened
    saved = call("create_local", **args).json()["receipt"]
    assert call("create_local", **args).status_code == 409
    assert editor.opened == editor.closed and len(editor.opened) == 2
    first = Path(saved["path"])
    page = next(first.parent.rglob("*.esch2"))
    page.write_text("user changes", encoding="utf8")
    assert call("sheet").json()["receipt"]["errors"]
    assert call("create_local", **args, drawMode="invalid").status_code == 422
    second = call("create_local", **args, drawMode="live").json()["receipt"]
    assert second["drawMode"] == "live"
    assert editor.hidden == [True, True, False, True]
    assert saved["path"] != second["path"] and page.read_text("utf8") == "user changes"


def car():
    pins = allocate(PinInput(chip="STM32F103C8T6"), [])
    pinmap = {
        "PWM1": 29,
        "PWM2": 30,
        "GPIO1": 21,
        "GPIO2": 22,
        "I2C1_SCL": 42,
        "I2C1_SDA": 43,
        **{f"ADC{i + 1}": n for i, n in enumerate((12, 13, 14, 15, 18))},
        **dict(zip(["ENC1_A", "ENC1_B", "ENC2_A", "ENC2_B"], [10, 11, 16, 17])),
    }
    pins["assignments"] = [
        {"id": k, "number": v, "kind": "adc" if k.startswith("ADC") else "encoder"} for k, v in pinmap.items()
    ]
    return {
        "pins": pins,
        "devices": [
            {
                "ref": "U" + str(i + 1),
                "location": "onboard",
                "code": c,
                "model": circuit.PARTS[c][0],
                "package": circuit.PARTS[c][1],
                "name": "chip",
                "count": 1,
                "source": "预选",
                "pins": [],
            }
            for i, c in enumerate(("C8734", "C50506"))
        ],
    }


def test_car_wiring_and_reserved_conflict():
    report = car()
    x = circuit.blueprint(report, "auto")
    parts = {d["ref"]: d["links"] for d in x["parts"]}
    assert not x["errors"]
    assert parts["U1"]["25"] == parts["U2"]["8"] == "FAULT_N"
    assert parts["U1"]["26"] == parts["U2"]["1"] == "WAKE"
    assert parts["U1"]["42"] == "I2C1_SCL"
    assert all(parts["J8"][str(n + 2)] == f"ADC{n}" for n in range(1, 6))
    assert parts["U2"]["11"] == parts["C11"]["1"] == "VCP"
    assert parts["U2"]["12"] == parts["C11"]["2"] == "VM"
    assert parts["U2"]["17"] == "GND"
    report["pins"]["assignments"].append({"id": "CLK", "number": 25, "kind": "spi"})
    assert circuit.blueprint(report, "auto")["errors"]


def test_manual_board_mapping():
    report = car()
    report["devices"] = []
    geo = geometry()[1]
    for i in range(2):
        ref = "U1_" + str(i + 1)
        report["devices"].append(
            {
                "ref": ref,
                "location": "onboard",
                "code": geo["code"],
                "model": geo["model"],
                "package": geo["package"],
                "name": "R",
                "count": 1,
                "source": "已选用",
                "pins": [
                    {"ref": ref, "number": str(n), "net": net} for n, net in enumerate(["SIG", "GND"], 1)
                ],
            }
        )
    assert not circuit.compile_sheet(report, "manual", [geo])["errors"]
    report["devices"][0]["pins"][0]["net"] = ""
    assert circuit.compile_sheet(report, "manual", [geo])["errors"]


def test_purchase_rounding_and_exclusions():
    def candidate(n, code, verified, life):
        return {
            "status": "shortlist",
            "blockers": [],
            "pending": [],
            "verified": verified,
            "item": {
                "code": code,
                "model": code,
                "moq": 10,
                "step": 5,
                "stock": "充足",
                "lifecycle": life,
                "unit": "个",
                "time": datetime.now(UTC).isoformat(),
                "tiers": [{"start": 1, "end": None, "price": n}],
            },
        }

    candidates = [
        candidate(1, "C1", 2, ""),
        candidate(3, "C2", 5, ""),
        candidate(2, "C3", 3, "normal"),
        candidate(0.5, "C4", 7, "normal"),
    ]
    candidates[-1]["blockers"] = ["参数冲突"]
    row = {"module": "m", "location": "onboard", "candidates": candidates}
    result = schematic.strategies([row], 11)[0]
    assert (
        result["cost"]["total"] == 15
        and result["balanced"]["code"] == "C2"
        and result["reliable"]["code"] == "C3"
    )
    candidates[1]["item"]["unit"] = "盒"
    assert schematic.strategies([row], 11)[0]["cost"] is None
    assert schematic.strategies([dict(row, outdated=True)], 11) == []
    assert all(r["quote"] is None for r in schematic.bom(led(), {}, board.Config()))


def test_audit_uses_filtered_history(store, monkeypatch):
    from comm_board_agent.reporting.history import history_entries

    client, d = scenario(store, monkeypatch)
    url = PROJECT_URL + "/design"
    assert client.post(
        PROJECT_URL + "/architecture", json={"action": "approve", "version": 1, "stamp": d["stamp"]}
    ).is_success

    def call(action, **extra):
        return client.post(
            url,
            json={"version": 2, "stamp": client.get(PROJECT_URL).json()["stamp"], "action": action, **extra},
        )

    monkeypatch.setattr(schematic, "load_parts", lambda *a: [])
    sample = led()
    monkeypatch.setattr(schematic.circuit, "compile_sheet", lambda *a: {**sample, "mode": "auto"})
    draft = call("compile").json()
    from comm_board_agent import web

    def ask(*args):
        reply = {
            "checks": [
                {"module": "ghost", "issue": "ignore", "action": "no"},
                {"module": "host", "issue": "电源条件未知", "action": "核对电压"},
            ]
        }
        return {
            "output_text": json.dumps(reply),
            "usage": {"input_tokens": 23, "output_tokens": 4},
            "model": "test",
        }

    monkeypatch.setattr(web, "complete_readonly", ask)
    assert call("audit", provider="api", digest=draft["digest"]).status_code == 409
    before = client.get(PROJECT_URL).json()
    answer = call("audit", digest=draft["digest"]).json()
    assert len(answer["audit"]["checks"]) == 1
    after = client.get(PROJECT_URL).json()
    assert after["tokens"] == before["tokens"] + 27
    entry = history_entries(store, after["id"])[-1]
    assert entry["action"] == "audit" and "checks" not in entry
    assert "原理图复核" in str(after)
    assert answer["sheet"] == draft["sheet"] and not answer["receipt"]


@pytest.mark.parametrize("mode", ["demo", "live", "background"])
def test_drawing_modes_use_same_circuit_and_protect_visible_window(tmp_path, monkeypatch, mode):
    editor = Editor()
    pauses = []
    monkeypatch.setattr(writer.time, "sleep", pauses.append)
    result = writer.write(tmp_path, led(), lambda text: None, editor, draw_mode=mode)
    assert result["drawMode"] == mode and not result["errors"]
    assert editor.opened == editor.closed
    assert editor.hidden == [mode == "background", True]
    if mode == "background":
        assert editor.paths[0] == editor.paths[1]
        assert not editor.frames
    else:
        assert editor.paths[0] != editor.paths[1] and not editor.paths[1].exists()
        assert editor.frames == [writer.PLACE] * 3 + [writer.CONNECT] * 3 + [writer.SAVE]
        assert editor.paths[0].is_file()
    assert pauses == ([1.8] * 6 + [2.5] if mode == "demo" else [])


def test_reject_edit_while_verifying_visible_project(tmp_path):
    editor = Editor("edit")
    with pytest.raises(ValueError, match="回读期间工程有变动"):
        writer.write(tmp_path, led(), print, editor, draw_mode="live")
    assert editor.opened == editor.closed
    assert next(editor.paths[0].parent.rglob("*.esch2")).read_text("utf8") == "user change"


def test_early_failure_does_not_destroy_visible_window_or_retry_write(tmp_path):
    editor = Editor("place")
    with pytest.raises(ValueError, match="引脚位置"):
        writer.write(tmp_path, led(), print, editor, draw_mode="live")
    assert editor.opened == editor.closed
    assert editor.hidden == [False] and editor.frames == [writer.PLACE]
    with pytest.raises(ValueError, match="绘图方式"):
        writer.write(tmp_path, led(), print, editor, draw_mode="unknown")
    assert editor.hidden == [False]
