"""Assemble a versioned, local, non-authorising board review from the approved handoff."""

import json
import math
import re
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from comm_board_agent.integrations.catalog import records
from comm_board_agent.requirements.electrical import Values, signal, solve_power
from comm_board_agent.requirements.pinplan import PinInput, allocate, profile
from comm_board_agent.state import preliminary, selection

EVENT = "board_review"


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    pins: PinInput = Field(default_factory=PinInput)
    values: dict[str, Values] = Field(default_factory=dict, max_length=256)
    margin: float = Field(default=0, ge=0, le=90)
    lots: int = Field(default=5, ge=1, le=100000, strict=True)
    budget: float | None = Field(default=None, gt=0, le=1e10)
    counts: dict[str, int] = Field(default_factory=dict, max_length=600)
    inventory: dict[str, int] = Field(default_factory=dict, max_length=600)
    extras: dict[str, float] = Field(default_factory=dict, max_length=64)


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stamp: str = Field(min_length=1, max_length=100)
    version: int = Field(ge=1)
    config: Config
    action: Literal["preview", "save"] = "preview"


def fresh(iso):
    try:
        age = datetime.now(UTC) - datetime.fromisoformat(iso)
        return -60 <= age.total_seconds() <= 900
    except (TypeError, ValueError):
        return False


def chosen(package, rows, reports):
    selected = []
    for m in package["modules"]:
        mid = m["id"]
        for where in ("onboard", "external"):
            report = next((r for r in reports if r["module"] == mid and r["location"] == where), {})
            candidates = (
                {c["item"]["code"]: c for c in report.get("candidates", [])}
                if not report.get("outdated")
                else {}
            )
            explicit = [
                r for r in rows if r["module"] == mid and r["state"] == "preferred" and r["location"] == where
            ]
            code = report.get("recommendation")
            if (
                not explicit
                and code in candidates
                and not candidates[code]["stale"]
                and not candidates[code]["blockers"]
                and fresh(report.get("generated"))
                and fresh(candidates[code]["item"]["time"])
            ):
                explicit = [{"code": code, "item": candidates[code]["item"], "proposed": True}]
            for r in explicit:
                c = candidates.get(r["code"])
                # Never overwrite the user's decision with the current recommendation.
                p = c["item"] if c and not c["stale"] else r["item"]
                if selection.incompatible(m["name"], where, p):
                    continue
                selected.append(
                    {
                        "module": mid,
                        "location": where,
                        "source": "预选" if r.get("proposed") else "已选用",
                        "name": m["name"],
                        "item": p,
                        "key": mid + "/" + p["code"],
                        "blocked": bool(
                            (c and c["blockers"])
                            or any(z.get("judgment") == "conflict" for z in r.get("citations", []))
                        ),
                    }
                )
    return selected


def estimate(items, cfg, qty):
    groups = {}
    for row in items:
        p = row["item"]
        code = p["code"]
        g = groups.setdefault(code, {"item": p, "per": 0, "modules": [], "flags": []})
        g["per"] += cfg.counts.get(row["key"], 1)
        g["modules"].append(row["name"])
        if row["blocked"]:
            g["flags"].append("有参数冲突")
        if (p["model"], p["unit"]) != (g["item"]["model"], g["item"]["unit"]):
            g["flags"].append("同编号资料不一致")
        if p["time"] > g["item"]["time"]:
            g["item"] = p
    extra = sum(Decimal(str(n)) for n in cfg.extras.values()) * qty
    total = extra
    missing = 0
    lines = []
    for code, g in groups.items():
        p = g["item"]
        net = max(0, g["per"] * qty - cfg.inventory.get(code, 0))
        step = p.get("step") or 1
        buy = math.ceil(max(net, p["moq"] or 1) / step) * step if net else 0
        subtotal = Decimal(0) if not buy else selection.quote(p, buy)
        if buy:
            if not fresh(p["time"]) or not p["moq"] or "同编号资料不一致" in g["flags"]:
                subtotal = None
                g["flags"].append("起订量或报价需刷新")
            if p["stock"] not in ("充足", "有货", "现货"):
                g["flags"].append("供货需确认")
        if subtotal is None:
            missing += 1
        else:
            total += subtotal
        breaks = [t["start"] for t in p["tiers"] if t["start"] > buy]
        next_qty = (
            math.ceil(min(breaks) / step) * step if breaks and buy and fresh(p["time"]) and p["moq"] else None
        )
        next_total = selection.quote(p, next_qty) if next_qty else None
        lines.append(
            {
                "moq": p["moq"],
                "step": p.get("step"),
                "stock": p["stock"],
                "nextQty": next_qty,
                "nextTotal": float(next_total) if next_total is not None else None,
                "model": p["model"],
                "code": code,
                "buy": buy,
                "need": net,
                "per": g["per"],
                "unit": p["unit"],
                "time": p["time"],
                "modules": g["modules"],
                "flags": g["flags"],
                "subtotal": float(subtotal) if subtotal is not None else None,
            }
        )
    return {
        "lots": qty,
        "known": float(total),
        "per": float(total / qty),
        "missing": missing,
        "extra": float(extra),
        "lines": lines,
        "over": cfg.budget is not None and total > Decimal(str(cfg.budget)),
    }


