"""Build a reproducible *review draft*, separate from the approved architecture and EDA files."""

import re
from collections import defaultdict
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from comm_board_agent.integrations import library
from comm_board_agent.integrations.catalog import Query
from comm_board_agent.requirements import corners
from comm_board_agent.state import advisor, board, selection


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cases: dict[str, dict[str, corners.Override]] = Field(default_factory=dict, max_length=6)
    ports: dict[str, corners.Port] = Field(default_factory=dict, max_length=256)
    notes: dict[str, Annotated[str, Field(max_length=600)]] = Field(default_factory=dict, max_length=200)
    nets: dict[str, Annotated[str, Field(max_length=48, pattern=r"^[\w+./-]*$")]] = Field(
        default_factory=dict, max_length=6000
    )


def slots(history):
    return {
        mid + "-" + str(i) + "-" + advisor.digest(part)[:12]: dict(part, module=mid)
        for mid, m in history.get("plan", {}).get("modules", {}).items()
        for i, part in enumerate(m["parts"])
    }


def assemble(package, rows, reports, cfg, history):
    result = board.build(package, rows, reports, cfg)
    chosen = list(result["items"])
    names = {m["id"]: m["name"] for m in package["modules"]}
    links = history.get("link", {}).get("links", {})
    counts = dict(cfg.counts)
    for k, slot in slots(history).items():
        if k not in links:
            continue
        link = links[k]
        mid = slot["module"]
        counts[k] = link["count"]
        blocked = any(
            r["module"] == mid and r["code"] == link["item"]["code"] and r["state"] == "excluded"
            for r in rows
        )
        chosen.append(
            {
                "key": k,
                "module": mid,
                "name": names[mid] + " · " + slot["role"],
                "item": link["item"],
                "blocked": blocked,
                "source": "配套试选",
                "location": "onboard",
            }
        )
    # If no primary decision exists, allow previewing the last suggested geometry, never price or approve it.
    shown = {(i["module"], i["location"]) for i in chosen if i["source"] != "配套试选"}
    for r in reports:
        if r.get("outdated") or (r["module"], r["location"]) in shown or r["location"] != "onboard":
            continue
        c = next(
            (c for c in r["candidates"] if c["item"]["code"] == r["recommendation"] and not c["blockers"]),
            None,
        )
        if c:
            chosen.append(
                {
                    "key": r["module"] + "/" + c["item"]["code"],
                    "module": r["module"],
                    "name": names[r["module"]],
                    "item": c["item"],
                    "blocked": False,
                    "source": "历史预选",
                    "location": "onboard",
                }
            )
    # Price expiry removes a part from the estimate, not from an existing engineering draft.
    if any(c["source"] == "历史预选" for c in chosen):
        frozen = [
            dict(c, state="preferred", code=c["item"]["code"]) for c in chosen if c["source"] == "历史预选"
        ]
        result = board.build(package, rows + frozen, reports, cfg)
    return result, chosen, counts


