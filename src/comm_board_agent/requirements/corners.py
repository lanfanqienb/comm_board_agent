"""Local what-if analysis. Preserve unknown inputs and the original operating point."""

import re
from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from comm_board_agent.requirements.electrical import (
    Number,
    Positive,
    Values,
    Voltage,
    solve_power,
)

CASES = {
    "standby": "待机",
    "run": "正常运行",
    "full": "满载",
    "start": "同时启动",
    "low": "低电量",
    "hot": "高温",
}


class Override(BaseModel):
    model_config = ConfigDict(extra="forbid")
    voltage: Positive | None = None
    current: Number | None = None
    peak: Number | None = None
    ambient: Voltage | None = None


class Port(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    protocol: Literal["", "GPIO", "UART", "I²C", "SPI", "ADC", "PWM", "CAN", "RS-485", "USB"] = ""
    bus: str = Field("", max_length=36)
    selector: str = Field("", max_length=36)
    note: str = Field("", max_length=320)


PROTOCOLS = {
    "I²C": (r"I[2²]C|IIC", "核对上拉、电容和总线速率", "7 位地址，如 0x3C"),
    "RS-485": (r"485", "核对收发器、终端、偏置和方向控制", "收发器与方向控制"),
    "CAN": (r"\bCAN\b|CAN总线", "核对控制器、收发器、终端和位速率", "收发器及终端"),
    "USB": (r"USB", "核对主从角色、差分对和时钟", "角色与差分对"),
    "SPI": (r"SPI", "核对工作模式、电平和片选", "独立片选"),
    "ADC": (r"ADC|模拟", "核对采样范围、输入阻抗和参考电压", "采样通道"),
    "PWM": (r"PWM", "核对周期、占空比及共用定时器", "通道"),
    "UART": (r"UART|USART|串口", "核对两端收发方向、波特率与电平", "收发方向"),
    "GPIO": (r"GPIO|开关量|数字输出", "核对方向和默认状态", "引脚"),
}


def ports(wires, settings):
    result = []
    used = defaultdict(list)
    for w in wires:
        k = w["key"]
        if w["kind"] == "power" or k.endswith("r"):
            continue
        opt = settings.get(k, Port())
        pt = opt.protocol or next(
            (
                p
                for p, r in PROTOCOLS.items()
                if re.search(r[0], w["label"] + " " + w["detail"], re.IGNORECASE)
            ),
            "",
        )
        bus = opt.bus.upper().replace(" ", "")
        value = opt.selector.upper().replace(" ", "")
        check = PROTOCOLS.get(pt, ("", "请明确接口类型及电气条件", "资源"))
        msg = []
        if pt == "I²C" and value:
            try:
                address = int(value, 16 if value.startswith("0X") else 10)
                if not 8 <= address <= 119:
                    raise ValueError
                value = str(address)
            except ValueError:
                msg.append("请输入有效的 7 位设备地址，保留地址需单独复核")
        if bus and value and pt in ("I²C", "SPI", "ADC", "PWM", "GPIO", "UART", "USB"):
            key = (pt, bus, value if pt not in ("UART", "USB") else "")
            used[key].append(msg)
        result.append(
            {
                "key": k,
                "source": w["source"],
                "target": w["target"],
                "label": w["label"],
                "protocol": pt,
                "hint": check[1],
                "field": check[2],
                "bus": opt.bus,
                "selector": opt.selector,
                "note": opt.note,
                "issues": msg,
            }
        )
    for group in used.values():
        if len(group) > 1:
            for msgs in group:
                msgs.append("同一总线的地址、片选或独占资源重复，请核对分配")
    for r in result:
        r["state"] = (
            "fail"
            if r["issues"]
            else "pass"
            if all(r[x] for x in ("bus", "protocol", "selector", "note"))
            else "pending"
        )
    if set(settings) - {x["key"] for x in result}:
        raise ValueError("接口已变化，请重新载入。")
    return result


def simulate(wires, custom, margin):
    power = {w["key"]: w for w in wires if w["kind"] == "power"}
    if set(custom) - CASES.keys() or any(set(opts) - power.keys() for opts in custom.values()):
        raise ValueError("工况或供电路径已变化，请重新载入。")
    results = []
    for case, title in CASES.items():
        patches = custom.get(case, {})
        rails = {}
        for key, w in power.items():
            patch = patches.get(key, Override()).model_dump(exclude_none=True)
            x = Values(**{**w["values"], **patch})
            if case == "start" and "current" not in patch:
                x.current = x.peak
            rails[key] = x
        data = solve_power(rails, margin)
        assumptions = []
        if case in ("standby", "full") and any(
            "current" not in patches.get(k, Override()).model_dump(exclude_none=True) for k in power
        ):
            assumptions.append("未逐路指定负载，暂沿用运行电流")
        if case == "hot" and any(
            r.upstream and r.mode != "direct" and not getattr(patches.get(k), "ambient", None)
            for k, r in rails.items()
        ):
            assumptions.append("请填写高温环境下各稳压器的环境温度")
        if case == "low" and any(
            not r.upstream and not getattr(patches.get(k), "voltage", None) for k, r in rails.items()
        ):
            assumptions.append("请填写低电量输入电压")
        if case == "start":
            assumptions.append("峰值同时出现按稳态上界估算，瞬态及保护动作仍需验证")
        if any(w.get("recheck") or w.get("discrepancy") for w in power.values()):
            assumptions.append("器件或依据变化，需复核基准值")
        issues = [k for k, row in data.items() if row["state"] == "fail"]
        pending = [k for k, row in data.items() if row["state"] == "pending"]
        status = "fail" if issues else "pending" if pending or assumptions or not power else "pass"
        results.append(
            {
                "id": case,
                "title": title,
                "state": status,
                "assumptions": assumptions,
                "failed": issues,
                "pending": pending,
                "rails": [
                    dict(key=k, **data[k], values=rails[k].model_dump(exclude_none=True)) for k in power
                ],
            }
        )
    return results
