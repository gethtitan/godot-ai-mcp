"""Public Router discovery contract; real backend coverage lives in integration/."""

import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plugin/addons/godot_ai_router"))

from project_hub import INSTRUCTIONS, ProjectHub
from router import Router

META = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientCapabilities": {},
}


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_router_and_hub_discover_without_handshake(self):
        for entry in (Router(None, AsyncMock()), ProjectHub({}, AsyncMock())):
            response = await entry.handle("server/discover", {"_meta": META})
            self.assertEqual(response["resultType"], "complete")
            self.assertEqual(response["supportedVersions"], ["2026-07-28"])
            self.assertIn("workspace_bind", response["instructions"])
            if isinstance(entry, ProjectHub):
                self.assertEqual(response["instructions"], INSTRUCTIONS)

