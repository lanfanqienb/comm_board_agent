"""Offline estimates. No model-generated expressions, guessed inputs or design approvals."""
from decimal import Decimal, localcontext
from fractions import Fraction
import re
import math

from comm_board_agent.requirements.engineering import engineering_groups


# Fields are shown in base units. Unit conversion is exact even for repeating decimals.
UNITS = {
    "V": {"V": 1, "mV": "0.001"}, "mA": {"mA": 1, "A": 1000, "µA": "0.001"},
    "mW": {"mW": 1, "W": 1000}, "mAh": {"mAh": 1, "Ah": 1000},
    "天": {"天": 1, "小时": "1/24"}, "秒": {"秒": 1, "ms": "0.001", "分钟": 60, "小时": 3600},
    "B": {"B": 1, "KiB": 1024, "MiB": 1048576, "MB": 1000000},
    "bps": {"bps": 1, "kbps": 1000, "Mbps": 1000000},
}


def field(key, title, unit, *, optional=False, integer=False, zero=False):
    return dict(key=key, title=title, unit=unit, units=list(UNITS.get(unit, {unit: 1})),
                optional=optional, integer=integer, zero=zero)


DAYS = field("days", "连续运行时间", "天")
INTERVAL = field("interval", "每隔多久记录一组", "秒")
SIZE = field("size", "每组完整数据大小（含时间戳等）", "B", integer=True)
SPECS = {
    "power": ("供电余量", "输入功率 − 板上自耗 − 负载功率 ÷ 转换效率",
              "板上自耗按输入端计，不含目标负载。还要核对瞬态、压降和散热。",
              [field("input_voltage_v", "输入电压", "V"), field("input_current_budget_ma", "总输入电流上限", "mA"),
               field("target_power_voltage_v", "输出电压", "V"), field("target_power_current_ma", "最大负载电流", "mA"),
               field("efficiency", "负载电源转换效率", "%", optional=True),
               field("self", "板上自耗", "mW", optional=True, zero=True)]),
    "battery": ("电池续航", "可用容量 ÷ 电池端平均电流",
                "平均值需包含采样、写入、通信和休眠。低温、老化或截止电压会降低可用容量。",
                [field("capacity", "电池标称容量", "mAh"), field("current", "电池端平均电流", "mA"),
                 field("usable", "实际可用容量比例", "%", optional=True), dict(DAYS, optional=True)]),
    "storage": ("记录与存储", "记录组数向上取整 × 每组字节数",
                "从第 0 秒开始，截止时刻不再记录。按全部通道合计，不含文件系统额外开销。",
                [DAYS, INTERVAL, SIZE, field("memory", "可用存储空间", "B", integer=True, optional=True)]),
    "serial": ("串口吞吐", "单向有效字节率 = 波特率 ÷ 每帧位数",
               "按每帧 8 个数据位估算。每帧位数含起始、校验、停止位，8N1 为 10 位。未考虑帧间停顿。",
               [field("default_baud_rate", "工作波特率", "bps", integer=True),
                field("bits", "每帧总位数", "位"), dict(SIZE, optional=True), dict(INTERVAL, optional=True)]),
    "pins": ("引脚预算", "可用 GPIO − 固定占用 − 业务需求",
             "只核对数量。还需结合具体芯片、封装、引脚复用和调试口检查可行性。",
             [field("gpio", "封装可用 GPIO 总数", "个", integer=True),
              field("reserved", "调试等固定占用", "个", zero=True, integer=True),
              field("used", "其他业务所需引脚", "个", zero=True, integer=True)]),
    "thermal": ("稳态温升", "环境温度 + 器件耗散功率 × 结到环境热阻",
                "热阻必须对应实际板层、铺铜和散热条件。仅用于稳态估算，不能替代热测试。",
                [field("ambient", "最高环境温度", "°C"), field("loss", "器件耗散功率", "W", zero=True),
                 field("resistance", "结到环境热阻", "°C/W"), field("limit", "允许结温上限", "°C", optional=True)]),
}


