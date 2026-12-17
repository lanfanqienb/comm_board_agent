"""One pin-level representation drives the screen, purchasing list and native drawing."""

import re
from collections import defaultdict

from comm_board_agent.integrations import library
from comm_board_agent.state import (
    advisor,
    electrical_review,
    fragments,
    layout,
    synthesis,
)

# Part identity is fixed, stock/price and library geometries are always queried separately.
PARTS = {
    **fragments.PARTS,
    "C8734": ("STM32F103C8T6", "LQFP-48(7x7)", "主控"),
    "C50506": ("DRV8833PWPR", "TSSOP-16-EP", "双 H 桥"),
    "C21190": ("0603WAF1001T5E", "0603", "1 kΩ"),
    "C2286": ("KT-0603R", "0603", "红色 LED"),
    "C25804": ("0603WAF1002T5E", "0603", "10 kΩ"),
    "C25900": ("0402WGF4701TCE", "0402", "4.7 kΩ"),
    "C14663": ("CC0603KRX7R9BB104", "0603", "100 nF"),
    "C15849": ("CL10A105KB8NNNC", "0603", "1 µF"),
    "C96446": ("CL10A106MA8NRNC", "0603", "10 µF"),
    "C23630": ("CL10A225KO8NNNC", "0603", "2.2 µF"),
    "C57112": ("0603B103K500NT", "0603", "10 nF"),
    **{
        code: (f"B-2100S{n:02d}P-A110", "插件,P=2.54mm", f"排针 {n}P")
        for code, n in [
            ("C124375", 2),
            ("C124376", 3),
            ("C124378", 4),
            ("C124379", 5),
            ("C124380", 6),
            ("C124381", 8),
        ]
    },
}
ST = "https://www.st.com/resource/en/application_note/an2586-getting-started-with-stm32f10xxx-hardware-development-stmicroelectronics.pdf#page=8"
TI = "https://www.ti.com/lit/ds/symlink/drv8833.pdf#page=15"
POWER = "V3V3"
GROUND = "GND"
NAME = re.compile(r"[A-Z_][A-Z0-9_]{0,30}$")


