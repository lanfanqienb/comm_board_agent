"""Read-only LCSC lookups and user-reviewed snapshots. No model calls or purchasing."""
from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import os
import re
from threading import Lock
from time import monotonic
from typing import Literal
from urllib.parse import urlsplit, urlunsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field

from comm_board_agent.integrations.lcsc_mcp import LcscMcpClient, LcscMcpError
from comm_board_agent.reporting.extract import MAX_BYTES, read_pages

CODE = r"C[0-9]{1,14}"
EVENT = "part_review"
TTL = 900


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    version: int = Field(ge=1)
    module: str = Field(min_length=1, max_length=48)
    action: Literal["search", "detail", "alternatives", "sheet", "save"]
    query: str = Field(min_length=1, max_length=90)
    refresh: bool = False
    page: int = Field(default=1, ge=1, le=9999)
    stamp: str = Field(default="", max_length=100)
    state: Literal["candidate", "preferred", "excluded", "removed"] = "candidate"
    location: Literal["onboard", "external"] = "onboard"
    quantity: int = Field(default=1, ge=1, le=1000000)
    note: str = Field(default="", max_length=500)
    snapshot: str = Field(default="", max_length=64)
    citation: str = Field(default="", max_length=64)
    quote: str = Field(default="", max_length=400)
    clearCitation: bool = False
    parameter: str = Field(default="", max_length=400)
    judgment: Literal["pending", "consistent", "conflict"] = "pending"
    removeCitations: list[str] = Field(default_factory=list, max_length=24)

    def keyword(self):
        for k in ("OPENAI_API_KEY", "LCSC_AGENT_API_KEY"):
            if os.getenv(k) and any(os.environ[k] in v for v in (self.query, self.note, self.quote)):
                raise ValueError("请勿在选型信息中填写密钥。")
        if self.action == "search":
            if not re.fullmatch(r"[\w .+/#(),%~°Ωμ×\-²³]+", self.query):
                raise ValueError("请输入型号或简短器件关键词。请拆开查询组合型号。")
            return self.query
        if not re.fullmatch(CODE, self.query.upper()):
            raise ValueError("请填写正确的立创 C 编号。")
        return self.query.upper()


def _url(value):
    if not isinstance(value, str):
        return ""
    url = urlsplit(value)
    if (url.scheme != "https" or url.hostname not in {"item.szlcsc.com", "www.szlcsc.com",
            "lceda.cn", "pro.lceda.cn", "www.lceda.cn", "www.lcsc.com"} or url.username or url.password):
        return ""
    if re.search("signature|accesskey|token=", url.query, re.I):
        return ""
    query = url.query
    if url.hostname.endswith("szlcsc.com") and "asst=" not in query:
        query += ("&" if query else "") + "asst=lcsc_agent"
    return urlunsplit(url._replace(query=query))


def _number(v, *, integer=True):
    if isinstance(v, bool) or v is None:
        return None
    try:
        n = float(v)
        if math.isfinite(n) and 0 < n <= 10**12:
            if not integer:
                return n
            if n.is_integer():
                return int(n)
    except (ValueError, TypeError, OverflowError):
        pass
    return None


def _text(x):
    return str(x).strip()[:400] if isinstance(x, (str, int, float)) else ""


def _part(p, at, detail=None):
    extra = detail or {}
    code = _text(p.get("productCode"))
    model = _text(p.get("productModel"))
    if not re.fullmatch(CODE, code) or not model:
        raise ValueError("商品资料不完整，无法确认编号。")
    params = {str(k)[:80]: _text(v) for k, v in (p.get("paramLinkedMap") or {}).items() if k and _text(v)}
    for r in extra.get("paramList") or []:
        if r.get("parameterName") and _text(r.get("parameterValue")):
            params[_text(r["parameterName"])] = _text(r["parameterValue"])
    tiers = []
    for t in p.get("productPriceList") or []:
        start, end = _number(t.get("startPurchasedNumber")), _number(t.get("endPurchasedNumber"))
        unit = _number(t.get("productPrice"), integer=False)
        if start and unit and ((end and end >= start) or str(t.get("endPurchasedNumber")) == "-1"):
            tiers.append(dict(start=start, end=end, price=unit))
    tiers.sort(key=lambda t: t["start"])
    return dict(code=code, model=model, brand=_text(p.get("productGradePlateName")),
                package=_text(p.get("encapsulationModel")), category=_text(p.get("productType")),
                stock=_text(extra.get("stockStatus") or p.get("stockStatus")),
                step=_number(p.get("theRatio")), moq=max(_number(p.get("minBuyNumber")) or 0,
                                                       _number(p.get("theRatio")) or 0) or None,
                unit=_text(p.get("productUnit")), packQty=_number(p.get("productMinEncapsulationNumber")),
                packUnit=_text(p.get("productMinEncapsulationUnit")), days=_number(p.get("deliveryTimeWayDays")),
                lifecycle=_text(p.get("productCycle")), smt=_text(p.get("smtLabel")),
                eda=_url(p.get("lcedaProjectUrl")), url=_url(extra.get("productUrl") or p.get("productUrl")),
                params=params, tiers=tiers, time=at, source="立创商城", detailed=detail is not None)


