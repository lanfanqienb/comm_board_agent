"""Composable component fragments. Inputs are exact orderable devices or explicit draft changes."""

from collections import defaultdict

from comm_board_agent.requirements.pinplan import PinInput, allocate
from comm_board_agent.state import advisor, synthesis

F4 = "https://www.st.com/resource/en/application_note/an4488-getting-started-with-stm32f4xxxx-mcu-hardware-development-stmicroelectronics.pdf#page=10"
PARTS = {
    "C5269943": ("STM32F407VET6TR", "LQFP-100(14x14)", "主控"),
    "C780769": ("AP63203WU-7", "TSOT-23-6", "3.3 V 降压"),
    "C13585": ("CL31A106KBHNNNE", "1206", "10 µF / 50 V"),
    "C45783": ("CL21A226MAQNNNE", "0805", "22 µF"),
    "C167872": ("FNR4030S3R9MT", "SMD,4x4mm", "3.9 µH"),
    "C154551": ("SS34", "SMC(DO-214AB)", "串联防反接"),
    "C2757850": ("AHT20", "SMD", "温湿度"),
    "C84681": ("CH340C", "SOP-16", "USB 转串口"),
    "C15725": ("CL10B104KC8NNNC", "0603", "100 nF"),
}
PIN_NAMES = {
    "C780769": ["FB", "EN", "VIN", "GND", "SW", "BST"],
    "C154551": ["C", "A"],
    "C2757850": ["NC", "VDD", "SCL", "SDA", "GND", "NC"],
    "C84681": [
        "GND",
        "TXD",
        "RXD",
        "V3",
        "D+",
        "D-",
        "NC.",
        "OUT#",
        "CTS#",
        "DSR#",
        "RI#",
        "DCD#",
        "DTR#",
        "RTS#",
        "R232",
        "VCC",
    ],
}
SAMPLES = {"f407", "climate", "ttl", "led"}


def example(mode):
    from comm_board_agent.state.circuit import PARTS as complete

    codes = {"ttl": ["C84681"], "f407": ["C5269943"], "climate": ["C8734", "C2757850"], "led": []}[mode]
    pins = allocate(
        PinInput(chip=complete[codes[0]][0] if codes else "", need={"i2c": 1} if mode == "climate" else {}),
        [],
    )
    devices = [
        {
            "ref": f"U{i + 1}",
            "location": "onboard",
            "code": c,
            "model": complete[c][0],
            "package": complete[c][1],
            "name": complete[c][2],
            "count": 1,
            "source": "独立样例",
            "pins": [],
        }
        for i, c in enumerate(codes)
    ]
    return {"devices": devices, "pins": pins, "blockers": []}


def main_pins(f4):
    nets = {str(n): "NC" for n in range(1, 101 if f4 else 49)}
    for n in (6, 11, 19, 21, 22, 28, 50, 75, 100) if f4 else (1, 9, 24, 36, 48):
        nets[str(n)] = "V3V3"
    for n in (10, 20, 27, 74, 99) if f4 else (8, 23, 35, 47):
        nets[str(n)] = "GND"
    for n, net in zip(
        (14, 72, 76, 94, 37) if f4 else (7, 34, 37, 44, 20),
        ("NRST", "SWDIO", "SWCLK", "BOOT0", "BOOT1"),
        strict=True,
    ):
        nets[str(n)] = net
    if f4:
        nets.update({"49": "VCAP1", "73": "VCAP2"})
    return nets


def protect(devices, rows, errors):
    for device in devices:
        d = next(x for x in rows if x["ref"] == device["ref"])
        if device["package"] != d["package"]:
            errors.append(d["ref"] + " 封装与模板不一致")
        for pin in device["pins"]:
            if pin["net"] and pin["net"].upper() != d["links"].get(pin["number"]):
                errors.append(d["ref"] + "." + pin["number"] + " 已有不同网络，请改用项目连接表。")


