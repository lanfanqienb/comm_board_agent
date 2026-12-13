"""Trusted free-form answers: exact original input, typed values and history."""

from __future__ import annotations

import copy
import json
import socket
import sqlite3
from contextlib import closing

import pytest

from comm_board_agent import cli
from comm_board_agent.requirements.analysis import content_projection
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.builtin import make_registry


PROJECT = "answer-flow"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Trusted answers must not call network or EDA")
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(cli, "load_dotenv", lambda: None)
    monkeypatch.setattr(cli, "_eda", forbidden)


class ForbiddenEda:
    def __getattr__(self, name):
        pytest.fail(f"No EDA during answers: {name}")


def source(original):
    return {"kind": "user_text", "input_id": original["input_id"], "start": 0,
            "end": len(original["raw_text"]), "quote": original["raw_text"]}


def read(store):
    return RequirementsService(ProjectStore(store.root), PROJECT).read_requirement_state(PROJECT)


def rows(store, include_inputs=True):
    tables = ["requirement_revisions", "requirement_input_processing", "requirement_events",
              "requirement_analysis_failures", "requirement_analysis_recoveries"]
    if include_inputs:
        tables.append("requirement_inputs")
    with closing(sqlite3.connect(store.database)) as connection:
        return {table: connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall() for table in tables}


def create_case(tmp_path, value_type="decimal", unit="mA", affected=1):
    store = ProjectStore(tmp_path)
    svc = RequirementsService(store, PROJECT)
    original = svc.ingest_input(project_id=PROJECT, task_id="requirements", client_message_id="goal",
                                raw_text="做一个记录器，最大负载和其他参数待澄清。")
    patches = [{"operation": "add", "content": "最大负载待澄清。", "category": "power", "priority": "must",
                "status": "user_stated", "sources": [source(original)], "verification_method": "检查负载指标"}]
    if affected > 1:
        patches.append({**patches[0], "content": "其他记录参数待澄清。"})
    registry = make_registry(ForbiddenEda(), svc, include_eda=False)
    result = registry.execute("propose_requirement_analysis", json.dumps({
        "input_id": original["input_id"], "expected_revision": None,
        "goal": {"goal_text": "记录器", "goal_source": [source(original)]}, "item_patches": patches}, ensure_ascii=False))
    assert result["ok"] is True
    q_input = svc.ingest_input(project_id=PROJECT, task_id="requirements", client_message_id="question",
                               raw_text="需要明确最大负载和其他指标。")
    result = registry.execute("propose_requirement_analysis", json.dumps({
        "input_id": q_input["input_id"], "expected_revision": result["current_revision_id"],
        "question_suggestions": [{"prompt": "最大负载是多少？", "reason": "最大负载尚未明确。",
                                  "sources": [source(q_input)], "affected_item_ids": [i["item_id"] for i in result["current_revision"]["items"]][:affected],
                                  "expected_value_type": value_type, "expected_unit": unit, "impact": ["负载边界"]}]}, ensure_ascii=False))
    assert result["ok"] is True
    return store, result["current_revision"], result["current_revision"]["questions"][0]


def answer(store, revision, question, text="峰值 180 mA", message="answer1", **kwargs):
    expected_question_digest = kwargs.pop("expected_question_digest", read(store)["question_digests"].get(question["question_id"], "missing"))
    return RequirementsService(store, PROJECT).record_clarification_answer(
        question_id=question["question_id"], client_message_id=message, raw_text=text,
        expected_revision=revision["revision_id"], expected_question_digest=expected_question_digest, **kwargs)


def test_answer_persists_typed_value_question_status_and_complete_answer_snapshot(tmp_path):
    store, old, q = create_case(tmp_path)
    result = answer(store, old, q)
    assert result["ok"] is True, result
    state = read(store)
    revision = state["current_revision"]
    assert revision["revision_no"] == old["revision_no"] + 1 and revision["parent_revision_id"] == old["revision_id"]
    assert revision["questions"][0]["status"] == "answered" and state["open_question_ids"] == []
    assert len(revision["answers"]) == 1
    saved = revision["answers"][0]
    assert saved["answer_id"] == result["answer_id"]
    assert saved["input_id"] == result["input_id"] and saved["question_id"] == q["question_id"]
    assert saved["answer_kind"] == "free_text" and saved["actor"] == "user"
    assert saved["selected_option_id"] is None and saved["adopted_assumption_id"] is None
    assert saved["answered_at"] and saved["source"]["quote"] == "峰值 180 mA"
    assert saved["free_text"] == "峰值 180 mA"
    assert saved["revision_id"] == revision["revision_id"]
    assert revision["items"] == [{**i, "revision_id": revision["revision_id"]} for i in old["items"]]
    assert revision["changed_item_ids"] == []
    assert result["answer_validation"] == {"value": "180", "unit": "mA", "merged_into_items": False}
    assert state["unprocessed_input_ids"] == [] and state["readiness"]["design_ready"] is False
    projected_answer = revision["content_projection"]["answers"][0]
    assert "input_digest" in projected_answer["source"] and "answered_at" not in projected_answer
    assert set(projected_answer) == {"answer_id", "question_id", "input_id", "source", "answer_kind",
                                     "selected_option_id", "free_text", "adopted_assumption_id"}
    with closing(sqlite3.connect(store.database)) as connection:
        assert json.loads(connection.execute("SELECT snapshot FROM requirement_revisions WHERE revision_id=?",
                                             (old["revision_id"],)).fetchone()[0]) == old