def _number(raw, f):
    if len(raw)>48:
        raise ValueError("请缩短试算值。")
    match = re.fullmatch(r"([+-]?[0-9]{1,14}(?:\.[0-9]{1,9})?)\s*(\S*)", raw.strip())
    if not match or match[2] not in ("", *f["units"]):
        raise ValueError(f"{f['title']}需要填写数值和匹配的单位。")
    unit = match[2] or f["unit"]
    n = Fraction(match[1]) * Fraction(UNITS.get(f["unit"], {}).get(unit, 1))
    if f["unit"] == "°C":
        good = n >= Fraction("-273.15")
    else:
        good = n >= 0 if f["zero"] else n > 0
    if (not good or (f["integer"] and n.denominator != 1) or
            (unit == "%" and n > 100) or (f["key"] == "bits" and n not in (10, 11, 12, Fraction("10.5"), Fraction("11.5")))):
        raise ValueError(f"请核对{f['title']}的数值范围或整数要求。")
    return n


def _fmt(n):
    if n.denominator == 1:
        return str(n.numerator)
    with localcontext() as ctx:
        ctx.prec = 10
        v = Decimal(n.numerator) / Decimal(n.denominator)
        return ("≈" if Fraction(v) != n else "") + format(v.normalize(), "f")


def calculate(kind, values):
    if kind not in SPECS:
        raise ValueError("请选择已有的试算类型。")
    title, formula, note, fields = SPECS[kind]
    if set(values) - {f["key"] for f in fields}:
        raise ValueError("试算项不匹配，请重新选择。")
    x, inputs, rows, missing = {}, [], [], []
    for f in fields:
        key = f["key"]
        raw = values.get(key, "").strip()
        if not raw or raw in f["units"]:
            if not f["optional"]:
                missing.append(f["title"])
            continue
        x[key] = _number(raw, f)
        inputs.append([f["title"], raw if not raw[-1].isdigit() else raw + " " + f["unit"]])
    if missing:
        raise ValueError("还需填写" + "、".join(missing) + "。")

    def row(name, n, unit):
        rows.append([name, _fmt(n) + " " + unit])

    verdict = "仅供估算"
    if kind == "power":
        supplied = x["input_voltage_v"] * x["input_current_budget_ma"]
        load = x["target_power_voltage_v"] * x["target_power_current_ma"]
        row("输入上限", supplied, "mW")
        row("负载所需", load, "mW")
        row("理想余量", supplied - load, "mW")
        balance = supplied - x.get("self", 0) - load * 100 / x.get("efficiency", 100)
        if {"self", "efficiency"} <= x.keys():
            row("计入损耗后余量", balance, "mW")
            verdict = "供电不足" if balance < 0 else "没有余量" if balance == 0 else "账面有余量"
        else:
            if "self" in x or "efficiency" in x:
                row("按已知损耗计算的余量上限", balance, "mW")
            verdict = "供电不足" if balance < 0 else "实际余量待核实"
            note = "缺少效率或自耗，最多只能估算上限。" + note
    elif kind == "battery":
        hours = x["capacity"] * x.get("usable", 100) / (100 * x["current"])
        row("续航时间", hours, "小时")
        row("折合天数", hours / 24, "天")
        if "days" in x:
            row("目标允许的平均电流", x["capacity"] * x.get("usable", 100) / (2400 * x["days"]), "mA")
            verdict = "续航不足" if hours < 24 * x["days"] else "预计可覆盖目标"
        if "usable" not in x:
            note = "未填写可用比例，按完整标称容量估算上限。" + note
            if verdict != "续航不足":
                verdict = "标称上限，实际待核实"
    elif kind == "storage":
        count = math.ceil(x["days"] * 86400 / x["interval"])
        size = count * x["size"]
        row("记录数量", count, "组")
        row("最低数据空间", size, "B")
        row("折合容量", size / 1048576, "MiB")
        if "memory" in x:
            row("剩余空间", x["memory"] - size, "B")
            verdict = "空间不足" if size > x["memory"] else "数据可容纳，需另留开销"
    elif kind == "serial":
        rate = x["default_baud_rate"] / x["bits"]
        row("单向理论上限", rate, "B/s")
        if "size" in x:
            row("每组至少用时", x["size"] * 1000 / rate, "ms")
        if "size" in x and "interval" in x:
            ratio = x["size"] / x["interval"] / rate
            row("通道占用率", ratio * 100, "%")
            verdict = "超过理论上限" if ratio > 1 else "没有余量" if ratio == 1 else "理论带宽有余量"
        elif "interval" in x:
            note = "还需每组字节数才能比较占用率。" + note
    elif kind == "pins":
        left = x["gpio"] - x["reserved"] - x["used"]
        row("剩余 GPIO", left, "个")
        verdict = "引脚不足" if left < 0 else "没有余量" if not left else "数量有余量"
    else:
        rise = x["loss"] * x["resistance"]
        row("估算温升", rise, "°C")
        row("估算结温", x["ambient"] + rise, "°C")
        if "limit" in x:
            margin = x["limit"] - x["ambient"] - rise
            row("温度余量", margin, "°C")
            verdict = "估算超温" if margin < 0 else "没有余量" if not margin else "估算有余量"
    return dict(kind=kind, title=title, formula=formula, values=values, inputs=inputs, rows=rows,
                verdict=verdict, note=note)


