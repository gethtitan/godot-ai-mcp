"""Progress and target-only cancellation across real stdio and HTTP boundaries."""

import asyncio
import contextlib
import subprocess
import sys
from pathlib import Path

import httpx2 as httpx
import pytest
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from tests.conftest import allocate_free_ports
from tests.integration.test_attach_bridge import _terminate_test_process, _wait_port_open


@pytest.fixture
async def progress_backend(tmp_path):
    port = allocate_free_ports(1)[0]
    script = Path(__file__).with_name("progress_server.py")
    with (tmp_path / "backend.log").open("wb") as log:
        process = subprocess.Popen([sys.executable, str(script), "backend", str(port)],
                                   stdout=log, stderr=log)
        try:
            await _wait_port_open(port)
            yield port, script
        finally:
            _terminate_test_process(process)


async def test_stdio_cancel_closes_only_target_http_stream_and_forwards_progress(progress_backend):
    port, script = progress_backend
    transport = StdioTransport(sys.executable, [str(script), "attach", str(port)])
    progress = []
    started = asyncio.Event()

    async def on_progress(value, total, message):
        progress.append((value, message))
        started.set()

    async with Client(transport, mode="2026-07-28", timeout=10) as client:
        target = asyncio.create_task(client.call_tool(
            "wait", {"label": "cancel-target", "seconds": 60}, progress_handler=on_progress))
        try:
            await asyncio.wait_for(started.wait(), 3)
            survivor = asyncio.create_task(client.call_tool(
                "wait", {"label": "survivor", "seconds": 0.3}))
            target.cancel()
            with pytest.raises(asyncio.CancelledError):
                await target
            assert (await survivor).data == {"label": "survivor"}
            async with asyncio.timeout(5):
                while True:
                    state = (await client.call_tool("status", {})).data
                    if "cancel-target" in state["cancelled"]:
                        break
                    await asyncio.sleep(0.05)
            assert state == {"active": [], "cancelled": ["cancel-target"],
                             "completed": ["survivor"]}
            assert progress == [(0, "cancel-target")]
        finally:
            target.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await target


async def test_closing_http_response_stream_cancels_only_that_request(progress_backend):
    port, _ = progress_backend
    url = f"http://127.0.0.1:{port}/mcp"
    headers = {"Accept": "application/json, text/event-stream",
               "MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/call",
               "Mcp-Name": "wait"}
    body = {"jsonrpc": "2.0", "id": "http-cancel", "method": "tools/call", "params": {
        "name": "wait", "arguments": {"label": "http-target", "seconds": 60},
        "_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
                  "io.modelcontextprotocol/clientCapabilities": {}, "progressToken": "http"},
    }}
    async with Client(url, mode="2026-07-28", timeout=10) as survivor:
        async with httpx.AsyncClient(timeout=10, trust_env=False) as raw:
            async with raw.stream("POST", url, headers=headers, json=body) as response:
                assert response.status_code == 200
                async for line in response.aiter_lines():
                    if line.startswith("data:") and "http-target" in line:
                        break
                else:
                    raise AssertionError("Expected progress on the original HTTP response stream")
                other = asyncio.create_task(survivor.call_tool(
                    "wait", {"label": "http-survivor", "seconds": 0.3}))
            # Exiting closes the sole POST stream; there is no cancel POST or DELETE.
            assert (await other).data == {"label": "http-survivor"}
            async with asyncio.timeout(5):
                while True:
                    state = (await survivor.call_tool("status", {})).data
                    if "http-target" in state["cancelled"]:
                        break
                    await asyncio.sleep(0.05)
            assert state == {"active": [], "cancelled": ["http-target"],
                             "completed": ["http-survivor"]}
