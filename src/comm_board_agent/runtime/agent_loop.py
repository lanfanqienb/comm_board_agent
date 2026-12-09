"""Durable model -> whitelisted tool -> model loop."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass

from comm_board_agent.models import ProjectState, RunStatus
from comm_board_agent.providers.base import ModelProvider
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.tools.registry import ToolRegistry


@dataclass(frozen=True)
class RunLimits:
    max_steps: int | None = None
    max_seconds: float | None = None
    max_total_tokens: int | None = None


class AgentRuntime:
    def __init__(self, provider: ModelProvider, tools: ToolRegistry, store: ProjectStore, limits: RunLimits | None = None) -> None:
        self.provider = provider
        self.tools = tools
        self.store = store
        self.limits = limits or RunLimits()

    def run(self, project_id: str, prompt: str | None = None) -> ProjectState:
        state = self.store.load(project_id)
        if prompt:
            state.conversation.append({"role": "user", "content": prompt})
            state.status = RunStatus.RUNNING
            state.final_text = None
            self.store.save(state, "user_prompt", {"prompt": prompt})
        elif not state.conversation:
            raise ValueError("A new project needs --prompt")
        elif state.status == RunStatus.COMPLETED:
            return state
        started = time.monotonic()
        run_steps = 0
        starting_tokens = state.input_tokens + state.output_tokens
        while True:
            # A model response is saved before tools run. An interrupted run can
            # finish calls missing a matching output. All current tools are read-only.
            pending = self._pending_calls(state)
            if pending:
                for call in pending:
                    call_id = call.get("call_id")
                    if not call_id:
                        state.status = RunStatus.FAILED
                        self.store.save(state, "invalid_model_call", {"call": call})
                        return state
                    result = self.tools.execute(call.get("name", ""), call.get("arguments", "{}"))
                    state.conversation.append({
                        "type": "function_call_output",
                        "call_id": call_id,
                        "output": json.dumps(result, ensure_ascii=False),
                    })
                    self.store.save(state, "tool_result", {"call_id": call_id, "tool": call.get("name"), "result": result})
                continue
            if ((self.limits.max_steps is not None and run_steps >= self.limits.max_steps) or
                (self.limits.max_total_tokens is not None and
                 state.input_tokens + state.output_tokens - starting_tokens >= self.limits.max_total_tokens) or
                (self.limits.max_seconds is not None and
                 time.monotonic() - started >= self.limits.max_seconds)):
                state.status = RunStatus.SUSPENDED
                self.store.save(state, "limit_reached", {"steps": state.steps, "tokens": state.input_tokens + state.output_tokens})
                return state
            try:
                response = self.provider.create_response(input_items=state.conversation, tools=self.tools.schemas())
            except Exception as exc:
                state.status = RunStatus.SUSPENDED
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
                requirements = self.store.load_requirements(project_id)
                if requirements.revision:
                    from comm_board_agent.requirements.models import summarize_requirements

                    summary = summarize_requirements(requirements)
                    state.phase = "requirements_analysis"
                    state.pending_questions = [*summary["unanswered"], *summary["conflicts"]]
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
