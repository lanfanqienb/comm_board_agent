"""Offline, version-bound requirement reports. No model calls or approvals."""
from __future__ import annotations

from datetime import datetime
from html import escape
from pathlib import Path
import re

from comm_board_agent.requirements.guidance import questions, advice, question_text
from comm_board_agent.requirements.planning import summary
from comm_board_agent.reporting import display
from comm_board_agent.state.drafts import timeline
from comm_board_agent.requirements.service import RequirementsService


_LABELS = {
    "must": "必须", "should": "期望", "optional": "可选", "user_stated": "用户陈述",
    "proposed": "待核实提案", "needs_clarification": "待澄清", "conflicted": "存在冲突",
    "defined": "已定义", "verified_by_rules": "规则核对通过", "verified_by_human": "人工审核通过",
    "unverified": "待核实", "incomplete": "不完整", "not_assessed": "未评估",
    "full": "完整", "partial": "部分", "none": "暂无", "unknown": "未知",
    "passed": "预检通过", "failed": "预检失败", "cannot_evaluate": "无法判定",
    "not_applicable": "不适用", "baud_order": "波特率顺序", "temperature_order": "温度上下限",
    "logic_level_consistency": "两端逻辑电平", "power_budget_precheck": "理想功率预算",
    "simultaneous_power_protection": "同时供电保护", "missing_or_invalid_operand": "参数缺失或无效",
    "missing_or_ambiguous_operand": "参数缺失或有歧义", "necessarily_over_budget": "即使无损也超出预算",
    "efficiency_and_board_consumption_unknown": "还缺转换效率和板子自身功耗",
    "target_power_condition_unknown": "目标供电条件未知", "other_power_unknown": "其他电源情况未知",
    "logic_level_mismatch_needs_clarification": "需明确能否转换电平",
    "explicit_no_level_conversion_conflict": "电平不匹配且禁止转换",
    "verifiable_protection_requirement_missing": "缺少可验证的保护要求",
    "no_current_revision": "还没有需求草稿", "no_user_confirmation": "当前版本未确认", "no_completeness_review": "完整性尚未通过核查",
    "unverifiable_must_requirements": "必须项验收标准尚不完备", "unprocessed_inputs": "有待处理输入",
    "blocking_questions": "仍有必答问题", "blocking_conflicts": "存在阻塞冲突",
    "validation_errors": "有未通过校验的字段", "missing_required_fields": "有必填项缺失",
    "no_requirement_items": "尚无有效需求条目", "precheck_findings": "工程预检仍有未决项",
    "recoverable_error": "有可恢复的错误", "manual_review_findings": "人工审核有未决项",
    "assumptions_requiring_acknowledgement": "假设尚未单独确认",
    "must_needs_clarification": "必须项需澄清", "no_real_goal": "目标不明确",
    "input_voltage_v": "输入电压", "input_current_budget_ma": "输入电流预算",
    "target_power_voltage_v": "目标供电电压", "target_power_current_ma": "目标负载电流",
}


def label(key):
    return _LABELS.get(key, key)


def decorate(store, view):
    from comm_board_agent.requirements.budgets import saved
    view["estimates"] = saved(store, view["project_id"], view["current_revision"]["revision_id"])
    pid = view["project_id"]
    view["project_name"] = store.project_labels().get(pid, {}).get("name", pid)
    view["releases"] = {v["id"]: v["release"] for v in timeline(store, pid) if v["release"]}
    return view


