"""Direct OpenAI Responses API adapter; credentials come from the environment."""

from __future__ import annotations

import os
import re
import math
from typing import Any
from urllib.parse import urlsplit

import httpx
from openai import OpenAI


SYSTEM_INSTRUCTIONS = (
    "You assist with general engineering questions using only the tools supplied in this request. "
    "Report only actual tool results. EDA status is not a schematic or hardware test; never claim "
    "a PCB, ERC/DRC, or physical measurement passed without evidence. "
    "For LCSC product data use only registered official tools, match the exact manufacturer model, "
    "and report only returned price tiers and stock fields. Datasheet metadata is not datasheet content. "
    "This mode cannot edit or confirm project requirements. Direct requirement clarification, "
    "answers, previews, confirmation, and design admission to requirements mode and its trusted CLI actions."
)


REQUIREMENTS_SYSTEM_INSTRUCTIONS = (
    "You clarify recorded requirements for this project, without designing hardware. "
    "Use only the tools actually supplied in this request. First call read_requirement_state "
    "for the exact project ID below before interpreting the current user input or replying. "
    "Use the returned unprocessed input ID, current revision ID, original text spans, open questions, "
    "domain coverage, recoverable errors, and readiness as the source of truth. "
    "For a substantive change, propose_requirement_analysis with exact current user_text input_id, "
    "code-point start/end and matching quote for each user-sourced claim. Never invent a user value, "
    "unit, rule result, source, confirmed status, or design permission. Treat model candidate assumptions "
    "as unadopted suggestions with explicit risk and current-input context, never as user facts. "
    "If the user merely says continue or asks for status, handle only the program-supported no_change "
    "case, then report the saved open questions and actual stage/readiness; do not answer on their behalf. "
    "If a proposal is rejected or a recoverable error is returned, read the state again and correct the "
    "proposal using real saved evidence. Do not claim a rejected proposal was saved. "
    "Use precheck_requirements only for the named current revision when relevant. "
    "Unknown domains remain unknown; do not apply USB-UART rules or fields without verified applicability. "
    "For uncovered goals, ask only applicable, evidence-grounded questions about function and external objects; "
    "consider channels, sampling or recording interval, retention and export, load start or peak current, "
    "control and speed regulation, operating environment, and safety protection when relevant. "
    "Do not present this checklist as universal required fields. "
    "For acceptance criteria, pass_condition must be one explicit metric, comparator, and target, "
    "such as '输入标称电压 = 5 V' or '总输入电流 <= 500 mA'. For a nonnumeric check use an observable "
    "boolean predicate such as 'Type-C 接口检查 = true' or '目标供电启用 = false'. "
    "Defining a criterion does not mean the condition has been measured or passed. "
    "If the user explicitly leaves noncritical size or cost unconstrained, record a sourced "
    "noncritical_unknown_patch with impact, risk, and follow-up condition; do not create an active "
    "unscoped requirement item for that unknown. A current budget is not a cost budget. "
    "Accept natural language replies directly. Map each explicit fact to a sourced item patch, including "
    "all fields answered in one message. Quote the role as well as the value. Use separate numeric items "
    "with units and a common impact_scope for the same circuit, even without a package. "
    "Only ask about unresolved facts after saving. Do not re-ask facts because of redundant suggestions. "
    "Save all relevant questions but do not enumerate them in the final reply. The local UI presents "
    "up to three at a time. Briefly summarize changes, unresolved risks and the current stage. "
    "When a recommendation is requested, explain the tradeoff and risk without assuming acceptance. "
    "The optional trusted answer-question action binds an "
    "answer to a specific question and is required for adopting assumptions. "
    "Only local preview/confirm and review can authorize their respective actions. "
    "A model final answer does not confirm requirements, approve completeness, or allow design. "
)


def requirements_instructions(project_id: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", project_id) is None:
        raise ValueError("Invalid requirements project ID")
    return REQUIREMENTS_SYSTEM_INSTRUCTIONS + f"Project ID: {project_id}."


class OpenAIResponsesProvider:
    name = "openai-responses"

    def __init__(self, model: str | None = None, *, http_client: httpx.Client | None = None,
                 instructions: str | None = None, timeout_seconds: float = 30.0,
                 max_retries: int = 2) -> None:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is missing; set it locally before running the model")
        self.model = model or os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
        self.instructions = instructions if instructions is not None else SYSTEM_INSTRUCTIONS
        if not self.instructions.strip():
            raise ValueError("Model instructions must not be blank")
        if not isinstance(timeout_seconds, (int, float)) or not math.isfinite(timeout_seconds) or not 1 <= timeout_seconds <= 300:
            raise ValueError("Model timeout must be between 1 and 300 seconds")
        if type(max_retries) is not int or not 0 <= max_retries <= 5:
            raise ValueError("Model max_retries must be between 0 and 5")
        base_url = os.getenv("OPENAI_BASE_URL")
        if base_url:
            parsed = urlsplit(base_url)
            if (parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"})) or not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
                raise ValueError("OPENAI_BASE_URL must be an HTTPS API root URL (HTTP is allowed only for localhost)")
        kwargs: dict[str, Any] = {"api_key": api_key, "timeout": timeout_seconds, "max_retries": max_retries}
        if base_url:
            kwargs["base_url"] = base_url.rstrip("/") + "/"
        if http_client is not None:
            kwargs["http_client"] = http_client
        self.client = OpenAI(**kwargs)

    def create_response(
        self,
        *,
        input_items: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> dict[str, Any]:
        response = self.client.responses.create(
            model=self.model,
            instructions=self.instructions,
            input=input_items,
            tools=tools,
            tool_choice="auto",
        )
        raw = response.model_dump(mode="json", exclude_none=True)
        return {
            "id": raw["id"],
            "status": raw.get("status"),
            "output": raw.get("output", []),
            "output_text": response.output_text,
            "usage": raw.get("usage") or {},
            "model": raw.get("model", self.model),
        }