def template(package, items, reports=()):
    wires = []
    by_module = {m["id"]: m for m in package["modules"]}
    supplies = {}
    for m in package["modules"]:
        for e in m["connections"]:
            if e["source"] != m["id"]:
                continue
            key = "w" + str(len(wires))
            wires.append(
                dict(
                    e,
                    key=key,
                    analog=bool(re.search("模拟|ADC", e["label"] + e["detail"], re.IGNORECASE)),
                    pull=bool(re.search(r"I[2²]C|IIC|开漏", e["label"] + e["detail"], re.IGNORECASE)),
                )
            )
            if e["kind"] == "power":
                supplies.setdefault(e["target"], []).append(key)
            if e["kind"] == "bus":
                wires.append(
                    dict(
                        wires[-1],
                        source=e["target"],
                        target=e["source"],
                        key=key + "r",
                        label=e["label"] + " · 反向",
                    )
                )
    for w in wires:
        base = {}
        provenance = []
        if w["kind"] == "power":
            parents = supplies.get(w["source"], [])
            if len(parents) == 1:
                base["upstream"] = parents[0]
            text = w["label"] + " " + w["detail"]
            volts = re.findall(r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*V(?![A-Za-z])", text, re.IGNORECASE)
            if (
                len(set(volts)) == 1
                and 0 < float(volts[0]) <= 10000
                and not re.search("[~～至±–—-]|最高|最低|至少|不超过", text)
            ):
                base["voltage"] = float(volts[0])
                provenance.append("工作点取自方案")
        for mid, fields in [
            (w["target"], {"vih": "输入高电平阈值VIH", "vil": "输入低电平阈值VIL"}),
            (w["source"], {"voh": "输出高电平VOH", "vol": "输出低电平VOL"}),
        ]:
            parts = [i for i in items if i["module"] == mid and not i["blocked"]]
            if len(parts) != 1:
                continue
            p = parts[0]["item"]
            if w["kind"] == "power":
                if mid != w["target"] or len(supplies.get(mid, [])) != 1:
                    continue
                param = "电机驱动电压(Vm)" if "电机驱动" in by_module[mid]["name"] else "工作电压"
                rng = selection.value_of(p["params"].get(param, ""), "V")
                if rng and rng[-1] <= 10000:
                    base.update(low=rng[0], high=rng[1])
                    provenance.append(p["code"] + " 商城" + param)
            else:
                for k, name in fields.items():
                    raw = p["params"].get(name, "")
                    hit = re.fullmatch(r"(\d+(?:\.\d+)?)\s*V", raw)
                    if hit and float(hit[1]) <= 10000:
                        base[k] = float(hit[1])
                        provenance.append(p["code"] + " 商城" + name)
        endpoints = {w["source"], w["target"]}
        basis = "|".join(sorted(i["key"] + "/" + i["location"] for i in items if i["module"] in endpoints))
        w.update(base=base, provenance=provenance, basis=basis)
        if w["kind"] != "power" or len(supplies.get(w["target"], [])) != 1:
            continue
        loads = [
            i for i in items if i["module"] == w["target"] and not i["blocked"] and i["location"] == "onboard"
        ]
        if len(loads) != 1:
            continue
        part = loads[0]["item"]
        ref = next(
            (
                c["evidence"]
                for r in reports
                if not r.get("outdated") and r["module"] == w["target"] and r["location"] == "onboard"
                for c in r["candidates"]
                if c["item"]["code"] == part["code"]
                and c["item"]["model"] == part["model"]
                and not c["stale"]
                and not c["blockers"]
                and (c.get("evidence") or {}).get("source") == "原厂手册"
            ),
            {},
        )
        facts = ref.get("facts", {})
        fact = facts.get("voltage") or facts.get("vin") or facts.get("motorVoltage")
        if fact:
            lo, hi = fact["value"]
            if "low" in base and (base["low"], base["high"]) != (lo, hi):
                w["discrepancy"] = "商城与原厂工作范围不同，需核实适用条件"
            base.update(low=lo, high=hi)
            provenance.append(f"{part['code']} · {ref['file']} 第 {fact['page']} 页 · {fact['quote']}")
            w["reference"] = dict(url=ref["url"], page=fact["page"], digest=ref["digest"])
    return wires


def build(package, rows, reports, cfg):
    if (
        any(not 1 <= n <= 10000 for n in cfg.counts.values())
        or any(not 0 <= n <= 10000000 for n in cfg.inventory.values())
        or any(not 0 <= n <= 1e8 for n in cfg.extras.values())
    ):
        raise ValueError("请检查每板用量、库存与配套费用。")
    items = chosen(package, rows, reports)
    modules = package["modules"]
    mcu = next((m for m in modules if re.search(r"主控|微控制器|单片机|MCU", m["name"], re.IGNORECASE)), None)
    if not mcu:
        mcu = next((m for m in modules if re.search("STM32", m["role"], re.IGNORECASE)), None)
    controller = [i for i in items if mcu and i["module"] == mcu["id"] and i["location"] == "onboard"]
    chip = next((i["item"]["model"] for i in controller if profile(i["item"]["model"])), "")
    if not chip and mcu and not controller:
        chip = selection._target(" ".join(mcu["resources"] + [mcu["role"]]))
    active = cfg.pins.chip or chip
    result = allocate(cfg.pins.model_copy(update={"chip": active}), mcu["resources"] if mcu else [])
    if cfg.pins.chip and controller and active.upper() != chip.upper():
        result["notes"].append("正在试排的型号与当前选型不同。")
        if result["state"] == "pass":
            result["state"] = "pending"
    if cfg.pins.chip and not controller:
        result["notes"].append("当前仅按试排型号检查，尚未关联已选主控。")
        if result["state"] == "pass":
            result["state"] = "pending"
    result.update(chip=active, suggested=chip, module=mcu["id"] if mcu else "")
    wires = template(package, items, reports)
    if set(cfg.values) - {w["key"] for w in wires}:
        raise ValueError("连接已变化，请重新加载本版方案。")
    rails = {}
    for w in wires:
        v = Values(**{**w["base"], **cfg.values.get(w["key"], Values()).model_dump(exclude_unset=True)})
        w["values"] = v.model_dump(exclude_none=True)
        if w["kind"] == "power":
            rails[w["key"]] = v
        else:
            if v.signalType:
                w.update(analog=v.signalType == "analog", pull=v.signalType == "openDrain")
            w.update(signal(v, w["analog"], w["pull"]))
    power = solve_power(rails, cfg.margin)
    for w in wires:
        if w["key"] in power:
            w.update(power[w["key"]])
    # A saved electrical assumption cannot silently follow a replacement part.
    for w in wires:
        basis = w["values"].get("basis")
        w["recheck"] = basis is not None and basis != w["basis"]
        if w.get("discrepancy"):
            w["missing"].append(w["discrepancy"])
            if w["state"] == "pass":
                w["state"] = "pending"
        if w["recheck"]:
            w["missing"].insert(0, "关联器件已变化，请重新核对手填条件")
            if w["state"] == "pass":
                w["state"] = "pending"
    used = {i["module"] for i in items}
    # Do not keep counting removed parts' costs.
    pricing = cfg.model_copy(update={"extras": {k: v for k, v in cfg.extras.items() if k in used}})
    stored = cfg.model_dump(exclude_unset=True)
    for w in wires:
        manual = stored.get("values", {}).get(w["key"])
        if manual and manual.get("basis") is None:
            manual["basis"] = w["basis"]
    return {
        "version": package["version"],
        "revision": package["revision"],
        "config": stored,
        "notice": selection.NOTICE,
        "pins": result,
        "wires": wires,
        "items": items,
        "unpriced": [m["name"] for m in modules if m["id"] not in used],
        "costs": [estimate(items, pricing, n) for n in dict.fromkeys([cfg.lots, 1, 5, 10])],
    }


def config(store, pid, package):
    with store._connect() as db:
        row = db.execute(
            "SELECT payload FROM events WHERE project_id=? AND event_type=? AND "
            "json_extract(payload,'$.version')=? ORDER BY id DESC LIMIT 1",
            (pid, EVENT, package["version"]),
        ).fetchone()
    if row and (saved := json.loads(row[0]))["revision"] == package["revision"]:
        return Config.model_validate(saved["config"])
    return Config()


def review(store, pid, view, req):
    current = preliminary.latest(store, pid, view) or {}
    package = current.get("handoff")
    if (
        not package
        or package["version"] != req.version
        or package["revision"] != view["current_revision_id"]
        or preliminary.blocked(view)
        or store.project_stamp(pid) != req.stamp
    ):
        raise ValueError("方案已变化，请确认当前版本后再核对。")
    rows = records(store, pid, req.version)
    result = build(package, rows, selection.reports(store, pid, req.version, rows), req.config)
    if req.action == "save":
        store.save(
            store.load(pid),
            EVENT,
            {"version": req.version, "revision": package["revision"], "config": result["config"]},
        )
    return {"stamp": store.project_stamp(pid), "board": result}
