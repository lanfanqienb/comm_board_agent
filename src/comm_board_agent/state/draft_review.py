"""Draft-only change sets and an evidence ledger. No promotion to engineering approval."""

import re
from collections import Counter

from comm_board_agent.state import advisor, electrical_review, fragments, synthesis

OPTIONS = {
    "power": ("2S 输入与降压", r"2S|两节|降压|防反接"),
    "filters": ("模拟输入滤波", r"滤波|RC低通"),
    "test": ("PWM 测试口", r"测试点|测试口"),
    "gpio": ("备用 2 路 GPIO", r"GPIO|备用引脚|备用通用口"),
    "uart": ("调试串口", r"UART|串口"),
    "spi": ("软件 SPI 显示", r"SPI"),
    "alt": ("试用另一款 100 nF", r"换电容|便宜|省钱|低价|降本|100\s*NF"),
}


def propose(sheet, request):
    if request.startswith("试算/"):
        return synthesis.update(sheet, request[3:])
    if not sheet.get("template") or sheet["mode"] != "auto":
        raise ValueError("只可调整项目自动生成的主控草案。")
    options = set(sheet["options"])
    text = request.strip().upper()
    if not text or re.search(r"不|别|取消|删除|移除|撤回|去掉|无需|保留原|改回|维持原|禁止", text):
        raise ValueError("请单独描述需要增加的功能。移除上次调整可选撤销。")
    keys = {key for key, (_, pattern) in OPTIONS.items() if re.search(pattern, text)}
    if not keys:
        raise ValueError("未识别修改，请从下面的可用调整中选择。")
    if "filters" in keys and any(k.startswith(("rc/", "sense/")) for k in options):
        raise ValueError("已有输入调理，使用试算重新选择参数。")
    if not keys - options:
        raise ValueError("草案已包含这些调整。")
    if "power" in keys and any(d["code"] == "C780769" for d in sheet["parts"]):
        raise ValueError("已有板上降压电路。")
    if "gpio" in keys and any(
        qty not in ("2", "两", "二")
        for qty in re.findall(
            r"(\d+|[一二三四五六七八九十两]+)\s*(?:路|个|根)?\s*(?:备用\s*)?(?:GPIO|备用引脚|备用通用口)",
            text,
        )
    ):
        raise ValueError("当前仅支持一次预留两路 GPIO。")
    return sorted(options | keys)


def changes(before, after):
    def index(s):
        result = {}
        for d in s["parts"]:
            details = [d.get("value"), d.get("package"), d["model"], d["role"]]
            label = " · ".join(dict.fromkeys(x for x in details if x))
            result[d["ref"]] = (label, d.get("code"), {p["number"]: p["net"] for p in d["pins"]})
        return result

    old, new = index(before), index(after)
    rows = []
    for ref in sorted(old.keys() | new.keys()):
        if old.get(ref) == new.get(ref):
            continue
        a, b = old.get(ref), new.get(ref)
        pins = []
        if a and b:
            pins = [
                f"{ref}.{k}　{a[2].get(k, '—')} → {b[2].get(k, '—')}"
                for k in sorted(a[2].keys() | b[2].keys())
                if a[2].get(k) != b[2].get(k)
            ]
        rows.append(
            {
                "ref": ref,
                "before": a[0] if a else "",
                "after": b[0] if b else "",
                "pins": pins,
            }
        )
    return {
        "rows": rows,
        "token": advisor.digest([before["digest"], after["digest"]]),
        "options": after["options"],
        "errors": after["errors"],
        "notes": [n for n in after["notes"] if n not in before["notes"]],
        "affected": [
            page["title"]
            for page in after["pages"]
            if page["digest"] not in {p["digest"] for p in before["pages"]}
        ],
    }


