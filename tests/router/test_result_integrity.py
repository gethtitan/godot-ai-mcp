"""Result fidelity through the public stdio transport boundary."""

import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROUTER = Path(__file__).resolve().parents[2] / "plugin/addons/godot_ai_router"
sys.path.insert(0, str(ROUTER))

from transport import Attach, ProtocolError  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "enhanced"))
from protocol import Client  # noqa: E402


class ResultIntegrityTests(unittest.IsolatedAsyncioTestCase):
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
            with self.assertRaisesRegex(AssertionError, "resultType"):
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
