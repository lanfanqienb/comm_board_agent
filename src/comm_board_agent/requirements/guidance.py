"""Read-only prioritisation and advice. No inferred values are committed here."""
from __future__ import annotations

from dataclasses import dataclass
import re

from comm_board_agent.requirements.decisions import plan, controller_question

BATCH_SIZE = 3
_LABELS = {
    "channel_count": "需要几路独立串口？",
    "uart_framing": "串口每次怎样收发数据？请选择帧格式。",
    "target_io_voltage_v": "目标设备的串口信号电平是多少？",
    "uart_logic_voltage_v": "转接板的串口信号电平是多少？",
    "default_baud_rate": "串口默认使用多快的速度？",
    "max_baud_rate": "最高需要支持多快的速度？",
    "target_power_voltage_v": "目标板需要多高的供电电压？",
    "target_power_current_ma": "目标板最多需要多少电流？",
    "design_function": "两端分别接什么设备，使用哪种接口？",
    "target_power_enabled": "需要给目标板供电吗？",
    "board_power_source": "接口板由 USB 还是外部电源供电？",
    "input_voltage_v": "标称输入电压是多少 V？",
    "input_current_budget_ma": "板子和外接负载合计最多可用多少 mA？",
    "target_other_power": "目标板还可能同时接其他电源吗？",
    "uart_signals": "需要哪些信号？例如只用 TX、RX 或还需流控。",
    "usage_environment": "在哪里使用？例如室内台架或户外。",
    "usb_connector": "USB 接口用哪一种？",
    "host_os_families": "需要支持哪些主机操作系统？",
    "isolation_requirement": "两端能否共地，是否需要电气隔离？",
}


@dataclass(frozen=True)
class Advice:
    text: str
    # Exact user-visible answer, validated again by the trusted answer path.
    choice: str | None = None


def questions(view):
    return plan(view).current


def question_text(q):
    return _LABELS.get(q["requirement_key"], re.sub(r"^\[usb_uart\] ", "", q["prompt"]))


def advice(view, q):
    revision = view["current_revision"]
    key = q["requirement_key"]
    invalid = {e["item_id"] for e in view["readiness"]["validation_errors"]}
    facts = {i["requirement_key"]: i["value"] for i in revision["items"]
             if i["status"] == "user_stated" and i.get("package_id") == "usb-uart-minimum"
             and i["item_id"] not in invalid}
    if q["allow_recommendation_adoption"]:
        return Advice("这是待核对的假设。请先查看风险，只有专门的假设采纳操作才能接受。")
    if q["reason"].startswith("precheck:logic_level_consistency:"):
        return Advice("先核对两端器件的输入输出规格，再决定是否允许电平转换。")
    if key == "usb_connector":
        return Advice("新做且没有旧线缆限制时，Type-C 可正反插。有固定线缆时以实物为准。", "Type-C")
    if key == "uart_framing":
        return Advice("若两端均可配置，可先选 8N1，配置简单。对端格式固定时须与它一致。", "8N1")
    if key == "uart_logic_voltage_v" and facts.get("target_io_voltage_v"):
        return Advice(f"已知目标端为 {facts['target_io_voltage_v']} V。先核对板端器件是否支持相同电平。")
    if key == "max_baud_rate" and facts.get("default_baud_rate"):
        return Advice(f"最高速率至少要覆盖已记录的默认值 {facts['default_baud_rate']} bps，再考虑升级需求。")
    if key == "input_current_budget_ma":
        supply = {"usb": "USB 端口", "external": "外接电源"}.get(facts.get("board_power_source"), "供电端")
        return Advice(f"请核对{supply}能保证的电流上限，合计板子和外接负载，不能直接套用默认值。")
    if key == "target_power_enabled":
        return Advice("若目标板已有独立电源，优先考虑只传信号，避免两路电源互相影响。")
    if key == "target_other_power":
        return Advice("把调试器、充电口等也算进去。能同时接入时需要明确防反灌要求。")
    if key == "board_power_source":
        return Advice("先看是否要脱离主机工作。需要离线运行时，评估外部供电。")
    if key in ("input_voltage_v", "target_io_voltage_v", "target_power_voltage_v", "target_power_current_ma"):
        return Advice("以对应设备的规格或实测值为准，供电电压与信号电平要分开确认。")
    hint = q.get("decision")
    if hint:
        from comm_board_agent.requirements.answers import parse_free_form
        from comm_board_agent.requirements.analysis import RequirementAnalysisError
        choice = hint["recommendation"]
        # Even a mislabelled model suggestion cannot invent ownership, evidence
        # or permission. Such facts require an independent user response.
        if choice and re.search(
            r"已(?:有|经|买|购|确认|核实|验证|测试|实测)|(?:尚|还)?(?:没|未)(?:有|买|购)|手头|实测|授权|通过验收"
            r"|确认需求|开始绘图|已批准|我有|必须使用|不得超过|硬性限制|(?:already|verified|confirmed|approved)\b",
            choice, re.I,
        ):
            choice = None
        from comm_board_agent.requirements.stages import unprovided
        from comm_board_agent.requirements.decisions import user_evidence
        if choice and unprovided(choice, user_evidence(revision)):
            choice = ("沿用已指定的主控系列，按接口和资源需求确定具体型号"
                      if controller_question(q["prompt"]) and re.search(r"STM32|GD32|ESP32|CH32|nRF52",
                                                                         user_evidence(revision), re.I)
                      else None)
        if choice:
            try:
                parse_free_form(q, choice)
            except RequirementAnalysisError:
                choice = None
        return Advice(q["reason"].removeprefix("分析建议（必要性尚未核验）："), choice)
    prompt = q["prompt"]
    if re.search("采样间隔|记录间隔|采样频率|采样周期", prompt):
        if "温度" in revision["goal_text"] and not re.search("精度|量程|误差|范围", prompt):
            choice = ("每分钟记录一次" if q["expected_value_type"] in (None, "text", "string")
                      and not q["expected_unit"] and not q["blocking"] else None)
            duration = ""
            if any(i["status"] == "user_stated" and i["unit"] in ("month", "个月", "月")
                   and str(i["value"]) == "1" and "记录" in i["content"] for i in revision["items"]):
                duration = "按 30 天估算，单通道会产生 43,200 条记录。"
            return Advice("若只观察缓慢的室温变化，可先考虑每分钟一次。" + duration +
                          "短时温度突变可能被漏掉，需缩短间隔。", choice)
        return Advice("先确定不能漏掉的最短变化持续多久，再选能捕捉它的采样间隔。")
    if controller_question(prompt):
        return Advice("课程或已有芯片会限制接口和开发工具。没有指定型号时，可让我按资料、成本和扩展需求推荐。")
    if re.search("电机|编码器|舵机", prompt):
        return Advice("型号和实际负载会影响驱动、电源与反馈接口。提供手头型号即可，额定和启动参数留给我查证。")
    if re.search("供电方式|电源来源|如何供电|供电来源", prompt):
        return Advice("是否需要离开电脑独立工作，会改变电源和充电电路。")
    if re.search("电池|续航", prompt):
        return Advice("先明确能否中途充电，再按采样、待机和写入各自的耗时估算续航。")
    if re.search("保存|导出|存储", prompt):
        return Advice("若需断电保留，优先考虑本地非易失存储；再按采样次数和每条大小估算容量。")
    if re.search("精度|误差|范围", prompt):
        return Advice("先说实际使用时的最低值、最高值，以及能接受的最大误差。")
    if re.search("峰值|启动电流|负载", prompt):
        return Advice("分别列出持续值、峰值及峰值持续时间，避免只按平均值估算。")
    if re.search("用途|功能|对象|两端|转换", prompt):
        return Advice("先描述谁连接谁、输入是什么、希望得到什么结果，暂时不必指定芯片。")
    if q.get("impact") and not q["blocking"]:
        return Advice("会影响" + "、".join(q["impact"])[:120])
    return None


