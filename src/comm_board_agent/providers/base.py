"""Normalized model provider contract, allowing script-based tests without an API key."""

from __future__ import annotations

from typing import Any, Protocol


class ModelProvider(Protocol):
    name: str
    model: str

    def create_response(
        self,
        *,
        input_items: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> dict[str, Any]: ...
