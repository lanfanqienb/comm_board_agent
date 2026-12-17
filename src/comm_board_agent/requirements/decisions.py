"""Plan the interview without changing the evidence or the admission checks."""
from __future__ import annotations

import re
from dataclasses import dataclass

from comm_board_agent.requirements.reconciliation import remaining_question

_ORDER = ("design_function", "target_power_enabled", "board_power_source", "input_voltage_v",
          "input_current_budget_ma", "target_power_voltage_v", "target_power_current_ma",
          "target_other_power", "target_io_voltage_v", "uart_logic_voltage_v", "channel_count",
          "uart_signals", "default_baud_rate", "max_baud_rate", "uart_framing",
          "isolation_requirement", "usb_connector", "host_os_families", "usage_environment")

# The model supplies the project-specific questions. Topic signals provide a
# conservative fallback for short requests and older unstructured suggestions.
_CONTROLLER = re.compile(r"主控|微控制器|单片机|\bMCU\b|处理器|STM32|ESP32|GD32|CH32|RP2040|nRF52", re.I)
_PART = re.compile(r"(?:STM32|GD32|CH32)[A-Z]\d{3}[A-Z][A-Z0-9]{2,}|ESP32-[A-Z0-9-]+|nRF52\d{3}|RP2040", re.I)
_DEVICE = r"电机|舵机|编码器|泵|加热|执行器|马达|压缩机"
_CURRENT = r"电流|功耗预算|功率预算|多少\s*mA|上限.*mA"
_FIXED = r"限流|受限|不得超过|硬性|考核|验收要求|上限为|必须|限制为|最大允许"
_HARDWARE = r"已买|买好|已购|购买|买了|已有|现成|手头|现有|指定型号|实物|在用"
_ENGINEERING = r"稳压效率|转换效率|去耦|叠层|走线|布线|阻抗计算|引脚复用|电容值|晶振频率|引脚分配|定时器分配|上拉电阻|降额系数|采样电阻|散热铜皮|GPIO.*(?:预算|数量)"
_FUNCTION = r"用途|实现什么|做什么|什么功能|承担.*功能|达到.*效果|最终.*效果|想看到|连接对象|两端"
_INTERFACE = r"独立|高速接口|差分|接口类型|数字.*模拟|模拟.*数字|输出类型|接口协议|是否隔离|需要隔离"
_MODEL = r"型号|选哪|具体.*芯片|指定.*(?:主控|芯片)|哪款|哪一款|选型"


def controller_question(text):
    return bool(_CONTROLLER.search(text) and re.search(_MODEL, text)
                and not re.search(r"传感器|电机|显示屏|OLED|驱动芯片|存储芯片", text, re.I))


def controller_known(text):
    text = "\n".join(part for part in re.split(r"[，。；\n]", text)
                     if not re.search("例如|比如|假如|不想用|不要用|是否|可以吗|[？?]", part))
    return bool(_PART.search(text) or re.search(
        r"(?:主控|芯片|型号|MCU|单片机).{0,12}(?:待定|不限|不指定|不限定|你选|帮我选|请推荐|交给|推荐即可)"
        r"|(?:无需指定|不指定|没有指定|推荐|自行选择|帮我选|已有型号为).{0,8}(?:主控|型号|芯片|MCU)"
        r"|(?:指定|主控(?:采用|选用|用|为))\s*[a-z]+[a-z0-9-]*\d[a-z0-9-]{4,}", text, re.I))


def linked_questions(view):
    """Presentation only. Ignore speculative text, inactive items and unsupported links."""
    from comm_board_agent.requirements.followup import cited_facts
    result = set()
    for item, _, quote, sentence in cited_facts(view):
        link = item.get("addresses_question")
        if not link or re.search("可能|或者|猜测|打算试试", sentence):
            continue
        value = str(item["value"]) if item["value"] is not None else ""
        if ((len(value) >= 2 and value.casefold() in quote.casefold())
                or (len(quote.strip()) >= 2 and quote.strip() in item["content"])
                or (len(item["content"]) >= 2 and item["content"] in quote)):
            result.add(link)
    return result


