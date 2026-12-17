"""Bounded synthesis over known orderable parts. All inputs are explicit engineering assumptions."""

import re
from math import isfinite, pi

R = {1000: "C21190", 4700: "C25900", 10000: "C25804"}
C = {10: "C57112", 100: "C14663", 1000: "C15849"}
PULL = "https://www.ti.com/lit/an/slva689a/slva689a.pdf#page=3"
PARAMS = {"rc": 1, "pull": 4, "light": 2, "sense": 2}


def parse(key):
    kind, *fields = key.split("/")
    if (
        kind not in PARAMS
        or len(fields) != PARAMS[kind]
        or any(not re.fullmatch(r"\d{1,7}(?:\.\d{1,6})?", x) for x in fields)
    ):
        raise ValueError("请核对计算项目和数值，暂支持六位小数。")
    values = list(map(float, fields))
    if any(not isfinite(x) or x <= 0 for x in values):
        raise ValueError("参数必须大于零，未知条件请留空。")
    return kind, values


def plan(key):
    kind, args = parse(key)

    def row(title, formula, detail, limit, codes):
        return {
            "key": key,
            "kind": kind,
            "title": title,
            "formula": formula,
            "detail": detail,
            "limit": limit,
            "codes": codes,
        }

    if kind == "rc":
        target = args[0]
        hz, r, c = min(
            ((1e9 / (2 * pi * r * c), r, c) for r in R for c in C), key=lambda x: (abs(x[0] - target), x[1])
        )
        err = 100 * (hz - target) / target
        if abs(err) > 20:
            raise ValueError("已核对的阻容组合距离目标超过 20%，请补充其他规格。")
        return row(
            "模拟输入低通",
            "fc = 1 / (2πRC)",
            f"目标 {target:g} Hz，{r} Ω × {c} nF，标称 {hz:.2f} Hz，偏差 {err:+.1f}%。",
            "按各通道相同、无源阻抗及负载试算。容差、ADC 采样时间与实际带宽需另核对。",
            [R[r], C[c]],
        )
    if kind == "pull":
        cap, rise, vol, sink = args
        if vol >= 3.3:
            raise ValueError("低电平上限应小于 3.3 V。")
        lower = (3.3 - vol) * 1000 / sink
        upper = rise * 1000 / (0.8473 * cap)
        valid = [r for r in R if r * 0.99 >= lower and r * 1.01 <= upper]
        if not valid:
            raise ValueError(
                f"允许 {lower:.0f} 至 {upper:.0f} Ω。没有满足上下限和 ±1% 容差的现有阻值，请复核总线参数。"
            )
        r = max(valid)
        return row(
            "I²C 双路上拉",
            "Rmin = (VDD − VOL) / IOL，Rmax = tr / (0.8473 Cb)",
            f"3.3 V，{cap:g} pF，{rise:g} ns，{vol:g} V，{sink:g} mA。允许 {lower:.1f} 至 {upper:.1f} Ω，试选 {r} Ω。",
            "按 ±1% 和单组上拉估算。存在模块内置上拉时需按并联等效阻值重算。",
            [R[r]],
        )
    if kind == "light":
        vf, current = args
        if vf >= 3.3:
            raise ValueError("LED 的最小正向压降须低于 3.3 V。")
        valid = [r for r in R if 1000 * (3.3 - vf) / (r * 0.99) <= current]
        if not valid:
            raise ValueError("已核对的电阻无法限制在目标电流内。")
        r = min(valid)
        return row(
            "3.3 V 电源指示",
            "Imax = (3.3 − Vf,min) / (0.99 R)",
            f"Vf 下限 {vf:g} V，目标不超过 {current:g} mA。试选 {r} Ω，估算上限 {1000 * (3.3 - vf) / (r * 0.99):.3f} mA。",
            "3.3 V 取标称值，需核实 LED 规格、供电偏差与实际亮度。",
            [R[r], "C2286"],
        )
    vmax, limit = args
    if limit > 3.3 or vmax <= limit:
        raise ValueError("分压目标须小于输入上限，且不高于 3.3 V。")
    candidates = []
    for r in R:
        for b in R:
            high = vmax * 1.01 * b / (0.99 * r + 1.01 * b)
            if high < limit:
                candidates.append((high, r, b))
    if not candidates:
        raise ValueError("现有分压阻值无法满足输入边界，请补充可选阻值。")
    high, r, b = max(candidates)
    return row(
        "模拟输入分压",
        "Vmax = Vin × 1.01 R下 / (0.99 R上 + 1.01 R下)",
        f"输入最高 {vmax:g} V，目标低于 {limit:g} V。上臂 {r} Ω，下臂 {b} Ω，最坏约 {high:.3f} V，等效源阻抗 {r * b / (r + b):.1f} Ω。",
        "按 ±1% 与理想信号源试算。仅适用于同规格单极性输入，不提供反压、断电或浪涌保护。",
        [R[r], R[b]],
    )


