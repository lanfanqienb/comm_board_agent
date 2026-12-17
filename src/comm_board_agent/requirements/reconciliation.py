"""Read-only reconciliation of legacy, unstructured questions and notes.

This is a display projection. A missing question is never evidence, an answer,
a change to the original revision, or permission to proceed with design.
"""
from __future__ import annotations

import re

from .followup import cited_facts, remaining_prompt, resolved_topics


_CONTROL = r"主控|MCU|微控制器|单片机|处理器"
_FAMILY = r"[A-Z]{2,}\d{2,}(?:[-A-Z0-9]+)?"
_PROBE = r"ST[- ]?LINK|J[- ]?LINK|DAP[- ]?LINK|CMSIS[- ]?DAP|下载器|调试器"
_NO_PURCHASE = r"(?:还|尚)?(?:未|没(?:有)?)(?:购[买入]?|买)(?!不到)"
_BOUGHT = r"已(?:经)?(?:购[买入]?|买|有)|买好|买了|现成的"
_OUTSIDE = r"外接|外置|插接"
_ON_BOARD = r"集成在板|板载|直接装在板|焊在板"
_ALERT = (r"冲突|不兼容|不匹配|超限|超出|超过|损坏|短路|反灌|不足|过热|失效|无法|禁止|不满足|不能|故障|危险|超标"
          r"|风险|安全|烧毁|烧坏|过载|欠压|过压|过流|保护缺失|隐患|可能导致|可能造成|不可|不稳定")


def _matches(pattern, text):
    return re.search(pattern, text, re.I) is not None


def _controller_decided(facts):
    for _, description, quote, sentence in facts:
        if (_matches(_CONTROL, description) and _matches(_CONTROL, quote)
                and not _matches(r"尚不确定|不知道|不清楚|不想|不希望|不要|不建议|未决定", sentence)
                and _matches(r"(?:没[有]?|不|未|无需)指定(?:的|具体)?(?:主控|型号|芯片)|"
                             r"型号(?:不限|不限定|待定)|(?:请|帮我|交给你|由你)(?:推荐|选型|选择)", quote)):
            return True
    return False


def _has_probe(facts, name):
    for _, description, quote, sentence in facts:
        if (_matches(_PROBE, description) and _matches(name, quote)
                and _matches(r"(?:我有|已有|已经有|手头有|手里有|有一[个台只支]|已买|已购|使用|采用)\s*(?:" + _PROBE + ")", quote)
                and not _matches(r"还没|没有|暂[无未]|不使用|不用|想买|打算买|不确定|不支持|不能|尚未", sentence)):
            return True
    return False


def _device_status(name, facts):
    """Keep ownership and integration independent for each named peripheral."""
    name = name.strip().removesuffix("模块").strip()
    if not name:
        return None, None
    pattern = re.escape(name)
    if re.fullmatch(r"OLED(?:显示)?屏?", name.replace(" ", ""), re.I):
        pattern = r"OLED|显示屏"
    states, placements = set(), set()
    for _, description, quote, sentence in facts:
        if (not _matches(pattern, quote) or not _matches(pattern, description)
                or _matches(r"不想|不希望|不用|并非|不采用|不使用|或者|也许|不买|买不到", sentence)):
            continue
        # A single predicate can govern a list ("A 和 B 都还没买"), but
        # never transfer the predicates of "A 已买，B 没买" to one another.
        for clause in re.split("[，,]", quote):
            if not _matches(pattern, clause):
                continue
            for value, test in (("absent", _NO_PURCHASE), ("owned", _BOUGHT)):
                if _matches(test, clause):
                    states.add(value)
            for value, test in (("external", _OUTSIDE), ("onboard", _ON_BOARD)):
                if _matches(test, clause) and _matches(test, description):
                    placements.add(value)
        # Only inherit placement in a subject-less continuation, never
        # from a clause that explicitly mentions a different component.
        continuation = re.search(r"[，,]\s*(?:希望|想|计划|优先)?(?:使用|用|采用)?(外接|外置|板载|集成在板)", quote)
        if continuation and _matches(continuation[1], description):
            placements.add("external" if _matches(_OUTSIDE, continuation[1]) else "onboard")
    return (next(iter(states)) if len(states) == 1 else None,
            next(iter(placements)) if len(placements) == 1 else None)


def _purchase_question(prompt, facts):
    # Recognize an ownership question and the two usual conditional branches.
    # Leave unrecognized follow-ups (such as dimensions or cost) untouched.
    head = re.match(
        r"^(?:你|您)?(?:手头|手里|目前|现在)?(?:是否)?(?:已有|有|已购买|已经购买|买了)"
        r"([^，,；;。？?]{1,64}?)(?:了吗|吗|了)?[？?]", prompt)
    if not head:
        head = re.match(r"^([^，,；;。？?]{1,64}?)(?:是否|都)?(?:已经|已)?(?:买好|购买|买|有现成模块)(?:了吗|吗|了)?[？?]", prompt)
    if not head:
        return prompt
    devices = [s.strip() for s in re.split(r"(?:以及|和|与|及|、)", head[1])]
    info = {name: _device_status(name, facts) for name in devices}
    if not any(state for state, _ in info.values()):
        return prompt
    unknown = [name for name, (state, _) in info.items() if not state]
    rest = prompt[head.end():]
    if all(state == "absent" for state, _ in info.values()):
        rest = re.sub(r"^(?:如[果]?|若)(?:已买|已有|有)[，,]?\s*(?:请)?(?:提供|填写|告知)"
                      r"(?:具体)?型号(?:或接口(?:标识|类型)?)?[；;。？?]\s*", "", rest)
        if all(placement for _, placement in info.values()):
            rest = re.sub(r"^(?:如果|若)(?:还没买|没买|没有|未购买)[，,]?\s*(?:希望|想|打算)?(?:使用|用)?"
                          r"外接模块还是(?:直接装在板上|集成在板上|板载)[？?]\s*", "", rest)
    return (head.group().replace(head[1], "和".join(unknown), 1) if unknown else "") + rest


