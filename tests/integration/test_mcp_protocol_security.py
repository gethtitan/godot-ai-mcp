"""Real SDK protocol routing behind Godot AI's HTTP security wrappers."""

from __future__ import annotations

import asyncio
import json
import socket
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx2 as httpx
import pytest
import uvicorn
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from godot_ai.server import GodotAIFastMCP

CAPABILITY = "c" * 32
MODERN = "2026-07-28"
LEGACY = "2025-11-25"


@asynccontextmanager
async def endpoint():
    server = GodotAIFastMCP("protocol-boundary-test")
    server._transport_capabilities = SimpleNamespace(http=CAPABILITY)
    entered, release = asyncio.Event(), asyncio.Event()

    @server.tool
    async def echo(value: str) -> dict:
        return {"value": value}

    @server.tool
    async def hold() -> dict:
        entered.set()
        await release.wait()
        return {"released": True}

    app = server.http_app(json_response=True)
    bounded = app.app.app
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1",
            headers={
                "authorization": f"Bearer {CAPABILITY}",
                "accept": "application/json, text/event-stream",
            },
        ) as client:
            yield server, bounded, client, entered, release


async def rpc(client, method, *, protocol=MODERN, params=None, headers=None):
    params = dict(params or {})
    routing = {"mcp-protocol-version": protocol}
    if protocol == MODERN:
        routing["mcp-method"] = method
        if "name" in params:
            routing["mcp-name"] = params["name"]
        params["_meta"] = {
            "io.modelcontextprotocol/protocolVersion": MODERN,
            "io.modelcontextprotocol/clientCapabilities": {},
        }
    return await client.post(
        "/mcp",
        headers={**routing, **(headers or {})},
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
    )


@pytest.mark.parametrize(
    "versions,code",
    [
        ([], -32020),
        (["unknown"], -32022),
        ([LEGACY], -32022),
        ([MODERN, MODERN], -32020),
        ([LEGACY, MODERN], -32020),
    ],
)
async def test_rejected_versions_never_dispatch_mutation(versions, code):
    async with endpoint() as fixture:
        _, _, client, entered, _ = fixture
        response = await client.post(
            "/mcp",
            headers=[("mcp-protocol-version", v) for v in versions],
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "hold"}},
        )
        assert response.status_code == 400, response.text
        assert response.json()["error"]["code"] == code
        assert not entered.is_set()
        assert "mcp-session-id" not in response.headers


async def test_auto_client_uses_modern_without_fallback():
    async with endpoint() as fixture:
        _, _, http, _, _ = fixture

        def factory(**kwargs):
            return httpx.AsyncClient(transport=http._transport, headers=http.headers)

        transport = StreamableHttpTransport("http://127.0.0.1/mcp", httpx_client_factory=factory)
        async with Client(transport) as client:
            result = await client.call_tool("echo", {"value": "modern"})
            assert result.data == {"value": "modern"}


@pytest.mark.parametrize("header", ["mcp-method", "mcp-name"])
@pytest.mark.parametrize("values", [[], ["wrong"], ["hold", "hold"]])
async def test_routing_headers_rejected_before_execution(header, values):
    async with endpoint() as fixture:
        _, _, client, entered, _ = fixture
        headers = [
            ("mcp-protocol-version", MODERN),
            ("mcp-method", "tools/call"),
            ("mcp-name", "hold"),
        ]
        headers = [(k, v) for k, v in headers if k != header] + [(header, v) for v in values]
        response = await client.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "hold",
                    "_meta": {
                        "io.modelcontextprotocol/protocolVersion": MODERN,
                        "io.modelcontextprotocol/clientCapabilities": {},
                    },
                },
            },
        )
        assert response.status_code == 400, response.text
        assert response.json()["error"]["code"] == -32020
        assert not entered.is_set()


@pytest.mark.parametrize(
    "meta,code",
    [
        ({}, -32602),
        ({"io.modelcontextprotocol/protocolVersion": MODERN}, -32602),
        (
            {
                "io.modelcontextprotocol/protocolVersion": LEGACY,
                "io.modelcontextprotocol/clientCapabilities": {},
            },
            -32020,
        ),
    ],
)
async def test_bad_metadata_cannot_execute(meta, code):
    async with endpoint() as fixture:
        _, _, client, entered, _ = fixture
        response = await client.post(
            "/mcp",
            headers={
                "mcp-protocol-version": MODERN,
                "mcp-method": "tools/call",
                "mcp-name": "hold",
            },
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "hold", "_meta": meta},
            },
        )
        assert response.status_code == 400, response.text
        assert response.json()["error"]["code"] == code
        assert not entered.is_set()


