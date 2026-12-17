"""Read version details and compare snapshots without changing the current draft."""
from comm_board_agent.reporting import display
from comm_board_agent.reporting.requirements import label, render
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.drafts import number_releases


def _entries(rev):
    data = {("目标", ""): rev["goal_text"]}
    for table, id_key in [("items", "item_id"), ("acceptance_criteria", "criterion_id"),
                          ("questions", "question_id"), ("answers", "answer_id"),
                          ("assumptions", "assumption_id")]:
        for item in rev[table]:
            if table == "items":
                title = "需求"
                value = f"{display.statement(item)} · {label(item['priority'])} · {label(item['status'])}"
                if item.get("value") is not None and display.amount(item) not in value:
                    value += " · " + display.amount(item)
            elif table == "acceptance_criteria":
                title = "验收标准"
                value = " · ".join([display.condition(item["pass_condition"]), item["method"], item["evidence_expected"],
                                    "已定义" if item["status"] == "defined" else "待完善"])
            elif table == "questions":
                title = "问题"
                value = item["prompt"].removeprefix("[usb_uart] ") + " · " + {
                    "open": "待答", "answered": "已回答", "cancelled": "已取消"}.get(item["status"], "已归档")
            elif table == "answers":
                title, value = "回答", display.display(item.get("free_text") or "已采纳假设")
            else:
                title = "假设"
                value = item["statement"] + (" · 已接受" if item.get("acknowledgement_answer_id") else " · 未接受")
            data[(title, item[id_key])] = value
    for field, name in [("risk_notes", "风险"), ("noncritical_unknowns", "待核实")]:
        for n, entry in enumerate(rev[field]):
            data[(name, n)] = entry if isinstance(entry, str) else entry["impact"] + " · " + entry["follow_up_condition"]
    return data


def compare(before, after):
    old, new = _entries(before) if before else {}, _entries(after)
    return [dict(kind=key[0], before=old.get(key), after=new.get(key))
            for key in dict.fromkeys([*new, *old]) if old.get(key) != new.get(key)]


def inspect_version(store, pid, revision, against, stamp):
    with store._connect() as db:
        db.execute("BEGIN")
        if stamp != store._project_stamp(db, pid):
            raise ValueError("项目已更新，请刷新。")
        raw = store._requirement_view(db, pid)
        if revision not in raw["revision_ids"] or (against and against not in raw["revision_ids"]):
            raise ValueError("找不到本项目的这条记录。")
        inputs = {i["input_id"]: i for i in raw["inputs"]}
        rev = store._saved_revision(db, pid, revision, inputs)
        before = store._saved_revision(db, pid, against, inputs) if against else None
        valid = {r[0] for r in db.execute("SELECT revision_id FROM requirement_revisions "
                                         "WHERE project_id=? AND revision_no<=?", (pid, rev["revision_no"]))}
    if revision != raw["current_revision"]["revision_id"]:
        raw.update(current_revision=rev, recoverable_errors=[],
                   inputs=[i for i in raw["inputs"] if i["processed_revision_id"] in valid],
                   confirmations=[c for c in raw["confirmations"] if c["revision_id"] in valid])
    view = RequirementsService(store, pid)._state_from_view(raw)
    view["releases"] = number_releases(raw["confirmations"])
    view["project_name"] = store.project_labels().get(pid, {}).get("name", pid)
    from comm_board_agent.requirements.budgets import saved
    view["estimates"] = saved(store, pid, revision)
    view["historical"] = True
    checks = dict(validation_results=[x for package in rev.get("precheck_validation_results", [])
                                      for x in package["validation_results"]],
                  blocking_conflicts=view["readiness"]["blocking_conflicts"],
                  calculation_records=[x for x in raw["calculation_records"]
                                       if x["calculation_id"] in rev.get("precheck_calculation_ids", [])])
    return dict(html=render(view, checks, "html"), changes=compare(before, rev),
                confirmed=view["readiness"]["record_confirmed"])