def prepare(event, req, package, rows, reports, cfg, history, progress, catalog):
    if req.action == "link":
        options = slots(history)
        if req.part not in options:
            raise ValueError("配套清单已更新，请重新选择。")
        links = {k: v for k, v in history.get("link", {}).get("links", {}).items() if k in options}
        if req.code:
            mid = options[req.part]["module"]
            query = Query(module=mid, version=req.version, action="detail", query=req.code)
            code = query.keyword()
            if any(r["state"] == "excluded" and r["module"] == mid and r["code"] == code for r in rows):
                raise ValueError("本模块已排除此器件。")
            detail = catalog.query(query)
            if detail.get("stale") or not detail["items"] or detail["items"][0]["code"] != code:
                raise ValueError("请刷新详情，核实编号后再试。")
            links[req.part] = {"item": detail["items"][0], "count": req.count}
        else:
            links.pop(req.part, None)
        event["links"] = links
        return
    if req.action == "eda":
        _, chosen, _ = assemble(package, rows, reports, cfg, history)
        codes = list(
            dict.fromkeys(
                c["item"]["code"] for c in chosen if c["location"] == "onboard" and not c["blocked"]
            )
        )
        if len(codes) > 60:
            raise ValueError("本轮查库最多处理 60 种板上器件。")
        event.update(geometry=library.lookup(codes, progress), codes=codes)
        return
    result = build(package, rows, reports, cfg, history)
    if result["digest"] != req.digest:
        raise ValueError("选型、报价时效或连接已变化，请重新载入。")
    if req.action == "confirm":
        if result["blockers"]:
            raise ValueError("请处理所有阻塞项后再确认绘图准备记录。")
        event["digest"] = result["digest"]
        return
    try:
        settings = Settings.model_validate(req.settings)
    except ValidationError:
        raise ValueError("请核对输入范围，网络名只支持字母、汉字、数字及 _ + . / -。") from None
    event.update(
        settings=settings.model_dump(exclude_none=True), basis=result["basis"], scopes=result["scopes"]
    )
    draft = build(package, rows, reports, cfg, {**history, "save": event})
    if set(settings.nets) - {pin["key"] for d in draft["devices"] for pin in d["pins"]}:
        raise ValueError("存在已失效的引脚编号，请重新载入。")
    if set(settings.notes) - set(draft["names"]):
        raise ValueError("模块已变化。")


def scopes_for(b, chosen, counts, eda, history):
    # Keep edits on unaffected modules even if another module is replaced or repriced.
    modules = defaultdict(list)
    parts = {}
    for item in chosen:
        p = item["item"]
        mid = item["module"]
        geometry = [d for d in eda.get("geometry", []) if d["code"] == p["code"]]
        part = advisor.digest(
            [
                p["code"],
                p["model"],
                p["package"],
                item["location"],
                counts.get(item["key"], 1),
                geometry,
                b["pins"]["assignments"] if b["pins"]["module"] == mid else [],
            ]
        )
        modules[mid].append(part)
        parts[item["key"]] = part
    notes = {
        k: advisor.digest([sorted(modules[k]), plan])
        for k, plan in history.get("plan", {}).get("modules", {}).items()
    }
    for k, v in modules.items():
        if k not in notes:
            notes[k] = advisor.digest(sorted(v))
    wires = {
        w["key"]: advisor.digest(
            [w["basis"], w["values"], sorted(modules[w["source"]]), sorted(modules[w["target"]])]
        )
        for w in b["wires"]
    }
    return {"parts": parts, "notes": notes, "wires": wires}


def retained(saved, scopes):
    prior = saved.get("scopes", {})

    def same(category, k):
        return prior.get(category, {}).get(k) == scopes[category].get(k)

    data = Settings.model_validate(saved.get("settings", {}))
    data.nets = {k: v for k, v in data.nets.items() if same("parts", k.rsplit("/", 2)[0])}
    data.notes = {k: v for k, v in data.notes.items() if same("notes", k)}
    data.ports = {k: v for k, v in data.ports.items() if same("wires", k)}
    data.cases = {
        case: {k: v for k, v in opts.items() if same("wires", k)} for case, opts in data.cases.items()
    }
    return data


