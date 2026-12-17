"""Presentation choices for the workbench. Suggestions never supply evidence on their own."""
import re
from comm_board_agent.reporting import display

_PRESETS = {
    "channel_count": ("1", "2", "4"),
    "default_baud_rate": ("9600 bps", "115200 bps", "460800 bps"),
    "max_baud_rate": ("115200 bps", "460800 bps", "921600 bps"),
    "input_voltage_v": ("3.3 V", "5 V", "12 V"),
    "input_current_budget_ma": ("100 mA", "300 mA", "500 mA"),
    "target_power_current_ma": ("50 mA", "100 mA", "200 mA"),
    "target_power_voltage_v": ("1.8 V", "3.3 V", "5 V"),
    "target_io_voltage_v": ("1.8 V", "3.3 V", "5 V"),
    "uart_logic_voltage_v": ("1.8 V", "3.3 V", "5 V"),
}
_HELP = {
    "channel_count": "一次只调试一台设备，通常一路就够了。",
    "uart_signals": "只收发数据通常用 TX、RX。设备要求硬件流控时需要额外信号。",
    "default_baud_rate": "上电后双方要用同一速率。有固定设备时先查它的串口设置。",
    "max_baud_rate": "这是要支持的最快速度，不能比默认速度低。没有提速需求可与默认值相同。",
    "usage_environment": "使用地点会影响温度、防护和可靠性要求。",
    "host_os_families": "选择需要连接的电脑系统，便于后续检查驱动兼容性。可多选。",
    "isolation_requirement": "两端能否共用地线会影响连接方式。不清楚时可先说明设备和供电场景。",
}
_SCENARIOS = [
    ("层数|几层", ["层数不限，按方案决定", "指定四层", "指定六层"]),
    ("指定.*(?:主控|芯片|型号)|(?:主控|芯片|MCU).*型号", ["没有指定型号"]),
    ("(?:电机|编码器|舵机).*(?:购买|买|型号|现成)", ["还没买", "已有实物，稍后补型号"]),
    ("(?:显示屏|OLED|传感器).*(?:买|模块|集成)", ["已有外接模块", "还没买，优先外接模块", "希望集成在板上"]),
    ("(?:想看到|最终.*效果|显示.*记录)", ["实时显示即可", "需要记录历史", "需要发送到电脑"]),
    ("引出|引脚|排针", ["尽可能引出可用引脚", "只引出要用的接口"]),
    ("连接哪些设备|外设|需要哪些接口", ["串口调试", "传感器采集", "连接显示屏"]),
    ("板子尺寸|尺寸限制|外形限制", ["没有尺寸限制", "要装入已有外壳"]),
    ("(?:屏幕|OLED).*(?:更新|刷新)", ["每秒刷新一次", "每 2 秒刷新一次", "自动更新即可"]),
    ("记录间隔|采样间隔|采样周期", ["每秒一次", "每分钟记录一次", "每 10 分钟一次"]),
    ("导出|保存方式", ["本地保存，连接电脑导出", "取出存储卡读取", "无线导出"]),
    ("电池类型|电池种类", ["可更换干电池", "可充电电池", "电池类型不限"]),
    ("用途|应用场景|用来做", ["学习和实验", "原型验证", "长期运行"]),
    ("环境|在哪里使用", ["普通室内", "室外使用", "工业现场"]),
    ("下载方式|调试方式|下载程序|下载器|程序下载", ["SWD 调试", "串口下载", "USB 下载"]),
    ("供电方式|如何供电", ["USB 供电", "电池供电", "外接电源"]),
]


def category(q):
    key, prompt = q["requirement_key"], q["prompt"]
    if q["reason"].startswith("precheck:") or re.search("预检|验收方法|功率核算|如何验证", prompt):
        return "工程核对"
    if key in ("usb_connector", "uart_framing", "default_baud_rate", "max_baud_rate", "uart_signals"):
        return "使用偏好"
    if not key and re.search("去耦|走线|叠层|布线|选型|晶振|封装|阻抗|布局|过孔|电容值", prompt):
        return "工程决策"
    return "关键需求"


