"""Modern public HTTP boundary, without a protocol session or initialize."""

from types import SimpleNamespace

import httpx2 as httpx

from godot_ai.server import GodotAIFastMCP


async def test_attach_rejects_legacy_handshake():
    import pytest
    from fastmcp import Client

    from godot_ai.attach.proxy import create_attach_proxy

    async def unused():
        raise AssertionError("Rejected legacy requests must not reach the backend")

    proxy = create_attach_proxy("http://127.0.0.1:1/mcp", unused, unused, lambda: "c" * 32)
    with pytest.raises(Exception, match="2026-07-28") as rejected:
        async with Client(proxy, mode="legacy"):
            raise AssertionError("Legacy initialization must fail")
    assert rejected.value.code == -32022
    assert rejected.value.data == {"supported": ["2026-07-28"], "requested": "2025-11-25"}


async def test_modern_http_discovery_and_direct_tool_call():
    server = GodotAIFastMCP("modern-chain")
    server._transport_capabilities = SimpleNamespace(http="c" * 32)

    @server.tool
    def echo(value: str) -> dict:
        return {"value": value}

    app = server.http_app(json_response=True)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1"
        ) as client:
            for method, args in (
                ("server/discover", {}),
                ("tools/call", {"name": "echo", "arguments": {"value": "new-chain"}}),
            ):
                response = await client.post(
                    "/mcp",
                    headers={
                        "authorization": "Bearer " + "c" * 32,
                        "accept": "application/json, text/event-stream",
                        "mcp-protocol-version": "2026-07-28",
                        "mcp-method": method,
                        **({"mcp-name": "echo"} if method == "tools/call" else {}),
                    },
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": method,
                        "params": {
                            **args,
                            "_meta": {
                                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                                "io.modelcontextprotocol/clientCapabilities": {},
                            },
                        },
                    },
                )
                assert response.status_code == 200, response.text
                assert "mcp-session-id" not in response.headers
                result = response.json()["result"]
                assert result["resultType"] == "complete"
                if method == "server/discover":
                    assert result["supportedVersions"] == ["2026-07-28"]
                else:
                    assert result["structuredContent"] == {"value": "new-chain"}
