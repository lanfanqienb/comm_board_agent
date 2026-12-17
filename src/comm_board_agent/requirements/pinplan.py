"""Conservative pin planning. Physical pad order is top-view, counterclockwise from pad 1.
ST DS5319 Rev 20 figures 6/8 & table 5; DS5792 Rev 13 figure 7 & pin definitions.
RM0008 AFIO_MAPR. Only the listed multiplexing combinations are in the search space.
"""

import re
from itertools import combinations

from pydantic import BaseModel, ConfigDict, Field

HEADER = "VBAT PC13 PC14 PC15 PD0 PD1 NRST "
TAIL = "PB5 PB6 PB7 BOOT0 PB8 PB9 VSS3 VDD3"
PADS = {
    # DS8626 Rev 12, Figure 13. Power pins deliberately retain the library labels.
    100: (  # noqa: SIM905 - rows correspond to package sides.
        "PE2 PE3 PE4 PE5 PE6 VBAT PC13 PC14 PC15 VSS VDD PH0 PH1 NRST PC0 PC1 PC2 PC3 VDD VSSA VREF+ VDDA PA0 PA1 PA2 "
        "PA3 VSS VDD PA4 PA5 PA6 PA7 PC4 PC5 PB0 PB1 PB2 PE7 PE8 PE9 PE10 PE11 PE12 PE13 PE14 PE15 PB10 PB11 VCAP1 VDD "
        "PB12 PB13 PB14 PB15 PD8 PD9 PD10 PD11 PD12 PD13 PD14 PD15 PC6 PC7 PC8 PC9 PA8 PA9 PA10 PA11 PA12 PA13 VCAP2 VSS VDD "
        "PA14 PA15 PC10 PC11 PC12 PD0 PD1 PD2 PD3 PD4 PD5 PD6 PD7 PB3 PB4 PB5 PB6 PB7 BOOT0 PB8 PB9 PE0 PE1 VSS VDD"
    ).split(),
    48: (
        HEADER + "VSSA VDDA PA0 PA1 PA2 PA3 PA4 PA5 PA6 PA7 PB0 PB1 PB2 PB10 PB11 VSS1 VDD1 "
        "PB12 PB13 PB14 PB15 PA8 PA9 PA10 PA11 PA12 PA13 VSS2 VDD2 PA14 PA15 PB3 PB4 " + TAIL
    ).split(),
    64: (
        HEADER + "PC0 PC1 PC2 PC3 VSSA VDDA PA0 PA1 PA2 PA3 VSS4 VDD4 PA4 PA5 PA6 PA7 PC4 PC5 "
        "PB0 PB1 PB2 PB10 PB11 VSS1 VDD1 PB12 PB13 PB14 PB15 PC6 PC7 PC8 PC9 PA8 PA9 PA10 PA11 PA12 "
        "PA13 VSS2 VDD2 PA14 PA15 PC10 PC11 PC12 PD2 PB3 PB4 " + TAIL
    ).split(),
}
ADC = [
    "PA0",
    "PA1",
    "PA2",
    "PA3",
    "PA4",
    "PA5",
    "PA6",
    "PA7",
    "PB0",
    "PB1",
    "PC0",
    "PC1",
    "PC2",
    "PC3",
    "PC4",
    "PC5",
]
FIXED = {
    "PA13": "SWDIO",
    "PA14": "SWCLK",
    "PB2": "BOOT1",
    "PC13": "备份域预留",
    "PC14": "低速时钟预留",
    "PC15": "低速时钟预留",
    "PD0": "高速时钟预留",
    "PD1": "高速时钟预留",
}
DEBUG = ("PA15", "PB3", "PB4")
KINDS = {
    "adc": "模拟输入",
    "encoder": "编码器",
    "pwm": "PWM",
    "gpio": "普通 GPIO",
    "uart": "串口",
    "i2c": "I²C",
    "spi": "SPI",
    "usb": "USB",
    "can": "CAN",
}
PATTERNS = {
    "adc": r"模拟(?:量)?(?:采集|输入)|ADC(?!位)",
    "encoder": r"编码器(?!数字输入|反馈|信号|供电)",
    "pwm": "PWM",
    "gpio": r"方向控制|GPIO|使能输出|片选输出",
    "uart": "串口|USART|UART",
    "i2c": "I[2²]C|IIC",
    "spi": "SPI",
    "usb": "USB",
    "can": r"\bCAN\b|CAN总线",
}
TIMERS = {
    "TIM1": [("默认", "PA8 PA9 PA10 PA11")],
    "TIM2": [
        ("默认", "PA0 PA1 PA2 PA3"),
        ("部分重映射 1", "PA15 PB3 PA2 PA3"),
        ("部分重映射 2", "PA0 PA1 PB10 PB11"),
        ("完全重映射", "PA15 PB3 PB10 PB11"),
    ],
    "TIM3": [
        ("默认", "PA6 PA7 PB0 PB1"),
        ("部分重映射", "PB4 PB5 PB0 PB1"),
        ("完全重映射", "PC6 PC7 PC8 PC9"),
    ],
    "TIM4": [("默认", "PB6 PB7 PB8 PB9")],
}
BUSES = {
    "uart": (
        "TX RX",
        [
            ("USART1", "PA9 PA10"),
            ("USART2", "PA2 PA3"),
            ("USART3", "PB10 PB11"),
            ("USART1*", "PB6 PB7"),
            ("USART3*", "PC10 PC11"),
        ],
    ),
    "i2c": ("SCL SDA", [("I2C1", "PB6 PB7"), ("I2C2", "PB10 PB11"), ("I2C1*", "PB8 PB9")]),
    "spi": ("SCK MISO MOSI", [("SPI1", "PA5 PA6 PA7"), ("SPI2", "PB13 PB14 PB15"), ("SPI1*", "PB3 PB4 PB5")]),
    "usb": ("DM DP", [("USB", "PA11 PA12")]),
    "can": ("RX TX", [("CAN1", "PA11 PA12"), ("CAN1*", "PB8 PB9")]),
}


class PinInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    chip: str = Field(default="", max_length=60)
    need: dict[str, int] = Field(default_factory=dict, max_length=10)
    locks: dict[str, str] = Field(default_factory=dict, max_length=80)
    reserve: list[str] = Field(default_factory=list, max_length=64)
    swdOnly: bool = False


def profile(chip):
    if re.fullmatch(r"STM32F407V[EG]T6(?:TR)?", chip.upper()):
        return {
            "size": 100,
            "source": "DS8626 Rev 12 · 图 13 与复用表",
            "url": "https://www.st.com/resource/en/datasheet/stm32f407ve.pdf#page=44",
        }
    match = re.fullmatch(r"STM32F103([CR])([8BCDE])T[67](?:TR)?", chip.upper())
    if not match or match[1] == "C" and match[2] not in "8B":
        return None
    size = 48 if match[1] == "C" else 64
    high = match[2] in "CDE"
    return {
        "size": size,
        "source": "DS5792 Rev 13" if high else "DS5319 Rev 20",
        "url": "https://www.st.com/resource/en/datasheet/stm32f103"
        + ("re.pdf#page=29" if high else "c8.pdf#page=" + ("26" if size == 48 else "24")),
    }


def infer(resources):
    counts, skipped = dict.fromkeys(KINDS, 0), []
    for resource in resources:
        key = next(
            (k for k, pattern in PATTERNS.items() if re.search(pattern, resource, re.IGNORECASE)), None
        )
        if not key:
            if not re.search("主控|微控制器|调试|下载|SWD|编码器数字输入|晶振|复位", resource, re.IGNORECASE):
                skipped.append(resource)
            continue
        multiple = re.search(r"(?:×|[xX*])\s*(\d+)", resource) or re.search(r"(\d+)\s*(?:组|路|个)", resource)
        n = int(multiple[1]) if multiple else 1
        if not 0 < n <= 64 or re.search(r"可选|待定|预留可选", resource):
            skipped.append(resource)
        else:
            counts[key] += n
    return counts, skipped