def sections(view, checks):
    r = view["current_revision"]
    ready = view["readiness"]
    assessment = view["completeness_assessment"]
    invalid = {e["item_id"] for e in ready["validation_errors"]}
    items = sorted((i for i in r["items"] if i["status"] != "withdrawn"),
                   key=lambda i: (i["priority"] != "must", i["content"], i["item_id"]))
    numbers = {i["item_id"]: f"R{n:02d}" for n, i in enumerate(items, 1)}
    def refs(ids):
        return "、".join(numbers.get(uid, "历史条目") for uid in ids) or "—"

    releases = view.get("releases", {})
    yield "项目概况", ("项目", "当前记录"), [
        ("目标", r["goal_text"]), ("需求版本", releases.get(r["revision_id"], "草稿")),
        ("最近确认版本", releases.get(view["last_confirmed_revision_id"], "无")),
        ("当前版确认", "已确认" if ready["record_confirmed"] else "未确认"),
        ("初步方案讨论", summary(view["planning"])),
        ("需求完整性", label(ready["completeness_status"])),
        ("规则覆盖", label(assessment.get("package_coverage_status", ready["coverage_status"]))),
        ("适用规则", "、".join(("USB 转串口基础检查" if p["package_id"] == "usb-uart-minimum" else p["package_id"]) for p in r["applied_rule_packages"]) or "无专用规则包"),
        ("正式设计准入", "可进入设计" if ready["design_ready"] else "尚不可进入设计"),
        ("正式设计阻塞原因", "、".join(map(label, ready["design_blockers"])) or "无"),
        ("待处理输入", f"{len(view['unprocessed_input_ids'])} 条未处理，未计入已确认条件" if view["unprocessed_input_ids"] else "无"),
    ]
    yield "需求明细", ("编号", "优先级", "内容", "记录值", "依据状态", "信息来源"), [
        (numbers[i["item_id"]], label(i["priority"]), display.statement(i), display.amount(i),
         "未通过校验，不能作为事实" if i["item_id"] in invalid else label(i["status"]),
         "、".join(dict.fromkeys({"user_text": "用户输入", "rule": "规则换算", "calculation": "工程计算"}.get(s["kind"], "记录") for s in i["sources"])))
        for i in items]
    yield "待澄清问题", ("类型", "问题", "建议（未采纳）"), [
        ("必答" if q["blocking"] else "可选", question_text(q), tip.text if (tip := advice(view, q)) else "—")
        for q in questions(view)]
    from comm_board_agent.requirements.decisions import plan
    interview = plan(view)
    if interview.later or interview.checks:
        yield "暂缓与后续核对", ("处理方式", "内容"), [
            *(("请 AI 推荐" if view["question_decisions"][q["question_id"]] == "delegate" else "待定",
               question_text(q)) for q in interview.later),
            *(("后续核算", check) for check in interview.checks)]
    from comm_board_agent.requirements.followup import STATE_LABELS
    answers = [(a["prompt"], a["text"], STATE_LABELS[a["status"]]) for a in view.get("answer_states", [])]
    if answers:
        yield "补充回答（以当前需求明细为准）", ("问题", "用户回答", "整理进度"), answers
    yield "阻塞冲突", ("涉及条目", "冲突说明"), [
        (refs(c["affected_item_ids"]), display.conflict(c, r)) for c in checks["blocking_conflicts"]]
    yield "工程预检", ("检查项", "状态", "说明"), [
        (label(row["rule_id"]), label(row["status"]), label(row.get("reason", "—")))
        for row in checks["validation_results"]]
    yield "功率计算", ("检查项", "参数", "输出需求减理想输入（正值为超预算）"), [
        (label(c["rule_id"].split(":")[-1]), "、".join(f"{label(o['key'])} = {display.amount(o)}" for o in c["operands"]),
         f"{c['result']} {c['result_unit']}") for c in checks["calculation_records"]
        if c["rule_id"].endswith(":power_budget_precheck")]
    from comm_board_agent.requirements.budgets import catalog
    estimates = [("需求推算", tool["auto"]) for tool in catalog(view)["tools"] if tool["auto"]]
    estimates.extend(("手工试算", saved) for saved in view.get("estimates", []))
    if estimates:
        def describe(pairs):
            return "、".join(f"{k} {v}" for k, v in pairs)
        yield "工程估算（不参与确认或实测判定）", ("来源与项目", "输入与算法", "结果", "适用范围"), [
            (origin + " · " + result["title"], describe(result["inputs"]) + "。" + result["formula"],
             result["verdict"] + "。" + describe(result["rows"]), result["note"]) for origin, result in estimates]
    yield "假设与风险", ("类别", "说明", "风险或待办"), [
        *(("已单独接受的假设" if a["acknowledgement_answer_id"] else "待确认假设", a["statement"], a["risk"])
          for a in r["assumptions"] if a["status"] == "active"),
        *(("模型候选，未采纳", c["statement"], c["risk"]) for c in view["candidate_assumptions"] if c["current_revision"]),
        *(("未知项", u["key"] + " · " + u["impact"], u["risk"] + " · " + u["follow_up_condition"])
          for u in r["noncritical_unknowns"]),
        *(("风险", text, "待核实") for text in view.get("notes", {}).get("risks", r["risk_notes"])),
        *(("候选建议", text, "未采纳") for text in view.get("notes", {}).get("recommendations", [])),
    ]
    yield "验收标准", ("条目", "状态", "通过条件", "检查方法", "预期证据"), [
        (refs(c["item_ids"]), "已定义" if c["status"] == "defined" else "待完善",
         display.condition(c["pass_condition"]), display.method(c["method"]), c["evidence_expected"]) for c in r["acceptance_criteria"]]
    if ready["unverifiable_must_requirements"]:
        yield "待完善的必须项", ("编号", "待办"), [
            (refs(ready["unverifiable_must_requirements"]), "补充或重新核实可验证的验收条件。")]