def blueprint(report, mode):
    if mode in fragments.SAMPLES:
        report = fragments.example(mode)
    options = set(report.get("draftOptions", [])) if mode == "auto" else set()
    rows = []
    notes = []
    errors = []
    sources = []

    def part(ref, code, x, y, nets, role, rotation=0, device=None):
        model, package, value = (
            PARTS[code] if device is None else (device["model"], device["package"], device["name"])
        )
        if isinstance(nets, list):
            nets = {str(i + 1): v for i, v in enumerate(nets)}
        rows.append(
            {
                "ref": ref,
                "code": code,
                "model": model,
                "package": package,
                "value": value,
                "role": role,
                "x": x,
                "y": y,
                "rotation": rotation,
                "links": nets,
                "origin": device["source"] if device else "外围建议",
            }
        )

    chips = [d for d in report.get("devices", []) if d["location"] == "onboard"]
    bridge = (
        len(chips) == 1
        and chips[0]["code"] == "C84681"
        and chips[0]["count"] == 1
        and chips[0]["model"] == "CH340C"
        and chips[0]["package"] == PARTS["C84681"][1]
    )
    template = False
    if mode == "led":
        title = "3.3 V 指示灯 · 独立样例"
        part("J1", "C124375", 180, 645, [GROUND, POWER], "外部稳压输入 · 1 地 / 2 正", 180)
        part("R1", "C21190", 410, 720, [POWER, "LED_A"], "限流")
        part("D1", "C2286", 640, 720, ["LED_A", GROUND], "1 为阳极，2 为阴极", 180)
        notes.append(
            "仅用于独立验证 EDA。3.3 V 输入经 1 kΩ 限流。按电阻负偏差 1% 和 LED 短路估算，电流上限约 3.34 mA，亮度仍需实测。"
        )
    elif bridge and mode != "manual":
        title = "USB 转串口 · 3.3 V TTL"
        fragments.bridge(part, chips[0], notes, sources)
        fragments.protect(chips, rows, errors)
    else:
        devices = chips
        selected = {d["code"]: d for d in devices}
        chips = {"C8734", "C50506", "C5269943", "C2757850", "C780769"}
        f4 = "C5269943" in selected
        assignments = report["pins"]["assignments"]
        assigned = {a["id"]: str(a["number"]) for a in assignments}
        motor = "C50506" in selected
        template = (
            mode != "manual"
            and len({"C8734", "C5269943"} & selected.keys()) == 1
            and set(selected) <= chips
            and len(selected) == len(devices)
            and all(d["count"] == 1 and (d["model"], d["package"]) == PARTS[d["code"]][:2] for d in devices)
        )
        if not template:
            title = "项目连接表 · 引脚草案"
            if not devices:
                errors.append("请先在元器件选型中选用板上器件或完成预选。")
            notes.append(
                "沿用绘图准备中的逐脚网络，未分配处请填写网络名或明确标记 NC。外围件可在选型中补充。"
            )
            for d in devices:
                grouped = defaultdict(dict)
                for pin in d["pins"]:
                    grouped[pin["ref"]][pin["number"]] = pin["net"]
                if len(grouped) != d["count"]:
                    errors.append(d["model"] + " 缺少引脚数据，请先在绘图准备中查库。")
                for ref, links in grouped.items():
                    i = len(rows)
                    part(
                        ref, d["code"], 340 + 600 * (i % 3), 680 - 540 * (i // 3), links, d["name"], device=d
                    )
        else:
            title = "小车控制与驱动 · 接口草案" if motor else "STM32F103 · 主控与扩展"
            if f4:
                title = "STM32F407 · 控制与扩展"
            if "C2757850" in selected:
                title = "温湿度采集与显示接口"
            sources.append(
                {
                    "label": "ST AN4488 · F4 供电" if f4 else "ST AN2586 · 供电与复位",
                    "url": fragments.F4 if f4 else ST,
                }
            )
            mcu = selected["C5269943" if f4 else "C8734"]
            nets = fragments.main_pins(f4)
            if report["pins"].get("state") == "fail":
                errors.append("主控试排存在冲突。")
            if len(report["pins"]["pads"]) != len(nets):
                errors.append("缺少本型号的完整引脚映射。")
            for a in assignments:
                number = str(a["number"])
                if not any(
                    str(p["number"]) == number and not p["fixed"] and a.get("pin", p["pin"]) == p["pin"]
                    for p in report["pins"]["pads"]
                ):
                    errors.append("试排与保留引脚冲突或焊盘编号不同 " + number)
                if (
                    number not in nets
                    or nets[number] != "NC"
                    or a["id"]
                    in {
                        "GND",
                        "NC",
                        "VM",
                        "V3V3",
                        "VCP",
                        "VINT",
                        "WAKE",
                        "FAULT_N",
                        "NRST",
                        "SWCLK",
                        "SWDIO",
                        "BOOT0",
                        "BOOT1",
                    }
                ):
                    errors.append("主控 " + number + " 脚重复分配或与保留功能冲突")
                else:
                    nets[number] = a["id"]
            if len(assigned) != len(assignments) or report["pins"].get("skipped"):
                errors.append("主控资源存在冲突或未分配的信号。")
            if motor:
                free = {
                    str(p["number"]): p["pin"]
                    for p in report["pins"]["pads"]
                    if not p["fixed"] and nets.get(str(p["number"])) == "NC"
                }
                for k, signal, pad in [
                    ("51" if f4 else "25", "FAULT_N", "PB12"),
                    ("52" if f4 else "26", "WAKE", "PB13"),
                ]:
                    if free.get(k) == pad:
                        nets[k] = signal
                    else:
                        errors.append(pad + " 无法用于 " + signal + "，请调整试排或使用项目连接表。")
            part(mcu["ref"], mcu["code"], 300, 530 if f4 else 680, nets, "主控与采集", device=mcu)
            part("J1", "C124375", 790, 865, [POWER, GROUND], "外供稳压 3.3 V")
            part("J2", "C124379", 790, 735, [POWER, "SWDIO", GROUND, "SWCLK", "NRST"], "SWD 自定义线序")
            part("R1", "C25804", 740, 565, ["BOOT0", GROUND], "默认从 Flash 启动")
            part("R2", "C25804", 740, 480, ["BOOT1", GROUND], "PB2 启动下拉")
            for j, (code, net, role) in enumerate(
                [("C14663", POWER, r) for r in ("VDD1", "VDD2", "VDD3", "VBAT", "VDDA")]
                + [("C15849", POWER, "VDDA"), ("C96446", POWER, "电源入口"), ("C14663", "NRST", "复位滤波")]
            ):
                part("C" + str(j + 1), code, 200 + 260 * (j % 4), 340 - 100 * (j // 4), [net, GROUND], role)
            if f4:
                for i in range(3):
                    part(
                        f"C{12 + i}",
                        "C14663",
                        600 + 260 * (i % 2),
                        335 - 100 * (i // 2),
                        [POWER, GROUND],
                        f"VDD{i + 4}",
                    )
                for i in (1, 2):
                    part(
                        f"C{14 + i}",
                        "C23630",
                        600 + 260 * (i - 1),
                        130,
                        [f"VCAP{i}", GROUND],
                        f"VCAP{i} 独立旁路",
                    )
            notes += [
                "外部稳压 3.3 V 供电，使用内部时钟，VBAT 与 VDD 同源。未占用的 GPIO 暂列 NC，下载口按图接线。",
                "所有外部信号均要求与 3.3 V 域兼容，未覆盖电源转换、线束保护和实物接线。",
            ]
            used = set()
            if motor:
                drv = selected["C50506"]
                sources.append({"label": "TI DRV8833 · 旁路与应用", "url": TI})
                used.update(["PWM1", "PWM2", "GPIO1", "GPIO2"])
                part(
                    drv["ref"],
                    "C50506",
                    1190,
                    740,
                    [
                        "WAKE",
                        "M1A",
                        GROUND,
                        "M1B",
                        "M2B",
                        GROUND,
                        "M2A",
                        "FAULT_N",
                        "PWM2",
                        "GPIO2",
                        "VCP",
                        "VM",
                        GROUND,
                        "VINT",
                        "GPIO1",
                        "PWM1",
                        GROUND,
                    ],
                    "两路 IN/IN 控制",
                    device=drv,
                )
                part("J3", "C124376", 1570, 855, ["VM", "NC", GROUND], "动力入口 · 1 正 / 3 地")
                part("J4", "C124378", 1570, 745, ["M1A", "M1B", "M2A", "M2B"], "两路电机")
                part(
                    "J5",
                    "C124380",
                    1570,
                    625,
                    [GROUND, "WAKE", "FAULT_N", "NC", "NC", GROUND],
                    "使能与故障测试口",
                )
                for i, (code, net, other, role) in enumerate(
                    [
                        ("C13585", "VM", GROUND, "VM 入口"),
                        ("C23630", "VINT", GROUND, "内部稳压旁路"),
                        ("C57112", "VCP", "VM", "电荷泵"),
                    ]
                ):
                    part("C" + str(i + 9), code, 1210, 540 - 100 * i, [net, other], role)
                part("R3", "C25804", 1510, 490, ["WAKE", GROUND], "默认休眠")
                part("R4", "C25804", 1510, 390, [POWER, "FAULT_N"], "故障上拉")
                notes += [
                    "驱动默认休眠。建议 PB13 控制 WAKE，PB12 读 FAULT_N，测试口仅作观测。反向时 PWM 归零不保证停机，需验证固件互锁和故障关断。",
                    "采样端接地，未设计外部限流。电池保护、堵转、散热焊盘及电容直流偏压降容须另核对，勿直接带载。",
                ]
            i2c = ["I2C1_SCL", "I2C1_SDA"]
            if "C2757850" in selected and not set(i2c) <= assigned.keys():
                errors.append("AHT20 需要一组已分配的 I²C 总线。")
            if set(i2c) <= assigned.keys():
                used.update(i2c)
                part("J6", "C124378", 325, 80, [GROUND, POWER, *i2c], "I²C 扩展")
                for i, n in enumerate(i2c):
                    part("R" + str(i + 5), "C25900", 530 + i * 255, 80, [POWER, n], "总线上拉")
                notes.append("I²C 按 4.7 kΩ 试配，需结合线长、速率与模块内置上拉复核。")
            groups = defaultdict(list)
            for a in assignments:
                if a["id"] not in used:
                    groups[a["kind"]].append(a["id"])
            j = 0
            for kind in sorted(groups, key=lambda k: (k != "encoder", k != "adc", k)):
                signals = groups[kind]
                for i in range(0, len(signals), 6):
                    group = signals[i : i + 6]
                    role = {"adc": "模拟输入", "encoder": "编码器"}.get(kind, "信号扩展")
                    part(
                        "J" + str(7 + j),
                        "C124381",
                        1160 + 350 * (j % 2),
                        100 - 160 * (j // 2),
                        [GROUND, POWER, *group, *(["NC"] * (6 - len(group)))],
                        role + " · " + group[0],
                    )
                    j += 1
            if motor:
                notes.append(
                    "J1 与 J3 已区分针数，未提供防反插保护。打样前需改用有防呆结构且满足峰值电流的动力连接器。"
                )
            fragments.extend(part, rows, selected, report, options, notes, sources, errors)
            fragments.protect(devices, rows, errors)
            if used - assigned.keys():
                errors.append("缺少试排信号 " + "、".join(sorted(used - assigned.keys())))
    if options and not template:
        if len(options) == 1 and next(iter(options)).startswith("pull/"):
            synthesis.repair_bus(rows, part, next(iter(options)), notes, sources, errors)
        else:
            errors.append("当前草案不支持自动修改，请使用项目连接表。")
    pages = fragments.arrange(rows, template, title)
    if len(rows) > 80:
        errors.append("每份草案最多支持 80 个器件，请按功能拆分。")
    return {
        "parts": rows,
        "pages": pages,
        "options": sorted(options),
        "template": template,
        "title": title,
        "notes": notes,
        "sources": sources,
        "errors": errors,
        "mode": mode,
    }


def compile_sheet(report, mode, found, edits=None):
    if mode in fragments.SAMPLES:
        report = fragments.example(mode)
    sheet = blueprint(report, mode)
    layout.place(sheet)
    errors = sheet["errors"]
    nets = defaultdict(list)
    lines = []
    by_pin = {}
    refs = set()
    points = {}
    if mode != "led":
        for issue in report.get("blockers", []):
            if "存在冲突或已排除" in issue["text"] or "试排型号与库器件不一致" in issue["text"]:
                errors.append(issue["text"])
    for d in sheet["parts"]:
        ref = d["ref"]
        if ref in refs or not re.fullmatch(r"[A-Za-z]+\d+(?:_\d+)?", ref):
            errors.append("位号重复或无效 " + ref)
        refs.add(ref)
        links = d.pop("links")
        check = library.verify(
            d, found, report["pins"]["pads"] if d["code"] in ("C8734", "C5269943") and mode != "led" else ()
        )
        d["pins"] = []
        if check["state"] != "pass" or not check.get("name"):
            errors.append(ref + " 查库未通过 · " + ("、".join(check["issues"]) or "缺少库名称"))
            continue
        d.update({k: check[k] for k in ("library", "name", "symbol", "footprint", "device")})
        if set(links) != {p["number"] for p in check["pins"]}:
            errors.append(ref + " 库引脚与连接定义不同")
        sign = -1 if d["rotation"] else 1
        for pin in check["pins"]:
            n = pin["number"]
            key = ref + "." + n
            net = (edits or {}).get(key, links.get(n, "")).strip().upper()
            x = d["x"] + sign * pin["x"]
            y = d["y"] + sign * pin["y"]
            name = pin["name"]
            if (
                d["code"] in ("C8734", "C5269943")
                and net == "NC"
                and any(str(a["number"]) == n for a in report["pins"]["assignments"])
            ):
                errors.append(key + " 主控已分配信号不可标 NC")
            if not NAME.fullmatch(net):
                errors.append(key + " 需要网络名或 NC")
            point = (d["page"], x, y)
            if point in points:
                errors.append(key + " 与 " + points[point] + " 脚位重叠")
            points[point] = key
            if mode != "manual" and net != links.get(n, ""):
                errors.append(key + " 模板网络被改动，请使用项目连接表")
            expected = fragments.PIN_NAMES.get(d["code"])
            if expected and (
                not n.isdigit() or not 1 <= int(n) <= len(expected) or name != expected[int(n) - 1]
            ):
                errors.append(key + " 与原理图定义的引脚名不同")
            if d["code"] == "C2286" and {"1": "A", "2": "K"}.get(n) != name:
                errors.append(key + " LED 极性不匹配")
            if d["code"] == "C50506" and (
                not n.isdigit()
                or not 1 <= int(n) <= 17
                or [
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
                ][int(n) - 1]
                != name.upper()
            ):
                errors.append(key + " 驱动脚名不匹配")
            is_ground = bool(re.fullmatch(r"VSS(?:A|_?\d+)?|GND", name.upper()))
            is_power = bool(re.fullmatch(r"VDD(?:A|_?\d+)?|VCC|VBAT|VM", name.upper()))
            if (is_power and net in ("GND", "NC")) or (
                is_ground and net in ("NC", "V3V3", "VM", "VCC", "VBAT")
            ):
                errors.append(key + " 电源或地连接错误")
            if net and net != "NC":
                nets[net].append(key)
            data = {
                "key": key,
                "number": n,
                "name": name,
                "net": net,
                "x": x,
                "y": y,
                "side": pin.get("side"),
                "power": is_power,
                "ground": is_ground,
            }
            d["pins"].append(data)
            by_pin[key] = data
            if mode != "led" and net and net != "NC":
                vec = {"left": (-1, 0), "right": (1, 0), "top": (0, 1), "bottom": (0, -1)}.get(
                    pin.get("side")
                )
                if not vec:
                    errors.append(key + " 未识别引出方向")
                else:
                    lines.append(
                        {
                            "page": d["page"],
                            "net": net,
                            "line": [[x, y], [x + sign * vec[0] * 75, y + sign * vec[1] * 75]],
                        }
                    )
    if mode == "led":
        lines = [
            {"net": POWER, "line": [[200, 650], [300, 650], [300, 720], [390, 720]]},
            {"net": "LED_A", "line": [[430, 720], [620, 720]]},
            {"net": GROUND, "line": [[660, 720], [785, 720], [785, 535], [300, 535], [300, 640], [200, 640]]},
        ]
        for w in lines:
            if {points.get((1, *w["line"][i])) for i in (0, -1)} != set(nets[w["net"]]):
                errors.append(w["net"] + " 端点与库引脚不符")
    for net, ends in nets.items():
        if len(ends) < 2:
            errors.append(net + " 只有一个端点 " + ", ".join(ends))
        if any(by_pin[k]["power"] for k in ends) and any(by_pin[k]["ground"] for k in ends):
            errors.append(net + " 电源与地短接")
    if not nets:
        errors.append("尚无有效网络")
    sheet.update(lines=lines, nets=dict(nets), nc=[k for k, pin in by_pin.items() if pin["net"] == "NC"])
    fragments.validate(sheet)
    if any("/" in k for k in sheet["options"]):
        sheet["calculations"] = [synthesis.plan(k) for k in sheet["options"] if "/" in k]
    if not errors:
        layout.route(sheet)
    if not errors:
        review = electrical_review.check(sheet)
        errors.extend(x["text"] for x in review["findings"] if x["severity"] == "冲突")
    sheet["digest"] = advisor.digest(sheet)
    return sheet
