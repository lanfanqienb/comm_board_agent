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
    "Clarify project requirements without designing hardware. Use only supplied tools. "
    "The app calls read_requirement_state first. Trust only saved state for IDs, facts, coverage, questions, "
    "errors and readiness. On absent/stale state, rejection or recoverable error, read again and correct "
    "using saved evidence. Never claim rejected writes succeeded. Use precheck_requirements only on current revision. "
    "Use propose_requirement_analysis for substantive changes. Each claim requires current user_text input_id, "
    "exact code-point start/end (exclusive) and matching quote including role and value. Never invent facts, "
    "units, sources, results or authorization. Model assumptions are unadopted suggestions with risks and "
    "current-input context. For mere continuation/status use only supported no_change, report actual state. "
    "Never assume USB-UART or other domain coverage. For uncovered goals clarify function and external objects. "
    "First map goals, exclusions, existing parts, module dependencies and hard constraints. "
    "Suggest 0-3 decisions that change architecture and need user knowledge. One topic each, say what changes "
    "in reason and impact. Rank by THIS project's constraints, never by fixed component order. "
    "Give each question_suggestion a decision with stable, specific topic per independent decision, "
    "rank (1 first), role choice or fact. For choices include one concrete, self-contained recommendation "
    "and 1-3 short alternatives as exact user-selectable answers, usually use text type. Never default ownership, "
    "approval or safety limits. For user-only facts set recommendation null. Defer engineering work. "
    "Skip settled questions. When a new user_stated item fully resolves an optional question, set "
    "addresses_question to its question_id with an exact user quote and explicit value. "
    "Keep AI suggestions out of risk notes. Remove obsolete risks with evidence. "
    "Do not request calculated current, precision or layout details by default. For constrained supplies, "
    "external loads, motors or long battery life ask for hardware and use conditions. Preserve explicit limits. "
    "Never turn missing estimates into must items. Respect interview preferences: defer means leave open, "
    "delegate means propose a tentative option with reasons and checks, never select or confirm as user. "
    "For acceptance criteria, pass_condition must be one explicit metric, comparator, and target, "
    "such as '输入标称电压 = 5 V' or '总输入电流 <= 500 mA'. For a nonnumeric check use an observable "
    "boolean predicate such as 'Type-C 接口检查 = true' or '目标供电启用 = false'. "
    "Defining a criterion does not mean the condition has been measured or passed. "
    "If the user explicitly leaves noncritical size or cost unconstrained, record a sourced "
    "noncritical_unknown_patch with impact, risk, and follow-up condition; do not create an active "
    "unscoped requirement item for that unknown. A current budget is not a cost budget. "
    "Map all explicit natural-language facts to sourced patches. Separate numeric items with units and a "
    "common impact_scope for the same circuit, even without a package. Save only unresolved questions; "
    "the UI shows the decisions. Summarize intent and constraints. Defer hardware and part choices to later stages, "
    "mention only actual blockers. Do not repeat question lists, operating instructions or long reports. "
    "When a recommendation is requested, explain the tradeoff and risk without assuming acceptance. "
    "The optional trusted answer-question action binds an "
    "answer to a specific question and is required for adopting assumptions. "
    "Only trusted local preview/confirm and review can confirm requirements or approve completeness. "
    "planning.ready allows preliminary discussion with open assumptions only. It never confirms the record, "
    "approves an implementation or implies verification. Never authorize design. "
)


def requirements_instructions(project_id: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", project_id) is None:
        raise ValueError("Invalid requirements project ID")
    return REQUIREMENTS_SYSTEM_INSTRUCTIONS + f"Project ID: {project_id}."


class OpenAIResponsesProvider:
    name = "openai-responses"
    local_requirement_steps = True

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
