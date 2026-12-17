"""Human-readable, deliberately filtered project event history."""

from __future__ import annotations

from typing import Any

from comm_board_agent.state.store import ProjectStore


def history_entries(store: ProjectStore, project_id: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for event in store.events(project_id):
        kind = event["event_type"]
        payload = event["payload"]
        detail: dict[str, Any]
        if kind == "design_review" and payload.get("action") == "audit":
            kind = "design_advisor"
        if kind == "design_advisor":
            detail = {"usage":payload.get("usage",{}),"model":payload.get("model",""),"action":payload["action"]}
        elif kind == "consultation":
            detail = {key: payload[key] for key in ("question", "text", "usage")}
            detail["model"] = payload.get("model", "")
        elif kind == "preliminary_plan" and "usage" in payload:
            detail = {"usage": payload["usage"], "model": payload.get("model"), "grouped": payload.get("grouped", False)}
        elif kind == "local_reply":
            detail = {"text": payload["text"]}
        elif kind == "user_prompt":
            detail = {"text": payload.get("prompt", "")}
        elif kind == "model_response":
            if payload.get("local_dispatch"):
                continue
            messages = []
            calls = []
            for item in payload.get("output", []):
                if item.get("type") == "message":
                    for part in item.get("content", []):
                        if part.get("type") == "output_text":
                            messages.append(part.get("text", ""))
                elif item.get("type") == "function_call":
                    calls.append({"tool": item.get("name"), "call_id": item.get("call_id")})
            detail = {"text": "\n".join(messages), "tool_calls": calls,
                      "model": payload.get("model"), "usage": payload.get("usage") or {}}
        elif kind == "tool_result":
            detail = {"tool": payload.get("tool"), "call_id": payload.get("call_id"),
                      "result": payload.get("result")}
        elif kind in {"model_error", "limit_reached", "turn_finished", "invalid_model_call"}:
            detail = {key: value for key, value in payload.items() if key != "call"}
        else:
            continue
        entries.append({"time": event["recorded_at"], "type": kind, **detail})
    return entries
