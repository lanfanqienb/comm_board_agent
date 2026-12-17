"""Multi-page regressions with synthetic geometry. No live project, user data or services."""

import io
import json
import zipfile

import pytest
from test_parts_workbench import PROJECT_URL, scenario
from test_parts_workbench import store as store_fixture
from test_schematic import car, netlist

from comm_board_agent.eda import writer
from comm_board_agent.requirements.pinplan import PADS, PinInput, allocate
from comm_board_agent.state import circuit, draft_review, fragments, schematic

store = store_fixture


def geometry(report, mode):
    rows = circuit.blueprint(report, mode)["parts"]
    found = {}
    for item in rows:
        code = item["code"]
        names = fragments.PIN_NAMES.get(code, list(item["links"]))
        if code == "C8734":
            names = PADS[48]
        if code == "C5269943":
            names = PADS[100]
        if code == "C50506":
            names = [
                "NSLEEP",
                "AOUT1",
                "AISEN",
                "AOUT2",
                "BOUT2",
                "BISEN",
                "BOUT1",
                "NFAULT",
                "BIN1",
                "BIN2",
                "VCP",
                "VM",
                "GND",
                "VINT",
                "AIN2",
                "AIN1",
                "GND",
            ]
        pins = [
            {"number": str(i + 1), "name": name, "x": -20, "y": i * 3, "side": "left"}
            for i, name in enumerate(names)
        ]
        found[code] = {
            "code": code,
            "model": item["model"],
            "name": item["model"],
            "library": "test",
            "device": "unit",
            "symbol": "sym",
            "footprint": "fp",
            "package": item["package"],
            "pins": pins,
            "pads": pins,
        }
    return list(found.values())


def project():
    a = car()
    a.update(
        names={"cpu": "主控", "drv": "双路电机驱动"},
        parts={},
        digest="approved",
        confirmed=False,
        blockers=[
            {"module": "", "tab": "eda", "text": "尚未建立器件级连接"},
            {"module": "drv", "tab": "plan", "text": "候选尚未由用户选用"},
        ],
    )
    lib = geometry(a, "auto")
    for d, mid in zip(a["devices"], ["cpu", "drv"], strict=True):
        d.update(key=mid, module=mid)
        d["pins"] = [
            dict(p, ref=d["ref"], key=mid + "." + p["number"], net="")
            for p in next(i for i in lib if i["code"] == d["code"])["pins"]
        ]
        a["blockers"].append(
            {
                "module": mid,
                "text": d["model"] + " 有引脚未分配，未接请标 NC",
                "tab": "eda",
                "target": "part-" + mid,
            }
        )
    return a


def build(a):
    return circuit.compile_sheet(a, "auto", geometry(a, "auto"))


def test_f407_multiplex_and_debug_guard():
    r = allocate(
        PinInput(
            chip="STM32F407VET6TR", need={"pwm": 12, "uart": 1, "can": 1, "spi": 1, "gpio": 3, "adc": 2}
        ),
        [],
    )
    assert len(r["pads"]) == 100 and r["pads"][48]["pin"] == "VCAP1"
    assert len({a["number"] for a in r["assignments"]}) == 24
    assert {p["pin"] for p in r["assignments"]}.isdisjoint({"PA13", "PA14", "PH0", "PH1", "PB2"})
    assert (
        allocate(PinInput(chip="STM32F407VET6", need={"gpio": 1}, locks={"GPIO1": "PA13"}), [])["state"]
        == "fail"
    )