def _data(result):
    if not result.get("ok") or not isinstance(result.get("result"), dict):
        raise ValueError("商城查询未成功，不能据此判断供货。")
    return result["result"], result["queried_at_utc"]


def lookup(client, action, q):
    if action == "detail":
        raw, at = _data(client.detail(q))
        part = _part(raw["productRecord"], at, raw)
        if part["code"] != q:
            raise ValueError("商城返回编号与查询不一致。")
        return dict(time=at, items=[part])
    if action == "alternatives":
        raw, at = _data(client.alternatives(q))
        groups = [raw[k] for k in ("all", "sameBrand", "domestic", "internation") if isinstance(raw.get(k), list)]
        if not groups:
            raise ValueError("未取得替代料数据。")
        rows = [r for group in groups for r in group]
    else:
        raw, at = _data(client.search(q))
        rows = raw["searchResult"]["productRecordList"]
    if not isinstance(rows, list):
        raise ValueError("未取得有效的商品列表。")
    found = {}
    for row in rows:
        p = row.get("productVO")
        if not p or row.get("isMro") or not p.get("productCode") or not p.get("productModel"):
            continue
        part = _part(p, at)
        if action != "alternatives" or part["code"] != q:
            if action=="alternatives" and row in (raw.get("domestic") or []):
                part["domesticAlternative"]=True
            found.setdefault(part["code"],part).update({"domesticAlternative":True} if part.get("domesticAlternative") else {})
    def exact(part):
        return q.casefold() in (part["model"].casefold(), part["code"].casefold())
    return dict(time=at, items=sorted(found.values(), key=lambda p: not exact(p))[:16])


def _pdf(client, code):
    raw, at = _data(client.datasheet_info(code))
    if raw.get("productCode") != code:
        raise ValueError("请核对资料对应的商品编号。")
    for group in (raw.get("files") or {}).get("fileTypeVOList", []):
        if group.get("fileType") != "pdf_property":
            continue
        for entry in group.get("detailVOList", []):
            url = entry.get("urlSign") or entry.get("linkAddress") or ""
            if urlsplit(url).netloc != "atta.szlcsc.com" or not url.startswith("https://atta.szlcsc.com/"):
                continue
            data = bytearray()
            # Only fetch an official attachment supplied for this code. Signed URLs
            # are transient and must never reach the browser, project or error text.
            with httpx.stream("GET", url, timeout=12, follow_redirects=False) as stream:
                stream.raise_for_status()
                for chunk in stream.iter_bytes(65536):
                    data.extend(chunk)
                    if len(data) > MAX_BYTES:
                        raise ValueError("规格书超过 12 MB，请在商品页查看。")
            return bytes(data), _text(entry.get("fileName")), at
    raise ValueError("未取得可读取的商城规格书，请在商品页核对原厂资料。")


def records(store, pid, version):
    with store._connect() as db:
        rows = db.execute("SELECT payload FROM events WHERE project_id=? AND event_type=? "
                          "AND json_extract(payload,'$.version')=? ORDER BY id", (pid, EVENT, version))
        selected = {}
        for row in rows:
            item = json.loads(row[0])
            key = item["module"], item["code"]
            if item["state"] == "removed":
                selected.pop(key, None)
            else:
                selected[key] = item
        return list(selected.values())


