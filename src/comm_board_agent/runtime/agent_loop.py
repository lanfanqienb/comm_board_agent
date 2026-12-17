"""Durable model -> whitelisted tool -> model loop."""

from __future__ import annotations

import json
import hashlib
import os
import time
from dataclasses import dataclass
from collections.abc import Callable
from threading import Event
from uuid import uuid4

from comm_board_agent.models import ProjectState, RunStatus
from comm_board_agent.providers.base import ModelProvider
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.requirements.guidance import questions
from comm_board_agent.runtime.recovery import issue, model_issue
from comm_board_agent.runtime.requirement_context import requirement_request
from comm_board_agent.runtime.local_chat import chosen_patches, local_reply, saved_reply
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.state.preliminary import with_reference
from comm_board_agent.tools.registry import ToolRegistry


@dataclass(frozen=True)
class RunLimits:
    max_steps: int | None = None
    max_seconds: float | None = None
    max_total_tokens: int | None = None


class AgentRuntime:
    def __init__(self, provider: ModelProvider, tools: ToolRegistry, store: ProjectStore,
                 limits: RunLimits | None = None, *, requirements_mode: bool = False,
                 progress: Callable[[str], None] | None = None, pause: Event | None = None) -> None:
        self.provider = provider
        self.tools = tools
        self.store = store
        self.limits = limits or RunLimits()
        self.requirements_mode = requirements_mode
        self.progress = progress or (lambda step: None)
        self.pause = pause

    def _refresh_requirement_state(self, state: ProjectState) -> dict | None:
        if not self.requirements_mode:
            return
        view = RequirementsService(self.store, state.project_id).read_requirement_state(state.project_id)
        state.phase = "requirements_clarification"
        state.requirement_stage_status = view["stage_status"]
        state.current_requirement_revision_id = view["current_revision_id"]
        state.record_confirmed = view["readiness"]["record_confirmed"]
        state.completeness_status = view["readiness"]["completeness_status"]
        state.design_ready = view["readiness"]["design_ready"]
        state.pending_questions = [q["prompt"] for q in questions(view)]
        return view

    def run(self, project_id: str, prompt: str | None = None, *,
            task_id: str = "clarify-requirements", client_message_id: str | None = None,
            shown_question_ids: list[str] | None = None, expected_stamp: str | None = None) -> ProjectState:
        with self.store.project_lock(project_id):
            if expected_stamp and self.store.project_stamp(project_id) != expected_stamp:
                raise ValueError("项目已变化，请刷新后重新发送。")
            return self._run_turn(project_id, prompt, task_id, client_message_id, shown_question_ids)

    def _run_turn(self, project_id: str, prompt: str | None,
                  task_id: str, client_message_id: str | None, shown_question_ids: list[str] | None) -> ProjectState:
        state = self.store.load(project_id)
        mode = "requirements" if self.requirements_mode else "general"
        if state.mode is not None and state.mode != mode:
            raise ValueError(f"mode_conflict: saved project uses {state.mode}")
        state.mode = mode
        state.last_provider = getattr(self.provider, "channel", "api")
        if not self.requirements_mode:
            state.phase = "general_assistance"
            state.pending_questions = []
        if prompt is not None:
            if self.requirements_mode:
                original = RequirementsService(self.store, project_id).ingest_input(
                    project_id=project_id, task_id=task_id,
                    client_message_id=client_message_id if client_message_id is not None else uuid4().hex,
                    raw_text=prompt,
                )
                already_logged = any(
                    event["event_type"] == "user_prompt" and
                    event["payload"].get("input_id") == original["input_id"]
                    for event in self.store.events(project_id)
                )
                prompt_event = {"prompt": prompt, "input_id": original["input_id"]}
            else:
                if not prompt.strip():
                    raise ValueError("Input text must not be blank")
                if any(os.getenv(key) and os.environ[key] in prompt
                       for key in ("OPENAI_API_KEY", "LCSC_AGENT_API_KEY")):
                    raise ValueError("credential_in_input: remove the configured API key before running")
                message_id = client_message_id if client_message_id is not None else uuid4().hex
                if not message_id.strip():
                    raise ValueError("Client message ID must not be blank")
                digest = hashlib.sha256(prompt.encode("utf-8", errors="strict")).hexdigest()
                matching = [event["payload"] for event in self.store.events(project_id)
                            if event["event_type"] == "user_prompt"
                            and event["payload"].get("client_message_id") == message_id]
                if not matching:
                    # Older general runs saved the ID in the raw-input ledger and
                    # only its input_id in the user_prompt event. Read that legacy
                    # link for retry detection; never create a new ledger row here.
                    legacy = [row for row in self.store.requirement_inputs(project_id)
                              if row["client_message_id"] == message_id]
                    logged_inputs = {event["payload"].get("input_id") for event in self.store.events(project_id)
                                     if event["event_type"] == "user_prompt"}
                    matching = [{"content_hash": row["content_hash"]} for row in legacy
                                if row["input_id"] in logged_inputs]
                if matching and any(event.get("content_hash") != digest for event in matching):
                    raise ValueError("idempotency_conflict: message ID was reused with different text")
                already_logged = bool(matching)
                prompt_event = {"prompt": prompt, "client_message_id": message_id, "content_hash": digest}
            if not already_logged:
                state.last_issue = None
                state.shown_question_ids = shown_question_ids or []
                state.conversation.append({"role": "user", "content": prompt})
                state.status = RunStatus.RUNNING
                state.final_text = None
                self.store.save(state, "user_prompt", prompt_event)
                if self.requirements_mode and not self._pending_calls(state):
                    reply = local_reply(RequirementsService(self.store, project_id), original["input_id"])
                    if reply is not None:
                        state.status = RunStatus.COMPLETED
                        state.model = state.response_id = state.last_response_status = None
                        state.final_text = reply
                        state.conversation.append({"role": "assistant", "content": reply})
                        self._refresh_requirement_state(state)
                        self.store.save(state, "local_reply", {"text": reply, "input_id": original["input_id"]})
                        return state
        view = self._refresh_requirement_state(state)
        if not state.conversation:
            raise ValueError("A new project needs --prompt")
        if (prompt is None and state.status == RunStatus.COMPLETED and view
                and view["unprocessed_input_ids"]):
            # Resume the existing ledger entry. A model can have finished
            # speaking while its proposed changes were rejected.
            state.status = RunStatus.RUNNING
        if state.status == RunStatus.COMPLETED:
            if self.requirements_mode:
                self.store.save(state, "requirement_state_refreshed", {"stage_status": state.requirement_stage_status})
            return state
        started = time.monotonic()
        state.last_issue = None
        state.final_text = None
        run_steps = 0
        starting_tokens = state.input_tokens + state.output_tokens
        local_steps = self.requirements_mode and getattr(self.provider, "local_requirement_steps", False)
        tried_choices = False
        while True:
            # A model response is saved before tools run. An interrupted run can
            # finish calls missing a matching output; writes must be idempotent.
            pending = self._pending_calls(state)
            if pending:
                for call in pending:
                    call_id = call.get("call_id")
                    if not call_id:
                        state.status = RunStatus.SUSPENDED
                        state.last_issue = issue("invalid_call", "模型返回了缺少编号的工具调用。", "没有执行这条调用。")
                        state.conversation.remove(call)
                        self._refresh_requirement_state(state)
                        self.store.save(state, "invalid_model_call", state.last_issue)
                        return state
                    self.progress(call.get("name", "tool"))
                    result = self.tools.execute(call.get("name", ""), call.get("arguments", "{}"))
                    state.conversation.append({
                        "type": "function_call_output",
                        "call_id": call_id,
                        "output": json.dumps(result, ensure_ascii=False),
                    })
                    after = self._refresh_requirement_state(state)
                    self.store.save(state, "tool_result", {"call_id": call_id, "tool": call.get("name"), "result": result})
                    if (local_steps and len(pending) == 1 and call.get("name") == "propose_requirement_analysis"
                            and prompt is not None and state.last_response_status == "completed"
                            and not (self.pause and self.pause.is_set())):
                        reply = saved_reply(view, result, after, prompt)
                        if reply is not None:
                            state.status = RunStatus.COMPLETED
                            state.final_text = reply
                            state.conversation.append({"role": "assistant", "content": reply})
                            self.store.save(state, "local_reply", {"text": reply, "input_id": view["unprocessed_input_ids"][0]})
                            return state
                    view = after
                continue
            if self.pause and self.pause.is_set():
                state.status = RunStatus.SUSPENDED
                state.last_issue = issue("paused", "已按要求暂停。", "可从最近保存的进度继续。")
                self.store.save(state, "turn_finished", {"status": state.status, "issue": state.last_issue})
                return state
            if ((self.limits.max_steps is not None and run_steps >= self.limits.max_steps) or
                (self.limits.max_total_tokens is not None and
                 state.input_tokens + state.output_tokens - starting_tokens >= self.limits.max_total_tokens) or
                (self.limits.max_seconds is not None and
                 time.monotonic() - started >= self.limits.max_seconds)):
                state.status = RunStatus.SUSPENDED
                limit = ("模型步骤" if self.limits.max_steps is not None and run_steps >= self.limits.max_steps
                         else "Token" if self.limits.max_total_tokens is not None and
                         state.input_tokens + state.output_tokens - starting_tokens >= self.limits.max_total_tokens
                         else "运行时间")
                state.last_issue = issue("limit_reached", f"已达到本次{limit}上限。", "下次运行将重新计算本次限制。")
                self._refresh_requirement_state(state)
                self.store.save(state, "limit_reached", {**state.last_issue, "steps": state.steps,
                                                         "tokens": state.input_tokens + state.output_tokens})
                return state
            try:
                items, tools = state.conversation, self.tools.schemas()
                if self.requirements_mode:
                    items, tools = requirement_request(items, tools, state.shown_question_ids)
                if (local_steps and [t["name"] for t in tools] == ["read_requirement_state"]
                        and items[-1].get("role") == "user"):
                    # The only available action is mandatory. Dispatch through
                    # the normal durable call/result path, with no model cost.
                    response = {"status": "completed", "local_dispatch": True, "output": [{
                        "type": "function_call", "call_id": "call_" + uuid4().hex,
                        "name": "read_requirement_state", "arguments": json.dumps({"project_id": project_id})}]}
                elif (local_steps and not tried_choices and getattr(self.provider, "direct_choices", False)
                      and any(t["name"] == "propose_requirement_analysis" for t in tools)
                      and (args := chosen_patches(view, prompt))):
                    tried_choices = True
                    self.progress("selected_choices")
                    response = {"status": "completed", "local_dispatch": True, "output": [{
                        "type": "function_call", "call_id": "call_" + uuid4().hex,
                        "name": "propose_requirement_analysis", "arguments": json.dumps(args, ensure_ascii=False)}]}
                else:
                    self.progress("model")
                    if self.requirements_mode:
                        items = with_reference(self.store, project_id, view, items)
                    response = self.provider.create_response(input_items=items, tools=tools)
            except Exception as exc:
                state.status = RunStatus.SUSPENDED
                state.last_issue = model_issue(exc)
                self._refresh_requirement_state(state)
                self.store.save(state, "model_error", state.last_issue)
                return state
            if not response.get("local_dispatch"):
                state.steps += 1
                run_steps += 1
            state.response_id = response.get("id")
            state.last_response_status = response.get("status")
            state.model = response.get("model", self.provider.model)
            usage = response.get("usage") or {}
            state.input_tokens += int(usage.get("input_tokens") or 0)
            state.output_tokens += int(usage.get("output_tokens") or 0)
            output = response.get("output") or []
            state.conversation.extend(output)
            has_pending_calls = bool(self._pending_calls(state))
            if not has_pending_calls:
                state.final_text = response.get("output_text") or None
                state.status = RunStatus.COMPLETED if state.last_response_status == "completed" else RunStatus.SUSPENDED
                if state.status == RunStatus.SUSPENDED or not state.final_text:
                    state.status = RunStatus.SUSPENDED
                    state.last_issue = issue("incomplete", "模型未完成回复。", "请稍后重试，已保存的工具结果会保留。")
                if self.requirements_mode:
                    view = self._refresh_requirement_state(state)
                    if state.status == RunStatus.COMPLETED and view["recoverable_errors"]:
                        state.status = RunStatus.SUSPENDED
                        state.last_issue = issue("analysis_rejected", "本轮有需求未通过校验，原话已保留。",
                                                 "可以重新分析，或补充更明确的条件。")
            self.store.save(state, "model_response", {
                "response_id": state.response_id,
                "local_dispatch": bool(response.get("local_dispatch")),
                "model": state.model,
                "status": response.get("status"),
                "usage": usage,
                "output": output,
            })
            if has_pending_calls:
                continue
            self.store.save(state, "turn_finished", {"status": state.status, "response_id": state.response_id,
                                                     "issue": state.last_issue})
            return state

    @staticmethod
    def _pending_calls(state: ProjectState) -> list[dict]:
        answered = {item.get("call_id") for item in state.conversation if item.get("type") == "function_call_output"}
        return [item for item in state.conversation if item.get("type") == "function_call" and item.get("call_id") not in answered]
