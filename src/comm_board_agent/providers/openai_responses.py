"""Direct OpenAI Responses API adapter; credentials come from the environment."""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import urlsplit

import httpx
from openai import OpenAI


SYSTEM_INSTRUCTIONS = (
    "You assist with communication interface board development. "
    "Report only actual tool results. EDA status is not a schematic or hardware test. "
    "Use tools for exact calculations or EDA status. Ask for missing board requirements. "
    "Never claim a PCB, ERC/DRC, or physical measurement passed without evidence."
)


class OpenAIResponsesProvider:
    name = "openai-responses"

    def __init__(self, model: str | None = None, *, http_client: httpx.Client | None = None) -> None:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is missing; set it locally before running the model")
        self.model = model or os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
        base_url = os.getenv("OPENAI_BASE_URL")
        if base_url:
            parsed = urlsplit(base_url)
            if (parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"})) or not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
                raise ValueError("OPENAI_BASE_URL must be an HTTPS API root URL (HTTP is allowed only for localhost)")
        kwargs: dict[str, Any] = {"api_key": api_key, "timeout": 30.0, "max_retries": 2}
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
            instructions=SYSTEM_INSTRUCTIONS,
            input=input_items,
            tools=tools,
            tool_choice="auto",
            max_output_tokens=1200,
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
