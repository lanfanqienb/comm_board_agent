"""Read-only answer receipts and conservative matching for old, generic cards."""
import re

MERGE_REQUEST = "请整理已保存的补充回答，保留原话依据，只更新能核实的需求。"
STATE_LABELS = {"pending": "已保存原话，待整理", "integrated": "已写入需求", "verify": "仍需核实",
                "historical": "已由后续修订替换"}


def answer_states(revision, errors, inputs=()):
    if not revision:
        return []
    invalid = {e["item_id"] for e in errors}
    previous = {uid for row in inputs for uid in (row.get("processing_details") or {}).get("integrated_answers", [])}
    questions = {q["question_id"]: q for q in revision["questions"]}
    by_input = {}
    for item in revision["items"]:
        if item["status"] == "withdrawn":
            continue
        for source in item["sources"]:
            if source["kind"] == "user_text":
                by_input.setdefault(source["input_id"], []).append((item, source))
    result = []
    for a in sorted(revision["answers"], key=lambda a: a["answered_at"]):
        q = questions[a["question_id"]]
        if q.get("requirement_key") or a["answer_kind"] != "free_text":
            continue
        uid, text = a["input_id"], a["source"]["quote"]
        links = by_input.get(uid, [])
        status = "historical" if uid in previous else "pending"
        if links:
            # Cropped evidence cannot silently account for the rest of an answer.
            covered = bytearray(len(text))
            for item, source in links:
                if item["status"] == "user_stated" and item["item_id"] not in invalid:
                    covered[source["start"]:source["end"]] = b"\1" * (source["end"] - source["start"])
            missing = any(not hit and char.isalnum() for char, hit in zip(text, covered))
            status = "verify" if missing or any(
                item["status"] != "user_stated" or item["item_id"] in invalid for item, _ in links
            ) else "integrated"
        result.append(dict(id=uid, prompt=q["prompt"], text=text, status=status))
    return result


def check_merge(payload, current, raw, inputs):
    """An action label alone is never evidence of a hardware requirement."""
    if raw.strip() != MERGE_REQUEST:
        return
    from comm_board_agent.requirements.analysis import RequirementAnalysisError
    from comm_board_agent.requirements.domains import assess_domains
    errors = assess_domains(current, inputs)["validation_errors"] if current else []
    allowed = {row["id"] for row in answer_states(current, errors, inputs.values())
               if row["status"] in {"pending", "verify"}}
    if any(payload[k] for k in ("goal", "domain_suggestions", "assumption_suggestions", "candidate_assumptions",
                                "noncritical_unknown_patches", "risk_note_patches")):
        raise RequirementAnalysisError("invalid_source", "Only integrate saved answers, without changing scope")
    for patch in [*payload["item_patches"], *payload["criterion_patches"]]:
        if patch["operation"] == "withdraw" or not any(
                s.get("input_id") in allowed and s["kind"] == "user_text" for s in patch["sources"]):
            raise RequirementAnalysisError("invalid_source", "Cite the saved answer as well as the current request")


_PERIOD = r"(?:每隔?|间隔(?:为|是)?|周期(?:为|是)?)\s*(\d+(?:\.\d+)?)\s*(秒钟?|分钟|小时|s|min|h)"
_UNSURE = r"是否|如果|假如|例如|比如|假设|可能|待定|不确定|不是|不要|建议|或|[?？]"