def bridge(part, device, notes, sources):
    part(
        device["ref"],
        "C84681",
        500,
        660,
        ["GND", "TXD", "RXD", "V3V3", "USB_DP", "USB_DM", *(["NC"] * 9), "V3V3"],
        "内置时钟",
        device=device,
    )
    part("J1", "C124375", 200, 800, ["V3V3", "GND"], "独立稳压输入")
    part("J2", "C124376", 200, 570, ["USB_DP", "USB_DM", "GND"], "USB 数据线束")
    part("J3", "C124378", 790, 660, ["TXD", "RXD", "GND", "NC"], "TTL · TX 接对端 RX")
    part("C1", "C14663", 500, 440, ["V3V3", "GND"], "VCC 旁路")
    notes.append(
        "仅验证外供 3.3 V 的转换核心。V3 与 VCC 同源，USB 只引出数据和地。需加插座、静电防护，核对 VBUS 检测、断电回灌及线序。"
    )
    sources.append(
        {"label": "WCH CH340 · 3.3 V 供电", "url": "https://www.wch.cn/downloads/CH340DS1_PDF.html"}
    )


def extend(part, rows, selected, report, options, notes, sources, errors):
    v, g = "V3V3", "GND"
    by_ref = {x["ref"]: x for x in rows}
    motor = "C50506" in selected
    if "C780769" in selected or "power" in options:
        notes[:2] = [
            "假定板外自带保护的 2S 电池，外部充电。输入经 SS34 后得到 VM，再降至 3.3 V。未实现电芯保护、充电、熔断及浪涌钳位。需核对二极管压降、温升、降容及负载。"
        ]
        if motor:
            rows.remove(by_ref["J3"])
            notes[:] = [n for n in notes if "J1 与 J3" not in n]
            notes.append("驱动接在防反二极管后，制动回灌可能抬高 VM。必须核算储能与钳位，未验证前禁止带载。")
        rows.remove(by_ref["J1"])
        start = len(rows)
        part("J1", "C124376", 160, 790, ["BAT_IN", "NC", g], "受保护的 2S 输入 · 1 正 / 3 地")
        part("D1", "C154551", 450, 790, ["VM", "BAT_IN"], "输入防反接")
        buck = selected.get("C780769")
        part(
            buck["ref"] if buck else "U90",
            "C780769",
            480,
            555,
            [v, "VM", "VM", g, "SW", "BST"],
            "固定输出 · EN 随输入",
            device=buck,
        )
        part("C20", "C13585", 160, 560, ["VM", g], "降压输入")
        part("C21", "C14663", 775, 790, ["BST", "SW"], "自举")
        part("L1", "C167872", 775, 560, ["SW", v], "降压储能")
        for i in range(2):
            part(f"C{22 + i}", "C45783", 475 + 300 * i, 360, [v, g], "降压输出")
        for d in rows[start:]:
            d["group"] = "supply"
        sources.append(
            {
                "label": "Diodes AP63203 · 表 2",
                "url": "https://www.diodes.com/datasheet/download/AP63200-AP63201-AP63203-AP63205.pdf#page=13",
            }
        )
    if sensor := selected.get("C2757850"):
        part(
            sensor["ref"],
            "C2757850",
            0,
            0,
            ["NC", v, "I2C1_SCL", "I2C1_SDA", g, "NC"],
            "I²C 地址 0x38",
            device=sensor,
        )
        part("C30", "C14663", 0, 0, [v, g], "温湿度传感器旁路")
        notes.append("AHT20 地址 0x38。J6 仅预留 3.3 V 显示线束，屏幕型号、引脚顺序及地址待核对。")
        sources.append(
            {
                "label": "奥松 AHT20 · 通信",
                "url": "https://www.aosong.com/userfiles/files/media/AHT20%20%E8%8B%B1%E6%96%87%E7%89%88%E8%AF%B4%E6%98%8E%E4%B9%A6%20A0%2020201222.pdf#page=8",
            }
        )
    synthesis.apply(part, rows, options, notes, sources, errors)
    if "filters" in options:
        inputs = [
            (d, k, n)
            for d in rows
            if d["ref"].startswith("J")
            for k, n in d["links"].items()
            if n.startswith("ADC")
        ]
        if not inputs or len(inputs) > 16:
            errors.append("没有可处理的模拟输入或超过 16 路。")
        for i, (d, k, n) in enumerate(inputs):
            d["links"][k] = "IN_" + n
            part(f"R{30 + i}", "C21190", 0, 0, ["IN_" + n, n], "采样隔离")
            part(f"C{40 + i}", "C57112", 0, 0, [n, g], "采样滤波")
        notes.append("1 kΩ 与 10 nF 的理想截止频率约 15.9 kHz。未计入信号源阻抗，不能防止过压。")
    if "test" in options:
        if not motor:
            errors.append("当前没有驱动测试信号。")
        else:
            part("J94", "C124376", 0, 0, ["PWM1", "PWM2", g], "PWM 测试")
    if "alt" in options:
        for d in rows:
            if (
                d["code"] == "C14663"
                and not d.get("group")
                and d["ref"] not in {f"C{i}" for i in range(40, 56)}
            ):
                d.update(code="C15725", model=PARTS["C15725"][0])
        notes.append("试用另一款 0603、100 nF、X7R。按本批数量刷新并核价，实际成本和偏压特性待核对。")
    main = rows[0]["links"]
    pads = {
        a["pin"]: str(a["number"])
        for a in report["pins"]["pads"]
        if not a["fixed"] and main.get(str(a["number"])) == "NC"
    }
    if "uart" in options:
        routes = [("USART1", "PA9", "PA10"), ("USART2", "PA2", "PA3"), ("USART3", "PB10", "PB11")]
        if "C5269943" in selected:
            routes.append(("USART3", "PD8", "PD9"))
        assigned = {a.get("unit") for a in report["pins"]["assignments"]}
        for unit, tx, rx in routes:
            if unit not in assigned and tx in pads and rx in pads:
                main[pads.pop(tx)] = "DBG_TX"
                main[pads.pop(rx)] = "DBG_RX"
                part("J90", "C124376", 0, 0, ["DBG_TX", "DBG_RX", g], unit + " 调试口")
                notes.append(f"{unit} 使用 {tx} 发送、{rx} 接收。3.3 V 逻辑，交叉接线。")
                break
        else:
            errors.append("没有空闲的整组调试串口，已保留现有分配。")
    for key, names, ref in [
        ("gpio", ["SPARE1", "SPARE2"], "J91"),
        ("spi", ["DISP_SCK", "DISP_MOSI", "DISP_CS", "DISP_DC", "DISP_RST"], "J92"),
    ]:
        if key not in options:
            continue
        if key == "spi" and "J6" not in by_ref:
            errors.append("缺少可调整的 I²C 显示扩展口。")
        if len(pads) < len(names):
            errors.append("空闲 GPIO 不足，不能覆盖已占用引脚。")
            continue
        for net in names:
            main[pads.pop(next(iter(pads)))] = net
        if key == "spi":
            by_ref["J6"]["role"] = "I²C 备用总线"
            notes.append(
                "显示改接软件 SPI，原 I²C 接口保留。需确认屏幕模式、线序和刷新率，原方案的通信约束仍需同步。"
            )
        part(
            ref,
            "C124381" if key == "spi" else "C124378",
            0,
            0,
            [g, v, *names] + (["NC"] if key == "spi" else []),
            "软件 SPI 屏幕" if key == "spi" else "备用 GPIO",
        )


