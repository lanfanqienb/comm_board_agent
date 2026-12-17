"""Offline regression for reusable calculators, attachments and reports."""
from io import BytesIO

import pytest
from pypdf import PdfWriter

from comm_board_agent import web
from comm_board_agent.requirements.budgets import calculate
from test_web_workspace import PROJECT_URL, PROJECT, browser, propose, store


def test_power_optimistic_limit_vs_effective():
    x = dict(input_voltage_v="5000 mV", input_current_budget_ma="0.3 A",
             target_power_voltage_v="3.3 V", target_power_current_ma="200 mA")
    result = calculate("power", x)
    assert result["rows"][-1] == ["理想余量", "840 mW"]
    assert result["verdict"] == "实际余量待核实"
    assert calculate("power", dict(x, efficiency="80 %", self="0.7 W"))["rows"][-1][1] == "-25 mW"
    assert calculate("power", dict(x, target_power_current_ma="1 A"))["verdict"] == "供电不足"
    assert calculate("power", dict(x, efficiency="40 %"))["verdict"] == "供电不足"


def test_duty_storage_bandwidth_and_limits():
    x = dict(capacity="2 Ah", current="2000 µA", days="30 天")
    assert "上限" in calculate("battery", x)["verdict"]
    assert calculate("battery", dict(x, usable="60 %"))["verdict"] == "续航不足"
    y = dict(days="30", interval="1 分钟", size="16 B", memory="0.5 MiB")
    r = calculate("storage", y)
    assert r["rows"][:2] == [["记录数量", "43200 组"], ["最低数据空间", "691200 B"]]
    assert r["verdict"] == "空间不足"
    assert calculate("storage", dict(y, days="1 小时", interval="7 秒"))["rows"][0][1] == "515 组"
    r = calculate("serial", dict(default_baud_rate="115.2 kbps", bits="10", size="12 B", interval="1 ms"))
    assert r["rows"][0][1] == "11520 B/s" and r["verdict"] == "超过理论上限"
    assert calculate("pins", dict(gpio="17", reserved="0", used="18"))["verdict"] == "引脚不足"
    thermal = calculate("thermal", dict(ambient="-10", loss="2", resistance="50", limit="80"))
    assert thermal["verdict"] == "估算超温" and thermal["rows"][1][1] == "90 °C"


@pytest.mark.parametrize("value", ["-1", "0", "1e9999", "2 V", "3.3.3", "NaN", "inf", "1" * 100])
def test_bad_input(value):
    with pytest.raises(ValueError):
        calculate("storage", dict(days="30", interval=value, size="1"))
    with pytest.raises(ValueError):
        calculate("battery", dict(capacity="100", current="2", usable="101"))
    with pytest.raises(ValueError):
        calculate("pins", dict(gpio="20", used="1.3", reserved="0"))


def test_logger_prefill_exact_only(store):
    propose(store, "温度记录器，采样周期 10 秒，连续记录 30 天，每组数据大小 16 B，电池容量 1 Ah？",
            [("采样周期", "10", "秒"), ("运行时间", "30", "天"), ("每组数据大小", "16", "B"), ("电池容量", "1", "Ah")])
    with browser(store) as c:
        data = c.get(PROJECT_URL).json()
        specs = {t["kind"]: t for t in data["engineering"]["tools"]}
        assert specs["storage"]["auto"]["rows"][0][1] == "259200 组"
        assert "capacity" not in specs["battery"]["values"]
        assert not specs["power"]["values"]


def test_estimates_are_revision_bound_and_never_approval(store):
    propose(store, "温度记录器，采样周期 10 秒", [("采样周期", "10", "秒")])
    with browser(store) as c:
        def get():
            return c.get(PROJECT_URL).json()

        d = get()
        body = dict(kind="storage", values=dict(days="30", interval="1 分钟", size="16"),
                    stamp=d["stamp"], revision=d["revisionId"])
        path = PROJECT_URL + "/estimate"
        assert c.post(path, json=body).is_success
        assert get()["stamp"] == d["stamp"]
        save = path + "?save=true"
        assert c.post(save, json=dict(body, revision="foreign")).status_code == 409
        assert c.post(save, json=body).is_success
        assert c.post(save, json=body).status_code == 409
        new = get()
        assert new["versions"] == d["versions"] and not new["confirmed"] and not new["designReady"]
        assert new["tokens"] == d["tokens"]
        assert len(new["engineering"]["saved"]) == 1
        report = c.post(PROJECT_URL + "/report/md", json=dict(stamp=new["stamp"])).json()["content"]
        assert "691200 B" in report and "手工试算" in report
        assert c.post(save, json=dict(body, stamp=new["stamp"], remove=True)).is_success
        assert not get()["engineering"]["saved"]
        assert c.post(save, json=dict(body, stamp=get()["stamp"])).is_success
        previous = web.RequirementsService(store, PROJECT).read_requirement_state(PROJECT)
        propose(store, "采样周期 20 秒", [("采样周期", "20", "秒")], previous=previous)
        after = get()
        assert not after["engineering"]["saved"]
        historic = c.post(PROJECT_URL+"/version", json=dict(stamp=after["stamp"], revision=d["revisionId"]))
        assert "691200 B" in historic.json()["html"]


def test_local_pdf_limits_and_no_writes(store):
    pdf = PdfWriter()
    pdf.add_blank_page(90, 120)
    stream = BytesIO()
    pdf.write(stream)
    with browser(store) as c:
        def read(data, query=""):
            return c.post("/api/pdf-pages"+query, content=data, headers={"Content-Type": "application/pdf"})

        assert read(b"not a PDF").status_code == 409
        assert read(stream.getvalue(), "?first=1&last=9").status_code == 409
        assert read(stream.getvalue(), "?first=2").status_code == 409
        assert read(stream.getvalue()).json() == {"total": 1, "pages": [{"text": "", "page": 1, "truncated": False}]}
        assert not store.list_projects()


def test_pdf_export_uses_escaped_report_without_mutation(store, monkeypatch):
    from comm_board_agent.reporting import pdf
    from pathlib import Path
    propose(store, "温度记录器 <b>名称</b>")
    def fake_print(html):
        assert "&lt;b&gt;" in html and "@page" in html
        return b"%PDF-report"
    monkeypatch.setattr(pdf, "print_report", fake_print)
    with browser(store) as c:
        data = c.get(PROJECT_URL).json()
        result = c.post(PROJECT_URL+"/report/pdf", json=dict(stamp=data["stamp"])).json()
        assert result["name"].endswith(".pdf") and Path(result["path"]).read_bytes() == b"%PDF-report"
        assert c.get(PROJECT_URL).json()["stamp"] == data["stamp"]