def build(package, rows, reports, cfg, history):
    b, chosen, counts = assemble(package, rows, reports, cfg, history)
    names = {m["id"]: m["name"] for m in package["modules"]}
    eda = history.get("eda", {})
    saved = history.get("save", {})
    basis = advisor.digest(
        [
            sorted((i["key"], i["item"]["code"], i["location"], counts.get(i["key"], 1)) for i in chosen),
            b["config"],
            b["pins"]["assignments"],
            eda.get("geometry", []),
            history.get("plan", {}).get("modules", {}),
        ]
    )
    reset = bool(saved and saved["basis"] != basis)
    scopes = scopes_for(b, chosen, counts, eda, history)
    settings = retained(saved, scopes) if reset else Settings.model_validate(saved.get("settings", {}))
    reset = reset and settings.model_dump(exclude_none=True) != saved["settings"]
    cases = corners.simulate(b["wires"], settings.cases, cfg.margin)
    ports = corners.ports(b["wires"], settings.ports)
    issues = []

    def warn(mid, text, tab, target=""):
        issues.append({"module": mid, "text": text, "tab": tab, "target": target})

    devices = []
    nets = defaultdict(list)
    references = defaultdict(list)
    for row in rows:
        for cit in row.get("citations", []):
            if row["state"] == "preferred":
                references[row["module"]].append(dict(cit, code=row["code"]))
    for i, c in enumerate(chosen):
        p = c["item"]
        mid = c["module"]
        onboard = c["location"] == "onboard"
        count = counts.get(c["key"], 1)
        main = mid == b["pins"]["module"] and c["source"] != "配套试选" and onboard
        match = main and b["pins"]["chip"].upper() == p["model"].upper()
        geom = (
            library.verify(p, eda.get("geometry", []), b["pins"]["pads"] if match else []) if onboard else {}
        )
        if main and not match:
            warn(mid, "主控试排型号与库器件不一致", "eda", "part-" + c["key"])
        ref = ("U" if onboard else "EXT") + str(i + 1)
        if mismatch := selection.incompatible(names[mid], c["location"], p):
            warn(mid, mismatch, "plan")
        if c["blocked"]:
            warn(mid, "当前器件存在冲突或已排除", "plan")
        if c["source"] in ("历史预选", "预选"):
            warn(mid, "候选尚未由用户选用", "plan")
        if onboard and geom.get("state") != "pass":
            warn(mid, p["model"] + " 的库映射需核对", "eda", "part-" + c["key"])
        if onboard and count > 100:
            warn(mid, "每种器件仅展开前 100 个实例", "eda", "part-" + c["key"])
        if c["source"] == "配套试选" and (
            p["stock"] not in ("现货", "有货", "充足") or not board.fresh(p["time"])
        ):
            warn(mid, p["model"] + " 配套件供货待刷新", "plan")
        pins = []
        mapping = {str(x["number"]): x["id"] for x in b["pins"]["assignments"]} if match else {}
        for j in range(min(count, 100)):
            for a in geom.get("pins", []):
                n = a["number"]
                key = c["key"] + "/" + str(j) + "/" + n
                instance = ref if count == 1 else ref + "_" + str(j + 1)
                net = settings.nets.get(key, "")
                pins.append(dict(a, key=key, ref=instance, net=net, suggested=mapping.get(n, "")))
                if net and net.upper() != "NC":
                    nets[net].append({"ref": instance, "number": n, "pin": a["name"], "module": mid})
        if any(
            x["net"].upper() == "NC"
            and (x["suggested"] or re.fullmatch(r"V(?:SS|DD)(?:A|_?\d+)?|GND", x["name"].upper()))
            for x in pins
        ):
            warn(mid, p["model"] + " 存在电源脚或试排信号被标为未接", "eda", "part-" + c["key"])
        if any(not x["net"] for x in pins):
            warn(mid, p["model"] + " 有引脚未分配，未接请标 NC", "eda", "part-" + c["key"])
        devices.append(
            dict(
                **{k: c[k] for k in ("key", "module", "location", "name", "source")},
                ref=ref,
                count=count,
                model=p["model"],
                code=p["code"],
                package=p["package"],
                geometry={k: v for k, v in geom.items() if k != "pins"},
                pins=pins,
            )
        )
    for r in reports:
        if r.get("outdated"):
            continue
        for candidate in r["candidates"]:
            p = candidate["item"]
            ref = candidate.get("evidence") or {}
            for fact in [*ref.get("passages", []), *ref.get("facts", {}).values()][:14]:
                references[r["module"]].append(
                    dict(
                        fact,
                        code=p["code"],
                        file=ref["file"],
                        url=ref["url"],
                        source=ref["source"],
                        digest=ref["digest"],
                    )
                )
    for d in devices:
        if (
            d["location"] == "onboard"
            and d["source"] == "已选用"
            and not any(
                x["code"] == d["code"]
                and (x.get("source") == "原厂手册" or x.get("judgment") == "consistent")
                for x in references[d["module"]]
            )
        ):
            warn(
                d["module"],
                d["model"] + " 缺少对应的原厂资料或已核对的规格书摘录",
                "eda",
                "note-" + d["module"],
            )
    for mid in names:
        if not any(i["module"] == mid and i["source"] in ("已选用", "预选", "历史预选") for i in chosen):
            warn(mid, "尚未明确选用器件或板外模块", "plan")
        if not settings.notes.get(mid, "").strip():
            warn(mid, "待记录原厂应用电路依据和人工复核结论", "eda", "note-" + mid)
    for name, connections in nets.items():
        labels = {x["pin"].upper() for x in connections}
        if any(re.fullmatch(r"VSS(?:A|_?\d+)?|GND", s) for s in labels) and any(
            re.fullmatch(r"VDD(?:A|_?\d+)?|VCC", s) for s in labels
        ):
            warn(connections[0]["module"], "网络 " + name + " 同时包含电源和地，请检查短接", "eda")
        if len(connections) < 2:
            warn(connections[0]["module"], "网络 " + name + " 只有一个端点", "eda")
    if not nets:
        warn("", "尚未建立器件级连接", "eda")
    if b["pins"]["module"] and b["pins"]["state"] != "pass":
        warn(b["pins"]["module"], "主控资源分配需复核", "check")
    for w in b["wires"]:
        if w["state"] != "pass":
            warn(w["target"], w["label"] + " · " + (w["errors"] + w["missing"])[0], "check")
    for r in ports:
        if r["state"] != "pass":
            warn(
                r["target"],
                r["label"] + " · " + (r["issues"] or ["接口资源未复核"])[0],
                "check",
                "port-" + r["key"],
            )
    for case in cases:
        if case["failed"]:
            warn("", case["title"] + "工况超限", "check", "case-" + case["id"])
        elif case["rails"] and case["state"] == "pending":
            warn("", case["title"] + "工况数据不完整", "check", "case-" + case["id"])
    options = slots(history)
    for k, v in options.items():
        if k in history.get("link", {}).get("links", {}):
            v["link"] = history["link"]["links"][k]
        elif not settings.notes.get(v["module"], "").strip():
            v["unresolved"] = True
    priced = [
        c
        for c in chosen
        if c["source"] != "历史预选"
        and not selection.incompatible(names[c["module"]], c["location"], c["item"])
    ]
    extras = {k: v for k, v in cfg.extras.items() if k in {c["module"] for c in priced}}
    costs = board.estimate(priced, cfg.model_copy(update={"counts": counts, "extras": extras}), cfg.lots)
    digest = advisor.digest(
        [basis, settings.model_dump(), issues, devices, references, package["version"], package["revision"]]
    )
    return {
        "version": package["version"],
        "revision": package["revision"],
        "names": names,
        "basis": basis,
        "scopes": scopes,
        "reset": reset,
        "settings": settings.model_dump(exclude_none=True),
        "cases": cases,
        "ports": ports,
        "devices": devices,
        "nets": nets,
        "parts": options,
        "references": references,
        "wires": b["wires"],
        "pins": b["pins"],
        "costs": costs,
        "blockers": issues,
        "digest": digest,
        "edaTime": eda.get("time"),
        "confirmed": not issues and history.get("confirm", {}).get("digest") == digest,
        "scope": "绘图前复核草案，仅供评审。未授权写入原理图或下单，需另行核对外围、封装尺寸、全部连接与实板表现。",
    }
