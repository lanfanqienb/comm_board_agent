"""Review real pad nets independently of the routing algorithm. No automatic engineering approval."""

import re
from collections import defaultdict

from comm_board_agent.state import fragments

POWER = {"V3V3", "3V3", "5V", "V5", "VBUS", "VM", "VBAT", "BAT_IN", "VCC", "VDD"}
OUTPUTS = {"C50506": {"2", "4", "5", "7"}, "C84681": {"2"}, "C780769": {"5"}}
CAPS = {"C14663", "C15725", "C15849", "C96446", "C23630", "C57112", "C13585", "C45783"}
RES = {"C21190", "C25900", "C25804"}


def bus_resistors(parts):
    for d in parts:
        if d["code"] not in RES and not re.fullmatch(r"R[0-9]+(?:_[0-9]+)?", d["ref"]):
            continue
        values = set(d["links"].values())
        for line in values:
            if re.fullmatch(r"I2C[0-9]*_(SDA|SCL)", line):
                yield d["ref"], line, values - {line}


def missing_pulls(parts):
    nets = {n for d in parts for n in d["links"].values()}
    known = {line for _, line, other in bus_resistors(parts) if other & POWER}
    return sorted(n for n in nets - known if re.fullmatch(r"I2C[0-9]*_(SDA|SCL)", n))


