"""Durable model -> whitelisted tool -> model loop."""

from __future__ import annotations

import json
import hashlib
import os
import time
from dataclasses import dataclass
from uuid import uuid4

from comm_board_agent.models import ProjectState, RunStatus
from comm_board_agent.providers.base import ModelProvider
from comm_board_agent.requirements.service import RequirementsService
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.registry import ToolRegistry


@dataclass(frozen=True)
class RunLimits:
    max_steps: int | None = None
    max_seconds: float | None = None
    max_total_tokens: int | None = None


class AgentRuntime:
    def __init__(self, provider: ModelProvider, tools: ToolRegistry, store: ProjectStore,
                 limits: RunLimits | None = None, *, requirements_mode: bool = False) -> None:
        self.provider = provider
        self.tools = tools
        self.store = store
        self.limits = limits or RunLimits()
        self.requirements_mode = requirements_mode

    def _refresh_requirement_state(self, state: ProjectState) -> None:
        if not self.requirements_mode:
            return
        view = RequirementsService(self.store, state.project_id).read_requirement_state(state.project_id)
        revision = view["current_revision"]
        state.phase = "requirements_clarification"
        state.requirement_stage_status = view["stage_status"]
        state.current_requirement_revision_id = view["current_revision_id"]
        state.record_confirmed = view["readiness"]["record_confirmed"]
        state.completeness_status = view["readiness"]["completeness_status"]
        state.design_ready = view["readiness"]["design_ready"]
        state.pending_questions = ([question["prompt"] for question in sorted(
            (q for q in revision["questions"] if q["status"] == "open"),
            key=lambda q: (not q["blocking"], q["question_id"]))] if revision else [])

    def run(self, project_id: str, prompt: str | None = None, *,
            task_id: str = "clarify-requirements", client_message_id: str | None = None) -> ProjectState:
        state = self.store.load(project_id)
        mode = "requirements" if self.requirements_mode else "general"
        if state.mode is not None and state.mode != mode:
            raise ValueError(f"mode_conflict: saved project uses {state.mode}")
        state.mode = mode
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
                state.conversation.append({"role": "user", "content": prompt})
                state.status = RunStatus.RUNNING
                state.final_text = None
                self.store.save(state, "user_prompt", prompt_event)
        self._refresh_requirement_state(state)
        if not state.conversation:
            raise ValueError("A new project needs --prompt")
        if state.status == RunStatus.COMPLETED:
            if self.requirements_mode:
                self.store.save(state, "requirement_state_refreshed", {"stage_status": state.requirement_stage_status})
            return state
        started = time.monotonic()
        run_steps = 0
        starting_tokens = state.input_tokens + state.output_tokens
        while True:
            # A model response is saved before tools run. An interrupted run can
            # finish calls missing a matching output; writes must be idempotent.
            pending = self._pending_calls(state)
            if pending:
                for call in pending:
                    call_id = call.get("call_id")
                    if not call_id:
                        state.status = RunStatus.FAILED
                        self._refresh_requirement_state(state)
                        self.store.save(state, "invalid_model_call", {"call": call})
                        return state
                    result = self.tools.execute(call.get("name", ""), call.get("arguments", "{}"))
                    state.conversation.append({
                        "type": "function_call_output",
                        "call_id": call_id,
                        "output": json.dumps(result, ensure_ascii=False),
                    })
                    self._refresh_requirement_state(state)
                    self.store.save(state, "tool_result", {"call_id": call_id, "tool": call.get("name"), "result": result})
                continue
            if ((self.limits.max_steps is not None and run_steps >= self.limits.max_steps) or
                (self.limits.max_total_tokens is not None and
                 state.input_tokens + state.output_tokens - starting_tokens >= self.limits.max_total_tokens) or
                (self.limits.max_seconds is not None and
                 time.monotonic() - started >= self.limits.max_seconds)):
                state.status = RunStatus.SUSPENDED
                self._refresh_requirement_state(state)
                self.store.save(state, "limit_reached", {"steps": state.steps, "tokens": state.input_tokens + state.output_tokens})
                return state
            try:
                response = self.provider.create_response(input_items=state.conversation, tools=self.tools.schemas())
            except Exception as exc:
                state.status = RunStatus.SUSPENDED
                self._refresh_requirement_state(state)
                self.store.save(state, "model_error", {"type": type(exc).__name__, "message": str(exc)})
                return state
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
                if self.requirements_mode:
                    self._refresh_requirement_state(state)
            self.store.save(state, "model_response", {
                "response_id": state.response_id,
                "model": state.model,
                "status": response.get("status"),
                "usage": usage,
                "output": output,
            })
            if has_pending_calls:
                continue
            self.store.save(state, "turn_finished", {"status": state.status, "response_id": state.response_id})
            return state

    @staticmethod
    def _pending_calls(state: ProjectState) -> list[dict]:
        answered = {item.get("call_id") for item in state.conversation if item.get("type") == "function_call_output"}
        return [item for item in state.conversation if item.get("type") == "function_call" and item.get("call_id") not in answered]