def page(view, offset=0):
    pending = questions(view)
    if not pending:
        return 0, [], "当前没有待答问题。"
    start = offset if 0 <= offset < len(pending) else 0
    batch = pending[start:start+BATCH_SIZE]
    lines = [f"待答 {len(pending)} 项，本批第 {start+1}–{start+len(batch)} 项"]
    for number, q in enumerate(batch, 1):
        lines.append(f"{number}. {'必答' if q['blocking'] else '可选'} · {question_text(q)}")
        tip = advice(view, q)
        if tip:
            action = f"  选「{tip.choice}」用 /use {number}" if tip.choice else ""
            lines.append(f"   建议（未采纳）  {tip.text}{action}")
    if len(pending) > BATCH_SIZE:
        lines.append("可直接用自己的话回答，输入 /next 换一批。")
    return start, batch, "\n".join(lines)


def recommendations(view, batch):
    lines = ["建议仅供选择，不会自动写入需求。"]
    r = view["current_revision"]
    if not r:
        return "先描述项目用途和使用环境，我再结合具体条件提供建议。"
    for conflict in view["readiness"]["blocking_conflicts"]:
        lines.append({"power_budget_precheck": "先解决功率超预算。核实最大负载，或重新确认供电端可用功率，别忽略转换损耗。",
                      "baud_order": "默认速率超过最高值，先核对哪一项要修改。",
                      "temperature_order": "温度下限超过上限，请核对数值及正负号。",
                      "logic_level_consistency": "电平不一致且禁止转换，请重新核对接口条件。"}
                     .get(conflict["kind"], conflict["details"]))
    for number, q in enumerate(batch, 1):
        tip = advice(view, q)
        if tip:
            lines.append(f"{number}. {question_text(q)}\n   {tip.text}" +
                         (f"  选「{tip.choice}」用 /use {number}" if tip.choice else ""))
    for candidate in [c for c in view["candidate_assumptions"] if c["current_revision"]][:3]:
        lines.append(f"模型候选（未采纳）  {candidate['statement']}\n   风险  {candidate['risk']}")
    if len(lines) == 1:
        if view.get("planning", {}).get("ready") and not view["readiness"]["design_ready"]:
            lines.append("可以先讨论初步方案，保留备选和待核实条件。正式设计仍需单独核对。")
        elif view["readiness"]["unverifiable_must_requirements"]:
            lines.append("建议先补齐必须项的验收标准，明确检查方法、通过条件和预期证据。")
        elif view["readiness"]["design_ready"]:
            lines.append("当前已具备设计准入条件，建议先用 /report 导出这一版供核对。")
        else:
            lines.append("当前没有足够依据推荐具体参数。可用 /report 核对缺项和使用边界。")
    return "\n".join(lines)
