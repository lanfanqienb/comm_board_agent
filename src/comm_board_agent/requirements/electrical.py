"""Local working-point checks. Missing quantities remain unknown throughout the tree."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Number = Annotated[float, Field(ge=0, le=1e8, allow_inf_nan=False)]
Positive = Annotated[float, Field(gt=0, le=1e8, allow_inf_nan=False)]
Voltage = Annotated[float, Field(ge=-10000, le=10000, allow_inf_nan=False)]


class Values(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    basis: str | None = Field(None, max_length=6000)
    voltage: Positive | None = None
    current: Number | None = None
    peak: Number | None = None
    capacity: Positive | None = None
    peakCapacity: Positive | None = None
    upstream: str | None = Field(default=None, max_length=24)
    mode: Literal["buck", "ldo", "direct"] | None = None
    efficiency: float | None = Field(None, gt=0, le=100)
    iq: Number | None = None
    low: Voltage | None = None
    high: Voltage | None = None
    theta: Positive | None = None
    ambient: Voltage | None = None
    maxTemp: Voltage | None = None
    mah: Positive | None = None
    usable: float | None = Field(None, gt=0, le=100)
    signalType: Literal["digital", "analog", "openDrain"] | None = None
    voh: Voltage | None = None
    vol: Voltage | None = None
    vih: Voltage | None = None
    vil: Voltage | None = None
    maximum: Voltage | None = None
    limit: Voltage | None = None
    minimum: Voltage | None = None
    pullup: Positive | None = None


def outcome(messages, missing):
    return {
        "state": "fail" if messages else "pending" if missing else "pass",
        "errors": messages,
        "missing": missing,
    }


def signal(x, analog=False, open_drain=False):
    errors, missing, margins = [], [], []
    if analog:
        if None in (x.minimum, x.maximum, x.low, x.high):
            missing.append("需要输出区间与允许采样区间")
        if x.minimum is not None and x.low is not None:
            margins.append(("采样下限", x.minimum - x.low))
        if x.maximum is not None and x.high is not None:
            margins.append(("采样上限", x.high - x.maximum))
        if any(
            lo is not None and hi is not None and lo > hi
            for lo, hi in [(x.minimum, x.maximum), (x.low, x.high)]
        ):
            errors.append("电压范围颠倒")
    else:
        for key, high, low in [("高电平", x.voh, x.vih), ("低电平", x.vil, x.vol)]:
            if high is None or low is None:
                missing.append(key + "的保证值或门限")
            else:
                margins.append((key, high - low))
        if any(lo is not None and hi is not None and lo >= hi for lo, hi in [(x.vol, x.voh), (x.vil, x.vih)]):
            errors.append("高低电平参数次序异常")
        if open_drain and x.pullup is None:
            missing.append("上拉电压与上拉网络")
        if open_drain and x.pullup is not None and x.vih is not None:
            margins.append(("上拉高电平", x.pullup - x.vih))
    if x.maximum is None or x.limit is None:
        missing.append("最高输出或输入耐压")
    else:
        margins.append(("输入耐压", x.limit - x.maximum))
    if open_drain and not analog and x.pullup is not None and x.limit is not None:
        margins.append(("上拉耐压", x.limit - x.pullup))
    if not analog and x.maximum is not None and x.voh is not None and x.maximum < x.voh:
        errors.append("输出上限低于保证高电平")
    for key, diff in margins:
        if diff < -1e-9:
            errors.append(f"{key}差 {abs(diff):.4g} V，请调整电平或更换器件")
        elif abs(diff) < 1e-9:
            missing.append(key + "无余量")
    return dict(**outcome(errors, missing), margins=[[k, round(v, 6)] for k, v in margins])


def solve_power(rails, margin=0):
    children = {k: [] for k in rails}
    for k, x in rails.items():
        if x.upstream:
            if x.upstream not in rails:
                raise ValueError("上级电源已变化，请重新选择。")
            children[x.upstream].append(k)
    results, visiting = {}, set()

    def solve(k):
        if k in visiting:
            raise ValueError("供电关系出现环路，请调整上级电源。")
        if k in results:
            return results[k]
        visiting.add(k)
        x = rails[k]
        errors, missing = [], []
        sub = [solve(child) for child in children[k]]
        if x.current is not None and x.peak is not None and x.current > x.peak:
            errors.append("持续电流大于峰值，请核对输入")
        if x.capacity is not None and x.peakCapacity is not None and x.capacity > x.peakCapacity:
            errors.append("可用峰值低于可用持续电流，请核对输入")
        if x.voltage is None:
            missing.append("工作电压")
        if x.low is None or x.high is None:
            missing.append("负载可用电压范围")
        if x.low is not None and x.high is not None and x.low > x.high:
            errors.append("电压上下限颠倒")
        if x.voltage is not None and (
            (x.low is not None and x.voltage < x.low) or (x.high is not None and x.voltage > x.high)
        ):
            errors.append("超出负载工作电压，请调整供电")
        out = {}
        for label, field, capacity in [("持续", "current", x.capacity), ("峰值", "peak", x.peakCapacity)]:
            local = getattr(x, field)
            known = local is not None and all(c[field + "In"] is not None for c in sub)
            subtotal = (local or 0) + sum(c[field + "In"] or 0 for c in sub)
            out[field] = subtotal if known else None
            out[field + "Min"] = subtotal
            if not known:
                missing.append(label + "负载或下级折算")
            if not capacity:
                missing.append(label + "可用电流")
            elif subtotal > capacity * (1 - margin / 100) + 1e-8:
                errors.append(
                    f"{label}需求超出预算 {subtotal - capacity * (1 - margin / 100):.3g} mA，请提高容量或减少负载"
                )
            elif known:
                out[field + "Free"] = capacity * (1 - margin / 100) - subtotal
            out[field + "In"] = None
        if x.upstream:
            vin = rails[x.upstream].voltage
            if None in (vin, x.voltage, x.mode, x.iq) or x.mode == "buck" and x.efficiency is None:
                missing.append("折算需两端电压、转换方式、自耗及开关效率")
            elif x.mode in ("ldo","buck") and vin <= x.voltage or x.mode == "direct" and vin != x.voltage:
                errors.append("输入输出电压与转换方式不符")
            else:
                for field in ("current", "peak"):
                    load = out[field]
                    if load is not None:
                        ratio = x.voltage / vin * 100 / x.efficiency if x.mode == "buck" else 1
                        out[field + "In"] = load * ratio + x.iq
                if out["currentIn"] is not None:
                    loss = max(0, (vin * out["currentIn"] - x.voltage * out["current"]) / 1000)
                    out["loss"] = loss
                    if x.mode != "direct":
                        if None in (x.theta, x.ambient, x.maxTemp):
                            missing.append("热阻、环境温度或结温上限")
                        else:
                            out["junction"] = x.ambient + loss * x.theta
                            if out["junction"] >= x.maxTemp:
                                errors.append("估算结温达到或超过上限，请降低损耗或改善散热")
        elif x.mah is not None:
            if x.usable is None or not out["current"]:
                missing.append("续航需可用比例及完整持续负载")
            else:
                out["hours"] = x.mah * x.usable / 100 / out["current"]
        if sub and any(child["state"] != "pass" for child in sub):
            missing.append("下级仍有待核对项")
        visiting.remove(k)
        results[k] = dict(**outcome(errors, missing), **out)
        return results[k]

    for k in rails:
        solve(k)
    return results
