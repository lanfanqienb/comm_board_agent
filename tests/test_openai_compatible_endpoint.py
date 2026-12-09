"""Verify custom API routing with a local fake transport, without a real key."""

from __future__ import annotations

import json

import httpx
import pytest

from comm_board_agent.providers.openai_responses import OpenAIResponsesProvider


def test_custom_base_url_routes_responses_request(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-token")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://www.micuapi.ai/v1")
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
    assert str(request.url) == "https://www.micuapi.ai/v1/responses"
    assert request.headers["authorization"] == "Bearer test-only-token"
    body = json.loads(request.content)
    assert body["model"] == "relay-model-name"
    assert response["output"][0]["call_id"] == "call-local"
    assert response["usage"]["total_tokens"] == 8


@pytest.mark.parametrize("invalid", ["http://remote.example/v1", "https://user:secret@example.com/v1", "https://example.com/v1?key=secret"])
def test_unsafe_base_url_is_rejected(monkeypatch, invalid: str) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-token")
    monkeypatch.setenv("OPENAI_BASE_URL", invalid)
    with pytest.raises(ValueError, match="OPENAI_BASE_URL"):
        OpenAIResponsesProvider()
