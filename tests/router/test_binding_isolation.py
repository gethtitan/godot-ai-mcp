"""Exercise caller isolation through the public Router and ProjectHub tool boundary."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plugin/addons/godot_ai_router"))

from project_hub import ProjectHub
from router import Router, result
from workspaces import Pool


class SessionBackend:
    """Recorded editor-session shape, without launching or mutating an editor."""

    def __init__(self, root):
        self.root = root
        self.calls = []

    async def request(self, method, params):
        return {"tools": [
            {"name": name, "inputSchema": {"properties": {"session_id": {}}}}
            for name in ("editor_state", "session_manage")
        ]}

    async def call(self, name, args, meta=None):
        self.calls.append((name, args))
        if name == "session_manage":
            return result({"sessions": [{
                "project_path": str(self.root), "session_id": "isolated-editor",
                "editor_pid": 123, "readiness": "ready",
            }]})
        return result({"session_id": args["session_id"]})


class BindingIsolationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        subprocess.run(["git", "-C", str(self.root), "init", "-q", "-b", "main"], check=True)
        subprocess.run([
            "git", "-C", str(self.root), "-c", "user.name=Fixture",
            "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false",
            "commit", "--allow-empty", "-qm", "Fixture",
        ], check=True)
        (self.root / "project.godot").touch()
        self.backend = SessionBackend(self.root)
        self.router = Router(Pool(self.root), self.backend)
        self.router.allowed = {"editor_state"}
        self.addAsyncCleanup(self.router.cache.close)

    async def request(self, meta, name="workspace_bind", **args):
        return await self.router.handle("tools/call", {
            "name": name, "arguments": args, "_meta": meta,
        })

    async def test_conflicting_present_identity_never_selects_a_workspace(self):
        for meta in (
            {"threadId": "", "x-codex-turn-metadata": {"thread_id": "valid"}},
            {"threadId": "valid", "x-codex-turn-metadata": {"thread_id": None}},
            {"threadId": False, "x-codex-turn-metadata": {"thread_id": "valid"}},
        ):
            with self.subTest(meta=meta):
                response = await self.request(meta, workspace="main")
                self.assertTrue(response["isError"], response)
        self.assertEqual(self.backend.calls, [])

    async def test_codex_cannot_release_a_project_hub_lease(self):
        registry = self.root / "projects.json"
        registry.write_text(json.dumps({"game": str(self.root)}), encoding="utf8")
        hub = ProjectHub(registry, self.backend)
        self.addAsyncCleanup(hub.close)
        hub.catalog.allowed = {"editor_state"}
        bound = await hub.handle("tools/call", {"name": "workspace_bind", "arguments": {
            "project": "game", "workspace": "main",
        }})
        self.assertFalse(bound["isError"], bound)
        key = bound["structuredContent"]["binding_id"]
        forged = await self.request({"threadId": "hub:" + key}, "workspace_release")
        self.assertTrue(forged["isError"], forged)
        state = await hub.handle("tools/call", {"name": "editor_state", "arguments": {
            "binding_id": key,
        }})
        self.assertFalse(state["isError"], state)
        self.assertEqual(state["structuredContent"]["session_id"], "isolated-editor")


if __name__ == "__main__":
    unittest.main()