def user_evidence(revision):
    """Use cited user text, not generated advice, question examples or trial values."""
    sources = [*revision["goal_source"],
               *(s for i in revision["items"] if i["status"] == "user_stated" for s in i["sources"]),
               *(a["source"] for a in revision["answers"] if a["answer_kind"] == "free_text")]
    return "\n".join(dict.fromkeys(s["quote"] for s in sources if s.get("kind") == "user_text"))


def allowed(q):
    return not q["blocking"] and not q["allow_recommendation_adoption"]


def can_delegate(q):
    role = (q.get("decision") or {}).get("role")
    if not allowed(q) or q["requirement_key"] or role in {"fact", "engineering"}:
        return False
    return bool(role == "choice" or not re.search(
        r"已有|现有|手头|手里|是否有|有没有|已经|已买|购买|买了|实物|指定|限制|必须|预算|上限|要求|环境|在哪里|用途|实际|现成|接口标识",
        q["prompt"]))


def check_later(prompt, evidence):
    if re.search(_HARDWARE + r"|供电来源|什么供电|如何供电|哪种电源|哪种电池|型号", prompt):
        return None
    if re.search(_CURRENT, prompt, re.I):
        if re.search(_DEVICE + r"|电池|续航|充电|外供|对外供电|给.*供电|限流|电流|负载|功率上限|电源模块|受限|\d\s*mA\b", evidence, re.I):
            # A motor or limited supply can change the architecture. Ask for
            # equipment and operating conditions before asking for a number.
            if not re.search(_DEVICE + r"|受限|限流|电流|负载|外供|对外供电|给.*供电|功率上限|电源模块|\d\s*mA\b", evidence, re.I):
                return "选定电池和工作周期后，按各模块工作、休眠和峰值电流估算续航。"
            return None
        return "选出器件后核算整板功耗、启动峰值和供电余量。有特殊的电源限制时请告诉我。"
    if re.search(_ENGINEERING, prompt, re.I) and not re.search(_FIXED + "|" + _ENGINEERING, evidence, re.I):
        return "方案确定后按器件规格和板厂条件核对工程细节。"
    if re.search("精度|小数位|时间容差|允许误差", prompt) and re.search("学习|演示|入门", evidence) and not re.search(
            _FIXED + r"|精度|误差|测量任务", evidence):
        return "选传感器时核对精度和使用范围。"
    return None


def inferred_check(q, revision, evidence):
    """An unrequested estimate can wait, while formal must checks remain intact."""
    if not q["reason"].startswith("generic:must_needs_clarification:"):
        return None
    item = next((i for i in revision["items"] if i["item_id"] in q["affected_item_ids"]), None)
    if (not item or item.get("package_id") or item.get("value") is not None
            or not re.search(_CURRENT, item["content"])
            or re.search(_CURRENT + "|" + _FIXED, evidence)):
        return None
    return check_later(item["content"], evidence)


def priority(q, evidence):
    prompt = q["prompt"]
    if q["reason"].startswith("precheck:"):
        return -30
    if q.get("decision"):
        return q["decision"]["rank"] - 100
    if re.search(_DEVICE, evidence) and re.search(_DEVICE, prompt) and re.search(_HARDWARE + "|型号", prompt):
        return -20
    if re.search(_FUNCTION, prompt):
        return -10
    if re.search(_HARDWARE + "|" + _INTERFACE, prompt):
        return -8
    if re.search(r"供电来源|电源范围|电池保护|充电|隔离|结构限制|层数|记录频率|采样间隔|采样周期|多久", prompt):
        return -5
    if re.search(r"导出|取回|存储|保存|供电|连接|接口", prompt):
        return -3
    if re.search(_CURRENT, prompt):
        return 3
    return 0


@dataclass
class Interview:
    current: list
    later: list
    checks: list[str]