def cited_facts(view):
    """Yield only user-stated evidence, checking the enclosing sentence for qualifiers.

    Extra context can veto a clipped quote. It never supplies a missing fact.
    """
    revision = view.get("current_revision") or {}
    inputs = {i["input_id"]: i["raw_text"] for i in view.get("inputs", [])}
    ready = view.get("readiness", {})
    bad = {e.get("item_id") for e in ready.get("validation_errors", [])}
    for c in [*revision.get("conflicts", []), *ready.get("blocking_conflicts", [])]:
        if c.get("status") != "resolved":
            bad.update(c.get("affected_item_ids", []))
    for item in revision.get("items", []):
        if item.get("status") != "user_stated" or item.get("item_id") in bad:
            continue
        description = item["content"] + " " + str(item.get("value") or "")
        for s in item.get("sources", []):
            if s["kind"] != "user_text":
                continue
            raw = inputs.get(s.get("input_id"))
            if raw is None:
                continue
            start, end = s.get("start", 0), s.get("end", len(raw))
            if not 0 <= start < end <= len(raw) or s.get("quote") != raw[start:end]:
                continue
            for part in re.finditer(r"[^；;。\n！？!?]+[！？!?]?", raw):
                left, right = max(start, part.start()), min(end, part.end())
                if left >= right or re.search(_UNSURE, part.group()):
                    continue
                yield item, description, raw[left:right], part.group()


def resolved_topics(view, facts=None):
    """Only retire a topic with one consistent, directly supported value."""
    found = {}
    for item, description, quote, sentence in (cited_facts(view) if facts is None else facts):
        if re.search(r"不使用|不采用|改为|取消|并非|不想|不需要|无需|禁止|不用|不支持", sentence):
            continue
        for topic, pattern in (
            ("环境", r"普通室内|室内使用|室内环境|室内台架|户外使用|工业现场"),
            ("调试", r"SWD|JTAG|(?:使用|采用|用)\s*ST-?Link\s*(?:下载|调试)"),
            ("供电", r"USB[^，。]{0,15}供电|电池供电|外接电源供电"),
        ):
            for match in re.finditer(pattern, quote, re.I):
                if re.search(pattern + "|" + topic, description, re.I):
                    found.setdefault(topic, set()).add(match.group().casefold())
        periods = re.findall(_PERIOD, quote)
        if len(periods) != 1:
            continue
        value, unit = periods[0]
        units = {"秒": "s", "秒钟": "s", "分钟": "min", "小时": "h"}
        numeric = item.get("unit")
        if numeric:
            if str(item.get("value")) != value or units.get(unit, unit) != units.get(numeric, numeric):
                continue
        elif (value, unit) not in re.findall(_PERIOD, description):
            continue
        # Only explicit synchrony carries a period across a clause boundary.
        clauses = re.split(r"[，,](?!\s*(?:并|且|同时)?同步)", quote)
        timed = next((c for c in clauses if re.search(_PERIOD, c)), "")
        for topic, pattern in (("采样", "采集|采样|测量"), ("刷新", "刷新|更新"), ("记录", "记录")):
            if re.search(pattern, timed) and re.search(pattern, description):
                found.setdefault(topic, set()).add((value, units.get(unit, unit)))
    return {topic for topic, values in found.items() if len(values) == 1}


def remaining_prompt(prompt, topics):
    """Split only explicit independent questions. Never drop an unknown clause."""
    if not topics:
        return prompt
    patterns = {
        "环境": r"(?:请问)?(?:使用|工作|运行)?环境(?:是什么|是怎样的|如何|在哪里|是室内还是室外)?|(?:在)?哪里使用",
        "调试": r"(?:使用|用|采用)?(?:什么|哪种)?(?:下载和|下载及|下载/)?调试方式(?:是什么|如何选择)?",
        "供电": r"(?:板子)?(?:如何供电|怎么供电|供电方式是什么|供电来源是什么)",
        "采样": r"(?:温湿度|温度)?(?:采集|采样|测量)(?:间隔|周期)(?:[为是]?多少秒?|是什么)|多久采集一次",
        "刷新": r"(?:屏幕|OLED)?(?:刷新|更新)(?:间隔|周期)(?:[为是]?多少秒?|是什么)|多久刷新一次",
        "记录": r"记录(?:间隔|周期)(?:[为是]?多少秒?|是什么)|多久记录一次",
    }
    parts = re.findall(r"[^？?；;]+[？?；;]?", prompt)
    keep = [part for part in parts if not any(
        re.fullmatch(patterns[t], part.strip().rstrip("？?；;。"), re.I) for t in topics)]
    return "".join(keep).strip() if len(keep) < len(parts) else prompt
