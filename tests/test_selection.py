"""All external lookups are replaced with small, offline observations."""
from decimal import Decimal

import pytest

from comm_board_agent.integrations import catalog, part_evidence as evidence
from comm_board_agent.state import selection as s
from test_parts_workbench import PROJECT_URL, fake, scenario, store


def request(**changes):
    return s.Request(**dict(dict(stamp="start", version=2, module="host"), **changes))


def module(**changes):
    return dict(dict(name="主控", role="STM32F103 采集", resources=[], id="host",
                     connections=[dict(kind="power", label="电源", target="host", detail="使用 3.3V 供电")],
                     checks=["检查复用"], requirementIds=[]), **changes)


def part(**changes):
    return dict(dict(model="STM32F103C8T6", brand="ST(意法半导体)", code="C1", stock="有货",
                     lifecycle="", moq=1, unit="个", tiers=[dict(start=10, end=None, price=0.1)],
                     params={"工作电压": "2V~3.6V", "CPU最大主频": "72MHz", "I/O数量": "37",
                             "程序存储容量": "64KB"}), **changes)


def manual(**changes):
    return dict(dict(first="DS5319 Rev 20 STM32F103C8 STM32F103CB 72 MHz maximum frequency "
                           "2.0 to 3.6 V application supply and I/Os",
                     other="STM32F103Tx STM32F103Cx STM32F103Rx STM32F103Vx\nGPIOs 26 37 51 80\n",
                     ordering="Ordering information\nFlash memory size\n8 = 64 Kbytes of Flash memory\n"
                              "B = 128 Kbytes of Flash memory", order_page=104, time="today", digest="abc"), **changes)


def test_incoming_power_only_and_no_guessed_limits():
    m = module()
    m["connections"].append(dict(kind="power", label="外设", target="out", detail="5V"))
    kind, target, words, rules = s.plan(m, request(voltage=1.8, pins=42))
    assert (kind, target, words) == ("mcu", "STM32F103", ["STM32F103"])
    assert rules == [("voltage", 3.3, "方案供电"), ("voltage", 1.8, "本次条件"), ("pins", 42, "本次条件")]
    m["connections"][0]["detail"] = "3.0~3.6 V"
    assert not s.plan(m, request())[3]
    assert s.plan(module(role="", linked=["控制器 STM32F103C8T6"]), request())[1] == "STM32F103C8T6"
    assert s.plan(module(role="", name="电池组"), request())[2] == []
    assert s.plan(module(role="", name="电池组"), request(location="external"))[2] == ["锂电池组"]


@pytest.mark.parametrize("raw,unit,expected", [
    ("1800mV~3.6V", "V", [1.8, 3.6]), ("2~3.6V", "V", [2,3.6]), ("1MB","KB",1024),
    ("1Mb","KB",None), ("2V@25℃", "V",None), ("4V~3V","V",None), ("2V~3.6V 典型值", "V",None),
    ("18通道","",None), ("-5V~5V","V",None), ("50mA","V",None)])
def test_units(raw,unit,expected):
    assert s.value_of(raw, unit) == expected


def test_no_cross_variant_evidence_and_no_other_brand():
    a = part()
    b = part(model="STM32F103CBT6")
    doc = evidence.document(a)
    assert doc == evidence.document(b)
    assert evidence.extract(a, doc, manual())["facts"]["flash"]["value"] == 64
    ref = evidence.extract(b, doc, manual())
    assert ref["facts"]["flash"]["value"] == 128
    assert ref["facts"]["pins"]["value"] == 37
    assert evidence.extract(b, doc, manual(first="STM32F103C8")) is None
    assert not evidence.document(part(brand="Other"))
    assert not evidence.document(part(model="STM32F103C8T6-extra"))
    assert "pins" not in evidence.extract(a, doc, manual(other="GPIOs 26 37 51 80"))["facts"]


def test_price_tiers_moq_and_no_extrapolation():
    assert s.quote(part(),1) is None and s.quote(part(),10) == Decimal(1)
    assert s.quote(part(moq=20),10) is None
    assert s.quote(part(tiers=part()["tiers"] * 2),10) is None