@pytest.mark.parametrize(("mode", "count", "pages"), [("f407", 18, 1), ("climate", 18, 2), ("ttl", 5, 1)])
def test_sample_modes_do_not_inherit_project(mode, count, pages):
    lib = geometry({}, mode)
    sheet = circuit.compile_sheet(project(), mode, lib)
    assert not sheet["errors"] and len(sheet["parts"]) == count and len(sheet["pages"]) == pages
    assert not draft_review.audit(project(), sheet, None)["blocks"]
    if mode == "f407":
        assert set(sheet["nets"]["VCAP1"]) == {"U1.49", "C15.1"}
        lib[0]["pins"][0]["name"] = "wrong"
        assert circuit.compile_sheet({}, mode, lib)["errors"]
    if mode == "ttl":
        assert set(sheet["nets"]["V3V3"]) == {"J1.1", "U1.4", "U1.16", "C1.1"}
    if mode == "climate":
        assert sheet["crossings"]["I2C1_SDA"] == [1, 2]


def test_readback_is_scoped_not_authorisation():
    a = project()
    s = build(a)
    assert not s["errors"]
    r = {
        "fileDigest": "test",
        "pins": sum(len(d["pins"]) for d in s["parts"]),
        "count": len(s["parts"]),
        "nets": len(s["nets"]),
        "drc": True,
    }
    data = draft_review.audit(a, s, r)
    assert len(data["resolved"]) == 3 and data["blocks"] == a["blockers"][1:2]
    assert not any(x["approved"] for x in data["ledger"].values())
    for broken in (
        None,
        dict(r, errors=["changed"]),
        dict(r, drc=False),
        dict(r, pins=0),
        dict(r, overlaps=1),
    ):
        assert draft_review.audit(a, s, broken)["blocks"] == a["blockers"]
    a["devices"][0]["pins"][0]["net"] = "GND"
    assert len(draft_review.audit(a, s, r)["resolved"]) == 1
    assert build(a)["errors"]


def test_verified_overlay_never_reuses_edited_or_outdated_drawing(tmp_path):
    report = project()
    basis, _, _ = schematic.restore(report, {}, "auto")
    sheet = build(report)
    path, pages = writer.initialize(tmp_path, sheet["pages"])
    receipt = {
        "path": str(path),
        "fileDigest": writer.fingerprint(path),
        "pins": sum(len(d["pins"]) for d in sheet["parts"]),
        "count": len(sheet["parts"]),
        "nets": len(sheet["nets"]),
        "drc": True,
    }
    version = {"basis": basis, "digest": sheet["digest"]}
    history = {
        "compile": dict(version, geometry=geometry(report, "auto")),
        "create_local": dict(version, result=receipt),
    }
    overlay = schematic.verified_overlay(None, "p", report, history)
    assert len(overlay["hints"]) == 65 and len(overlay["resolved"]) == 3
    assert all(not pin["net"] for d in report["devices"] for pin in d["pins"])
    assert not schematic.verified_overlay(None, "p", dict(report, confirmed=True), history)
    pages[0][0].write_text("Edited", encoding="utf8")
    assert not schematic.verified_overlay(None, "p", report, history)


def test_multipage_and_hardware_guards(tmp_path):
    a = project()
    a["draftOptions"] = ["filters", "power", "test"]
    s = build(a)
    assert not s["errors"] and len(s["pages"]) == 4
    assert s["crossings"]["VM"] == [1, 3]
    assert len(s["nets"]["ADC1"]) == 3
    actual = netlist(s)
    assert writer.compare(s["parts"], actual) == []
    actual["components"]["U2"]["pinInfoMap"]["12"]["net"] = "VM_P3"
    assert writer.compare(s["parts"], actual)
    path, pages = writer.initialize(tmp_path, s["pages"])
    assert len(json.loads(path.read_text("utf8"))["profile"]["sheets"]) == 4
    fingerprint = writer.fingerprint(path)
    pages[-1][0].write_text("external edit", encoding="utf8")
    assert writer.fingerprint(path) != fingerprint
    s["parts"] = [d for d in s["parts"] if d["ref"] != "C20"]
    diode = next(d for d in s["parts"] if d["ref"] == "D1")
    for pin in diode["pins"]:
        pin["net"] = "VM" if pin["net"] == "BAT_IN" else "BAT_IN"
    fragments.validate(s)
    assert "缺少必要外围" in str(s["errors"]) and "极性错误" in str(s["errors"])