# Only complete, same-scope assertions can prefill a calculator. A device name
# or an example in a question can order the tools but cannot supply a value.
_LABELS = {
    "days": "连续记录时间|连续记录时长|续航时间|运行时间|连续记录|连续运行",
    "interval": "采样周期|记录间隔|采样间隔",
    "size": "每组字节数|每组数据大小|每组记录大小",
    "memory": "可用存储容量|可用存储空间",
    "capacity": "电池容量|电池标称容量",
    "current": "电池端平均电流|电池平均电流",
    "usable": "可用容量比例", "efficiency": "转换效率|电源转换效率", "self": "板上自耗|接口板自身功耗",
    "gpio": "可用GPIO总数|可用引脚数", "used": "业务所需引脚", "reserved": "固定占用引脚",
}
_ALIASES = {"s": "秒", "min": "分钟", "h": "小时", "d": "天", "字节": "B", "uA": "µA"}
_FIELDS = {f["key"]: f for spec in SPECS.values() for f in spec[3]}


def _generic(item, inputs):
    if not item.get("unit"):
        return
    unit = _ALIASES.get(item["unit"], item["unit"])
    for key, label in _LABELS.items():
        if unit not in _FIELDS[key]["units"]:
            continue
        pattern = rf"(?:{label})\s*(?:为|是|=|：|:)?\s*(\d+(?:\.\d+)?)\s*{re.escape(item['unit'])}"
        for s in item["sources"]:
            if s["kind"] != "user_text":
                continue
            for clause in re.finditer(r"[^，,;；。\n]+", inputs[s["input_id"]]["raw_text"]):
                if (clause.start() < s["start"] or clause.end() > s["end"]):
                    continue
                match = re.fullmatch(pattern, clause.group().strip())
                if match and match[1] == str(item["value"]):
                    yield key, match[1] + " " + unit