_STYLE = """
body{font:16px/1.65 'Microsoft YaHei',sans-serif;color:#18344b;background:#eff4f7;margin:0}
main{max-width:1040px;margin:2rem auto;padding:3rem;background:white;border-top:6px solid #087a73}
h1{margin:0;font-size:1.8rem}h2{font-size:1.2rem;margin:2rem 0 .6rem;color:#08655f}
p{color:#52677a}table{width:100%;border-collapse:collapse;font-size:.93rem;text-align:left}
td,th{padding:.6rem .8rem;border-bottom:1px solid #dbe5ec;vertical-align:top;overflow-wrap:anywhere;min-width:3em}
th{background:#e2f3ef}tr:nth-child(even){background:#f6f9fb}section{overflow:auto}
@media(max-width:750px){main{padding:1rem;margin:0}table{min-width:32rem}}
p.audit{display:none}
@page{size:A4;margin:16mm 13mm 17mm;
@bottom-right{content:counter(page) " / " counter(pages);font:9pt sans-serif;color:#52677a}}
@media print{html{font-size:12px}body{print-color-adjust:exact;-webkit-print-color-adjust:exact}
h1,p,td,th{overflow-wrap:anywhere}thead{display:table-header-group}
td,th{min-width:0;padding:5pt}th{white-space:nowrap}
th:nth-child(2):nth-last-child(4){min-width:4em}
th:first-child:nth-last-child(2){min-width:7em}
details{display:none}p.audit{display:block;font-size:8pt}h2{margin:1.3em 0 .4em}
section:has(>p){break-inside:avoid}main{margin:0;padding:0}body{background:white;font-size:10pt}table{font-size:9pt;min-width:0}
h2{break-after:avoid}tr{break-inside:avoid}section{overflow:visible}}
"""


def render(view, checks, fmt):
    title = "需求报告 · " + view.get("project_name", view["project_id"])
    rev = view["current_revision"]
    audit = f"第 {rev['revision_no']} 版 · {rev['revision_id']} · {rev['content_digest']}"
    note = ("生成于 " + datetime.now().astimezone().isoformat(timespec="seconds") +
            "。仅反映导出时的记录。验收标准尚需执行验证，预检不能替代实测。")
    if view.get("historical"):
        note = "历史快照，仅供核对，不代表当前设计许可。" + note
    if fmt == "html":
        lines = ['<!doctype html><html lang="zh-CN"><meta charset="utf-8">',
                 '<meta name="viewport" content="width=device-width, initial-scale=1">',
                 f"<title>{escape(title)}</title><style>{_STYLE}</style>",
                 f"<main><h1>{escape(title)}</h1><p>{escape(note)}</p>"]
        for name, headers, rows in sections(view, checks):
            lines.append(f"<section><h2>{name}</h2>")
            if rows:
                lines.append("<table><thead><tr>" + "".join(f"<th>{h}</th>" for h in headers) + "</tr></thead><tbody>")
                for row in rows:
                    lines.append("<tr>" + "".join(f"<td>{escape(str(x))}</td>" for x in row) + "</tr>")
                lines.append("</tbody></table>")
            else:
                lines.append("<p>暂无记录</p>")
            lines.append("</section>")
        lines.append(f"<details><summary>技术追溯信息</summary><p>{escape(audit)}</p></details><p class='audit'>{escape(audit)}</p></main></html>")
    else:
        def cell(x):
            return re.sub(r"([\\|*_\[\]`~])", r"\\\1", escape(" ".join(str(x).splitlines())))
        lines = ["# " + cell(title), "", note]
        for name, headers, rows in sections(view, checks):
            lines.extend(["", "## " + name, ""])
            if rows:
                for row in [headers, ["---"] * len(headers), *rows]:
                    lines.append("| " + " | ".join(map(cell, row)) + " |")
            else:
                lines.append("暂无记录")
        lines.append("\n技术追溯信息　" + audit)
    return "\n".join(lines) + "\n"


def export_report(store, project_id, fmt="html", *, folder=Path("reports/private"), expected_stamp=None):
    if fmt not in {"html", "md", "pdf"}:
        raise ValueError("报告格式仅支持 html、md 或 pdf。")
    stamp = store.project_stamp(project_id)
    if expected_stamp and expected_stamp != stamp:
        raise ValueError("项目已更新，请刷新后重新选择。")
    if store.resolve_project_mode(project_id) != "requirements":
        raise ValueError("工具对话项目没有需求报告。")
    svc = RequirementsService(store, project_id)
    view = svc.read_requirement_state(project_id)
    revision = view["current_revision"]
    if not revision:
        raise ValueError("还没有需求版本，请先完成一次需求分析。")
    checks = svc.precheck_requirements(revision["revision_id"])
    if not checks["ok"] or store.project_stamp(project_id) != stamp:
        raise ValueError("生成期间项目已更新，请重新导出。")
    content = render(decorate(store, view), checks, "html" if fmt == "pdf" else fmt)
    if fmt == "pdf":
        from comm_board_agent.reporting.pdf import print_report
        data = print_report(content)
    else:
        data = content.encode("utf-8")
    if store.project_stamp(project_id) != stamp:
        raise ValueError("生成期间项目已更新，请重新导出。")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{project_id}-v{revision['revision_no']}-{datetime.now():%Y%m%d-%H%M%S-%f}.{fmt}"
    with path.open("xb") as f:
        f.write(data)
    return path.resolve()