def check(sheet):
    parts = sheet["parts"]
    records = [
        {"ref": d["ref"], "code": d["code"], "links": {str(p["number"]): p["net"] for p in d["pins"]}}
        for d in parts
    ]
    issues = []
    checked = set()
    index = {d["ref"]: d for d in records}

    def hit(rule, part, net, text, action, hard=True):
        issues.append(
            {
                "rule": rule,
                "ref": part,
                "net": net if net in sheet["nets"] else "",
                "text": text,
                "action": action,
                "severity": "冲突" if hard else "待查证",
                "module": "",
            }
        )

    def connects(codes, a, b):
        return [x for x in records if x["code"] in codes and set(x["links"].values()) == {a, b}]

    drivers = defaultdict(list)
    checked.add("驱动冲突与电源脚")
    for d, row in zip(parts, records, strict=True):
        ref = d["ref"]
        code = d["code"]
        links = row["links"]
        for p in d["pins"]:
            n = p["net"]
            k = p["number"]
            if not n or n == "NC":
                continue
            if k in OUTPUTS.get(code, set()):
                drivers[n].append(p["key"])
                if n == "GND" or n in POWER:
                    hit(
                        "OUTPUT_RAIL",
                        ref,
                        n,
                        f"{p['key']} 输出直接接到 {n}",
                        "断开并复核供电、驱动方式与外围。",
                    )
            if code in ("C8734", "C5269943") and p["power"] and n in {"VM", "VBUS", "5V", "V5", "BAT_IN"}:
                hit(
                    "MCU_SUPPLY",
                    ref,
                    n,
                    f"{ref} 电源脚接入 {n}",
                    "复核该网络实际电压，确认供电范围前停止输出。",
                )
        if code in CAPS | RES and len(links) == 2 and len(set(links.values())) == 1:
            hit("BYPASS", ref, "", ref + " 两端在同一网络", "复核器件两端，排除误接或被旁路。")
        if code == "C2286" and (sheet.get("mode") == "led" or sheet.get("template") and ref == "D80"):
            checked.add("LED 极性与限流")
            anode = "LED_A" if sheet["mode"] == "led" else "LED_PWR"
            if links != {"1": anode, "2": "GND"} or not connects(RES, anode, "V3V3"):
                hit("LED", ref, anode, "指示灯极性或限流路径不符", "核对正负极、串联电阻和电源方向。")
        if code == "C84681":
            checked.add("USB 与串口方向")
            if links.get("4") == "V3V3" and links.get("16") != "V3V3":
                hit(
                    "USB_PWR",
                    ref,
                    "V3V3",
                    "CH340C 的 V3 与 3.3 V 供电配置不一致",
                    "核对 VCC 和 V3 的供电模式。",
                )
            for k, wrong in (("5", "USB_DM"), ("6", "USB_DP")):
                if links.get(k) == wrong:
                    hit("USB_POLARITY", ref, wrong, ref + " USB 数据对极性颠倒", "核对连接器针序和 D+ / D−。")
        if not sheet.get("template"):
            continue
        if code in ("C8734", "C5269943"):
            checked.update(["启动与复位", "电源去耦", "调试引脚"])
            for k, net in fragments.main_pins(code == "C5269943").items():
                if net != "NC" and links.get(k) != net:
                    hit("MCU_FIXED", ref, net, f"{ref}.{k} 应接 {net}", "检查实际封装、电源与保留引脚。")
            for net in ("BOOT0", "BOOT1"):
                if not connects(RES, net, "GND"):
                    hit("BOOT", ref, net, net + " 缺少下拉", "核实启动模式与上下拉。")
            if not connects(CAPS, "NRST", "GND"):
                hit("RESET", ref, "NRST", "复位滤波缺失", "核对 NRST 外围。")
            for n in ("VCAP1", "VCAP2") if code == "C5269943" else ():
                if len(connects({"C23630"}, n, "GND")) != 1 or len(sheet["nets"].get(n, [])) != 2:
                    hit("VCAP", ref, n, n + " 独立旁路不完整", "核对独立电容和负载，勿外接其他用途。")
            required = 8 if code == "C5269943" else 5
            for num in [*range(1, 6), *range(12, 12 + required - 5)]:
                if index.get("C" + str(num)) not in connects({"C14663", "C15725"}, "V3V3", "GND"):
                    hit(
                        "DECOUPLE",
                        ref,
                        "V3V3",
                        f"C{num} 缺少对应的 100 nF 去耦",
                        "复核该供电脚的电容、接地和料号。",
                    )
        if code == "C50506":
            checked.add("驱动休眠与旁路")
            if links.get("1") != "WAKE" or not connects(RES, "WAKE", "GND"):
                hit("WAKE", ref, "WAKE", "驱动默认休眠缺少明确下拉", "复核上电、复位、故障下的使能电平。")
            for tag, a, b in [("C57112", "VCP", "VM"), ("C23630", "VINT", "GND"), ("C13585", "VM", "GND")]:
                if not connects({tag}, a, b) or (
                    tag == "C13585" and index.get("C9") not in connects({tag}, a, b)
                ):
                    hit("MOTOR_CAP", ref, a, f"{a} 至 {b} 缺少指定旁路", "复核电容值、有效容量及连接。")
            if any(
                links.get(pin) != expected for pin, expected in (("11", "VCP"), ("12", "VM"), ("14", "VINT"))
            ):
                hit(
                    "MOTOR_RAIL",
                    ref,
                    "VM",
                    "驱动电源或电荷泵引脚连接不符",
                    "核对 VM、VCP 与 VINT 的实际焊盘。",
                )
            if links.get("8") != "FAULT_N" or not connects(RES, "FAULT_N", "V3V3"):
                hit("FAULT", ref, "FAULT_N", "故障信号或上拉缺失", "核对 nFAULT 与故障采集。")
        if code == "C780769":
            checked.add("降压应用电路")
            for tag, a, b, count in [
                ("C45783", "V3V3", "GND", 2),
                ("C14663", "BST", "SW", 1),
                ("C167872", "SW", "V3V3", 1),
                ("C13585", "VM", "GND", 1),
            ]:
                if len(connects({tag}, a, b)) < count or (
                    tag == "C13585" and index.get("C20") not in connects({tag}, a, b)
                ):
                    hit(
                        "BUCK",
                        ref,
                        a,
                        f"固定输出外围不符 · {a} 至 {b}",
                        "对照 AP63203 表 2，核对自举、电感和输入输出电容。",
                    )
            if any(
                links.get(pin) != expected
                for pin, expected in (("2", "VM"), ("4", "GND"), ("5", "SW"), ("6", "BST"))
            ):
                hit("BUCK_PINS", ref, "SW", "降压使能、地或开关节点不符", "核对 EN、GND、SW 与 BST。")
            if links.get("1") != "V3V3" or links.get("3") != "VM":
                hit("BUCK_FB", ref, "V3V3", "反馈或输入接错", "核对 FB 与 VIN。")
        if code == "C154551" and links != {"1": "VM", "2": "BAT_IN"}:
            hit("POLARITY", ref, "VM", "输入二极管极性不符", "核对阴极、阳极及电池方向。")
    for net, keys in drivers.items():
        if len(keys) > 1:
            hit(
                "DRIVERS",
                keys[0].split(".")[0],
                net,
                net + " 存在多个主动输出 " + "、".join(keys),
                "检查并联许可、驱动模式及互锁。",
            )
    if any(n.startswith("I2C") for n in sheet["nets"]):
        checked.add("I²C 上拉")
    for ref, line, other in bus_resistors(records):
        if other & POWER and other != {"V3V3"}:
            hit(
                "PULL_RAIL",
                ref,
                line,
                line + " 上拉电源与预设 V3V3 不一致",
                "核对各端耐压、上拉电源及电平转换。",
                hard=bool(sheet.get("template")),
            )
    missing = missing_pulls(records)
    for net in missing:
        hit(
            "PULL",
            "",
            net,
            net + " 未发现板上上拉",
            "先确认外部上拉。需要板上上拉时可计算并预览。",
            hard=bool(sheet.get("template")),
        )
    if (sheet.get("mode") == "manual" or not sheet.get("template")) and not (
        {"C84681", "C2286"} & {d["code"] for d in records}
    ):
        hit(
            "COVERAGE",
            "",
            "",
            "自定义连接仅覆盖已知规则",
            "逐个确认其余引脚的电气方向、工作条件和接口保护。",
            False,
        )
    return {
        "checked": sorted(checked),
        "findings": issues,
        "missingPulls": missing,
        "conflicts": sum(x["severity"] == "冲突" for x in issues),
    }
