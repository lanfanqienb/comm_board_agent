"""Bounded module-level sourcing, independent of model and design authorisation."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from comm_board_agent.integrations.catalog import CODE, Query, records
from comm_board_agent.integrations.part_evidence import evidence
from comm_board_agent.state import preliminary

EVENT = "module_shortlist"
MAX_PARTS = 4
NOTICE = "本内容由 AI 依据立创商城商品详情数据整理，仅供参考。商品价格、库存、参数与规格书内容以立创商城页面及原厂文档为准。"


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)
    version: int = Field(ge=1)
    module: str = Field(min_length=1, max_length=48)
    stamp: str = Field(min_length=1, max_length=100)
    quantity: int = Field(default=1, ge=1, le=1000000, strict=True)
    location: Literal["onboard", "external"] = "onboard"
    keyword: str = Field(default="", max_length=40)
    budget: float | None = Field(default=None, gt=0, le=100000000)
    voltage: float | None = Field(default=None, gt=0, le=1000)
    flash: int | None = Field(default=None, gt=0, le=10000000)
    pins: int | None = Field(default=None, gt=0, le=10000)
    refresh: bool = False
    strategy: Literal["balanced","cost","contest","reliable","power","compact","hand","domestic"] = "balanced"
    outputMa: float | None = Field(default=None,gt=0,le=1000000)
    terms: list[str] = Field(default_factory=list,max_length=3)


def _fingerprint(rows, module):
    related = sorted((r["code"], r["updated"]) for r in rows if r["module"] == module)
    return sha256(json.dumps(related).encode()).hexdigest()


def incompatible(name, location, item):
    if location != "external":return ""
    category=item.get("category","")
    if re.search("电池|电芯",name) and re.search("管理|保护芯片|电池座|二极管|充电芯片|静电|浪涌",category):
        return "这是电池相关元件，不能代替成品电池组"
    if re.search("电机|马达",name) and re.search("霍尔|传感器|驱动芯片|驱动IC",category):
        return "这是检测或驱动元件，不能代替电机总成"
    return ""

def reports(store, pid, version, rows):
    latest = {}
    with store._connect() as db:
        result = db.execute("SELECT payload FROM events WHERE id IN (SELECT MAX(id) FROM events "
                            "WHERE project_id=? AND event_type=? AND json_extract(payload,'$.version')=? "
                            "GROUP BY json_extract(payload,'$.module'),json_extract(payload,'$.location'))",
                            (pid, EVENT, version))
        for row in result:
            item = json.loads(row[0])
            key = item["module"], item["location"]
            if item["review"] != _fingerprint(rows, item["module"]):
                item.update(outdated=True, recommendation=None)
            latest[key] = item
    return list(latest.values())


def package_for(store, pid, view, req):
    current = preliminary.latest(store, pid, view) or {}
    package = current.get("handoff")
    if (not package or package["version"] != req.version or package["revision"] != view["current_revision_id"]
            or preliminary.blocked(view) or not any(m["id"] == req.module for m in package["modules"])):
        raise ValueError("请先确认当前系统方案，并选择有效模块。")
    if store.project_stamp(pid) != req.stamp:
        raise ValueError("项目已更新，请刷新后重新筛选。")
    return package


# Seeds are queries only. No stock, ratings, prices or approvals are inferred from them.
PROFILES = [
    (r"电机驱动|直流驱动|H桥", "motor", ["双路直流电机驱动"], ["直流电机驱动模块"]),
    (r"电机|马达", "external", [], ["编码器直流电机"]),
    (r"电池组|电池包", "external", [], ["锂电池组"]),
    (r"电源|稳压|降压", "power", ["降压转换器"], ["降压模块"]),
    (r"温湿度", "sensor", ["温湿度传感器"], ["温湿度模块"]),
    (r"存储|闪存", "memory", ["SPI Flash"], ["存储模块"]),
    (r"蓝牙|WiFi|无线", "radio", ["无线通信芯片"], ["无线模块"]),
    (r"USB.*[接连]|Type.C", "port", ["USB Type-C连接器"], ["USB模块"]),
    (r"温度", "sensor", ["温度传感器"], ["温度模块"]),
    (r"循迹", "sensor", ["运算放大器"], ["循迹模块"]),
    (r"显示|OLED", "display", ["排针"], ["OLED模块"]),
    (r"485", "bus", ["RS485收发器"], ["RS485模块"]),
    (r"USB.*(串口|UART)|串口.*USB", "bus", ["USB转串口"], ["USB转串口模块"]),
    (r"主控|微控制器|单片机|MCU", "mcu", ["微控制器"], ["单片机开发板"]),
]
MODEL = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{2,9}\d[A-Za-z0-9]*[-A-Za-z0-9.]*)(?![A-Za-z0-9])")
FAMILY = re.compile(r"STM32[A-Z]\d{3}|GD32[A-Z]\d{3}|ESP32|RP2040", re.I)


def _target(text):
    for token in MODEL.findall(text):
        token = token.rstrip(".-").upper()
        if len(token) >= 5 and sum(c.isdigit() for c in token) >= 2 and not re.match(
                r"(?:LQFP|QFN|TSSOP|GPIO|UART|USART|TIM|USB|RS|SWD|ADC|PWM|IIC|SPI|CAN)\d", token):
            return token
    return ""


def plan(module, req):
    external = req.location == "external"
    name = module["name"]
    text = " ".join([name, *module["resources"], module["role"]])
    kind, words = "general", []
    for pattern, tag, inside, outside in PROFILES:
        if re.search(pattern, name, re.I):
            kind, words = tag, outside if external else inside
            break
    target = _target(text)
    if kind == "mcu" and not target:
        # Limit fallback to a recognisable controller identifier in a linked requirement.
        linked = {_target(t) for t in module.get("linked", [])}
        controllers = [t for t in linked if FAMILY.match(t)]
        if len(controllers) == 1:
            target = controllers[0]
    if kind == "mcu" and external:
        target = ""
    if kind == "motor" and not target and not external and re.search(r"双路|两路|×\s*2\s*路", text):
        words = ["DRV8833", "DRV8848", "双路直流电机驱动"]
    if not external and not target and kind=="power" and re.search("降压|稳压",text):
        words = ["TPS62130", "TPS62160", "降压转换器"]
    if not external and not target and kind=="sensor" and "温度" in name and "湿度" not in name:
        words = ["TMP117","温度传感器"]
    if target:
        words = [target]
    if req.terms:
        from comm_board_agent.state.advisor import term
        if not all(t and term(t)==t for t in req.terms):
            raise ValueError("选型检索词无效，请核对型号。")
        if not target or FAMILY.fullmatch(target):
            words = list(dict.fromkeys([*req.terms,*words]))[:4]
    if req.keyword:
        words = [req.keyword]
    rules = []
    if not external and kind == "mcu":
        # Only use an explicit, unambiguous incoming supply. Never output rails or signal levels.
        supplies = [e for e in module["connections"] if e["kind"] == "power" and e["target"] == module["id"]]
        inputs = " ".join(e["label"] + " " + e["detail"] for e in supplies)
        volts = re.findall(r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*[Vv](?![A-Za-z])", inputs)
        if len(volts) == 1 and not re.search(r"[~～至±–—\-]|不超过|至少", inputs):
            rules.append(("voltage", float(volts[0]), "方案供电"))
        for resource in module["resources"]:
            count = re.fullmatch(r"(?:模拟采集|模拟输入|ADC输入|ADC采集)\s*[×x]\s*(\d{1,3})\s*路", resource, re.I)
            if count and int(count[1]):
                rules.append(("adc", int(count[1]), "方案资源上限核对"))
                break
    if not external and kind == "motor" and re.search(r"双路|两路|×\s*2\s*路", text):
        rules.append(("bridges", 2, "双路独立驱动预选"))
    rail = {"motor":"motorVoltage","power":"vin"}.get(kind,"voltage")
    for key, value in ((rail, req.voltage),("amps",req.outputMa),
                       ("flash", req.flash), ("pins", req.pins)):
        if value is not None and not any(k == key and v == value for k, v, _ in rules):
            rules.append((key, value, "本次条件"))
    return kind, target, words, rules


# Exact labels only. Deliberately do not substitute absolute maximum, ADC bit depth,
# nominal output, logic supply or transient peak ratings for the requested condition.
FIELDS = {
    "voltage": ("工作电压", "V"),
    "motorVoltage": ("电机驱动电压(Vm)", "V"),
    "bridges": ("H桥数量", ""),
    "frequency": ("CPU最大主频", "MHz"),
    "flash": ("程序存储容量", "KB"),
    "pins": ("I/O数量", ""),
    "adc": ("ADC通道数", ""),
    "amps": ("输出电流", "mA"),
    "vin": ("输入电压", "V"),
}


def value_of(text, unit):
    if unit == "mA":
        match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(m?A)",text)
        return round(float(match[1])*(1000 if match[2]=="A" else 1),6) if match and len(match[1])<16 else None
    if unit == "V":
        m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(m?V)?\s*[~～至–-]\s*(\d+(?:\.\d+)?)\s*(m?V)", text)
        if m:
            lo = float(m[1]) / (1000 if (m[2] or m[4]) == "mV" else 1)
            hi = float(m[3]) / (1000 if m[4] == "mV" else 1)
            if 0 <= lo <= hi <= 100000:
                return [lo, hi]
        return None
    m = re.fullmatch(r"(\d{1,10})\s*" + unit, text)
    if m:
        return int(m[1])
    if unit == "KB" and (m := re.fullmatch(r"(\d{1,6})\s*MB", text)):
        return int(m[1]) * 1024
    return None


def display(value, unit):
    if isinstance(value, list):
        return f"{value[0]:g}–{value[1]:g} V"
    return f"{value:g} {unit}".strip()


def check_parameters(item, rules, ref):
    facts = ref["facts"] if ref else {}
    checks = []
    tests = rules + [(k, None, "交叉核对") for k in facts if not any(k == key for key, _, _ in rules)]
    for key, need, origin in tests:
        name, unit = FIELDS[key]
        raw = item["params"].get(name, "")
        listed = value_of(raw, unit)
        original = facts.get(key, {}).get("value")
        value = original if original is not None else listed
        requirement = "" if need is None else ("覆盖 " if unit == "V" else "≥ ") + display(need, unit)
        if listed is not None and original is not None and listed != original:
            status = "conflict"
        elif value is None:
            status = "unknown"
        elif need is not None and not (value[0] <= need <= value[1] if unit == "V" else value >= need):
            status = "fail"
        elif original is None:
            status = "listed"
        else:
            status = "verified"
        checks.append(dict(name=name, key=key, origin=origin, need=requirement, listed=raw,
                           original=display(original, unit) if original is not None else "", status=status))
    return checks


def quote(item, quantity):
    if (item["moq"] and quantity < item["moq"]) or quantity % (item.get("step") or 1):
        return None
    tiers = [t for t in item["tiers"] if t["start"] <= quantity and (not t["end"] or t["end"] >= quantity)]
    if len(tiers) == 1:
        return Decimal(str(tiers[0]["price"])) * quantity
    return None


def evaluate(item, req, target, rules, ref, review, stale):
    fail, pending, good = [], [], []
    code, model = item["code"], item["model"].upper()
    if target:
        family = bool(FAMILY.fullmatch(target))
        if (family and not model.startswith(target)) or (not family and model != target):
            fail.append("与方案中的" + ("系列 " if family else "型号 ") + target + " 不符")
        else:
            good.append("符合方案" + ("系列 " if family else "型号 ") + target)
    if review and any(c.get("judgment") == "conflict" for c in review.get("citations", [])):
        fail.append("已有人工标记的参数冲突")
    checks = check_parameters(item, rules, ref)
    for check in checks:
        name, status = check["name"], check["status"]
        if status == "fail":
            fail.append(name + "不能满足 " + check["need"])
        elif status == "conflict":
            fail.append(name + "的原厂数据与商城不一致")
        elif status == "unknown":
            pending.append("缺少可直接比较的" + name)
        elif status == "listed":
            pending.append(name + "仅有商城数据")
        elif check["need"]:
            good.append(name + "符合条件")
    verified = len({c["key"] for c in checks if c["status"] == "verified"})
    if not verified:
        pending.append("原厂参数待查证")
    if not rules:
        pending.append("未识别出可核对的硬性参数")
    if req.location == "external" and ref and ref["source"] == "原厂手册":
        pending.append("仅查到芯片资料，板外模块与接口待核对")
    if stale:
        pending.append("查询未刷新，供货与报价待核对")
    elif item["stock"] in {"充足", "有货", "现货"}:
        good.append("商城显示" + item["stock"])
    elif item["stock"] in {"无货", "缺货", "售罄"}:
        fail.append("当前无现货")
    else:
        pending.append("供货状态待确认")
    if item["lifecycle"].upper() in {"停产", "EOL", "NRND", "已停产", "不推荐新设计"}:
        fail.append("生命周期提示 " + item["lifecycle"])
    if not item["moq"]:
        pending.append("起订量未知")
    elif req.quantity < item["moq"]:
        fail.append(f"未达 {item['moq']} 件起订量")
    if req.quantity % (item.get("step") or 1):
        fail.append(f"数量需为 {item['step']} 的倍数")
    cost = None if stale else quote(item, req.quantity)
    if req.budget is not None:
        if cost is None:
            pending.append("缺少本档报价，无法核对预算")
        elif cost > Decimal(str(req.budget)):
            fail.append(f"超过本批 ¥{req.budget:g} 预算")
    status = "rejected" if fail else "review" if pending else "shortlist"
    return dict(item=item, status=status, reasons=good, blockers=fail, pending=pending, checks=checks,
                verified=verified, evidence=ref, stale=stale, total=float(cost) if cost is not None else None,
                prior=review["state"] if review else None)


def rank(row):
    return ({"shortlist": 0, "review": 1, "rejected": 2}[row["status"]],
            len(row["blockers"]), len(row["pending"]), -row["verified"],
            row["total"] is None, row["total"] or 0)


def preference(row, strategy):
    """Return a comparable number within a single profile. No inference from brand names."""
    item=row["item"]
    params=item["params"]
    package=item.get("package","").upper()
    if strategy=="contest":
        days=item.get("days")
        if days:
            return days, f"货期字段 {days} 天"
    if strategy=="reliable":
        life=item["lifecycle"].upper()
        known=life in {"ACTIVE","正常","量产","在产"}
        return (-int(known), "生命周期有在产标记" if known else "在产状态待核对")
    if strategy=="hand":
        if re.search("BGA|QFN|WLCSP|DFN|EP|POWERPAD",package):
            return 2,"隐蔽焊点或散热焊盘，需评估工艺"
        if re.search("DIP|THROUGH|直插",package):
            return 0,"直插封装"
        if re.search("QFP|SOP|SOT",package):
            return 1,"外露引脚，仍需确认间距"
    if strategy=="compact":
        m=re.search(r"(\d{1,3}(?:\.\d+)?)\s*[×X*]\s*(\d{1,3}(?:\.\d+)?)\s*(?:MM|\))",package)
        if m and not re.search("BGA.*BALL",package):
            area=float(m[1])*float(m[2])
            return area,f"封装标注面积约 {area:g} mm²，未含外围"
    if strategy=="power":
        m=re.fullmatch(r"(\d{1,8}(?:\.\d+)?)\s*(nA|uA|μA|mA)",params.get("静态电流(Iq)","").replace("µ","μ"))
        if m:
            value=float(m[1])*{"nA":.001,"uA":1,"μA":1,"mA":1000}[m[2]]
            return value,f"目录静态电流 {value:g} μA，测试条件待复核"
    if strategy=="domestic":
        origin=params.get("品牌归属地") or params.get("品牌地区")
        if origin:
            return int(origin not in {"国产","中国","中国大陆"}),"品牌地区 "+origin
    return None,""


def shortlist(catalog, package, req, rows, progress=lambda step: None):
    module = next(m for m in package["modules"] if m["id"] == req.module)
    linked = [r["text"] for r in package["requirements"] if r["id"] in module["requirementIds"]]
    kind, target, words, rules = plan(dict(module, linked=linked), req)
    prior = {r["code"]: r for r in rows if r["module"] == req.module}
    excluded = [code for code, r in prior.items() if r["state"] == "excluded"]
    codes = [code for code, r in prior.items() if r["location"] == req.location and code not in excluded]
    codes.sort(key=lambda code: prior[code]["state"] != "preferred")
    if not words and not codes:
        raise ValueError("未识别出独立器件，请切换板载或板外，或在型号框中填入器件关键词再筛选。")
    trace, warnings = [], []

    def query(action, text):
        body = Query(module=req.module, version=req.version, action=action, query=text, refresh=req.refresh)
        body.keyword()
        try:
            result = catalog.query(body)
        except ValueError as exc:
            if str(exc).startswith("未配置"):
                raise
            trace.append(dict(action=action, query=text, failed=True))
            raise
        trace.append(dict(action=action, query=text, time=result["time"], cached=bool(result.get("cached")),
                          stale=bool(result.get("stale")), count=len(result.get("items", []))))
        return result

    batches = []
    for word in words:
        progress("寻找候选 · " + word)
        if re.fullmatch(CODE, word.upper()):
            batches.append([word.upper()])
            continue
        try:
            results = query("search", word)
        except ValueError as exc:
            if not trace or str(exc).startswith(("未配置", "请勿", "请输入")):
                raise
            warnings.append(word + " 检索未完成")
            continue
        if results.get("stale"):
            warnings.append(word + " 使用上次检索结果，供货以重新获取的详情为准")
        found = results["items"]
        batches.append([i["code"] for i in found])
        if len(words) == 1 and len(found) == 1 and not target and found[0]["code"] not in excluded:
            try:
                progress("查找商城替代料")
                more = query("alternatives", found[0]["code"])
                batches.append([i["code"] for i in more["items"]])
            except ValueError:
                warnings.append("替代料查询未完成")
    # Round-robin so a long list of package variants cannot displace every alternative.
    pool = []
    for i in range(max(map(len, batches), default=0)):
        for batch in batches:
            if i < len(batch) and batch[i] not in prior and batch[i] not in pool:
                pool.append(batch[i])
    local=[]
    if req.strategy=="domestic" and pool and not target and not req.keyword:
        try:
            progress("查找国产替代线索")
            alternatives=query("alternatives",pool[0])
            local=[p["code"] for p in alternatives["items"] if p.get("domesticAlternative") and p["code"] not in prior]
            pool=list(dict.fromkeys(pool[:1]+local[:2]+pool[1:]))
        except ValueError:
            warnings.append("暂未取得国产替代分组")
    if req.keyword:
        codes = pool[:1] + codes + pool[1:]
    else:
        codes += pool
    codes = list(dict.fromkeys(codes))
    if not codes and warnings and not batches:
        raise ValueError("商城查询未完成，请稍后重试。已保留上次结果。")
    candidates, documents = [], {}
    omitted=0
    for index, code in enumerate(codes[:MAX_PARTS], 1):
        progress(f"核对供货 {index}/{min(MAX_PARTS, len(codes))} · {code}")
        try:
            detail = query("detail", code)
        except ValueError as exc:
            if str(exc).startswith("未配置"):
                raise
            warnings.append(code + " 详情查询失败，未参与比较")
            continue
        item = detail["items"][0]
        mismatch=incompatible(module["name"],req.location,item)
        if mismatch:
            omitted+=1
            warnings.append(item["model"]+" · "+mismatch)
            continue
        progress("查证手册 · " + item["model"])
        ref = evidence(item, query, documents)
        row = evaluate(item, req, target, rules, ref, prior.get(code), bool(detail.get("stale")))
        if (not target and req.keyword and req.keyword.upper() not in (item["model"].upper(), code)
                and not (FAMILY.fullmatch(req.keyword) and item["model"].upper().startswith(req.keyword.upper()))):
            row["pending"].append("关键词关联项，需确认器件用途与替代关系")
            if not row["blockers"]:
                row["status"] = "review"
        candidates.append(row)
    if codes and not candidates and omitted<len(codes[:MAX_PARTS]):
        raise ValueError("未能读取候选详情，请重试。已保留上次结果。")
    # An equal count of packs, parts and sets does not buy the same quantity.
    units = {r["item"]["unit"] for r in candidates if r["status"] == "shortlist"}
    comparable = len(units) == 1 and "" not in units
    if not comparable and len(units) > 1:
        warnings.append("报价单位不同，不按总价排名。")
    for row in candidates:
        row["metric"],row["preference"]=preference(row,req.strategy)
        if req.strategy=="domestic" and row["item"]["code"] in local:
            row.update(metric=0, preference="商城国产替代分组，需复核替代关系")
    if req.strategy not in {"balanced","cost"} and not any(r["metric"] is not None for r in candidates):
        warnings.append("该偏好缺少可比较数据，已采用综合排序")
    def order(r):
        prefix=rank(r)[:3]
        price=rank(r)[-2:] if comparable else ()
        confidence=(-r["verified"],)
        if req.strategy=="cost":
            return prefix+price+confidence
        return prefix+(r["metric"] is None,r["metric"] or 0)+confidence+price
    candidates.sort(key=order)
    eligible = [r for r in candidates if r["status"] == "shortlist"]
    best = eligible[0] if eligible else None
    if best:
        explanation = "、".join(best["reasons"])
        if best["preference"]:
            explanation+="。"+best["preference"]
        peers = [r for r in eligible if r["verified"] == best["verified"] and r["metric"]==best["metric"]]
        if comparable and len(peers) > 1 and all(r["total"] is not None for r in peers):
            diff = Decimal(str(peers[1]["total"])) - Decimal(str(best["total"]))
            if diff:
                explanation += f"。同等查证项中，比 {peers[1]['item']['model']} 本批少 ¥{diff:,.2f}"
            else:
                explanation += "。同等查证项中有多款总价并列最低"
        if any(r["total"] is None for r in eligible):
            explanation += "。报价不全，无法确定最低采购成本"
            if len(peers) > 1 and all(r["total"] is None for r in peers):
                explanation += "，同等条件按检索顺序展示"
    elif candidates:
        explanation = "当前没有同时满足筛选条件和查证要求的候选。请查看每项原因。"
    else:
        explanation = "没有可比较的结果。可换用更短的型号或关键词，也可核对已排除记录。"
    follow = list(module["checks"])
    if kind == "mcu":
        follow.insert(0, "核对封装引脚、模拟通道、定时器及调试接口能否同时分配。")
    if kind == "motor":
        follow.insert(0, "核对每路连续电流、堵转峰值、散热条件和电源全范围。")
    return dict(version=req.version, revision=package["revision"], module=req.module, location=req.location,
                review=_fingerprint(rows, req.module), generated=datetime.now(timezone.utc).isoformat(),
                inputs=req.model_dump(exclude={"stamp", "refresh"}), words=words, target=target,
                requirements=module["requirementIds"], resources=module["resources"],
                recommendation=best["item"]["code"] if best else None, explanation=explanation,
                candidates=candidates, excluded=excluded, warnings=warnings, trace=trace,
                considered=len(codes), follow=follow, notice=NOTICE)


def run(store, pid, req, catalog, state, progress=lambda step: None):
    with store.project_lock(pid):
        package = package_for(store, pid, state(), req)
        rows = records(store, pid, req.version)
    # Never hold the project lock during remote reads or PDF extraction.
    report = shortlist(catalog, package, req, rows, progress)
    with store.project_lock(pid):
        progress("复核方案版本并保存")
        package_for(store, pid, state(), req)
        store.save(store.load(pid), EVENT, report)
        return dict(stamp=store.project_stamp(pid), reports=reports(store, pid, req.version, rows))
