"""Caller-visible catalog behavior, independent of listing history."""

import asyncio
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plugin/addons/godot_ai_router"))
from router import Router


def tool(name):
    return {
        "name": name,
        "inputSchema": {"type": "object", "properties": {"session_id": {"type": "string"}}},
    }


class Backend:
    def __init__(self):
        self.tools = [tool("first"), tool("session_manage")]
        self.calls = []

    async def request(self, method, params):
        offset = int(params.get("cursor", 0))
        return {
            "tools": copy.deepcopy(self.tools[offset : offset + 1]),
            **({"nextCursor": str(offset + 1)} if offset + 1 < len(self.tools) else {}),
        }

    async def call(self, name, args, meta=None):
        self.calls.append(name)
        return {"content": [], "structuredContent": {"sessions": []}}


class CatalogTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovery_provides_explicit_private_cache_contract(self):
        response = await Router(None, Backend()).handle("server/discover", {})
        self.assertEqual(response["ttlMs"], 0)
        self.assertEqual(response["cacheScope"], "private")
        self.assertEqual(response["supportedVersions"], ["2026-07-28"])

    async def test_direct_and_partial_list_calls_do_not_require_catalog_history(self):
        for partial in (False, True):
            upstream = Backend()
            router = Router(None, upstream)
            if partial:
                await router.handle("tools/list", {})
            response = await router.handle(
                "tools/call", {"name": "session_manage", "arguments": {"op": "list"}}
            )
            self.assertFalse(response.get("isError", False), response)
            self.assertEqual(upstream.calls, ["session_manage"])

    async def test_removed_and_unscoped_tools_are_never_forwarded(self):
        upstream = Backend()
        router = Router(None, upstream)
        await router.handle("tools/list", {"cursor": "1"})
        upstream.tools = [tool("first"), {"name": "unsafe", "inputSchema": {"properties": {}}}]
        for name in ("session_manage", "unsafe", "session_activate"):
            response = await router.handle(
                "tools/call", {"name": name, "arguments": {"op": "list"}}
            )
            self.assertTrue(response["isError"], response)
        self.assertEqual(upstream.calls, [])

    async def test_concurrent_listing_does_not_revoke_another_page(self):
        upstream = Backend()
        router = Router(None, upstream)
        await asyncio.gather(
            router.handle("tools/list", {"cursor": "1"}), router.handle("tools/list", {})
        )
        response = await router.handle(
            "tools/call", {"name": "session_manage", "arguments": {"op": "list"}}
        )
        self.assertFalse(response.get("isError", False), response)