def controls(view, q, tip, options):
    key, unit, kind = q["requirement_key"], q["expected_unit"], q["expected_value_type"]
    why = _HELP.get(key) or (q["reason"].removeprefix("分析建议（必要性尚未核验）：")[:150]
                             if not q["blocking"] else "请核对这个条件，避免影响后续方案。")
    choice = tip.choice if tip else None
    if tip:
        why = tip.text
    errors = view["readiness"]["validation_errors"]
    invalid = {e["item_id"] for e in errors}
    facts = {i["requirement_key"]: i["value"] for i in view["current_revision"]["items"]
             if i.get("requirement_key") and i["status"] == "user_stated" and i["item_id"] not in invalid}
    if not key and re.search("叠层|几层|层数", q["prompt"]):
        why = "有板厂或课程指定层数就直接说明。没有硬性要求时，可以等布线和成本评估后再决定。"
    if not key and re.search("调试方式|下载方式", q["prompt"]):
        why = "说明手边有什么下载器，或希望只接电脑就能下载程序，后续再核对芯片支持的方式。"
    if not key and re.search("环境.*温度|工作环境|淋水|冷凝", q["prompt"]):
        why = "说清使用地点、冷热程度以及是否会遇水，暂时不需要知道防护等级。"
    if key == "channel_count":
        choice = "1"
    if key == "uart_signals":
        choice = '["TX","RX"]'
    if key == "default_baud_rate" and (facts.get("max_baud_rate") or 115200) >= 115200:
        choice = "115200 bps"
    if key == "max_baud_rate":
        if not any(e.get("key") == "default_baud_rate" for e in errors):
            choice = f"{facts.get('default_baud_rate') or 115200} bps"
        why = _HELP[key] + (" 已记录默认值 " + str(facts["default_baud_rate"]) + " bps。" if facts.get("default_baud_rate") else "")
    values = _PRESETS.get(key, ())
    if not key and not unit and kind == "boolean":
        values = ("是", "否")
    if not key and not unit and kind in (None, "string", "text"):
        for pattern, examples in _SCENARIOS:
            if re.search(pattern, q["prompt"]):
                values = examples
                break
    if not key and kind in ("integer", "decimal", "number") and unit:
        numeric = {"s": (1, 10, 60), "秒": (1, 10, 60), "min": (1, 5, 10), "分钟": (1, 5, 10),
                   "天": (7, 30, 31), "V": (1.8, 3.3, 5), "mA": (50, 100, 500), "mm": (10, 20, 50)}
        values = [f"{v} {unit}" for v in numeric.get(unit, ()) if kind != "integer" or isinstance(v, int)]
    if hint := q.get("decision"):
        from comm_board_agent.requirements.answers import parse_free_form
        from comm_board_agent.requirements.analysis import RequirementAnalysisError
        why = tip.text
        from comm_board_agent.requirements.stages import unprovided
        from comm_board_agent.requirements.decisions import user_evidence
        evidence = user_evidence(view["current_revision"])
        values = []
        for v in dict.fromkeys([choice, *hint["alternatives"]]):
            if v and not unprovided(v, evidence):
                try:
                    parse_free_form(q, v)
                    values.append(v)
                except RequirementAnalysisError:
                    continue
    options.extend((v, v) for v in values)
    candidate = None
    if key and any(e.get("key") == key for e in errors):
        choice = None
        value = next(e.get("candidate_value") for e in errors if e.get("key") == key)
        if value is not None and kind in ("integer", "decimal"):
            candidate = (str(value) + " " + (unit or "")).strip()
            why = "上次填写的值还需核实。请核对后选择，也可以改填其他值。"
            options = [("核实为 " + candidate, candidate)] + [(k,v) for k,v in options if v != candidate]
    if choice and not any(v == choice for _, v in options):
        options.append((display.display(choice), choice))
    if q["allow_recommendation_adoption"]:
        choice, options = None, []
    return dict(options=options, category=category(q), kind=kind, candidate=candidate, advice=why,
                title=display.FIELDS.get(key, ""), choice=choice)


def fixes(conflicts, revision):
    values = {i.get("requirement_key"): display.amount(i) for i in revision["items"]
              if i["status"] == "user_stated" and i.get("requirement_key")}
    result = []
    for conflict in conflicts:
        if conflict["kind"] == "baud_order" and all(k in values for k in ("default_baud_rate", "max_baud_rate")):
            result.extend([["提高上限", "把最高波特率调整为 " + values["default_baud_rate"] + "，默认值不变。"],
                           ["降低默认值", "把默认波特率调整为 " + values["max_baud_rate"] + "，最高值不变。"]])
        else:
            result.append(["核对冲突", "请帮我分析以下冲突，列出可选方案，暂不修改需求。\n" + display.conflict(conflict, revision)])
    return result
