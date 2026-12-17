"""Terminal presentation and local commands. Commands never become model proposals."""
from __future__ import annotations

import re
import sqlite3
from uuid import uuid4

from comm_board_agent.models import RunStatus
from comm_board_agent.reporting.requirements import export_report
from comm_board_agent.requirements.answers import parse_free_form
from comm_board_agent.requirements.analysis import chat_intent
from comm_board_agent.requirements.domains import parse_domain_answer
from comm_board_agent.requirements.guidance import BATCH_SIZE, advice, page, questions, recommendations
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.runtime.local_chat import status_text
from comm_board_agent.runtime.recovery import recovery_text


def display_answer(state, view):
    if state.status != RunStatus.COMPLETED:
        return recovery_text(state)
    text = state.final_text or ""
    if not view:
        return text
    if view["unprocessed_input_ids"]:
        return (f"还有 {len(view['unprocessed_input_ids'])} 条输入未处理。"
                "可用 /retry 重新分析，或补充更明确的条件。\n" + status_text(view))
    _, batch, block = page(view)
    if not batch or block in text:
        return text
    # The saved state determines the visible questions, including when a
    # provider ignores the instruction and returns a long questionnaire.
    if (len(re.findall(r"[?？]", text)) > 0 or "answer-question" in text
            or len(re.findall(r"(?m)^\s*(?:\d+[.、)]|[-*])\s*", text)) > BATCH_SIZE):
        return status_text(view)
    return (text + "\n" + block).strip()


class ChatSession:
    def __init__(self, runtime, store, project_id, requirements):
        self.runtime = runtime
        self.store = store
        self.project_id = project_id
        self.service = RequirementsService(store, project_id) if requirements else None
        self.offset = 0
        self.shown = []
        self.revision = None

    def view(self):
        return self.service.read_requirement_state(self.project_id) if self.service else None

    def show(self, view, offset=0):
        self.offset, self.shown, block = page(view, offset)
        self.revision = view["current_revision_id"]
        return block

    def _answer(self, number, text):
        if not 1 <= number <= len(self.shown):
            return "请先用 /questions 查看本批问题，然后使用本批编号。"
        q = self.shown[number-1]
        with self.store.project_lock(self.project_id):
            view = self.view()
            if self.revision != view["current_revision_id"] or q not in questions(view):
                return "版本已更新，本次没有写入。请核对新问题。\n" + self.show(view)
            if view["unprocessed_input_ids"]:
                return "还有未处理的输入，请先用 /retry 完成分析。"
            if q["allow_recommendation_adoption"]:
                return "假设必须单独核对风险并使用 answer-question 的 adopt_recommendation 操作。"
            if text is None:
                tip = advice(view, q)
                if not tip or not tip.choice:
                    return "这项没有可直接采纳的选项，请说明实际条件。"
                text = tip.choice
            try:
                if q["requirement_key"]:
                    parse_domain_answer(q, text, {})
                else:
                    parse_free_form(q, text)
            except ValueError:
                return "答案的格式或单位不匹配，未写入。请按问题注明的单位填写，也可以用自然语言补充。"
            qid = q["question_id"]
            result = self.service.record_clarification_answer(
                question_id=qid, client_message_id=uuid4().hex, raw_text=text,
                expected_revision=self.revision, expected_question_digest=view["question_digests"][qid])
            if not result["ok"]:
                return f"未能合并答案（{result['error']}），请用 /status 核对最新状态。"
            self.show(result)
            prefix = "已写入对应字段" if q["requirement_key"] else "已保存问题回答，关联需求仍需单独核对"
            return f"{prefix}「{text}」。\n" + status_text(result)

    def send(self, prompt):
        if prompt == "/help":
            return self.help()
        if prompt in ("/retry", "/resume", "恢复运行", "重试", "重试上次请求"):
            state = self.store.load(self.project_id)
            view = self.view()
            if not state.conversation or (state.status == RunStatus.COMPLETED and not (view and view["unprocessed_input_ids"])):
                return "当前没有需要恢复的任务。"
            prompt = None
        elif self.service:
            if chat_intent(prompt) == "status" and self.store.load(self.project_id).last_issue:
                prompt = "/status"
            if re.fullmatch(r"(?:我不知道[，, ]*)?(?:你|请|帮我|你帮我)?(?:推荐一下|有什么建议|有什么推荐|怎么选)[?？。]?", prompt):
                prompt = "/recommend"
            if prompt in ("/status", "/next", "下一批", "/questions", "/recommend", "推荐一下", "你有什么建议"):
                view = self.view()
                if prompt == "/status":
                    self.show(view)
                    state = self.store.load(self.project_id)
                    return status_text(view) + ("\n" + recovery_text(state) if state.last_issue else "")
                if prompt in ("/next", "下一批", "/questions"):
                    offset = self.offset if self.shown and self.revision == view["current_revision_id"] else 0
                    if self.shown and prompt != "/questions" and self.revision == view["current_revision_id"]:
                        offset += BATCH_SIZE
                    return self.show(view, offset)
                self.show(view, self.offset if self.revision == view["current_revision_id"] else 0)
                return recommendations(view, self.shown)
            if prompt in ("/report", "/report html", "/report md", "/report pdf", "生成需求报告"):
                fmt = prompt.split()[-1] if prompt.startswith("/report ") else "html"
                try:
                    path = export_report(self.store, self.project_id, fmt)
                except ValueError as exc:
                    return str(exc)
                return f"已导出需求报告\n{path}"
            match = re.fullmatch(r"(?:/use\s+|采用推荐\s*)([1-9]\d?)", prompt)
            if match:
                return self._answer(int(match[1]), None)
            match = re.fullmatch(r"/answer\s+([1-9]\d?)\s+(.+)", prompt)
            if match:
                return self._answer(int(match[1]), match[2].strip())
        if prompt and prompt.startswith("/"):
            return "未识别这个命令。输入 /help 查看用法。"
        shown = [q["question_id"] for q in self.shown] if prompt and self.service else []
        state = self.runtime.run(self.project_id, prompt, **({"shown_question_ids": shown} if shown else {}))
        view = self.view()
        if view:
            self.shown = []
            if state.status == RunStatus.COMPLETED and not view["unprocessed_input_ids"]:
                self.show(view)
        return display_answer(state, view)

    def help(self):
        return (("直接输入需求或回答。/questions 查看本批，/next 换一批，/recommend 查看建议，"
                 "/answer 1 答案 指定本批问题，/use 1 采用本批标明的选项，"
                 "/status 查看状态，/report 导出需求报告，/report md 导出 Markdown，/report pdf 导出 PDF。\n"
                 if self.service else "") + "/retry 恢复上轮（可能产生模型费用），/exit 退出。")

    def interact(self):
        print(self.help())
        state = self.store.load(self.project_id)
        if state.status in {RunStatus.SUSPENDED, RunStatus.FAILED, RunStatus.RUNNING}:
            print(recovery_text(state))
        elif self.service:
            view = self.view()
            if view["unprocessed_input_ids"]:
                print("上轮还有待处理输入，可输入 /retry 恢复。")
            elif questions(view):
                print(self.show(view))
        while True:
            try:
                prompt = input("你> ").strip()
            except (EOFError, KeyboardInterrupt):
                return 0
            if prompt == "/exit":
                return 0
            if prompt:
                try:
                    print("Agent> " + self.send(prompt))
                except (ValueError, OSError, sqlite3.Error) as exc:
                    print(f"本次操作未完成。{exc}")
                except KeyboardInterrupt:
                    print("本轮已中断，输入 /retry 可从最近保存的进度继续。")