def remaining_question(view, q):
    """Return only the unresolved part, without changing question identity."""
    original = q["prompt"]
    if (q.get("blocking") or q.get("requirement_key") or q.get("allow_recommendation_adoption")
            or q.get("reason", "").startswith(("precheck:", "generic:must_needs_clarification:"))):
        return original
    facts = list(cited_facts(view))
    topics = resolved_topics(view, facts)
    prompt = remaining_prompt(original, topics)
    if "刷新" in topics:
        prompt = re.sub(r"^(?:观察[^，？?]{1,12}时[，,])?(?:你|您)?(?:希望|想要)?(?:屏幕|显示屏|OLED)"
                        r"多久(?:更新|刷新)一次[？?](?:例如(?:每(?:隔)?(?:\d+|几)?(?:秒|分钟|小时)一次[、，,]?)+"
                        r"(?:或只要能自动(?:更新|刷新)就行)?。)?",
                        "", prompt, flags=re.I)
    if _controller_decided(facts):
        prompt = re.sub(r"^(?:" + _CONTROL + "|" + _FAMILY + r")\s*(?:有没有|是否有|有)?(?:必须使用|指定|要求使用)?的?"
                        r"(?:具体)?型号(?:吗)?(?:[，,](?:例如|比如)(?:课程|学校|老师|项目)指定或(?:手头)?已有的?芯片)?[？?]"
                        r"(?:如果没有[，,](?:可以|可)?交给(?:我|AI)(?:后续)?推荐。)?", "", prompt, flags=re.I)
    probe = re.search(_PROBE, prompt, re.I)
    if probe and _has_probe(facts, _PROBE if probe[0] in ("下载器", "调试器") else re.escape(probe[0])):
        # A probe on the desk says nothing about SWD, connector pinout or
        # whether USB-only downloading is also necessary.
        prompt = re.sub(r"^(?:(?:学习时)?(?:打算|准备|想)?(?:怎样|如何)(?:给[A-Z0-9 -]{1,18})?下载程序[？?])?"
                        r"已有\s*(?:" + _PROBE + r")\s*(?:等下载器)?[，,]还是(?:希望|想要)?"
                        r"(只用(?:一根)?\s*(?:Type-C|USB(?:-C)?)\s*线(?:连接电脑)?(?:就能|即可)?下载(?:程序)?)[？?]",
                        r"还需要\1吗？", prompt, flags=re.I)
        prompt = re.sub(r"^(?:你|您)?(?:手头|手里)?(?:是否|有没有|有|已有)\s*(?:" + _PROBE +
                        r")\s*(?:等)?(?:下载器|调试器)?(?:吗)?[？?]", "", prompt, flags=re.I)
    return _purchase_question(prompt, facts).strip()


def classify_notes(view):
    """Move only unambiguous notes. Real hazards outrank advisory wording."""
    result = dict(risks=[], recommendations=[], checks=[], resolved=[])
    revision = view.get("current_revision") or {}
    topics = resolved_topics(view)
    for note in revision.get("risk_notes", []):
        text = note if isinstance(note, str) else note.get("text", "")
        bucket = "risks"
        if not _matches(_ALERT, text):
            if _matches(r"暂推荐|优先推荐|建议(?:选用|使用|采用)|推荐(?:方案|选用|使用|采用|型号|主控)|候选(?:方案|型号|器件)|建议尚未采纳", text):
                bucket = "recommendations"
            elif _outdated_note(text, topics):
                bucket = "resolved"
            elif _matches(r"后续需(?:要)?(?:核对|核算|查证|确认|校核|验证)|(?:方案|选型|设计)阶段(?:需|再|应)"
                          r"|(?:接口|供电|电平|通信|时序)兼容性(?:待|需)核对", text):
                bucket = "checks"
        result[bucket].append(note)
    return result


def _outdated_note(text, topics):
    # A whole note may retire only when *all* it asserts is one missing
    # condition. Additional obligations or distinct unknowns remain visible.
    for topic, subject in (
        ("刷新", r"(?:刷新|更新)(?:时限|周期|间隔)"),
        ("采样", r"(?:测量|采样|采集)(?:周期|间隔)"),
        ("记录", r"记录(?:周期|间隔)"),
        ("环境", r"(?:工作|使用|运行)环境"),
        ("供电", r"供电(?:方式|来源)"),
        ("调试", r"调试方式"),
    ):
        if topic not in topics:
            continue
        unknown = r"(?:尚未|未)(?:指定|明确|确定|提供)"
        label = "(?:" + subject + ")"
        missing = "(?:" + unknown + label + "|" + label + unknown + ")"
        context = r"(?:实时显示|屏幕|显示屏|OLED)?" if topic == "刷新" else ""
        criteria = r"(?:，后续需(?:结合[^，；。]{1,28})?(?:明确|补充|完善)验收标准)?"
        if re.fullmatch(context + missing + criteria + "[。.]?", text, re.I):
            return True
    return False
