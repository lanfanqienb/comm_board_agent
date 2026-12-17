"""Boundaries shared by intake, discussion and system architecture."""
import re

# Keep protocols, electrical units and user-specified identifiers intact.
_IDENTIFIER = re.compile(
    r"(?<![a-z0-9])(?:P[A-K](?:1[0-5]|[0-9])|GPIO[_ -]?\d+|(?:LQFP|BGA|QFN|SOP|SOIC|TSSOP)[ -]?\d+"
    r"|(?:SHT|AHT|DHT|LM|NE|AT|CD|MP|HC|AM|SG|ESP|IRF|XL|W|CH|G)[-_]?\d{2,}[a-z0-9.-]*"
    r"|[a-z]{2,12}[-_]?\d{3,}[a-z0-9._+-]*|[a-z]{2,10}\d{1,2}[a-z]+\d{2,}[a-z0-9._+-]*)"
    r"(?![a-z0-9])", re.I)
_INTERFACES = re.compile(
    r"(?:(?:RS|TIA|EIA|IEEE|USB|ISO|IEC|IPC|CAN|UART|USART|SPI|I2C|I2S|MIPI|PWM|ADC|TIM|CAT|SD|ETH|SWD|RJ)[-_]?[0-9.-]+|STM32|ESP32)", re.I)


def unprovided(text, evidence):
    known = evidence.casefold()
    return [t for t in _IDENTIFIER.findall(text) if not _INTERFACES.fullmatch(t)
            and t.casefold() not in known]


def consultation(text):
    """Route comparisons before invoking the tool-capable requirements agent."""
    text = (text or "").strip()
    if not text:
        return False
    from comm_board_agent.requirements.analysis import chat_intent
    if chat_intent(text):
        return False
    if re.search(r"只(?:想)?(?:咨询|问|讨论|分析|比较|解释|了解|聊)|(?:不要|不必|不需要|先别|别|暂不|不)(?:再|去|实际)?(?:修改|改动|更新|变更|写入|写回|保存|改|动|记录)(?:任何|已有|当前|项目|需求|方案|配置|这些|内容|原文|已有|[，,。！!？?\s]|$)", text):
        return True
    if re.search(r"^(?:请)?(?:帮我)?(?:我想|我需要|我要)?(?:做|制作|设计|开发|搭建)(?:一|个|块|套|台)", text):
        return False
    if re.search(r"为什么|为啥|谁(?:提|说|定)|有什么影响|有何区别|有何风险|哪些影响|什么区别", text) and not re.search(
            r"(?:并|然后|同时|。|，)(?:请|帮我)?(?:新增|修改|写入|更新|记录|删除|取消|把|将)", text):
        return True
    if re.search(r"(?:^|[。！\n，,])\s*(?:请|帮我|直接|同时|再|然后|并|我想|我要){0,4}(?:把|将|修改|改成|换成|新增|删除|取消|添加|要求|确定|采用|使用|记录|保留|做|设计|制作|生成).{1,}(?:[。！\n]|$)", text) and not re.search(
            r"(?:吗|呢|如何|怎样|怎么样|什么影响|可不可以|行不行|能否|是否|[？?])\s*[。？?]?$", text):
        return False
    return bool(re.search(
        r"为什么|为啥|怎么选|怎么样|有何|能换|是否可以|哪[个种]更|(?:有|的|什么|哪些)(?:影响|区别|差别|优缺点|取舍|风险)|有什么|谁(?:提|说|定)|"
        r"有什么依据|谁的建议|怎么理解|能否解释|(?:解释|对比|比较|分析)一下|可不可以|可以吗|行不行|"
        r"^(?:请问|能否|怎么|如何|能不能|是否|帮我比较|请比较|请解释)|[？?]$", text))
