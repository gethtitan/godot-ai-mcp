"""Result fidelity through the public stdio transport boundary."""

import asyncio
import importlib.util
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROUTER = Path(__file__).resolve().parents[2] / "plugin/addons/godot_ai_router"
sys.path.insert(0, str(ROUTER))

import transport  # noqa: E402
from transport import Attach, ProtocolError  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "enhanced"))
from protocol import Client  # noqa: E402


class ResultIntegrityTests(unittest.IsolatedAsyncioTestCase):
    async def test_request_and_listen_share_metadata_and_validate_terminal_results(self):
        backend = """
import json, sys
for line in sys.stdin:
    msg = json.loads(line)
    if "id" not in msg:
        continue
    result = {"meta": msg["params"]["_meta"]}
    if not msg["params"].get("invalid"):
        result["resultType"] = "complete"
    print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}), flush=True)
"""
        client = Attach([sys.executable, "-u", "-c", backend])
        await client.start()
        try:
            meta = {
                transport.VERSION_KEY: "stale",
                transport.CAPABILITIES_KEY: {"x": {}},
                "trace": "probe",
            }
            params = {"_meta": meta.copy()}
            expected = {
                transport.VERSION_KEY: "2026-07-28",
                transport.CAPABILITIES_KEY: {},
                "trace": "probe",
            }
            self.assertEqual((await client.request("ping", params, 5))["meta"], expected)
            async with asyncio.timeout(5):
                messages = [msg async for msg in client.listen(params)]
            self.assertEqual([msg["result"]["meta"] for msg in messages], [expected])
            self.assertEqual(params, {"_meta": meta})
            with patch.object(transport, "record") as record:
                with self.assertRaisesRegex(transport.RoutingError, "resultType"):
                    await client.request("ping", {"invalid": True}, 5)
                record.assert_not_called()
            async with asyncio.timeout(5):
                with self.assertRaisesRegex(transport.RoutingError, "resultType"):
                    await anext(client.listen({"invalid": True}))
        finally:
            await client.close()

    async def test_router_and_hub_reject_invalid_catalog_before_reporting_success(self):
        backend = """
import json, sys
for line in sys.stdin:
    request = json.loads(line)
    result = {"tools": []}
    if "cursor" in request["params"]:
        result["resultType"] = request["params"]["cursor"]
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
"""
        for entry in ("router", "project_hub"):
            relay = f"""
import asyncio, sys
sys.path.insert(0, {str(ROUTER)!r})
from {entry} import {"Router" if entry == "router" else "ProjectHub"} as Entry
from transport import Attach, serve
async def run():
    upstream = Attach([sys.executable, "-u", "-c", {backend!r}])
    await upstream.start()
    try:
        await serve(Entry(None, upstream).handle)
    finally:
        await upstream.close()
asyncio.run(run())
"""
            client = Attach([sys.executable, "-u", "-c", relay])
            await client.start()
            try:
                for params in ({}, {"cursor": "unknown"}):
                    with self.subTest(entry=entry, params=params):
                        with self.assertRaises(ProtocolError) as caught:
                            await client.request("tools/list", params, 5)
                        self.assertEqual(caught.exception.error["code"], -32603)
                        self.assertIn("resultType", caught.exception.error["message"])
                page = await client.request("tools/list", {"cursor": "complete"}, 5)
                self.assertEqual(page, {"resultType": "complete", "tools": []})
            finally:
                await client.close()

    async def test_cancel_before_first_task_step_releases_request_id(self):
        # Queue both lines before the event loop can schedule the handler.
        incoming = asyncio.Queue()
        meta = {transport.VERSION_KEY: transport.VERSION, transport.CAPABILITIES_KEY: {}}
        request = json.dumps(
            {"jsonrpc": "2.0", "method": "ping", "id": 7, "params": {"_meta": meta}}
        )
        incoming.put_nowait(request)
        incoming.put_nowait(
            json.dumps(
                {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 7}}
            )
        )
        replies = []

        async def handle(method, params):
            return {"resultType": "complete"}

        def receive(message):
            replies.append(message)
            incoming.put_nowait(None)

        with (
            patch.object(transport.threading, "Thread"),
            patch.object(transport.asyncio, "Queue", return_value=incoming),
            patch.object(transport, "emit", receive),
        ):
            server = asyncio.create_task(transport.serve(handle))
            for _ in range(3):  # dispatch, cancellation, completion callback
                await asyncio.sleep(0)
            self.assertEqual(replies, [])
            incoming.put_nowait(request)
            await asyncio.wait_for(server, 2)
        self.assertEqual(
            replies, [{"jsonrpc": "2.0", "id": 7, "result": {"resultType": "complete"}}]
        )

    async def test_tool_result_must_declare_the_modern_complete_type(self):
        backend = """
import json, sys
for line in sys.stdin:
    request = json.loads(line)
    print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': {
        'content': [], 'structuredContent': {'value': 1}, 'isError': False
    }}), flush=True)
"""
        client = Client(SimpleNamespace(backend=[sys.executable, "-u", "-c", backend]), "direct")
        await client.conn.start()
        try:
            with self.assertRaisesRegex(transport.RoutingError, "resultType"):
                await client.call("probe")
        finally:
            await client.conn.close()

    @unittest.skipUnless(
        importlib.util.find_spec("PIL"), "Requires the live lab's Pillow dependency"
    )
    async def test_screenshot_requires_a_decodable_image_not_only_a_png_prefix(self):
        backend = """
import json, sys
for line in sys.stdin:
    request = json.loads(line)
    print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': {
        'resultType': 'complete', 'content': [
            {'type': 'image', 'mimeType': 'image/png', 'data': 'iVBORw0KGgo='}
        ], 'isError': False
    }}), flush=True)
"""
        client = Client(SimpleNamespace(backend=[sys.executable, "-u", "-c", backend]), "direct")
        await client.conn.start()
        try:
            with self.assertRaisesRegex(AssertionError, "decode"):
                await client.call("editor_screenshot", source="game")
        finally:
            await client.conn.close()

    async def test_protocol_error_retains_code_message_and_data_across_stdio(self):
        backend = """
import json, sys
for line in sys.stdin:
    request = json.loads(line)
    print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'error': {
        'code': -32602, 'message': 'Invalid tool arguments',
        'data': {'parameter': 'nested', 'values': [False, None, '错误']}
    }}), flush=True)
"""
        # Two actual stdio hops: caller -> relay -> recording external service.
        relay = (
            "import asyncio, sys\n"
            f"sys.path.insert(0, {str(ROUTER)!r})\n"
            "from transport import Attach, serve\n"
            "async def main():\n"
            f"    upstream = Attach([sys.executable, '-u', '-c', {backend!r}])\n"
            "    await upstream.start()\n"
            "    try:\n"
            "        await serve(upstream.request)\n"
            "    finally:\n"
            "        await upstream.close()\n"
            "asyncio.run(main())\n"
        )
        client = Attach([sys.executable, "-u", "-c", relay])
        await client.start()
        try:
            with self.assertRaises(ProtocolError) as caught:
                await client.request("tools/call", {"name": "probe", "arguments": {}})
            self.assertEqual(caught.exception.error, {
                "code": -32602,
                "message": "Invalid tool arguments",
                "data": {"parameter": "nested", "values": [False, None, "错误"]},
            })
        finally:
            await client.close()