def update(sheet, key):
    kind = plan(key)["kind"]
    if sheet["mode"] != "auto" or (not sheet.get("template") and kind != "pull"):
        raise ValueError("请先生成项目主控草案。")
    options = set(sheet["options"])
    if key in options:
        raise ValueError("当前草案已按这些参数计算。")
    options = {o for o in options if o.split("/")[0] != kind}
    if kind in ("rc", "sense"):
        options.discard("filters")
        options = {o for o in options if o.split("/")[0] not in ("rc", "sense")}
    return sorted(options | {key})


def apply(part, rows, options, notes, sources, errors):
    for key in sorted(o for o in options if "/" in o):
        spec = plan(key)
        kind = spec["kind"]
        codes = spec["codes"]
        notes.append(spec["title"] + " · " + spec["detail"] + spec["limit"])
        if kind in ("sense", "rc"):
            inputs = [
                (d, k, n)
                for d in rows
                if d["ref"].startswith("J")
                for k, n in d["links"].items()
                if n.startswith("ADC")
            ]
            if not inputs or len(inputs) > 16 or "filters" in options:
                errors.append("没有可调理的外部 ADC 输入，或与原滤波级重复。")
                continue
            for i, (d, k, n) in enumerate(inputs):
                d["links"][k] = "IN_" + n
                part(
                    f"R{30 + i}",
                    codes[0],
                    0,
                    0,
                    ["IN_" + n, n],
                    "分压上臂" if kind == "sense" else "采样隔离",
                )
                ref = ("R" if kind == "sense" else "C") + str(40 + i)
                part(ref, codes[1], 0, 0, [n, "GND"], "分压下臂" if kind == "sense" else "采样滤波")
        if kind == "pull":
            from comm_board_agent.state.circuit import PARTS

            pull = [d for d in rows if d["ref"] in ("R5", "R6")]
            if len(pull) != 2:
                errors.append("没有两路 I²C 上拉位置。")
                continue
            for d in pull:
                model, package, value = PARTS[codes[0]]
                d.update(code=codes[0], model=model, package=package, value=value)
            sources.append({"label": "TI SLVA689A · 上拉计算", "url": PULL})
        if kind == "light":
            part("R80", codes[0], 0, 0, ["V3V3", "LED_PWR"], "指示限流")
            part("D80", codes[1], 0, 0, ["LED_PWR", "GND"], "电源指示", 180)
            for d in rows[-2:]:
                d["group"] = "indicator"


def repair_bus(rows, part, key, notes, sources, errors):
    """One bounded, additive pass. No changes to supplied part nets or existing pulls."""
    from comm_board_agent.state.electrical_review import bus_resistors, missing_pulls

    original = {r["ref"]: dict(r["links"]) for r in rows}
    nets = {n for pins in original.values() for n in pins.values()}
    missing = missing_pulls(rows)
    buses = {line.rsplit("_", 1)[0] for line in missing}
    if (
        not missing
        or len(missing) > 6
        or "V3V3" not in nets
        or any(not {bus + "_SCL", bus + "_SDA"} <= nets for bus in buses)
    ):
        errors.append("仅支持给具备 V3V3 和完整 SCL/SDA 网络对的草案补齐最多六路缺失上拉。")
        return
    spec = plan(key)
    for ref, line, other in bus_resistors(rows):
        if line.rsplit("_", 1)[0] in buses and other != {"V3V3"}:
            errors.append(f"{ref} 连接 {line}，请先核实现有偏置或串阻和供电，未自动添加上拉。")
            return
    available = (f"R{i}" for i in range(501, 601) if f"R{i}" not in original)
    for line in missing:
        part(next(available), spec["codes"][0], 0, 0, ["V3V3", line], line + " 建议上拉")
        rows[-1]["group"] = "repair"
    if missing_pulls(rows) or any(r["links"] != original[r["ref"]] for r in rows if r["ref"] in original):
        errors.append("补齐后未通过二次检查，保留原草案。")
    notes.append(
        "仅补充未检出上拉的 "
        + "、".join(missing)
        + "。确认各路均属 3.3 V 且无外部上拉后再采用。"
        + spec["detail"]
    )
    sources.append({"label": "TI SLVA689A · 上拉计算", "url": PULL})
