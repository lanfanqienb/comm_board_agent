"""Cross-view consistency, replay protection and explicit edit regressions."""
from comm_board_agent.reporting.requirements import export_report
from comm_board_agent.requirements.decisions import plan
from comm_board_agent.requirements.followup import MERGE_REQUEST
from comm_board_agent.requirements.models import RequirementAnalysisProposal
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.runtime.requirement_context import _compact_state
from comm_board_agent.state.store import ProjectStore
from test_web_workspace import PROJECT, PROJECT_URL, propose, store, browser
from test_domain_packages import field, execute, ingest
from test_requirement_reliability import _with_criterion, CHANGE
from test_requirement_chat_and_engineering import runtime


def test_free_answer_needs_both_sources_and_survives_failure(store):
    propose(store, "做一个记录器", [("记录器", True, None)], prompts=["工作环境是什么？"])
    with browser(store) as c:
        d = c.get(PROJECT_URL).json()
        q, = d["questions"]
        group = dict(stamp=d["stamp"], revision=d["revisionId"],
                     answers=[dict(question=q["id"], digest=q["digest"], text="普通室内")])
        receipt = c.post(PROJECT_URL + "/answers", json=group)
        assert receipt.json() == {"ok": True, "stored": 0, "pending": 1}
        assert c.post(PROJECT_URL + "/answers", json=group).status_code == 409
        data = c.get(PROJECT_URL).json()
        assert not data["questions"] and data["answerStates"][0]["status"] == "pending"
        assert "已保存原话，待整理" in export_report(store, PROJECT).read_text(encoding="utf-8")
        svc = RequirementsService(store, PROJECT)
        row = svc.ingest_input(project_id=PROJECT, task_id="clarify-requirements",
                               client_message_id="organize", raw_text=MERGE_REQUEST)
        view = svc.read_requirement_state(PROJECT)
        compact = _compact_state(view)["current_revision"]
        assert compact["integration_task"] and compact["answers"][0]["integration"] == "pending"
        cmd = dict(kind="user_text", input_id=row["input_id"], start=0, end=len(MERGE_REQUEST), quote=MERGE_REQUEST)
        args = dict(input_id=row["input_id"], expected_revision=data["revisionId"],
                    item_patches=[dict(operation="add", content="普通室内", category="environment",
                                      priority="must", verification_method="核对使用场景", status="user_stated",
                                      sources=[cmd])])
        rejected = svc.propose_analysis(RequirementAnalysisProposal.model_validate(args))
        assert rejected["error"] == "invalid_source"
        failed = c.get(PROJECT_URL).json()
        assert failed["answerStates"] == data["answerStates"] and failed["pending"]
        args["item_patches"][0]["sources"].append(view["current_revision"]["answers"][0]["source"])
        req = RequirementAnalysisProposal.model_validate(args)
        result = svc.propose_analysis(req)
        assert result["ok"] and result["answer_states"][0]["status"] == "integrated"
        assert svc.propose_analysis(req)["replayed"]
        assert c.get(PROJECT_URL).json()["answerStates"][0]["status"] == "integrated"
        assert not result["readiness"]["record_confirmed"]
        assert "已写入需求" in export_report(store, PROJECT).read_text(encoding="utf-8")
        new = propose(store, "改为室外", [("普通室内", "室外", None)], previous=result)
        assert new["answer_states"][0]["status"] == "historical"


def test_only_answered_parts_disappear_across_views(store):
    old = propose(store, "学习用温湿度计", [("测温", True, None)],
                  prompts=["使用环境是什么？", "采样间隔是多少？需要防水吗？", "多久刷新一次？"])
    new = propose(store, "普通室内，每2秒采集并刷新温度", [("使用环境", "普通室内", None),
                  ("采集和刷新周期", "2", "s")], previous=old)
    expected = ["需要防水吗？"]
    assert [q["prompt"] for q in plan(new).current] == expected
    assert [q["prompt"] for q in _compact_state(new)["current_revision"]["questions"]] == expected
    with browser(store) as c:
        d = c.get(PROJECT_URL).json()
        assert [q["prompt"] for q in d["questions"]] == expected
        assert "采样间隔" in d["questions"][0]["raw"]
    report = export_report(store, PROJECT).read_text(encoding="utf-8")
    assert "需要防水吗" in report and "多久刷新一次" not in report
    assert len(plan(old).current) == 3


def test_partial_evidence_and_uncertainty(store):
    from comm_board_agent.requirements.followup import answer_states
    a = dict(answer_kind="free_text", question_id="q", input_id="i", answered_at="today", source=dict(quote="室内，还要防水"))
    item = dict(item_id="it", status="user_stated", sources=[dict(kind="user_text", input_id="i", start=0, end=2)])
    r = dict(answers=[a], questions=[dict(question_id="q", prompt="环境？")], items=[item])
    assert answer_states(r, [])[0]["status"] == "verify"
    item["sources"][0]["end"] = 7
    assert answer_states(r, [{"item_id":"it"}])[0]["status"] == "verify"


def test_exact_replacement_recovers_role_and_updates_direct_test(tmp_path):
    store = ProjectStore(tmp_path)
    old, patch = _with_criterion(store, "最高波特率 921600 bps", 921600)
    text = "将最高波特率从 921600 bps 改为 460800 bps。"
    row, source = ingest(store, "replace", text)
    update = dict(field("max_baud_rate", 460800, "bps"), operation="update", item_id=patch["item_ids"][0],
                  sources=[dict(source, start=text.index("460800"), end=len(text)-1, quote="460800 bps")])
    payload = dict(input_id=row["input_id"], expected_revision=old["current_revision_id"], item_patches=[update])
    result = execute(store, payload)
    assert result["ok"] and not result["readiness"]["validation_errors"]
    assert execute(store, payload)["replayed"]
    rev = result["current_revision"]
    assert rev["items"][0]["sources"] == [source]
    assert rev["acceptance_criteria"][0]["pass_condition"] == "最高波特率 = 460800 bps"
    assert rev["acceptance_criteria"][0]["status"] == "defined"
    assert old["current_revision"]["items"][0]["value"] == 921600


def test_explicitly_unchanged_field_checked_before_local_edit(store):
    from comm_board_agent.requirements.edits import explicit_edit
    first = propose(store, "USB 转 TTL UART，最高波特率 921600 bps，默认波特率 115200 bps",
                    [("max_baud_rate", 921600, "bps"), ("default_baud_rate", 115200, "bps")], usb=True)
    for bad in (CHANGE.replace("115200", "9600"), "不要" + CHANGE, CHANGE.replace("921600", "1"), CHANGE + "另有要求"):
        row = dict(input_id="new", raw_text=bad)
        assert not explicit_edit(first["current_revision"], row, {"new": row})
    state = runtime(store).run(PROJECT, CHANGE)
    assert state.steps == 0
    view = RequirementsService(store, PROJECT).read_requirement_state(PROJECT)
    assert {i["requirement_key"]:i["value"] for i in view["current_revision"]["items"]} == {
        "default_baud_rate": 115200, "max_baud_rate": 460800}
    assert not view["readiness"]["validation_errors"] and not view["readiness"]["design_ready"]