def allocate(cfg, resources):
    default, skipped = infer(resources)
    if any(k not in KINDS or not 0 <= n <= 64 for k, n in cfg.need.items()):
        raise ValueError("请核对资源种类及数量。")
    need = {**default, **cfg.need}
    info = profile(cfg.chip)
    result = {
        "profile": info,
        "need": need,
        "inferred": default,
        "skipped": skipped,
        "assignments": [],
        "pads": [],
        "notes": [],
        "options": {},
        "free": 0,
        "state": "pending",
        "reason": "请指定支持的完整型号后缀。",
    }
    if not info:
        return result
    pads = PADS[info["size"]]
    fixed = {p: FIXED.get(p, p) for p in pads if not p.startswith("P") or p in FIXED}
    f4 = info["size"] == 100
    if f4:
        fixed.pop("PD0", None)
        fixed.pop("PD1", None)
        fixed.update(PH0="高速时钟预留", PH1="高速时钟预留")
    if not cfg.swdOnly:
        fixed.update({p: "JTAG 预留" for p in DEBUG})
    for p in cfg.reserve:
        if p not in pads or p in fixed:
            return dict(result, reason=f"{p} 已占用或不属于当前封装，请检查保留清单。", state="fail")
        fixed[p] = "用户预留"
    free = [p for p in pads if p not in fixed]
    result["pads"] = [{"pin": p, "number": i, "fixed": fixed.get(p, "")} for i, p in enumerate(pads, 1)]
    result["free"] = len(free)

    def fail(msg):
        return dict(result, state="fail", reason=msg)

    if not f4 and need["can"] and need["usb"]:
        return fail("当前 F103 配置不支持 USB 与 CAN 同时占用共享资源。")
    if (
        need["pwm"] > 16
        or need["encoder"] > 4
        or 2 * need["encoder"] + need["adc"] + need["pwm"] + need["gpio"] > len(free)
    ):
        return fail("引脚或定时器需求超过本配置的可分配上限。")
    if any(need[k] > n for k, n in {"uart": 3, "i2c": 2, "spi": 2, "usb": 1, "can": 1}.items()):
        return fail("通信外设需求超过当前映射表范围，请减少端口、核对共用关系或更换配置。")
    if need["encoder"] + (need["pwm"] + 3) // 4 > len(TIMERS):
        return fail("编码器和 PWM 所需的独立定时器超出当前映射表范围。")
    # Each alternative binds a whole peripheral, its remap and all signal pins atomically.
    groups = []

    def group(key, names, routes):
        choices = []
        for unit, mode, pins, functions in routes:
            if not all(p in free for p in pins):
                continue
            vals = [
                {
                    "id": name,
                    "pin": p,
                    "kind": key,
                    "unit": unit,
                    "mode": mode,
                    "fn": fn,
                    "number": pads.index(p) + 1,
                }
                for name, p, fn in zip(names, pins, functions, strict=True)
            ]
            for v in vals:
                opts = result["options"].setdefault(v["id"], [])
                if v["pin"] not in opts:
                    opts.append(v["pin"])
            if all(cfg.locks.get(v["id"], v["pin"]) == v["pin"] for v in vals):
                choices.append((unit, pins, vals))
        groups.append((key, names, choices))

    buses = BUSES
    timers = TIMERS
    if f4:
        # Use a deliberately limited set of AF mappings, independent of the F103 MAPR.
        buses = {
            "uart": (
                "TX RX",
                [
                    ("USART1", "PA9 PA10"),
                    ("USART2", "PA2 PA3"),
                    ("USART3", "PB10 PB11"),
                    ("USART3", "PD8 PD9"),
                ],
            ),
            "i2c": ("SCL SDA", [("I2C1", "PB6 PB7"), ("I2C1", "PB8 PB9"), ("I2C2", "PB10 PB11")]),
            "spi": ("SCK MISO MOSI", [("SPI1", "PA5 PA6 PA7"), ("SPI2", "PB13 PB14 PB15")]),
            "usb": ("DM DP", [("OTG_FS", "PA11 PA12")]),
            "can": ("RX TX", [("CAN1", "PD0 PD1"), ("CAN1", "PB8 PB9")]),
        }
        timers = {k: [v[0]] for k, v in TIMERS.items()}
        result["notes"].append("F407 使用 AF 复用。请另核对 DMA 流、外设时钟及 USB 的 VBUS 与时钟源。")
    for key, (labels, paths) in buses.items():
        for n in range(need[key]):
            names = [f"{key.upper()}{n + 1}_{label}" for label in labels.split()]
            group(
                key,
                names,
                [
                    (
                        unit.rstrip("*"),
                        "重映射" if "*" in unit else "默认",
                        pins.split(),
                        [unit.rstrip("*") + "_" + f for f in labels.split()],
                    )
                    for unit, pins in paths
                ],
            )
    for key in ("encoder", "pwm"):
        n = need[key]
        for i in range(n if key == "encoder" else (n + 3) // 4):
            names = (
                [f"ENC{i + 1}_{suffix}" for suffix in "AB"]
                if key == "encoder"
                else [f"PWM{j + 1}" for j in range(i * 4, min(n, i * 4 + 4))]
            )
            routes = []
            for unit, paths in timers.items():
                for mode, path in paths:
                    for channels in [(0, 1)] if key == "encoder" else combinations(range(4), len(names)):
                        routes.append(
                            (
                                unit,
                                mode,
                                [path.split()[c] for c in channels],
                                [unit + "_CH" + str(c + 1) for c in channels],
                            )
                        )
            if key == "encoder":
                routes.sort(key=lambda v: (v[1] != "默认", v[0] == "TIM1"))
            group(key, names, routes)
    for key in ("adc", "gpio"):
        for i in range(need[key]):
            group(
                key,
                [key.upper() + str(i + 1)],
                [
                    ("", "默认", [pin], ["ADC1_IN" + str(ADC.index(pin)) if key == "adc" else "GPIO"])
                    for pin in (ADC if key == "adc" else sorted(free, key=lambda p: p in ADC))
                ],
            )
    names = {name for _, ids, _ in groups for name in ids}
    orphan = set(cfg.locks) - names
    if orphan:
        return fail("锁定信号已不在本次需求中，请先解除 " + "、".join(sorted(orphan)))
    if len(set(cfg.locks.values())) != len(cfg.locks):
        return fail("多个锁定信号占用了同一引脚，请解除其中一个锁定。")
    for key, ids, choices in groups:
        if not choices:
            return fail(" / ".join(ids) + " 无可用映射，请核对锁定、调试预留或封装。")
    groups.sort(key=lambda g: (not any(k in cfg.locks for k in g[1]), g[0] in ("adc", "gpio"), len(g[2])))
    limit = 18000
    failed = set()

    def search(i, used, units):
        nonlocal limit
        if i == len(groups):
            return []
        token = i, frozenset(used), frozenset(units)
        if limit <= 0 or token in failed:
            return None
        limit -= 1
        key, _ids, choices = groups[i]
        if key == "adc" and len(set(ADC).intersection(free) - used) < sum(
            k == "adc" for k, _, _ in groups[i:]
        ):
            return None
        for unit, pins, values in choices:
            if unit in units or used.intersection(pins):
                continue
            rest = search(i + 1, used.union(pins), units.union([unit]) if unit else units)
            if rest is not None:
                return values + rest
        failed.add(token)
        return None

    rows = search(0, set(), set())
    if rows is None:
        if limit <= 0:
            return dict(result, reason="本轮搜索达到上限，未能确定是否有解。")
        return fail("当前映射组合冲突。请检查锁定、定时器与通信端口，或尝试更大封装。")
    if cfg.swdOnly:
        result["notes"].append("需在固件中关闭 JTAG 并保留 SWD。PA13、PA14 始终保留。")
    if need["spi"]:
        result["notes"].append("SPI 仅分配三根总线信号，请另外预留片选 GPIO。")
    if need["pwm"] > 1:
        result["notes"].append("同一计时器上的 PWM 共用周期，需确认频率要求。每组最多 4 路。")
    if any(need[k] < default[k] for k in KINDS):
        result["notes"].append("手工数量低于某项方案需求，不能按原需求判定通过。")
    pending = bool(skipped or not rows or result["notes"] or any(r["mode"] != "默认" for r in rows))
    if any(r["mode"] != "默认" for r in rows):
        result["notes"].append("有外设需要配置 AFIO 重映射，请核对固件设置。")
    return dict(
        result,
        assignments=rows,
        free=len(free) - len(rows),
        state="pending" if pending else "pass",
        reason=f"已分配 {len(rows)} 个信号，保留 SWD。" if rows else "未识别出待分配信号。",
    )
