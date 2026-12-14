"""Read-only prioritisation and advice. No inferred values are committed here."""
from __future__ import annotations

from dataclasses import dataclass
import re

from comm_board_agent.requirements.domains import redundant_suggestions

BATCH_SIZE = 3
_ORDER = ("design_function", "target_power_enabled", "board_power_source", "input_voltage_v",
          "input_current_budget_ma", "target_power_voltage_v", "target_power_current_ma",
          "target_other_power", "target_io_voltage_v", "uart_logic_voltage_v", "channel_count",
          "uart_signals", "default_baud_rate", "max_baud_rate", "uart_framing",
          "isolation_requirement", "usb_connector", "host_os_families", "usage_environment")
_LABELS = {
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
    revision = view["current_revision"]
    if not revision:
        return []
    hidden = redundant_suggestions(revision, view["completeness_assessment"])

    def rank(q):
        key = q["requirement_key"]
        if q["reason"].startswith("precheck:"):
            priority = -2
        elif q["reason"] == "generic:empty_record_scope":
            priority = -1
        elif key in _ORDER:
            priority = _ORDER.index(key)
        elif re.search("用途|功能|连接对象|接口类型|两端", q["prompt"]):
            priority = 0
        elif re.search("供电|电池|电压|负载|电流|续航", q["prompt"]):
            priority = 2
        elif re.search("采样|精度|范围|间隔", q["prompt"]):
            priority = 5
        else:
            priority = len(_ORDER)
        return not q["blocking"], priority, q["created_at"], q["prompt"], q["question_id"]

    return sorted((q for q in revision["questions"] if q["status"] == "open"
                   and q["question_id"] not in hidden), key=rank)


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
        if view["readiness"]["unverifiable_must_requirements"]:
            lines.append("建议先补齐必须项的验收标准，明确检查方法、通过条件和预期证据。")
        elif view["readiness"]["design_ready"]:
            lines.append("当前已具备设计准入条件，建议先用 /report 导出这一版供核对。")
        else:
            lines.append("当前没有足够依据推荐具体参数。可用 /report 核对缺项和使用边界。")
    return "\n".join(lines)
