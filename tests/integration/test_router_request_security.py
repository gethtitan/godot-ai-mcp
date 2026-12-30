"""Router stdio rejection must happen before dispatch."""

import asyncio
import json
import sys
from pathlib import Path

import pytest

ROUTER = Path(__file__).resolve().parents[2] / "plugin/addons/godot_ai_router"
VERSION_KEY = "io.modelcontextprotocol/protocolVersion"
CAPABILITIES_KEY = "io.modelcontextprotocol/clientCapabilities"


@pytest.mark.parametrize(
    "meta,code",
    [
        (None, -32602),
        ([], -32602),
        ({VERSION_KEY: "2026-07-28"}, -32602),
        ({VERSION_KEY: "2026-07-28", CAPABILITIES_KEY: []}, -32602),
        ({VERSION_KEY: "2025-11-25", CAPABILITIES_KEY: {}}, -32022),
    ],
)
async def test_invalid_request_never_dispatches(meta, code):
    script = (
        "import asyncio,sys; sys.path.insert(0, sys.argv[1]); from transport import serve\n"
        "async def handler(method, params):\n return {'dispatched': True}\n"
        "asyncio.run(serve(handler))"
    )
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        script,
        str(ROUTER),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
    )
    try:
        proc.stdin.write(
            (
                json.dumps(
                    {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"_meta": meta}}
                )
                + "\n"
            ).encode()
        )
        response = json.loads(await asyncio.wait_for(proc.stdout.readline(), 3))
        assert response["error"]["code"] == code, response
        assert "result" not in response
        if code == -32022:
            assert response["error"]["data"] == {
                "supported": ["2026-07-28"],
                "requested": "2025-11-25",
            }
    finally:
        proc.stdin.close()
        await asyncio.wait_for(proc.wait(), 3)