@pytest.mark.parametrize("value_type,unit,text,expected", [
    ("decimal", "V", "3.3000000000000000000000000000000001 V", "3.3000000000000000000000000000000001"),
    ("number", "mA", "180.00mA", "180"), ("integer", None, "12", 12),
    ("boolean", None, "true", True), ("boolean", None, "否", False),
    ("text", None, "室内台架使用", "室内台架使用"), ("string", None, "Windows 11", "Windows 11"),
    ("decimal", None, "-0.00", "0")])
def test_answer_types_are_explicit_and_decimals_exact(tmp_path, value_type, unit, text, expected):
    store, revision, q = create_case(tmp_path, value_type, unit)
    result = answer(store, revision, q, text)
    assert result["ok"] is True, result
    assert result["answer_validation"]["value"] == expected
    assert read(store)["current_revision"]["items"] == [{**i, "revision_id": result["current_revision_id"]} for i in revision["items"]]


@pytest.mark.parametrize("text", ["180", "180 V", "NaN mA", "Infinity mA", "180 mA and 200 mA"])
def test_invalid_numeric_answers_preserve_input_and_open_question(tmp_path, text):
    store, old, q = create_case(tmp_path)
    before = rows(store, include_inputs=False)
    result = answer(store, old, q, text)
    assert result["ok"] is False
    state = read(store)
    assert state["current_revision"] == old
    assert state["open_question_ids"] == [q["question_id"]]
    assert state["inputs"][-1]["raw_text"] == text
    assert result["input_id"] in state["unprocessed_input_ids"]
    assert rows(store, include_inputs=False) == before


@pytest.mark.parametrize("text,error", [("不确定，按推荐", "recommendation_unavailable"), ("不知道", "answer_unknown"),
                                      ("你好", "non_answer_input"), ("继续", "non_answer_input")])
def test_unknown_recommendation_and_chat_do_not_close_question(tmp_path, text, error):
    store, old, q = create_case(tmp_path, "text", None)
    result = answer(store, old, q, text)
    assert result["ok"] is False and result["error"] == error
    state = read(store)
    assert state["current_revision"] == old and state["open_question_ids"] == [q["question_id"]]
    assert state["inputs"][-1]["raw_text"] == text
    assert result["input_id"] in state["unprocessed_input_ids"]


def test_same_message_replay_and_new_message_duplicate_have_distinct_idempotence(tmp_path):
    store, old, q = create_case(tmp_path)
    first = answer(store, old, q)
    assert first["ok"] is True
    before = rows(store)
    replay = answer(ProjectStore(store.root), old, q)
    assert replay["ok"] is True and replay["replayed"] is True
    assert replay["input_id"] == first["input_id"] and replay["answer_id"] == first["answer_id"]
    assert rows(store) == before
    current = read(store)["current_revision"]
    duplicate = answer(store, current, q, message="answer2")
    assert duplicate["ok"] is True and duplicate["created_revision"] is False
    assert duplicate["answer_id"] == first["answer_id"] and duplicate["input_id"] != first["input_id"]
    assert duplicate["processing_type"] == "no_change"
    state = read(store)
    assert state["current_revision"] == current and len(current["answers"]) == 1
    assert state["unprocessed_input_ids"] == []
    assert state["inputs"][-1]["processing_details"]["category"] == "duplicate_answer"


def test_changed_answer_appends_history_and_preserves_other_versions(tmp_path):
    store, old, q = create_case(tmp_path)
    first = answer(store, old, q)
    assert first["ok"] is True
    after_first = read(store)["current_revision"]
    changed = answer(store, after_first, q, "200 mA", message="answer2")
    assert changed["ok"] is True and changed["answer_id"] != first["answer_id"]
    current = read(store)["current_revision"]
    assert len(current["answers"]) == 2 and changed["answer_validation"]["value"] == "200"
    assert current["items"] == [{**i, "revision_id": current["revision_id"]} for i in old["items"]]
    assert {a["free_text"] for a in current["answers"]} == {"峰值 180 mA", "200 mA"}
    assert {a["revision_id"] for a in current["answers"]} == {current["revision_id"]}