def test_constraints_conflicts_and_hold():
    ref = evidence.extract(part(), evidence.document(part()), manual())
    def evaluate(req, item=None, target="STM32F103", review=None, old=False):
        return s.evaluate(item or part(), req, target, s.plan(module(), req)[3], ref, review, old)
    assert evaluate(request(voltage=3.6, flash=64, pins=37))["status"] == "shortlist"
    assert evaluate(request(voltage=3.7))["status"] == "rejected"
    assert evaluate(request(flash=128))["status"] == "rejected"
    assert evaluate(request(pins=38))["status"] == "rejected"
    assert evaluate(request(budget=1))["status"] == "review"
    assert evaluate(request(quantity=10,budget=1))["status"] == "shortlist"
    assert evaluate(request(quantity=10,budget=.99))["status"] == "rejected"
    assert evaluate(request(), target="STM32F103CBT6")["status"] == "rejected"
    assert evaluate(request(), old=True)["status"] == "review"
    assert evaluate(request(), part(stock="缺货"))["status"] == "rejected"
    assert evaluate(request(), part(lifecycle="EOL"))["status"] == "rejected"
    conflict = evaluate(request(), part(params={"工作电压":"2V~5V"}))
    assert conflict["checks"][0]["status"] == "conflict" and conflict["status"] == "rejected"
    assert evaluate(request(), review=dict(state="preferred", citations=[dict(judgment="conflict")]))["status"] == "rejected"


def test_motor_rail_is_not_logic_supply():
    m = module(name="双路电机驱动",role="直流电机")
    req = request(voltage=8.4)
    _, _, words, rules = s.plan(m,req)
    assert "DRV8833" in words
    i = part(model="DRV8833PWPR",brand="TI",params={"工作电压":"3.05V~5.5V","H桥数量":"2"})
    lookup = {c["key"]: c["status"] for c in s.check_parameters(i, rules, None)}
    assert lookup["motorVoltage"] == "unknown"
    pdf = manual(first="DRV8833 Dual H-Bridge Motor Driver", other="VM Motor power supply voltage range(1) 2.7 10.8 V")
    ref = evidence.extract(i, evidence.document(i), pdf)
    assert ref["facts"]["motorVoltage"]["page"] == 5
    assert s.evaluate(i, req, "", rules, ref, None, False)["status"] == "shortlist"


def test_automatic_selection_honours_exclusions(monkeypatch):
    hits = []
    def read(*args):
        hits.append(args)
        return manual()
    monkeypatch.setattr(evidence, "read_manufacturer", read)
    class Shop:
        def query(self, query):
            if query.action == "search":
                return dict(items=[part(code=f"C{i}") for i in range(7)],time="now")
            assert query.action == "detail" and query.query != "C0"
            return dict(time="now",items=[part(code=query.query,tiers=[dict(start=1,end=None,price=8-int(query.query[1:]))])])
    rows = [dict(module="host",code="C0",state="excluded",updated="t",location="onboard")]
    pkg = dict(revision="id",requirements=[],modules=[module()])
    report = s.shortlist(Shop(),pkg,request(),rows)
    assert report["recommendation"] == "C4" and report["considered"] == 6
    assert len(report["candidates"]) == 4 and len(hits) == 1
    assert "少 ¥1.00" in report["explanation"]


def test_web_roundtrip_no_design_or_model_mutation(store, monkeypatch, fake):
    c, d = scenario(store, monkeypatch)
    url = PROJECT_URL + "/selection"
    args = dict(module="host", version=2, stamp=d["stamp"], keyword="EXAMPLE", quantity=100)
    assert c.post(url,json=args).status_code == 409
    assert c.post(PROJECT_URL+"/architecture",json=dict(action="approve",stamp=d["stamp"],version=1)).is_success
    before = c.get(PROJECT_URL).json()
    args["stamp"] = before["stamp"]
    assert c.post(url,json=dict(args,module="missing")).status_code == 409
    for rejected in (dict(quantity=0), dict(quantity=1.5), dict(budget=-1), dict(keyword="test-private-key")):
        assert c.post(url,json={**args,**rejected}).status_code in (409,422)
    assert not fake.hits
    response = c.post(url,json=args)
    assert response.status_code == 200
    body = response.json()
    r, = body["reports"]
    assert r["recommendation"] is None and r["candidates"][0]["status"] == "review"
    assert c.post(url,json=args).status_code == 409
    assert not c.get(url).json()["progress"]
    after = c.get(PROJECT_URL).json()
    assert after["selections"] == [r] and not after["parts"]
    assert after["tokens"] == before["tokens"] and after["preliminary"] == before["preliminary"]
    q = dict(query="C123", module="host",version=2)
    item = c.post(PROJECT_URL+"/parts",json=dict(q,action="detail")).json()
    saved = c.post(PROJECT_URL+"/parts",json=dict(q,action="save",stamp=body["stamp"],snapshot=item["snapshot"],
                                                state="excluded")).json()
    assert saved["reports"][0]["outdated"]
    again = c.post(url,json=dict(args,stamp=saved["stamp"])).json()
    assert again["reports"][0]["excluded"] == ["C123"]
    assert c.post(PROJECT_URL+"/architecture",json=dict(action="restore",version=2,restore=1,
                                                       stamp=again["stamp"])).is_success
    assert not c.get(PROJECT_URL).json().get("selections")
    assert c.post(url,json=args).status_code == 409