def proposed_pins(sheet):
    if not sheet or sheet["mode"] != "auto":
        return []
    roles = {
        "FAULT_N": "低有效故障输入",
        "WAKE": "默认低电平输出",
        "DBG_TX": "串口发送",
        "DBG_RX": "串口接收",
    }
    return [
        {
            "number": p["number"],
            "pin": p["name"],
            "id": p["net"],
            "fn": roles.get(p["net"], "软件 SPI" if p["net"].startswith("DISP_") else "备用 GPIO"),
        }
        for d in sheet["parts"]
        if d["code"] in ("C8734", "C5269943")
        for p in d["pins"]
        if p["net"] in roles or p["net"].startswith(("DISP_", "SPARE"))
    ]


def audit(report, sheet, receipt):
    sample = sheet["mode"] in fragments.SAMPLES
    devices = [] if sample else report["devices"]
    reviewed = bool(
        receipt
        and not receipt.get("errors")
        and receipt.get("fileDigest")
        and not sheet["errors"]
        and receipt.get("pins") == sum(len(d["pins"]) for d in sheet["parts"])
        and receipt.get("count") == len(sheet["parts"])
        and receipt.get("drc") is True
        and receipt.get("nets") == len(sheet["nets"])
        and not receipt.get("overlaps")
    )
    parts = {d["ref"]: d for d in sheet["parts"]}
    by_module = {}
    verified = set()
    ledger = {}
    for item in devices:
        if item["location"] != "onboard":
            continue
        refs = (
            [item["ref"]]
            if item["count"] == 1
            else [item["ref"] + "_" + str(i + 1) for i in range(item["count"])]
        )
        by_module.setdefault(item["module"], refs[0])
        complete = True
        for ref in refs:
            d = parts.get(ref)
            if not d or any(item[k] != d[k] for k in ("code", "model", "package")):
                complete = False
                continue
            upstream = {p["number"]: p for p in item["pins"] if p["ref"] == ref}
            actual = {p["number"]: p for p in d["pins"]}
            if (
                not actual
                or set(actual) != set(upstream)
                or any(
                    not p["net"]
                    or p["name"] != upstream[n]["name"]
                    or (upstream[n]["net"] and upstream[n]["net"].upper() != p["net"])
                    for n, p in actual.items()
                )
            ):
                complete = False
            refs_for_code = [
                f for f in report.get("references", {}).get(item["module"], []) if f["code"] == item["code"]
            ]
            ledger[ref] = {
                "id": item["key"],
                "module": item["module"],
                "origin": item["source"],
                "approved": item["source"] == "已选用",
                "evidence": [
                    {k: f.get(k) for k in ("source", "page", "file", "digest", "judgment")}
                    for f in refs_for_code[:12]
                ],
            }
        for ref in refs:
            if ref in ledger:
                ledger[ref]["pinMatch"] = reviewed and complete
        if reviewed and complete:
            verified.add("part-" + item["key"])
    for ref, d in parts.items():
        ledger.setdefault(
            ref,
            {
                "id": "draft/" + ref + "/" + d["code"],
                "module": "",
                "origin": d["origin"],
                "approved": False,
                "evidence": [],
            },
        )
        ledger[ref].update(
            page=d["page"], code=d["code"], model=d["model"], package=d["package"], readback=reviewed
        )
    linked = {
        x.split(".")[0]
        for ends in sheet["nets"].values()
        if len({v.split(".")[0] for v in ends}) > 1
        for x in ends
    }
    onboard = [i for i in devices if i["location"] == "onboard"]
    complete_board = bool(
        reviewed
        and onboard
        and len(verified) == len(onboard)
        and any(i in linked and not l["id"].startswith("draft/") for i, l in ledger.items())
    )
    pending = []
    resolved = []
    tasks = []

    def add(severity, text, action, ref="", net="", mid=""):
        tasks.append(
            {
                "severity": severity,
                "text": text,
                "action": action,
                "ref": ref if ref in parts else "",
                "net": net if net in sheet["nets"] else "",
                "module": mid,
            }
        )

    for issue in [] if sample else report["blockers"]:
        text = issue["text"]
        mid = issue["module"]
        if issue["tab"] == "eda" and (
            (issue.get("target") in verified and text.endswith("有引脚未分配，未接请标 NC"))
            or (complete_board and text == "尚未建立器件级连接")
        ):
            resolved.append(dict(issue, evidence="新会话回读 · 仅本版草案的结构已核对"))
            continue
        pending.append(issue)
        wire = next(
            (
                w
                for w in report.get("wires", [])
                if w["target"] == mid and text.startswith(w["label"] + " · ")
            ),
            None,
        )
        conflict = bool(wire and wire.get("errors")) or any(
            x in text for x in ("冲突", "短接", "不一致", "已排除", "被标为未接")
        )
        kind = "冲突" if conflict else "待决定" if "选用" in text else "待查证"
        action = {
            "plan": "回到选型核对型号、安装位置和数量。",
            "eda": "补充引脚或对应手册依据，在绘图准备中复核。",
            "check": "在整板检查补齐工作条件并复算。",
        }[issue["tab"]]
        if wire:
            action = " / ".join(wire["errors"] + wire["missing"]) + "。" + action
        add(kind, text, action, by_module.get(mid, ""), mid=mid)
    rules = electrical_review.check(sheet)
    tasks.extend(rules["findings"])
    for page in sheet["pages"]:
        for warning in page.get("quality", {}).get("warnings", []):
            add("待查证", page["title"] + " · " + warning, "打开原图检查位置和实际连接。")
    for error in sheet["errors"]:
        if any(x["text"] == error for x in rules["findings"]):
            continue
        add("冲突", error, "先修正连接或查库问题。", error.split(".")[0].split(" ")[0])
    for error in (receipt or {}).get("errors", [])[:12]:
        add("冲突", error, "保留原工程，重新生成独立副本比对。")
    codes = {d["code"]: d["ref"] for d in parts.values()}
    questions = []
    if "C50506" in codes and sheet.get("template"):
        drv = codes["C50506"]
        add(
            "待查证",
            "PWM 归零仍可能反转",
            "IN1=0、IN2=1 为反转。验证上电、复位、故障及编码器断线时的休眠、双输入和人工恢复时序。",
            drv,
            "WAKE",
        )
        add(
            "待查证",
            "未设置外部采样限流",
            "按双电机堵转、刹车回灌和电池边界复算母线、驱动散热和连接器。",
            drv,
            "VM",
        )
        if any("电机" in report["names"].get(t["module"], "") and t["severity"] == "待决定" for t in tasks):
            questions.append("电机已经买好了吗？有型号或铭牌就能继续核对堵转电流。")
    if "C780769" in codes and sheet.get("template"):
        add(
            "待查证",
            "电池防护和转换余量",
            "串联防反不能代替电芯保护。按电池低端电压、二极管压降、负载、效率与温升核算。",
            codes["C780769"],
            "VM",
        )
    if "ADC1" in sheet["nets"] and sheet.get("template"):
        add(
            "待查证",
            "模拟量范围与参考电压",
            "核对最高输出和断电倒灌。输入 RC 只能滤波，不能代替限压。",
            net="ADC1",
        )
    connectors = Counter(d["code"] for d in parts.values() if d["ref"].startswith("J"))
    for code, count in connectors.items():
        if count > 1:
            refs = [ref for ref, d in parts.items() if d["code"] == code]
            add(
                "优化",
                "、".join(refs) + " 使用同款接口",
                "核对线序及误插后果，优先采用不同防呆结构和明确的丝印。",
                refs[0],
            )
    if not sample:
        for t in tasks:
            if t["severity"] != "待决定" or "候选" in t["text"]:
                continue
            name = report["names"].get(t["module"], "")
            if re.search("电池", name):
                questions.append("电池包是否自带保护，充电是在板外完成吗？")
            if re.search("循迹|传感器", name):
                questions.append(f"{name}已有模块型号或输出范围吗？")
    tasks.sort(key=lambda t: ["冲突", "待决定", "待查证", "优化"].index(t["severity"]))
    return {
        "blocks": pending,
        "resolved": resolved,
        "issues": tasks,
        "rules": rules,
        "ledger": ledger,
        "questions": list(dict.fromkeys(questions))[:3],
        "verified": reviewed,
        "wires": [] if sample else report.get("wires", []),
        "cases": [] if sample else report.get("cases", []),
    }