def interface_preference(q, evidence):
    """Split an optional future interface choice from unverified equipment facts."""
    hint = q.get("decision") or {}
    text = q["prompt"]
    if (hint.get("role") != "fact" or q["requirement_key"] or q.get("expected_unit")
            or q["expected_value_type"] not in (None, "string", "text")
            or re.search(r"已购|已买|手头|现有|已有|必须|指定|实物|买好|在用", evidence + text)
            or not re.search(r"打算|希望|准备|想用|想选|计划|考虑", text)):
        return q
    if ("数字" in text and "模拟" in text and "循迹" in text
            and not re.search("模拟|数字|ADC|GPIO", evidence, re.I)):
        return dict(q, original_prompt=text, prompt="循迹接口希望接收哪种信号？",
                    reason="数字输入便于判断轨迹位置。模拟采集可以保留灰度信息，需预留采集通道。",
                    decision=dict(hint, role="choice", recommendation="按数字量输入规划循迹接口",
                                  alternatives=["按模拟量输入规划循迹接口"]))
    if (re.search("OLED|显示屏", text, re.I) and re.search("I[²2]C", text, re.I)
            and re.search("SPI", text, re.I) and not re.search("I[²2]C|SPI", evidence, re.I)):
        return dict(q, original_prompt=text, prompt="显示扩展希望预留哪种接口？",
                    reason="优先减少连线，若有更高刷新要求可考虑独立的 SPI 接口。",
                    decision=dict(hint, role="choice", recommendation="预留 I²C 显示接口",
                                  alternatives=["预留 SPI 显示接口"]))
    return q


def plan(view):
    from comm_board_agent.requirements.domains import redundant_suggestions
    revision = view["current_revision"]
    if not revision:
        return Interview([], [], [])
    hidden = redundant_suggestions(revision, view["completeness_assessment"])
    decisions = view.get("question_decisions", {})
    evidence = user_evidence(revision)
    linked = linked_questions(view)
    seen = set()
    answered_topics = {q["decision"]["topic"] for q in revision["questions"] if q.get("decision")
                       and (q["status"] == "answered" or q["question_id"] in linked)}
    current, later, checks = [], [], []
    controller_seen = False
    # Preserve an existing preference if a later turn paraphrases the same decision.
    for q in sorted(revision["questions"], key=lambda x: (
            x["question_id"] not in decisions, priority(x, evidence), x["created_at"], x["question_id"])):
        uid = q["question_id"]
        if q["status"] != "open" or uid in hidden:
            continue
        if note := inferred_check(q, revision, evidence):
            checks.append(note + " 正式确认前仍需核实该项。")
            continue
        if allowed(q):
            hint = q.get("decision") or {}
            topic = hint.get("topic") or q["prompt"].strip()
            if uid in linked or topic in answered_topics or topic in seen:
                continue
            prompt = remaining_question(view, q)
            if not prompt:
                continue
            if prompt != q["prompt"]:
                q = dict(q, original_prompt=q["prompt"], prompt=prompt)
                q.pop("decision", None)  # A recommendation for a compound question may no longer fit.
            q = interface_preference(q, evidence)
            seen.add(topic)
            if controller_question(q["prompt"]) and not re.search("以及|同时|还需|[？?].+|[；;]|和.*(?:接口|下载|调试)", q["prompt"]):
                if controller_seen or controller_known(evidence):
                    continue
                controller_seen = True
            if decisions.get(uid) in ("delegate", "defer"):
                later.append(q)
                continue
            if hint.get("role") == "engineering":
                checks.append(q["prompt"])
                continue
            note = check_later(q["prompt"], evidence)
            if note:
                checks.append(note)
                continue
        current.append(q)

    def rank(q):
        key = q["requirement_key"]
        # Preserve field dependencies inside an explicitly bound package.
        score = _ORDER.index(key) if key in _ORDER else priority(q, evidence)
        # A placeholder for an empty record is not a hard contradiction.
        urgent = q["blocking"] and q["reason"] != "generic:empty_record_scope"
        return not urgent, q["reason"] == "generic:empty_record_scope", score, q["created_at"], q["prompt"], q["question_id"]

    return Interview(sorted(current, key=rank), sorted(later, key=rank), list(dict.fromkeys(checks)))
