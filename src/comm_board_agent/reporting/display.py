"""Human-readable presentation of recorded data. Never used as engineering evidence."""
import json
import re

FIELDS = {
    "design_function": "转接功能", "usb_connector": "USB 接口", "board_power_source": "转接板供电",
    "input_voltage_v": "标称输入电压", "input_current_budget_ma": "总输入电流预算",
    "uart_logic_voltage_v": "转接板逻辑电平", "target_io_voltage_v": "目标端逻辑电平",
    "channel_count": "独立串口数", "default_baud_rate": "默认波特率", "max_baud_rate": "最高波特率",
    "uart_framing": "串口帧格式", "uart_signals": "串口信号线", "target_power_enabled": "给目标板供电",
    "target_power_voltage_v": "目标供电电压", "target_power_current_ma": "目标最大负载电流",
    "target_other_power": "目标板有其他电源", "host_os_families": "支持的系统",
    "usage_environment": "使用环境", "isolation_requirement": "电气隔离",
    "operating_temp_min_c": "最低工作温度", "operating_temp_max_c": "最高工作温度",
    "board_width_mm": "板宽", "board_height_mm": "板高",
}
VALUES = {"usb": "USB 供电", "external": "外部供电", "usb_to_ttl_uart": "USB 转 TTL UART",
          "type_c": "Type-C", "micro_b": "Micro-B", "type_a": "Type-A", "other": "其他",
          "indoor_bench": "室内台架", "no_constraint": "不限系统", "present": "有", "absent": "无",
          "required": "需要隔离", "not_required": "不需要隔离", "true": "是", "false": "否"}


def display(value):
    if isinstance(value, list):
        return "、".join(map(str, value))
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, str):
        if value.startswith("["):
            try:
                arr = json.loads(value)
                if isinstance(arr, list) and all(isinstance(x, str) for x in arr):
                    return display(arr)
            except ValueError:
                pass
        if value.startswith(("other:", "other：")):
            return value[6:].strip()
        return VALUES.get(value, value)
    return "未给出" if value is None else str(value)


def amount(item):
    return (display(item["value"]) + " " + (item.get("unit") or "")).strip()


def statement(item):
    key = item.get("requirement_key")
    if key in FIELDS and item["content"].startswith(key + ":"):
        suffix = item["content"][len(key)+1:].strip()
        return FIELDS[key] + "：" + (display(suffix) if item["value"] == "other" else amount(item))
    return item["content"]


def condition(text):
    return re.sub(r"\s*={1,2}\s*(true|false)$", lambda m: "应通过" if m[1].lower() == "true" and "检查" in text
                  else "应为" + display(m[1].lower()), text, flags=re.I).replace("<= ", "≤ ").replace(">= ", "≥ ")


def method(text):
    if text == "Inspect the explicitly recorded package field":
        return "与设备规格和记录的参数逐项核对。"
    return text


def conflict(c, revision):
    items = {i.get("requirement_key"): amount(i) for i in revision["items"] if i["item_id"] in c["affected_item_ids"]}
    def get(key):
        return items.get(key, "待核对")
    if c["kind"] == "baud_order":
        return f"默认波特率 {get('default_baud_rate')} 高于最高波特率 {get('max_baud_rate')}。请降低默认值或提高上限。"
    if c["kind"] == "logic_level_consistency":
        return f"转接板 {get('uart_logic_voltage_v')} 与目标端 {get('target_io_voltage_v')} 电平不一致，当前要求禁止转换。请核对两端规格。"
    if c["kind"] == "temperature_order":
        return "最低工作温度超过最高工作温度，请核对正负号和范围。"
    if c["kind"] == "power_budget_precheck":
        return (f"目标负载 {get('target_power_voltage_v')} × {get('target_power_current_ma')} 超过"
                f"输入预算 {get('input_voltage_v')} × {get('input_current_budget_ma')}。请核对电源和负载。")
    return c["details"]
