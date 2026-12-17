"""Exercise the production local path and third-stage decisions with a fresh project."""
import json
import pytest

from comm_board_agent import web
from comm_board_agent.integrations import catalog
from test_advance import advance, ref, screen
from test_web_workspace import PROJECT_URL, browser, store


def scenario(store, monkeypatch):
    screen(store)
    def complete(pid, job, prompt, guide):
        doc = dict(summary="采集水位并本地报警", modules=[dict(id="host", name="主控", role="采集并报警")], links=[])
        return dict(output_text=json.dumps(doc), usage=dict(input_tokens=8, output_tokens=3))
    monkeypatch.setattr(web, "complete_readonly", complete)
    monkeypatch.setattr(web.CodexProvider, "create_response", lambda *a, **kw: pytest.fail("unexpected model request"))
    client = browser(store)
    before = client.get(PROJECT_URL).json()
    choice, export, _ = before["questions"]
    body = advance(before, answers=[dict(**ref(choice), text=choice["choice"], recommended=True)],
                   delegates=[ref(export)])
    assert client.post(PROJECT_URL + "/advance", json=body).json()["status"] == "completed"
    d = client.get(PROJECT_URL).json()
    assert d["adoptedRecommendations"] == ["蜂鸣器报警"]
    assert d["answerStates"][0]["status"] == "integrated" and d["tokens"] == 11
    return client,d


def test_only_explicit_approved_plan_and_matching_module(store, monkeypatch):
    c, d = scenario(store, monkeypatch)
    query = dict(action="detail", query="C123", module="host", version=1)
    url = PROJECT_URL + "/parts"
    assert c.post(url,json=query).status_code == 409
    assert c.post(PROJECT_URL+"/architecture",json=dict(action="approve",stamp=d["stamp"],version=1)).is_success
    assert c.post(url,json=query).status_code == 409
    assert c.post(url,json=dict(query,version=2,module="unknown")).status_code == 409
    monkeypatch.delenv("LCSC_AGENT_API_KEY", raising=False)
    assert "未配置" in c.post(url,json=dict(query,version=2)).text


class Example:
    def __init__(self):
        self.hits = []
        self.fail = False

    def result(self, **values):
        return dict(ok=True, queried_at_utc="2026-12-16T01:02:03+00:00", result=values)

    def part(self, code, model="EXAMPLE"):
        return dict(productCode=code, productModel=model, productGradePlateName="Example", stockStatus="无货",
                    productUrl="https://item.szlcsc.com/123.html", minBuyNumber=10, productUnit="个",
                    productPriceList=[dict(startPurchasedNumber=100, endPurchasedNumber=-1, productPrice=1.5),
                                      dict(startPurchasedNumber=1, productPrice=-1)],
                    lcedaProjectUrl="javascript:void(0)", paramLinkedMap={"封装": "测试"})

    def detail(self, code):
        self.hits.append(code)
        if self.fail:
            raise catalog.LcscMcpError("private diagnostic")
        return self.result(productRecord=self.part(code), stockStatus="充足",
                           paramList=[dict(parameterName="工作温度", parameterValue="示例值")])

    def search(self, text):
        return self.result(searchResult=dict(productRecordList=[dict(productVO=self.part("C124","EXAMPLETR")),
                                                               dict(productVO=self.part("C123"))]))

    def alternatives(self, code):
        return self.result(sameBrand=[dict(productVO=self.part("C125","other"))],
                           internation=[dict(productVO=self.part("C125","other"))])


@pytest.fixture()
def fake(monkeypatch):
    example = Example()
    monkeypatch.setenv("LCSC_AGENT_API_KEY", "test-private-key")
    monkeypatch.setattr(catalog, "LcscMcpClient", lambda: example)
    return example


