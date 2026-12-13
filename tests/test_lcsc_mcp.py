"""Verify the independent MCP client and the Agent's allowed tool surface."""

import json

import httpx
import pytest

from comm_board_agent.integrations.lcsc_mcp import LcscMcpClient, LcscMcpError
from comm_board_agent.tools.builtin import make_registry


def test_mcp_handshake_list_and_read_only_search() -> None:
    seen = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://agent.szlcsc.com/mcp"
        assert request.headers["authorization"] == "Bearer test-secret"
        message = json.loads(request.content)
        seen.append(message["method"])
        if message["method"] == "initialize":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": message["id"], "result": {
                "protocolVersion": "2025-06-18", "serverInfo": {"name": "lcsc", "version": "1"}}})
        if message["method"] == "notifications/initialized":
            return httpx.Response(202)
        if message["method"] == "tools/list":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": message["id"], "result": {
                "tools": [{"name": "search_components", "inputSchema": {
                    "properties": {"keyword": {}, "spot_only": {}}, "required": ["keyword"]}}]}})
        assert message["params"] == {"name": "search_components", "arguments": {
            "keyword": "STM32F407VGT6", "spot_only": True}}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": message["id"], "result": {
            "content": [{"type": "text", "text": json.dumps({
                "code": 200, "ok": True, "result": {"searchResult": {"totalCount": 1}}})}]}})

    client = LcscMcpClient("test-secret", transport=httpx.MockTransport(respond))
    result = client.search("STM32F407VGT6", spot_only=True)
    assert seen == ["initialize", "notifications/initialized", "tools/list", "tools/call"]
    assert result["ok"] is True
    assert result["result"]["searchResult"]["totalCount"] == 1
    assert "test-secret" not in json.dumps(result)


def test_unlisted_or_write_tool_is_rejected() -> None:
    client = LcscMcpClient("test-secret", transport=httpx.MockTransport(lambda _: pytest.fail("network call")))
    with pytest.raises(ValueError, match="not allowed"):
        client.call("create_bom", {})


def test_server_schema_change_stops_before_business_call() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        message = json.loads(request.content)
        if message["method"] == "initialize":
            return httpx.Response(200, json={"result": {"protocolVersion": "2025-06-18"}})
        if message["method"] == "notifications/initialized":
            return httpx.Response(202)
        if message["method"] == "tools/list":
            return httpx.Response(200, json={"result": {"tools": [{"name": "search_components",
                "inputSchema": {"properties": {"new_required": {}}, "required": ["new_required"]}}]}})
        pytest.fail("must not call business tool after schema mismatch")

    client = LcscMcpClient("test-secret", transport=httpx.MockTransport(respond))
    with pytest.raises(LcscMcpError, match="schema changed"):
        client.search("STM32F407VGT6")


def test_registry_exposes_only_three_mcp_read_tools() -> None:
    class NoEda:
        pass

    class FakeClient:
        def search(self, keyword, *, spot_only=False):
            return {"ok": True, "keyword": keyword, "spot_only": spot_only}

        def detail(self, product_code):
            return {"ok": True, "product_code": product_code}

        def datasheet_info(self, product_code):
            return {"ok": True, "product_code": product_code}

    without = make_registry(NoEda(), include_eda=False)
    assert not any("lcsc" in tool["name"] for tool in without.schemas())
    registry = make_registry(NoEda(), include_eda=False, lcsc_client=FakeClient())
    names = {tool["name"] for tool in registry.schemas()}
    assert {"search_lcsc_components", "read_lcsc_component_detail",
            "read_lcsc_datasheet_info"} <= names
    assert not any("jlc_product" in name or "jlc_stock" in name for name in names)
    assert registry.execute("search_lcsc_components", '{"keyword":"CH340C"}')["ok"] is True
    assert registry.execute("read_lcsc_component_detail", '{"product_code":"not-a-code"}')["error"] == "invalid_arguments"