def _suggestions(view):
    rev = view["current_revision"]
    inputs = {i["input_id"]: i for i in view["inputs"]}
    bad = {e["item_id"] for e in view["readiness"]["validation_errors"]}
    bad.update(i for c in view["readiness"]["blocking_conflicts"] for i in c["affected_item_ids"])
    facts = {}

    def add(key, raw, item):
        if item["item_id"] in bad:
            return
        try:
            _number(raw, _FIELDS[key])
        except ValueError:
            return
        sources = facts.setdefault(key, {})
        sources[item["item_id"]] = (raw, tuple(item["impact_scope"]))

    for _, group in engineering_groups(rev, inputs):
        for k, i in group.items():
            if k in _FIELDS and i:
                add(k, str(i["value"]) + " " + i["unit"], i)
    for i in rev["items"]:
        if i["status"] != "user_stated" or len(i["impact_scope"]) > 1:
            continue
        if not i["impact_scope"] and len(rev["domain_context"]["domains"]) > 1:
            continue
        k = i.get("requirement_key")
        if k in _FIELDS and i.get("unit"):
            add(k, str(i["value"]) + " " + i["unit"], i)
        elif k == "uart_framing" and (m := re.fullmatch(r"8([NEO])(1|2|1\.5)", str(i["value"]))):
            bits = Fraction(9 + (m[1] != "N")) + Fraction(m[2])
            add("bits", _fmt(bits) + " 位", i)
        elif not k:
            for key, raw in _generic(i, inputs):
                add(key, raw, i)
    return {k: next(iter(matches.values())) for k, matches in facts.items() if len(matches) == 1}


def catalog(view):
    rev = view["current_revision"]
    facts = _suggestions(view)
    goal = rev["goal_text"]
    hints = []
    if re.search("STM32|最小系统|单片机|MCU", goal, re.I):
        hints.append("先说明要接的外设、下载方式、供电和已有型号。引脚复用、复位、时钟与去耦留给方案核对。")
    if re.search("([四六八468]|多)层|高速板", goal):
        hints.append("先区分指定层数和可调整的偏好，说明板框、连接器位置和高速接口。叠层、阻抗与回流路径需结合板厂和器件资料。")
    if re.search("电池|续航|记录器", goal):
        hints.append("明确连续运行的天数、记录间隔和导出方式。没有实测平均电流时可以试算多种情形。")
    order = {"serial": "UART|串口", "pins": "STM32|MCU|最小系统|引脚", "battery": "电池|续航", "storage": "存储|记录器",
             "thermal": "散热|发热|功放|驱动", "power": "电源|供电"}
    tools = []
    for kind, (title, formula, note, fields) in SPECS.items():
        candidates = {f["key"]: facts[f["key"]] for f in fields if f["key"] in facts}
        if len({v[1] for v in candidates.values()}) > 1:
            candidates = {}
        values = {k: v[0] for k, v in candidates.items()}
        complete = all(f["optional"] or f["key"] in values for f in fields)
        auto = calculate(kind, values) if complete else None
        tools.append(dict(kind=kind, title=title, fields=fields, formula=formula, note=note, values=values, auto=auto))
    def rank(tool):
        kind = tool["kind"]
        return (not tool["auto"], not re.search(order[kind], goal, re.I),
                -len(tool["values"]), list(order).index(kind))
    tools.sort(key=rank)
    return dict(tools=tools, hints=hints)


def saved(store, pid, revision):
    import json
    with store._connect() as db:
        rows = db.execute("SELECT payload FROM events WHERE project_id=? AND event_type='budget_estimate' ORDER BY id",
                          (pid,))
        current = {}
        for (payload,) in rows:
            entry = json.loads(payload)
            if entry["revision"] == revision:
                current[entry["kind"]] = entry.get("result")
    return [v for v in current.values() if v]


def record(store, pid, body):
    """An estimate is a separate, version-bound note. Never mutate a requirement snapshot."""
    from datetime import datetime, timezone
    if body.kind not in SPECS:
        raise ValueError("未知试算类型。")
    result = None if body.remove else calculate(body.kind, body.values)
    with store._connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if store._project_stamp(db, pid) != body.stamp:
            raise ValueError("项目已更新，请刷新后重新试算。")
        view = store._requirement_view(db, pid)
        rev = view["current_revision"]
        if not rev or rev["revision_id"] != body.revision:
            raise ValueError("需求已更新，请重新试算。")
        entry = dict(revision=body.revision, kind=body.kind, result=result)
        db.execute("INSERT INTO events(project_id,recorded_at,event_type,payload) VALUES (?,?,?,?)",
                   (pid, datetime.now(timezone.utc).isoformat(), "budget_estimate", store._encode(entry)))
    return result