def test_catalog_price_provenance_and_readonly_cache(fake):
    svc = catalog.Catalog()
    req = catalog.Query(action="detail", module="mod", version=1, query="c123")
    initial = svc.query(req)
    p, = initial["items"]
    assert p["stock"] == "充足" and p["params"]["工作温度"] == "示例值"
    assert p["tiers"] == [dict(price=1.5, start=100, end=None)] and p["moq"] == 10
    assert p["url"].endswith("asst=lcsc_agent") and not p["eda"]
    assert svc.query(req)["cached"] and fake.hits == ["C123"]
    fake.fail = True
    req.refresh = True
    fallback = svc.query(req)
    assert fallback["stale"] and fallback["time"] == initial["time"]
    req.query = "C124"
    with pytest.raises(ValueError, match="查询失败"):
        svc.query(req)
    req.action = "search"
    req.query = "example"
    exact, related = svc.query(req)["items"]
    assert exact["code"] == "C123" and related["stock"] == "无货"
    req.action = "alternatives"
    req.query = "C123"
    assert [p["code"] for p in svc.query(req)["items"]] == ["C125"]


@pytest.mark.parametrize("url", ["http://atta.szlcsc.com/a.pdf", "https://atta.szlcsc.com.other.com/a",
                                 "https://other.example/a", "https://user@atta.szlcsc.com/a"])
def test_skip_untrusted_spec_links(monkeypatch, fake, url):
    fake.datasheet_info = lambda code: fake.result(productCode=code, files=dict(fileTypeVOList=[
        dict(fileType="pdf_property", detailVOList=[dict(urlSign=url)])]))
    monkeypatch.setattr(catalog.httpx,"stream", lambda *a, **k: pytest.fail("unexpected download"))
    with pytest.raises(ValueError, match="未取得"):
        catalog._pdf(fake,"C123")


def test_store_evidence_version_and_recovery(store, monkeypatch, fake):
    monkeypatch.setattr(catalog, "_pdf", lambda *a: (b"sample", "spec.pdf", "date"))
    monkeypatch.setattr(catalog, "read_pages", lambda data, first, last:
                        dict(total=2,pages=[dict(page=first,text="EXAMPLE module 123",truncated=False)]))
    c, d = scenario(store, monkeypatch)
    url = PROJECT_URL + "/parts"
    assert c.post(PROJECT_URL+"/architecture",json=dict(action="approve",stamp=d["stamp"],version=1)).is_success
    d = c.get(PROJECT_URL).json()
    base = dict(query="C123", module="host", version=2)
    product = c.post(url,json=dict(base,action="detail")).json()
    pdf = c.post(url,json=dict(base,action="sheet",page=2)).json()
    assert c.get(PROJECT_URL).json()["stamp"] == d["stamp"]
    save = dict(base,action="save",state="preferred",stamp=d["stamp"],snapshot=product["snapshot"],
                citation=pdf["snapshot"],page=2,quote="module 123",quantity=10,parameter="工作温度",judgment="conflict")
    for fields in (dict(snapshot="fake"),dict(note="test-private-key"),dict(quantity=0),dict(quote="fabricated"),
                   dict(page=1),dict(parameter="invalid"),dict(stamp="stale"),dict(module="ghost"),dict(version=1),dict(price=3)):
        assert c.post(url,json={**save,**fields}).status_code in (409,422)
    assert c.post(url,json=save).is_success
    assert c.post(url,json=save).status_code == 409
    saved = c.get(PROJECT_URL).json()
    item, = saved["parts"]
    assert item["state"] == "preferred" and item["evidence"]["page"] == 2 and item["quantity"] == 10
    assert saved["tokens"] == d["tokens"] and saved["revisionId"] == d["revisionId"]
    assert saved["preliminary"] == d["preliminary"]
    assert item["evidence"]["value"] == "示例值" and item["evidence"]["judgment"] == "conflict"
    more = c.post(url,json=dict(save,stamp=saved["stamp"],quote="EXAMPLE")).json()
    assert len(more["rows"][0]["citations"]) == 2
    excluded = c.post(url,json=dict(base,action="save",stamp=more["stamp"],state="excluded",
                                    removeCitations=[more["rows"][0]["citations"][-1]["id"]])).json()
    assert excluded["rows"][0]["evidence"] == item["evidence"]
    assert c.post(PROJECT_URL+"/architecture",json=dict(action="restore",version=2,restore=1,
                                                      stamp=excluded["stamp"])).is_success
    assert not c.get(PROJECT_URL).json().get("parts")
    assert c.post(url,json=dict(base,action="detail")).status_code == 409
