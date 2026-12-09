"""Only explicitly registered, validated functions can be called by the model."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError


ToolHandler = Callable[[BaseModel], dict[str, Any]]


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    parameters: type[BaseModel]
    handler: ToolHandler

    def api_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters.model_json_schema(),
        }


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolDefinition] = {}

    def register(self, definition: ToolDefinition) -> None:
        if definition.name in self._tools:
            raise ValueError(f"Duplicate tool: {definition.name}")
        self._tools[definition.name] = definition

    def schemas(self) -> list[dict[str, Any]]:
        return [definition.api_schema() for definition in self._tools.values()]

    def execute(self, name: str, arguments: str) -> dict[str, Any]:
        definition = self._tools.get(name)
        if definition is None:
            return {"ok": False, "error": "unknown_tool", "message": f"Tool {name!r} is not allowed"}
        try:
            parsed = json.loads(arguments)
            if not isinstance(parsed, dict):
                raise ValueError("Arguments must be a JSON object")
            validated = definition.parameters.model_validate(parsed)
        except (json.JSONDecodeError, ValidationError, ValueError) as exc:
            return {"ok": False, "error": "invalid_arguments", "message": str(exc)}
        try:
            result = definition.handler(validated)
            if not isinstance(result, dict):
                raise TypeError("Tool must return a JSON object")
            return result
        except Exception as exc:
            return {"ok": False, "error": "tool_error", "message": f"{type(exc).__name__}: {exc}"}
