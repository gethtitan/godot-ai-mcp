"""Exercise cancellation through actual stdio processes, without private SDK hooks."""

import asyncio
import json
import sys
import unittest
from pathlib import Path


class ProgressTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.proc = await asyncio.create_subprocess_exec(
            sys.executable, "-u", str(Path(__file__).with_name("progress_peer.py")), "relay",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        )

    async def asyncTearDown(self):
        self.proc.stdin.close()
        try:
            await asyncio.wait_for(self.proc.wait(), 5)
        except TimeoutError:
            self.proc.kill()
            await self.proc.wait()

    def send(self, payload):
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", **payload}).encode() + b"\n")

    def call(self, key, label, seconds=0):
        self.send({"id": key, "method": "tools/call", "params": {
            "name": "wait", "arguments": {"label": label, "seconds": seconds},
            "_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
                      "io.modelcontextprotocol/clientCapabilities": {}, "progressToken": key},
        }})

    async def receive(self):
        line = await asyncio.wait_for(self.proc.stdout.readline(), 5)
        self.assertTrue(line, "stdio peer exited without a response")
        return json.loads(line)

    async def test_cancel_suppresses_queued_progress_and_keeps_other_requests_usable(self):
        self.call(1, "cancelled", 60)
        first = await self.receive()
        self.assertEqual(first["params"]["message"], "cancelled")
        self.send({"method": "notifications/cancelled", "params": {"requestId": 1}})
        self.call("1", "survivor")
        observed = []
        while True:
            msg = await self.receive()
            observed.append(msg)
            if msg.get("id") == "1":
                break
        self.assertEqual([m["params"]["message"] for m in observed if "method" in m],
                         ["survivor", "survivor"])
        self.assertEqual(observed[-1]["result"]["structuredContent"], {"label": "survivor"})
        self.assertEqual(observed[-1]["result"]["resultType"], "complete")

    async def test_invalid_cancel_id_does_not_cancel_integer_request(self):
        self.call(1, "integer", 0.1)
        await self.receive()
        self.send({"method": "notifications/cancelled", "params": {"requestId": True}})
        self.call("barrier", "barrier", 0.2)
        results = []
        while "barrier" not in results:
            msg = await self.receive()
            if "id" in msg:
                results.append(msg["id"])
        self.assertEqual(results, [1, "barrier"])

    async def test_duplicate_inflight_id_cannot_replace_cancel_target(self):
        self.call(7, "original", 60)
        await self.receive()
        self.call(7, "replacement")
        rejected = await self.receive()
        self.assertEqual(rejected.get("error", {}).get("code"), -32600)
        self.send({"method": "notifications/cancelled", "params": {"requestId": 7}})
        self.call(8, "barrier")
        messages = []
        while True:
            msg = await self.receive()
            messages.append(msg)
            if msg.get("id") == 8:
                break
        self.assertFalse(any(msg.get("id") == 7 for msg in messages))
        self.assertEqual([msg["params"]["message"] for msg in messages if "method" in msg],
                         ["barrier", "barrier"])

    async def test_completed_and_unknown_cancel_are_ignored_without_duplicate_terminal(self):
        self.call("done", "done")
        while (await self.receive()).get("id") != "done":
            pass
        for key in ("done", "unknown"):
            self.send({"method": "notifications/cancelled", "params": {"requestId": key}})
        self.call("next", "next")
        messages = [await self.receive(), await self.receive(), await self.receive()]
        self.assertEqual([m.get("id") for m in messages], [None, None, "next"])
        self.assertEqual(messages[-1]["result"]["structuredContent"], {"label": "next"})

    async def test_stdin_disconnect_cleans_waiters_without_a_terminal_response(self):
        self.call(4, "disconnect", 60)
        await self.receive()
        self.proc.stdin.close()
        await asyncio.wait_for(self.proc.wait(), 5)
        self.assertEqual(await self.proc.stdout.read(), b"")
        self.assertEqual(self.proc.returncode, 0)