@pytest.mark.parametrize("affected", [0, 2])
def test_no_unique_affected_item_saves_only_answer_without_guessing_target(tmp_path, affected):
    store, old, q = create_case(tmp_path, affected=affected)
    result = answer(store, old, q)
    assert result["ok"] is True
    current = read(store)["current_revision"]
    assert len(current["answers"]) == 1 and current["changed_item_ids"] == []
    assert current["items"] == [{**i, "revision_id": current["revision_id"]} for i in old["items"]]


@pytest.mark.parametrize("invalid", ["stale", "missing", "foreign"])
def test_invalid_question_or_base_does_not_lose_received_input(tmp_path, invalid):
    store, old, q = create_case(tmp_path)
    question = copy.deepcopy(q)
    expected = copy.deepcopy(old)
    if invalid == "stale":
        expected["revision_id"] = "outdated"
    elif invalid == "missing":
        question["question_id"] = "not-found"
    else:
        other_store, _other_old, other_q = create_case(tmp_path / "other")
        question["question_id"] = other_q["question_id"]
    before = rows(store, include_inputs=False)
    result = answer(store, expected, question)
    assert result["ok"] is False
    assert rows(store, include_inputs=False) == before
    assert read(store)["current_revision"] == old
    assert result["input_id"] in read(store)["unprocessed_input_ids"]


def test_unsupported_question_type_preserves_input(tmp_path):
    store, old, q = create_case(tmp_path, "complex-number", None)
    result = answer(store, old, q, "1+2i")
    assert result["ok"] is False and result["error"] == "unsupported_answer_type"
    assert read(store)["current_revision"] == old
    assert result["input_id"] in read(store)["unprocessed_input_ids"]


def test_answer_transaction_failure_rolls_back_except_received_input(tmp_path):
    store, old, q = create_case(tmp_path)
    before = rows(store, include_inputs=False)
    with closing(sqlite3.connect(store.database)) as connection:
        connection.execute("CREATE TRIGGER fail_answer_processing BEFORE INSERT ON requirement_input_processing "
                           "BEGIN SELECT RAISE(ABORT, 'answer processing failure'); END")
    result = answer(store, old, q)
    assert result["ok"] is False and result["error"] == "storage_error"
    assert rows(store, include_inputs=False) == before
    assert read(store)["current_revision"] == old
    assert result["input_id"] in read(store)["unprocessed_input_ids"]


def test_answer_endpoint_is_trusted_cli_only_and_cannot_be_model_called(tmp_path, monkeypatch, capsys):
    store, old, q = create_case(tmp_path)
    tools = make_registry(ForbiddenEda(), RequirementsService(store, PROJECT), include_eda=False)
    before = rows(store)
    assert tools.execute("record_clarification_answer", "{}") ["error"] == "unknown_tool"
    assert rows(store) == before
    with pytest.raises(TypeError):
        answer(store, old, q, actor="claimed-user", status="answered")
    assert rows(store) == before
    monkeypatch.setattr(cli, "DATA_ROOT", store.root)
    exit_code = cli.main(["answer-question", "--project", PROJECT, "--question-id", q["question_id"],
                          "--message-id", "cli-answer", "--text", "180 mA", "--expected-revision", old["revision_id"],
                          "--expected-question-digest", read(store)["question_digests"][q["question_id"]]])
    result = json.loads(capsys.readouterr().out)
    assert exit_code == 0 and result["ok"] is True and result["answer_id"]


def test_empty_answers_projection_is_compatible_and_nonempty_answers_are_real_content(tmp_path):
    store, old, q = create_case(tmp_path)
    inputs = {i["input_id"]: i for i in read(store)["inputs"]}
    assert content_projection(old, inputs) == old["content_projection"]
    assert old["content_projection"]["answers"] == []
    assert answer(store, old, q)["ok"] is True
    state = read(store)
    current = state["current_revision"]
    inputs = {i["input_id"]: i for i in state["inputs"]}
    projection = content_projection(current, inputs)
    changed = copy.deepcopy(current)
    changed["answers"][0]["free_text"] = "other answer"
    assert content_projection(changed, inputs) != projection