def test_bound_preview_export(tmp_path):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("../../SCH_2-P2_2026.png", b"\x89PNG\r\n\x1a\n")
        archive.writestr("SCH_1-P1_2026.png", b"garbage")
    rows = [{}, {}]
    writer.previews(tmp_path, stream.getvalue(), rows)
    assert [x.name for x in tmp_path.iterdir()] == ["P2.png"] and rows[1]["preview"]


@pytest.mark.parametrize(
    "text", ["不加调试串口", "去掉滤波", "保留原有GPIO", "预留4路GPIO", "换成其他主控", ""]
)
def test_ambiguous_change_is_rejected(text):
    with pytest.raises(ValueError):
        draft_review.propose(build(project()), text)


def test_revision_bound_changes(store, monkeypatch):
    client, detail = scenario(store, monkeypatch)
    assert client.post(
        PROJECT_URL + "/architecture", json={"action": "approve", "version": 1, "stamp": detail["stamp"]}
    ).is_success
    report = project()
    lib = geometry(dict(report, draftOptions=["power", "filters", "gpio", "test"]), "auto") + geometry(
        report, "auto"
    )
    monkeypatch.setattr(schematic.drawing, "build", lambda *args: dict(report))
    monkeypatch.setattr(
        schematic.library,
        "lookup",
        lambda codes, progress: list({d["code"]: d for d in lib if d["code"] in codes}.values()),
    )

    def call(action, **args):
        return client.post(
            PROJECT_URL + "/design",
            json={"version": 2, "stamp": client.get(PROJECT_URL).json()["stamp"], "action": action, **args},
        )

    d = call("compile").json()
    assert d["sheet"] and not d["sheet"]["errors"]
    args = {"digest": d["digest"], "request": "增加2S降压、滤波、PWM测试点"}
    proposal = call("propose", **args).json()
    assert proposal["stamp"] == d["stamp"] and not proposal["proposal"]["errors"]
    assert call("apply_change", token="stale", **args).status_code == 409
    applied = call("apply_change", token=proposal["proposal"]["token"], **args).json()
    assert applied["undo"] and applied["digest"] != d["digest"] and not applied["receipt"]
    assert call("sheet").json()["digest"] == applied["digest"]
    assert call("undo_change", digest=d["digest"]).status_code == 409
    restored = call("undo_change", digest=applied["digest"]).json()
    assert restored["digest"] == d["digest"] and not restored["undo"]
    report["digest"] = "changed"
    assert call("sheet").json()["stale"]


def test_display_and_cost_proposals_do_not_change_selected_chips():
    report = project()
    orig = build(report)
    options = draft_review.propose(orig, "换成 SPI 屏，试用便宜的 100 nF")
    assert options == ["alt", "spi"]
    new = build(dict(report, draftOptions=options))
    assert not new["errors"]
    assert {"DISP_MOSI", "DISP_CS", "DISP_RST"} <= new["nets"].keys()
    assert new["nets"]["I2C1_SDA"] == orig["nets"]["I2C1_SDA"]
    assert any(d["code"] == "C15725" for d in new["parts"])
    assert [x["code"] for x in orig["parts"] if x["ref"].startswith("U")] == [
        x["code"] for x in new["parts"] if x["ref"].startswith("U")
    ]
    assert "待核对" in "".join(new["notes"])
    for text in ["不增加 SPI", "不预留串口", "改回 GPIO", "预留四路 GPIO"]:
        with pytest.raises(ValueError):
            draft_review.propose(orig, text)


def test_uart_requires_an_available_tx_rx_pair():
    assert "整组调试串口" in str(build(dict(project(), draftOptions=["uart"]))["errors"])
    available = fragments.example("f407")
    compiled = build(dict(available, draftOptions=["uart"]))
    assert not compiled["errors"]
    assert len(compiled["nets"]["DBG_TX"]) == len(compiled["nets"]["DBG_RX"]) == 2
    assert len(draft_review.proposed_pins(compiled)) == 2