def test_intervening_change_discards_result(store,monkeypatch,fake):
    c,d = scenario(store,monkeypatch)
    assert c.post(PROJECT_URL+"/architecture",json=dict(action="approve",stamp=d["stamp"],version=1)).is_success
    old = c.get(PROJECT_URL).json()
    args = dict(module="host",version=2,stamp=old["stamp"],keyword="EXAMPLE")
    def during_lookup(*a):
        assert c.post(PROJECT_URL+"/selection",json=args).status_code == 409
        assert c.get(PROJECT_URL+"/selection").json()["progress"]
        assert c.post(PROJECT_URL+"/label",json=dict(name="更名",stamp=old["stamp"],archived=False)).is_success
        return dict()
    monkeypatch.setattr(s,"shortlist",during_lookup)
    assert c.post(PROJECT_URL+"/selection",json=args).status_code == 409
    assert not c.get(PROJECT_URL).json()["selections"]


def test_adc_channels_need_correct_column_and_heading():
    pdf = manual(other="STM32F103Tx STM32F103Cx STM32F103Rx STM32F103Vx\nGPIOs 26 37 51 80\n"
                       "12-bit synchronized ADC\nNumber of channels\n2\n7 channels\n2\n10 channels")
    item = part(params={"ADC(位数)": "12bit"})
    req = request()
    rules = s.plan(module(resources=["模拟采集 × 9 路"]),req)[3]
    assert s.check_parameters(item,rules,None)[1]["status"] == "unknown"
    source = evidence.extract(item,evidence.document(item),pdf)
    assert source["facts"]["adc"]["value"] == 10
    assert s.check_parameters(item,rules,source)[1]["status"] == "verified"
    assert not any(c["status"] == "verified" for c in s.check_parameters(item,[("adc",11,"test")],source) if c["key"]=="adc")
    pdf["other"] = pdf["other"].replace("STM32F103Tx", "STM32F103Rx")
    assert "adc" not in evidence.extract(item,evidence.document(item),pdf)["facts"]


def test_unavailable_source_preserves_uncertainty(monkeypatch):
    monkeypatch.setattr(evidence, "read_manufacturer", lambda *a: (_ for _ in ()).throw(ValueError()))
    ref = evidence.evidence(part(),lambda *_:dict(pages=[dict(text="STM32F103C8T6")],file="abc",time="now",digest="f"),{})
    assert ref["source"] == "商城规格书" and not ref["facts"]
    assert s.evaluate(part(),request(),"",s.plan(module(),request())[3],ref,None,False)["status"]=="review"
    assert evidence.evidence(part(),lambda *_:dict(pages=[dict(text="STM32F103C8T6TR")]),{}) is None


def test_controller_keyword_with_unknown_target_and_no_credentials(monkeypatch):
    monkeypatch.delenv("LCSC_AGENT_API_KEY", raising=False)
    pkg=dict(revision="id",requirements=[],modules=[module()])
    with pytest.raises(ValueError,match="未配置"):
        s.shortlist(catalog.Catalog(),pkg,request(),[])
    with pytest.raises(ValueError,match="未识别"):
        s.shortlist(catalog.Catalog(),dict(pkg,modules=[module(name="组合模块",role="待完善")]),request(),[])