@pytest.mark.parametrize("protocol", [MODERN, LEGACY])
async def test_protocol_guards_auth_host_origin_and_body(protocol):
    async with endpoint() as fixture:
        _, bounded, client, entered, _ = fixture
        for headers, status in (
            ({"authorization": "Bearer wrong"}, 401),
            ({"host": "attacker.example"}, 403),
            ({"origin": "https://attacker.example"}, 403),
        ):
            response = await rpc(
                client, "tools/call", protocol=protocol, params={"name": "hold"}, headers=headers
            )
            assert response.status_code == status, response.text
        bounded.max_body_bytes = 128
        response = await rpc(
            client,
            "tools/call",
            protocol=protocol,
            params={"name": "hold", "arguments": {"value": "x" * 256}},
        )
        assert response.status_code == 413, response.text
        assert not entered.is_set()


async def test_modern_concurrency_limit():
    async with endpoint() as fixture:
        _, bounded, client, entered, release = fixture
        bounded.max_concurrency = 1
        first = asyncio.create_task(rpc(client, "tools/call", params={"name": "hold"}))
        try:
            await asyncio.wait_for(entered.wait(), 5)
            response = await rpc(client, "tools/list")
            assert response.status_code == 503, response.text
            assert response.json()["error"]["code"] == "TRANSPORT_OVERLOADED"
        finally:
            release.set()
            response = await first
        assert response.status_code == 200, response.text
        assert response.json()["result"]["structuredContent"] == {"released": True}


@pytest.mark.parametrize("method", ["initialize", "notifications/initialized"])
async def test_legacy_requests_rejected_without_a_session(method):
    async with endpoint() as fixture:
        _, _, client, entered, _ = fixture
        response = await rpc(client, method, protocol=LEGACY)
        assert response.status_code == 400, response.text
        error = response.json()["error"]
        assert error["code"] == -32022
        assert error["data"] == {"supported": [MODERN], "requested": LEGACY}
        assert "Upgrade" in error["message"]
        assert "mcp-session-id" not in response.headers
        assert not entered.is_set()


@pytest.mark.parametrize("method", ["GET", "DELETE"])
@pytest.mark.parametrize(
    "headers", [{}, {"mcp-protocol-version": LEGACY}, {"mcp-protocol-version": MODERN}]
)
async def test_no_legacy_stream_or_session_delete(method, headers):
    async with endpoint() as fixture:
        _, _, client, entered, _ = fixture
        response = await client.request(method, "/mcp", headers={"mcp-protocol-version": MODERN})
        assert response.status_code == 405, response.text
        assert not entered.is_set()


async def test_subscription_does_not_consume_regular_request_capacity():
    # ASGITransport buffers SSE until completion, so use a bounded public ASGI
    # endpoint for the admission test below rather than waiting for an infinite stream.
    from godot_ai.transport.security import BoundedHTTPMiddleware

    entered, release = asyncio.Event(), asyncio.Event()

    async def endpoint(scope, receive, send):
        if dict(scope["headers"]).get(b"mcp-method") == b"subscriptions/listen":
            entered.set()
            await release.wait()
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    app = BoundedHTTPMiddleware(endpoint, max_concurrency=1)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1"
    ) as http:
        subscription = asyncio.create_task(
            http.post(
                "/mcp",
                headers={"mcp-protocol-version": MODERN, "mcp-method": "subscriptions/listen"},
            )
        )
        try:
            await asyncio.wait_for(entered.wait(), 2)
            response = await http.post(
                "/mcp", headers={"mcp-protocol-version": MODERN, "mcp-method": "tools/list"}
            )
            assert response.status_code == 204
            overflow = await http.post(
                "/mcp",
                headers={"mcp-protocol-version": MODERN, "mcp-method": "subscriptions/listen"},
            )
            assert overflow.status_code == 503
        finally:
            release.set()
            await subscription


