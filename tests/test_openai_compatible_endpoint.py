"""Verify custom API routing with a local fake transport, without a real key."""

from __future__ import annotations

import json

import httpx
import pytest
from openai import APIStatusError

from comm_board_agent.providers.openai_responses import (
    OpenAIResponsesProvider, SYSTEM_INSTRUCTIONS, requirements_instructions,
)


def test_custom_base_url_routes_responses_request(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-token")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://gateway.example.invalid/v1")
    monkeypatch.setenv("OPENAI_MODEL", "relay-model-name")
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={
            "id": "resp-local-test", "object": "response", "created_at": 1,
            "model": "relay-model-name", "status": "completed",
            "output": [{
                "id": "fc-local", "type": "function_call", "call_id": "call-local",
                "name": "calculate_uart_frame", "arguments": "{}", "status": "completed",
            }],
            "usage": {"input_tokens": 5, "output_tokens": 3, "total_tokens": 8},
        })

    transport = httpx.MockTransport(handle)
    with httpx.Client(transport=transport) as http_client:
        provider = OpenAIResponsesProvider(http_client=http_client)
        response = provider.create_response(input_items=[{"role": "user", "content": "hello"}], tools=[])

    assert len(requests) == 1
    request = requests[0]
    assert str(request.url) == "https://gateway.example.invalid/v1/responses"
    assert request.headers["authorization"] == "Bearer test-only-token"
    body = json.loads(request.content)
    assert body["model"] == "relay-model-name"
    assert body["instructions"] == SYSTEM_INSTRUCTIONS
    assert response["output"][0]["call_id"] == "call-local"
    assert response["usage"]["total_tokens"] == 8


def test_requirements_instructions_are_sent_without_legacy_usb_tool(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-token")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    bodies = []

    def handle(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"id": "resp-test", "object": "response", "created_at": 1,
            "model": "offline-model", "status": "completed", "output": [], "usage": {}})

    with httpx.Client(transport=httpx.MockTransport(handle)) as http_client:
        provider = OpenAIResponsesProvider(model="offline-model", http_client=http_client,
                                           instructions=requirements_instructions("temperature-project"),
                                           timeout_seconds=90.0, max_retries=0)
        provider.create_response(input_items=[{"role": "user", "content": "继续"}], tools=[])
    assert len(bodies) == 1
    instructions = bodies[0]["instructions"]
    assert "read_requirement_state" in instructions
    assert "propose_requirement_analysis" in instructions
    assert "Project ID: temperature-project." in instructions
    assert "总输入电流 <= 500 mA" in instructions
    assert "noncritical_unknown_patch" in instructions
    assert "answer-question" in instructions
    assert "propose_usb_uart_requirements" not in instructions
    assert instructions != SYSTEM_INSTRUCTIONS


def test_requirements_client_uses_one_ninety_second_attempt(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-token")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    attempts = []

    def fail(request: httpx.Request) -> httpx.Response:
        attempts.append(request.extensions.get("timeout"))
        return httpx.Response(500, json={"error": {"message": "offline failure", "type": "server_error"}})

    with httpx.Client(transport=httpx.MockTransport(fail)) as http_client:
        provider = OpenAIResponsesProvider(http_client=http_client,
            instructions=requirements_instructions("temperature-project"),
            timeout_seconds=90.0, max_retries=0)
        with pytest.raises(APIStatusError):
            provider.create_response(input_items=[{"role": "user", "content": "继续"}], tools=[])
    assert len(attempts) == 1
    assert attempts[0]["read"] == 90.0


@pytest.mark.parametrize("invalid", ["http://remote.example/v1", "https://user:secret@example.com/v1", "https://example.com/v1?key=secret"])
def test_unsafe_base_url_is_rejected(monkeypatch, invalid: str) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-token")
    monkeypatch.setenv("OPENAI_BASE_URL", invalid)
    with pytest.raises(ValueError, match="OPENAI_BASE_URL"):
        OpenAIResponsesProvider()
