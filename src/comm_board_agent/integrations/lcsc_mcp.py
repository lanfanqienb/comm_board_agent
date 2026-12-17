"""Small independent client for the official LCSC Agent MCP read-only tools.

The bearer token is read from the process environment and is never put in a
tool argument, model prompt, result, or project event.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from datetime import datetime, timezone
from typing import Any

import httpx


MCP_ENDPOINT = "https://agent.szlcsc.com/mcp"
READ_ONLY_TOOLS = frozenset({"search_components", "get_component_detail", "get_datasheet_info", "find_alternatives"})


def _client_info():
    info = {"name": "comm-board-agent", "version": "0.1.0"}
    path = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "skills/lcsc-agent/_meta.json"
    try:
        version = json.loads(path.read_text(encoding="utf-8-sig"))["version"]
        if isinstance(version, str) and len(version) < 32:
            info["skill_version"] = version
    except (OSError, TypeError, ValueError, KeyError):
        pass
    return info


class LcscMcpError(RuntimeError):
    """A safe error message that does not contain request headers or secrets."""


class LcscMcpClient:
    def __init__(self, api_key: str | None = None, *, transport: httpx.BaseTransport | None = None) -> None:
        self._api_key = api_key if api_key is not None else os.getenv("LCSC_AGENT_API_KEY", "")
        if not self._api_key:
            raise ValueError("LCSC_AGENT_API_KEY is missing")
        self._transport = transport

    @staticmethod
    def _decode_response(response: httpx.Response) -> dict[str, Any]:
        if response.status_code not in (200, 202):
            raise LcscMcpError(f"LCSC MCP HTTP {response.status_code}")
        if not response.content:
            return {}
        if "text/event-stream" in response.headers.get("content-type", ""):
            messages = [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]
            if not messages:
                raise LcscMcpError("LCSC MCP returned an empty event stream")
            payload = messages[-1]
        else:
            payload = response.text
        try:
            value = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise LcscMcpError("LCSC MCP returned invalid JSON") from exc
        if not isinstance(value, dict):
            raise LcscMcpError("LCSC MCP returned a non-object response")
        if value.get("error"):
            error = value["error"]
            code = error.get("code", "unknown") if isinstance(error, dict) else "unknown"
            raise LcscMcpError(f"LCSC MCP protocol error {code}")
        return value.get("result", value)

    def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name not in READ_ONLY_TOOLS:
            raise ValueError(f"LCSC MCP tool {name!r} is not allowed")
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            "MCP-Protocol-Version": "2025-06-18",
        }
        session_id: str | None = None
        sequence = 0
        try:
            with httpx.Client(timeout=20.0, transport=self._transport, follow_redirects=False) as client:
                def rpc(method: str, params: dict[str, Any] | None = None, *, notification: bool = False) -> dict[str, Any]:
                    nonlocal sequence, session_id
                    sequence += 1
                    packet: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
                    if params is not None:
                        packet["params"] = params
                    if not notification:
                        packet["id"] = sequence
                    request_headers = dict(headers)
                    if session_id:
                        request_headers["Mcp-Session-Id"] = session_id
                    response = client.post(MCP_ENDPOINT, headers=request_headers, json=packet)
                    session_id = response.headers.get("Mcp-Session-Id", session_id)
                    return self._decode_response(response)

                initialized = rpc("initialize", {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": _client_info(),
                })
                if initialized.get("protocolVersion") not in {"2025-06-18", "2024-11-05"}:
                    raise LcscMcpError("LCSC MCP returned an unsupported protocol version")
                rpc("notifications/initialized", notification=True)
                listed = rpc("tools/list", {})
                tools = {item.get("name"): item for item in listed.get("tools", []) if isinstance(item, dict)}
                definition = tools.get(name)
                if not isinstance(definition, dict):
                    raise LcscMcpError(f"LCSC MCP tool {name} is unavailable")
                schema = definition.get("inputSchema") or {}
                allowed = set(schema.get("properties") or {})
                required = set(schema.get("required") or [])
                if name == "search_components" and "original_query" in allowed and "keyword" in arguments:
                    arguments = {"original_query": arguments["keyword"], **arguments}
                if not set(arguments) <= allowed or not required <= set(arguments):
                    raise LcscMcpError(f"LCSC MCP tool {name} argument schema changed")
                raw = rpc("tools/call", {"name": name, "arguments": arguments})
        except httpx.HTTPError as exc:
            raise LcscMcpError(f"LCSC MCP transport failed: {type(exc).__name__}") from exc
        if raw.get("isError"):
            raise LcscMcpError(f"LCSC MCP tool {name} returned an error")
        content = raw.get("content") or []
        if not content or content[0].get("type") != "text":
            raise LcscMcpError(f"LCSC MCP tool {name} returned no JSON text")
        try:
            business = json.loads(content[0]["text"])
        except (ValueError, TypeError) as exc:
            raise LcscMcpError(f"LCSC MCP tool {name} returned invalid business JSON") from exc
        if not isinstance(business, dict):
            raise LcscMcpError(f"LCSC MCP tool {name} returned invalid business data")
        return {
            "ok": business.get("ok") is True and business.get("code") == 200,
            "source": MCP_ENDPOINT,
            "tool": name,
            "queried_at_utc": datetime.now(timezone.utc).isoformat(),
            "code": business.get("code"),
            "result": business.get("result"),
            "note": "Price tiers and stock fields are only those returned by the MCP service; verify current purchase terms on the product page.",
        }

    def search(self, keyword: str, *, spot_only: bool = False) -> dict[str, Any]:
        return self.call("search_components", {"keyword": keyword, "spot_only": spot_only})

    def alternatives(self, product_code: str) -> dict[str, Any]:
        return self.call("find_alternatives", {"product_code": product_code,
                                              "original_query": product_code + " 替代料", "limit": 6})

    def detail(self, product_code: str) -> dict[str, Any]:
        return self.call("get_component_detail", {"product_code": product_code})

    def datasheet_info(self, product_code: str) -> dict[str, Any]:
        return self.call("get_datasheet_info", {"product_code": product_code})