def arrange(rows, template, title):
    labels = {
        "supply": "输入保护与 3.3 V 降压",
        "core": "主控、启动与调试",
        "motor": "双路驱动与故障监测",
        "ports": "采集、通信与扩展",
        "indicator": "电源状态指示",
        "repair": "I²C 上拉补充",
    }
    groups = defaultdict(list)
    for d in rows:
        ref = d["ref"]
        group = "core"
        if template:
            if d["code"] == "C50506" or ref in ("J3", "J4", "J5", "C9", "C10", "C11", "R3", "R4", "J94"):
                group = "motor"
            elif (
                d["code"] == "C2757850"
                or (ref.startswith("J") and ref not in ("J1", "J2"))
                or (ref.startswith("R") and ref not in ("R1", "R2"))
                or (ref.startswith("C") and int(ref[1:]) >= 30)
            ):
                group = "ports"
        groups[d.get("group", group)].append(d)
    pages = []
    for key, label in labels.items():
        if not (parts := groups.get(key)):
            continue
        for offset in range(0, len(parts), 16 if key == "ports" else 100):
            page = parts[offset : offset + 16] if key == "ports" else parts
            pages.append({"title": label if len(groups) > 1 else title, "refs": [d["ref"] for d in page]})
            for i, d in enumerate(page):
                d.update(page=len(pages), group=key)
                if key == "ports":
                    d.update(x=180 + (i % 3) * 325, y=790 - (i // 3) * 150)
                if key == "motor":
                    d.update(x=d["x"] - 900, y=d["y"])
                    if d["ref"] == "J94":
                        d.update(x=675, y=260)
                if key == "core" and template and d["ref"].startswith("C"):
                    n = int(d["ref"][1:])
                    if rows[0]["code"] == "C5269943":
                        j = n - 1 if n <= 8 else n - 4
                        d.update(x=600 + 275 * (j % 3), y=470 - 115 * (j // 3))
                    else:
                        d.update(x=180 + 268 * ((n - 1) % 4), y=345 - 125 * ((n - 1) // 4))
    return pages


def validate(sheet):
    errors = sheet["errors"]
    pages = {d["ref"]: d["page"] for d in sheet["parts"]}
    endpoints = {p["key"]: p["net"] for d in sheet["parts"] for p in d["pins"]}
    crossings = {}
    for net, pins in sheet["nets"].items():
        page_ids = set()
        for key in pins:
            if endpoints.pop(key, None) != net:
                errors.append(f"{key} 与 {net} 的端点清单不一致")
                continue
            page_ids.add(pages[key.split(".")[0]])
        if len(page_ids) > 1:
            crossings[net] = sorted(page_ids)
    if set(endpoints) != set(sheet["nc"]) or any(n != "NC" for n in endpoints.values()):
        errors.append("引脚端点与未连接清单不一致")
    sheet["crossings"] = crossings
    for i, page in enumerate(sheet["pages"], 1):
        page["digest"] = advisor.digest([d for d in sheet["parts"] if d["page"] == i])
    if not sheet["template"]:
        return
    # Independent invariants. A missing part can leave a net with several valid endpoints.
    parts = {d["ref"]: d for d in sheet["parts"]}
    required = {f"C{i}" for i in range(1, 9)} | {"R1", "R2", "J1", "J2"}
    codes = {d["code"] for d in parts.values()}
    if "C5269943" in codes:
        required.update(f"C{i}" for i in range(12, 17))
    if "C780769" in codes:
        required.update(("D1", "L1", "C20", "C21", "C22", "C23"))
    if "C50506" in codes:
        required.update(("C9", "C10", "C11", "R3", "R4", "J4"))
    if "C2757850" in codes:
        required.add("C30")
    if "J6" in parts:
        required.update(("R5", "R6"))
    for ref in sorted(required - parts.keys()):
        errors.append(ref + " 缺少必要外围")
    for ref, d in parts.items():
        nets = {p["number"]: p["net"] for p in d["pins"]}
        if d["code"] in ("C8734", "C5269943"):
            for n, v in main_pins(d["code"] == "C5269943").items():
                if v != "NC" and nets.get(n) != v:
                    errors.append(f"{ref}.{n} 要求 {v}")
        if ref.startswith(("R", "L", "C", "D")) and len(set(nets.values())) < 2:
            errors.append(ref + " 两端短接或缺失")
        if d["code"] == "C154551" and nets != {"1": "VM", "2": "BAT_IN"}:
            errors.append(ref + " 防反二极管极性错误")
        if d["code"] == "C780769" and nets != {
            "1": "V3V3",
            "2": "VM",
            "3": "VM",
            "4": "GND",
            "5": "SW",
            "6": "BST",
        }:
            errors.append(ref + " 降压反馈或输入连接错误")