def test_related_frequency_and_retention_requirement_is_not_overwritten_by_load_answer(tmp_path):
    store, old, q = create_case(tmp_path)
    # An explicit model update changes the related requirement before the user
    # answers a different dimension. affected_item_ids is not a replace command.
    svc = RequirementsService(store, PROJECT)
    original = svc.ingest_input(project_id=PROJECT, task_id="requirements", client_message_id="frequency",
                                raw_text="每分钟采样一次，连续记录30天。")
    target = old["items"][0]
    result = make_registry(ForbiddenEda(), svc, include_eda=False).execute("propose_requirement_analysis", json.dumps({
        "input_id": original["input_id"], "expected_revision": old["revision_id"],
        "item_patches": [{"operation": "update", "item_id": target["item_id"], "content": original["raw_text"],
                          "category": "performance", "priority": "must", "status": "user_stated",
                          "sources": [source(original)], "verification_method": "检查采样时间戳和保存期限"}]}, ensure_ascii=False))
    assert result["ok"] is True
    before = result["current_revision"]
    accepted = answer(store, before, q)
    assert accepted["ok"] is True
    after = read(store)["current_revision"]
    assert after["items"] == [{**i, "revision_id": after["revision_id"]} for i in before["items"]]
    assert after["changed_item_ids"] == []
    assert accepted["answer_validation"]["merged_into_items"] is False


def test_expected_question_digest_rejects_changed_question_binding_after_intake(tmp_path):
    store, old, q = create_case(tmp_path)
    before = rows(store, include_inputs=False)
    result = answer(store, old, q, expected_question_digest="0" * 64)
    assert result["ok"] is False and result["error"] == "stale_question"
    assert rows(store, include_inputs=False) == before
    assert result["input_id"] in read(store)["unprocessed_input_ids"]
    assert read(store)["current_revision"] == old


def test_answer_recovers_existing_source_failure_only_in_same_successful_transaction(tmp_path):
    store, old, q = create_case(tmp_path)
    # Intake is trusted and retained even when the first operation uses a stale
    # version. A malformed model proposal on that exact pending input is audited.
    stale = {**old, "revision_id": "stale"}
    first = answer(store, stale, q)
    assert first["error"] == "stale_revision"
    saved_input = next(i for i in read(store)["inputs"] if i["input_id"] == first["input_id"])
    bad_source = {**source(saved_input), "quote": "forged"}
    svc = RequirementsService(store, PROJECT)
    result = make_registry(ForbiddenEda(), svc, include_eda=False).execute("propose_requirement_analysis", json.dumps({
        "input_id": saved_input["input_id"], "expected_revision": old["revision_id"],
        "item_patches": [{"operation": "add", "content": "new requirement", "category": "other",
                          "priority": "must", "status": "user_stated", "sources": [bad_source],
                          "verification_method": "Inspect requirement"}]}))
    assert result["error"] == "invalid_source"
    assert read(store)["stage_status"] == "ERROR_RECOVERABLE"
    before = rows(store, include_inputs=False)
    with closing(sqlite3.connect(store.database)) as connection:
        connection.execute("CREATE TRIGGER fail_answer_recovery BEFORE INSERT ON requirement_analysis_recoveries "
                           "BEGIN SELECT RAISE(ABORT, 'answer recovery failure'); END")
    rejected = answer(store, old, q)
    assert rejected["error"] == "storage_error"
    assert rows(store, include_inputs=False) == before
    with closing(sqlite3.connect(store.database)) as connection:
        connection.execute("DROP TRIGGER fail_answer_recovery")
    accepted = answer(ProjectStore(store.root), old, q)
    assert accepted["ok"] is True
    state = read(store)
    assert state["recoverable_errors"] == [] and len(state["analysis_recoveries"]) == 1


def test_other_model_changes_preserve_answer_history_and_answered_question(tmp_path):
    store, old, q = create_case(tmp_path)
    assert answer(store, old, q)["ok"] is True
    before = read(store)["current_revision"]
    svc = RequirementsService(store, PROJECT)
    original = svc.ingest_input(project_id=PROJECT, task_id="requirements", client_message_id="other-change",
                                raw_text="另增加数据导出功能。")
    result = make_registry(ForbiddenEda(), svc, include_eda=False).execute("propose_requirement_analysis", json.dumps({
        "input_id": original["input_id"], "expected_revision": before["revision_id"],
        "item_patches": [{"operation": "add", "content": original["raw_text"], "category": "other",
                          "priority": "must", "status": "user_stated", "sources": [source(original)],
                          "verification_method": "检查数据导出"}]}, ensure_ascii=False))
    assert result["ok"] is True
    assert result["current_revision"]["answers"] == [{**a, "revision_id": result["current_revision_id"]} for a in before["answers"]]
    assert result["current_revision"]["questions"][0]["status"] == "answered"
