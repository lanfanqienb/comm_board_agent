"""Only explicitly registered, validated functions can be called by the model."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError


ToolHandler = Callable[[BaseModel], dict[str, Any]]
ValidationErrorHandler = Callable[[dict[str, Any]], dict[str, Any] | None]


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON object key is not allowed")
        result[key] = value
    return result


def _reject_nonfinite_json(value: str) -> None:
    raise ValueError("Non-finite JSON numbers are not allowed")


def _finite_json_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite JSON numbers are not allowed")
    return number


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    parameters: type[BaseModel]
    handler: ToolHandler
    on_invalid_arguments: ValidationErrorHandler | None = None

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
        parsed: Any = None
        try:
            parsed = json.loads(arguments, object_pairs_hook=_unique_json_object,
                                parse_constant=_reject_nonfinite_json, parse_float=_finite_json_float)
            if not isinstance(parsed, dict):
                raise ValueError("Arguments must be a JSON object")
            validated = definition.parameters.model_validate(parsed)
        except (json.JSONDecodeError, ValidationError, ValueError):
            result = {"ok": False, "error": "invalid_arguments",
                      "message": "Tool arguments failed JSON or schema validation."}
            if isinstance(parsed, dict) and definition.on_invalid_arguments is not None:
                try:
                    attributed = definition.on_invalid_arguments(parsed)
                except Exception:
                    attributed = None
                if attributed:
                    result.update(attributed)
            return result
        try:
            result = definition.handler(validated)
            if not isinstance(result, dict):
                raise TypeError("Tool must return a JSON object")
            return result
        except Exception as exc:
            return {"ok": False, "error": "tool_error", "message": f"{type(exc).__name__}: {exc}"}