async def test_real_tcp_rejects_conflicting_headers_before_tool_execution():
    server = GodotAIFastMCP("tcp-protocol-boundary")
    server._transport_capabilities = SimpleNamespace(http=CAPABILITY)
    calls = []

    @server.tool
    def mutate() -> dict:
        calls.append("mutate")
        return {"done": True}

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    app = server.http_app(json_response=True)
    app.app.app.max_body_bytes = 1024
    runner = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
    task = asyncio.create_task(runner.serve(sockets=[sock]))
    try:
        async with asyncio.timeout(5):
            while not runner.started:
                await asyncio.sleep(0.01)
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as client:
            base = [
                ("authorization", f"Bearer {CAPABILITY}"),
                ("accept", "application/json, text/event-stream"),
                ("mcp-protocol-version", MODERN),
                ("mcp-method", "tools/call"),
                ("mcp-name", "mutate"),
            ]
            body = {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {
                    "name": "mutate",
                    "_meta": {
                        "io.modelcontextprotocol/protocolVersion": MODERN,
                        "io.modelcontextprotocol/clientCapabilities": {},
                    },
                },
            }
            for extra in [
                [("mcp-protocol-version", MODERN)],
                [("Mcp-Method", "tools/list")],
                [("Mcp-Name", "mutate")],
                [("authorization", "Bearer wrong")],
            ]:
                response = await client.post("/mcp", headers=base + extra, json=body)
                assert response.status_code in (400, 401), response.text
                assert calls == []
            for rejected_headers in (
                [(k, LEGACY if k == "mcp-protocol-version" else v) for k, v in base],
                [(k, "wrong" if k == "mcp-name" else v) for k, v in base],
                [(k, "tools/list" if k == "mcp-method" else v) for k, v in base],
            ):
                response = await client.post("/mcp", headers=rejected_headers, json=body)
                assert response.status_code == 400, response.text
                assert calls == []
            oversized = {
                **body,
                "params": {**body["params"], "arguments": {"large": "x" * 2048}},
            }
            response = await client.post("/mcp", headers=base, json=oversized)
            assert response.status_code == 413, response.text
            assert calls == []
            response = await client.post("/mcp", headers=base, json=body)
            assert response.status_code == 200, response.text
            assert response.json()["result"]["structuredContent"] == {"done": True}
            assert calls == ["mutate"]
    finally:
        runner.should_exit = True
        await asyncio.wait_for(task, 5)
        sock.close()


async def test_obsolete_session_headers_do_not_create_protocol_state():
    async with endpoint() as fixture:
        _, _, client, _, _ = fixture
        for session in ("invented", "other-client"):
            response = await rpc(
                client,
                "tools/call",
                params={"name": "echo", "arguments": {"value": session}},
                headers={"mcp-session-id": session, "last-event-id": "stale"},
            )
            assert response.status_code == 200, response.text
            assert response.json()["result"]["structuredContent"] == {"value": session}
            assert "mcp-session-id" not in response.headers


async def test_attach_cannot_fall_back_to_a_legacy_only_http_endpoint():
    from godot_ai.attach.proxy import create_attach_proxy

    seen = []

    async def legacy_only(scope, receive, send):
        body = bytearray()
        while True:
            message = await receive()
            body.extend(message.get("body", b""))
            if not message.get("more_body", False):
                break
        request = json.loads(body)
        seen.append((dict(scope["headers"])[b"mcp-protocol-version"], request["method"]))
        response = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": request["id"],
                "error": {
                    "code": -32022,
                    "message": "Only legacy supported",
                    "data": {"supported": [LEGACY], "requested": MODERN},
                },
            }
        ).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 400,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send({"type": "http.response.body", "body": response})

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    runner = uvicorn.Server(
        uvicorn.Config(legacy_only, lifespan="off", log_level="error", access_log=False)
    )
    task = asyncio.create_task(runner.serve(sockets=[sock]))

    async def ready():
        return SimpleNamespace(instance_id="legacy-only")

    try:
        async with asyncio.timeout(5):
            while not runner.started:
                await asyncio.sleep(0.01)
        proxy = create_attach_proxy(
            f"http://127.0.0.1:{port}/mcp", ready, ready, lambda: CAPABILITY
        )
        async with Client(proxy, mode=MODERN, timeout=5) as client:
            with pytest.raises(Exception, match="Only legacy supported") as rejected:
                await client.list_tools()
            assert rejected.value.code == -32022
            assert rejected.value.data == {"supported": [LEGACY], "requested": MODERN}
        assert seen == [(MODERN.encode(), "tools/list")]
    finally:
        runner.should_exit = True
        await asyncio.wait_for(task, 5)
        sock.close()


async def test_custom_http_path_cannot_bypass_version_gate():
    server = GodotAIFastMCP("alternate-path")
    server._transport_capabilities = SimpleNamespace(http=CAPABILITY)
    app = server.http_app(path="/alternate")
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1"
        ) as client:
            response = await client.post(
                "/alternate",
                headers={
                    "authorization": f"Bearer {CAPABILITY}",
                    "mcp-protocol-version": LEGACY,
                    "accept": "application/json, text/event-stream",
                },
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            )
            assert response.status_code == 400
            assert response.json()["error"]["code"] == -32022