class Catalog:
    """Bounded, per-workbench cache. Only explicit user decisions go into project events."""

    def __init__(self):
        self.cache = OrderedDict()
        self.lock = Lock()

    def remember(self, key, value):
        with self.lock:
            self.cache[key] = monotonic(), value
            self.cache.move_to_end(key)
            while len(self.cache) > 128:
                self.cache.popitem(last=False)

    def query(self, req):
        q = req.keyword()
        key = req.action, q, req.page if req.action == "sheet" else 0
        with self.lock:
            then, old = self.cache.get(key, (0, None))
        if old and not req.refresh and monotonic() - then < TTL:
            return dict(old, cached=True)
        try:
            if not os.getenv("LCSC_AGENT_API_KEY"):
                raise ValueError("未配置立创商城连接。请配置 LCSC_AGENT_API_KEY 后重启工作台。")
            client = LcscMcpClient()
            if req.action == "sheet":
                data, name, at = _pdf(client, q)
                page = read_pages(data, req.page, req.page + (5 if req.page == 1 else 0))
                result = dict(time=at, code=q, file=name, digest=sha256(data).hexdigest(), **page)
            else:
                result = lookup(client, req.action, q)
            result["snapshot"] = sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
            self.remember(key, result)
            return result
        except (LcscMcpError, httpx.HTTPError, KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
            if old:
                return dict(old, cached=True, stale=True)
            if type(exc) is ValueError and str(exc).startswith(("未配置", "规格书超过", "文件共有", "未取得可读取")):
                raise
            raise ValueError("查询失败，请检查立创连接或稍后重试。暂时无法判断供货或资料情况。") from None

    def save(self, store, pid, req):
        code = req.keyword()
        rows = records(store, pid, req.version)
        prev = next((r for r in rows if r["module"] == req.module and r["code"] == code), None)
        event = dict(version=req.version, module=req.module, code=code, state=req.state, quantity=req.quantity,
                     location=req.location, note=req.note, updated=datetime.now(timezone.utc).isoformat())
        if req.state != "removed":
            item = prev and prev["item"]
            if req.snapshot:
                with self.lock:
                    _, detail = self.cache.get(("detail", code, 0), (0, None))
                if not detail or detail["snapshot"] != req.snapshot:
                    raise ValueError("商品信息已更新，请重新查阅详情。")
                item = detail["items"][0]
            if not item:
                raise ValueError("请先查看商品详情。")
            if not prev and sum(r["module"] == req.module for r in rows) >= 24:
                raise ValueError("每个模块最多保留 24 项，请先移除不需要的记录。")
            citations = (prev or {}).get("citations", [])
            citations = [r for r in citations if r["id"] not in req.removeCitations]
            if req.clearCitation:
                citations = []
            if req.citation or req.quote:
                with self.lock:
                    _, sheet = self.cache.get(("sheet", code, req.page), (0, None))
                if (not sheet or sheet["snapshot"] != req.citation or len(req.quote) < 3
                        or req.quote not in sheet["pages"][0]["text"]):
                    raise ValueError("请选择本页规格书中的连续原文，至少 3 个字符。")
                if req.parameter and req.parameter not in item["params"]:
                    raise ValueError("该参数不在本次商城快照中，请刷新后重新核对。")
                if req.judgment != "pending" and not req.parameter:
                    raise ValueError("请指定要核对的商城参数。")
                field_value = item["params"].get(req.parameter)
                uid = sha256(json.dumps([sheet["digest"], req.page, req.quote, req.parameter, field_value]).encode()).hexdigest()
                citations = [r for r in citations if r["id"] != uid]
                if len(citations) >= 24:
                    raise ValueError("已保存 24 条摘录，请先清理不再使用的摘录。")
                citations.append(dict(id=uid, file=sheet["file"], page=req.page, quote=req.quote,
                                      digest=sheet["digest"], source="立创商城规格书摘录", time=sheet["time"],
                                      parameter=req.parameter, value=field_value, judgment=req.judgment))
            event.update(item=item, citations=citations, evidence=citations[-1] if citations else None)
        elif not prev:
            raise ValueError("这条记录已移除。")
        store.save(store.load(pid), EVENT, event)
        from comm_board_agent.state.selection import reports
        rows = records(store, pid, req.version)
        return dict(stamp=store.project_stamp(pid), rows=rows, reports=reports(store, pid, req.version, rows))
