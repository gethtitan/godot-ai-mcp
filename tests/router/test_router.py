import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

# Exercise the same standalone modules loaded by the installed stdio entry point.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plugin/addons/godot_ai_router"))

from editors import Editor, select_session
from project_hub import ProjectHub
from router import Router, catalog, result
from workspaces import Lease, Pool, RoutingError, caller


def session(path, sid="S1", pid=123):
    return {
        "project_path": path.as_posix() + "/",
        "session_id": sid,
        "editor_pid": pid,
        "readiness": "ready",
    }


class SafetyTests(unittest.TestCase):
    def test_git_fast_path_checks_reflog_and_detach(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            common = root / ".git"
            (common / "logs").mkdir(parents=True)
            (root / "project.godot").touch()
            head = common / "HEAD"
            head.write_text("ref: refs/heads/main\n")
            log = common / "logs" / "HEAD"
            log.write_text("old\tcheckout: moving from HEAD to main\n")
            info = "\n".join(map(str, (root, common, common, "main")))
            with patch(
                "workspaces.git",
                side_effect=[str(common), info, info, info.removesuffix("main") + "HEAD"],
            ) as git:
                pool = Pool(root)
                lease = pool.current("main")
                with log.open("a") as f:
                    f.write("next\tcommit: normal edit\n")
                self.assertEqual(pool.current("main"), lease)
                self.assertEqual(git.call_count, 2)
                with log.open("a") as f:
                    f.write("again\tcheckout: moving from HEAD to main\n")
                self.assertNotEqual(pool.current("main"), lease)
                head.write_text("abc123\n")
                with self.assertRaisesRegex(RoutingError, "detached"):
                    pool.current("main")

    def test_never_use_parent_session_or_turn(self):
        for meta in (
            {},
            {"sessionId": "parent"},
            {"threadId": "a", "x-codex-turn-metadata": {"thread_id": "b"}},
        ):
            with self.assertRaises(RoutingError):
                caller(meta)
        self.assertEqual(caller({"x-codex-turn-metadata": {"thread_id": "a"}}), "a")

    def test_opencode_session_is_distinct_and_unambiguous(self):
        key = "ai.opencode/sessionID"
        self.assertEqual(caller({key: "alpha", "progressToken": 1}), "opencode:alpha")
        self.assertNotEqual(caller({key: "alpha"}), caller({"threadId": "alpha"}))
        for meta in (
            {key: None}, {key: " "}, {key: 1}, {"threadId": "opencode:alpha"},
            {key: "alpha", "threadId": "alpha"},
            {key: "alpha", "x-codex-turn-metadata": {"thread_id": "alpha"}},
            {"x-codex-turn-metadata": "invalid"},
        ):
            with self.subTest(meta=meta), self.assertRaises(RoutingError):
                caller(meta)

    def test_exact_path_only(self):
        path = Path.cwd()
        other = dict(session(path.parent), is_active=True)
        self.assertIsNone(select_session([other], path))
        self.assertEqual(select_session([session(path), other], path)["editor_pid"], 123)
        with self.assertRaises(RoutingError):
            select_session([session(path), session(path)], path)

    def test_catalog_hides_global_switch_and_unknown_unscoped_tools(self):
        def tool(name, fields):
            return {"name": name, "inputSchema": {"properties": fields}}

        visible = catalog(
            [
                tool("session_activate", {"session_id": {}}),
                tool("future", {}),
                tool("test_run", {"suite": {}, "session_id": {}}),
            ]
        )
        self.assertEqual([t["name"] for t in visible], ["test_run"])
        self.assertEqual(visible[0]["inputSchema"]["properties"], {"suite": {}})


class RoutingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        common = Path(temp.name).resolve() / "game" / ".git"
        common.mkdir(parents=True)
        with patch("workspaces.git", return_value=str(common)):
            self.pool = Pool(common.parent)
        self.generation = "claim1"
        self.pool.current = lambda name: Lease(name, "feature", self.generation)
        self.pool._slots = {n: common.parent.parent / n for n in ("slot-01", "slot-02")}
        self.pool._stamp = self.pool._pool_stamp()
        self.pool.discover = Mock()
        self.a = self.pool.path("slot-01")
        self.b = self.pool.path("slot-02")
        self.sessions = [session(self.a), dict(session(self.b, "S2", 456), is_active=True)]
        self.sent = []
        self.lists = 0

        async def call(name, args, meta=None):
            if name == "session_manage":
                self.lists += 1
                return result({"sessions": self.sessions})
            self.sent.append((name, args))
            return result({"ok": True})

        async def request(method, params):
            return {"tools": [
                {"name": name, "inputSchema": {"properties": {"session_id": {}}}}
                for name in self.router.allowed
            ]}

        self.router = Router(self.pool, Mock(call=call, request=request))
        self.router.cache.REFRESH = 60  # Only the timer test depends on wall time.
        self.addAsyncCleanup(self.router.cache.close)
        self.router.allowed = {"test_run", "test_manage", "session_manage", "editor_manage"}

    def request(self, thread, name, **args):
        return self.router.handle(
            "tools/call",
            {"name": name, "arguments": args, "_meta": {"threadId": thread, "sessionId": "parent"}},
        )

    async def bind(self, thread="a", slot="slot-01"):
        response = await self.request(thread, "workspace_bind", workspace=slot)
        self.assertFalse(response["isError"], response)

    async def test_project_hub_two_main_worktrees(self):
        registry = self.a.parent / "registry.json"
        registry.write_text(json.dumps({"A": str(self.a), "B": str(self.b)}), encoding="utf8")
        hub = ProjectHub(registry, self.router.upstream)
        self.addAsyncCleanup(hub.close)
        hub.catalog.allowed = self.router.allowed
        for root in (self.a, self.b):
            root.mkdir()
            (root / "project.godot").touch()
            (root / ".git").mkdir()
            with patch("workspaces.git", return_value=str(root / ".git")):
                router = hub.get_router(root)
                router.pool.current = self.pool.current

        async def call(name, **args):
            return await hub.handle("tools/call", {"name": name, "arguments": args})

        self.assertTrue(
            (await call("workspace_bind", project=str(self.a), workspace="main"))["isError"]
        )
        self.assertTrue((await call("test_run"))["isError"])
        first, second = await asyncio.gather(
            *(call("workspace_bind", project=alias, workspace="main") for alias in ("A", "B"))
        )
        a, b = [x["structuredContent"]["binding_id"] for x in (first, second)]
        self.assertNotEqual(a, b)
        await call("test_run", binding_id=a, suite="A")
        await call("test_run", binding_id=b, suite="B")
        self.assertEqual(
            [args for _, args in self.sent],
            [{"session_id": "S1", "suite": "A"}, {"session_id": "S2", "suite": "B"}],
        )
        registry.write_text(json.dumps({"A": str(self.b)}), encoding="utf8")
        self.assertTrue((await call("test_run", binding_id=a))["isError"])
        self.assertTrue((await call("test_run", binding_id=b))["isError"])
        self.assertFalse((await call("workspace_release", binding_id=a))["isError"])
        self.assertTrue((await call("workspace_status", binding_id=a))["isError"])
        await hub.close()
        self.assertFalse(hub.bindings)

    async def test_hub_schema_is_separate_from_codex(self):
        self.router.upstream.request = AsyncMock(return_value={"tools": []})
        hub = ProjectHub(self.a, self.router.upstream)
        page = await hub.handle("tools/list", {})
        schemas = {t["name"]: t["inputSchema"] for t in page["tools"]}
        self.assertIn("workspace_projects", schemas)
        self.assertEqual(schemas["workspace_bind"]["required"], ["workspace", "project"])
        self.assertEqual(schemas["workspace_release"]["required"], ["binding_id"])
        codex = await self.router.handle("tools/list", {})
        self.assertEqual(codex["tools"][0]["inputSchema"]["required"], ["workspace"])

    async def test_independent_bindings_and_followup(self):
        await asyncio.gather(self.bind(), self.bind("b", "slot-02"))
        await self.request("a", "test_run", suite="A")
        await self.request("b", "test_run", suite="B")
        await self.request("a", "test_manage", op="results_get")
        self.assertEqual([a["session_id"] for _, a in self.sent], ["S1", "S2", "S1"])
        self.assertTrue((await self.request("parent", "test_run"))["isError"])

    async def test_no_override_and_no_activation(self):
        await self.bind()
        for name, args in [
            ("session_activate", {}),
            ("test_run", {"session_id": "S2"}),
            ("workspace_bind", {"workspace": "slot-02"}),
            ("editor_manage", {"op": "quit"}),
        ]:
            self.assertTrue((await self.request("a", name, **args))["isError"])
        self.assertFalse(self.sent)

    async def test_reject_unknown_slot(self):
        for slot in ("../slot-01", "slot-1", "slot-01/sub", "archive"):
            self.assertTrue((await self.request("a", "workspace_bind", workspace=slot))["isError"])

    async def test_reassignment_to_same_branch_revokes_lease(self):
        await self.bind()
        self.generation = "claim2"
        self.assertTrue((await self.request("a", "test_run"))["isError"])
        self.assertIsNone(self.pool.lookup("a"))
        self.assertFalse(self.sent)

    async def test_editor_reconnected(self):
        await self.bind()
        self.sessions[0] = session(self.a, "replacement", 789)
        await self.request("a", "test_run")
        self.assertEqual(self.sent[0][1]["session_id"], "replacement")

    async def test_no_replay_after_lost_response(self):
        await self.bind()
        self.router.upstream.call = AsyncMock(
            side_effect=[result({"sessions": self.sessions}), TimeoutError()]
        )
        self.assertTrue((await self.request("a", "test_run"))["isError"])
        self.assertEqual(self.router.upstream.call.await_count, 2)

    async def test_last_release_only(self):
        await self.bind()
        await self.bind("b")
        with patch.object(Editor, "stop", new_callable=AsyncMock, return_value=True) as stop:
            await self.request("a", "workspace_release")
            stop.assert_not_awaited()
            await self.request("b", "workspace_release")
            stop.assert_awaited_once()
        self.assertTrue((await self.request("a", "test_run"))["isError"])

    async def test_external_editor_not_closed(self):
        await self.bind()
        self.assertTrue((await self.request("a", "workspace_restart"))["isError"])
        self.assertFalse(
            (await self.request("a", "workspace_release"))["structuredContent"]["stopped"]
        )
        self.assertFalse(self.sent)

    async def test_parallel_start_once(self):
        self.sessions.clear()

        def launch(editor):
            self.sessions.append(session(self.a))
            return Mock(pid=123, poll=lambda: None)

        with (
            patch("editors.external_editor", return_value=False),
            patch.object(Editor, "launch", autospec=True, side_effect=launch) as start,
        ):
            await asyncio.gather(self.bind("a"), self.bind("b"))
            start.assert_called_once()

    async def test_duplicate_sessions_not_routed(self):
        await self.bind()
        self.sessions.append(session(self.a, "duplicate"))
        self.assertTrue((await self.request("a", "test_run"))["isError"])
        self.assertFalse(self.sent)

    async def test_release_waits_for_import_and_verifies_owner(self):
        editor = Editor(self.pool, "slot-01", self.router.upstream.call)
        editor.owned_pid = Mock(side_effect=[123, 123, 123, None])
        editor.find = AsyncMock(
            side_effect=[dict(session(self.a), readiness="importing"), session(self.a), None]
        )
        with patch("editors.asyncio.sleep", new_callable=AsyncMock):
            self.assertTrue(await editor.stop())
        self.assertEqual(
            self.sent, [("editor_manage", {"op": "quit", "params": {}, "session_id": "S1"})]
        )

    async def test_do_not_stop_another_pid(self):
        editor = Editor(self.pool, "slot-01", self.router.upstream.call)
        editor.owned_pid = Mock(return_value=999)
        with self.assertRaises(RoutingError):
            await editor.stop()
        self.assertFalse(self.sent)

    def managed(self):
        owner = patch.object(
            Editor,
            "owned_pid",
            autospec=True,
            side_effect=lambda editor: 123 if editor.root == self.a else 456,
        )
        owner.start()
        self.addCleanup(owner.stop)
        self.now = 0.0
        self.router.cache.clock = lambda: self.now
        return self.router.cache

    async def test_no_scene_can_open_first_scene_and_release(self):
        self.managed()
        self.sessions[0]["readiness"] = "no_scene"
        self.router.allowed.add("scene_open")
        with patch("editors.asyncio.sleep", side_effect=AssertionError("unexpected wait")):
            bound = await self.request("a", "workspace_bind", workspace="slot-01")
            self.assertEqual(bound["structuredContent"]["readiness"], "no_scene")
            await self.request("a", "scene_open", path="res://main.tscn")
            self.assertEqual(self.sent[-1][1]["session_id"], "S1")
        editor = Editor(self.pool, "slot-01", self.router.upstream.call)
        editor.owned_pid = Mock(side_effect=[123, 123, None])
        editor.find = AsyncMock(side_effect=[self.sessions[0], None])
        with patch("editors.asyncio.sleep", new_callable=AsyncMock):
            self.assertTrue(await editor.stop())
        self.assertEqual(self.sent[-1][1]["op"], "quit")

    async def test_bind_while_playing_and_forward_to_matching_session(self):
        self.sessions[0]["readiness"] = "playing"
        self.router.allowed.update({"editor_screenshot", "game_manage", "project_manage"})
        with patch("editors.asyncio.sleep", side_effect=AssertionError("unexpected wait")):
            bound = await self.request("a", "workspace_bind", workspace="slot-01")
            self.assertEqual(bound["structuredContent"]["readiness"], "playing")
            for name, args in [
                ("editor_manage", {"op": "state"}),
                ("editor_screenshot", {"source": "game"}),
                ("game_manage", {"op": "debug_status"}),
                ("project_manage", {"op": "stop"}),
            ]:
                response = await self.request("a", name, **args)
                self.assertFalse(response["isError"])
                self.assertEqual(self.sent[-1], (name, dict(args, session_id="S1")))
            released = await self.request("a", "workspace_release")
            self.assertFalse(released["structuredContent"]["stopped"])
            self.assertEqual(len(self.sent), 4)

    async def test_refresh_tracks_play_transitions_but_not_importing(self):
        cache = self.managed()
        await self.bind()
        for state in ("playing", "ready", "playing"):
            self.sessions[0] = dict(self.sessions[0], readiness=state)
            await cache.refresh()
            self.assertEqual(cache.entries["slot-01"].session["readiness"], state)
        self.sessions[0] = dict(self.sessions[0], readiness="importing")
        await cache.refresh()
        self.assertFalse(cache.entries)

    async def test_stop_managed_game_once_before_editor_quit(self):
        editor = Editor(self.pool, "slot-01", self.router.upstream.call)
        playing = dict(session(self.a), readiness="playing")
        editor.owned_pid = Mock(side_effect=[123, 123, 123, 123, None])
        editor.find = AsyncMock(side_effect=[playing, playing, session(self.a), None])
        with patch("editors.asyncio.sleep", new_callable=AsyncMock):
            self.assertTrue(await editor.stop())
        self.assertEqual(self.sent, [
            ("project_manage", {"op": "stop", "session_id": "S1"}),
            ("editor_manage", {"op": "quit", "params": {}, "session_id": "S1"}),
        ])

    async def test_refused_game_stop_keeps_binding_and_never_quits(self):
        self.managed()
        await self.bind()
        self.sessions[0]["readiness"] = "playing"
        self.router.upstream.call = AsyncMock(side_effect=[
            result({"sessions": self.sessions}), result({"error": "refused"}, True)
        ])
        response = await self.request("a", "workspace_release")
        self.assertTrue(response["isError"])
        self.assertIsNotNone(self.pool.lookup("a"))
        self.assertEqual(self.router.upstream.call.await_count, 2)

    async def test_managed_hit_and_one_background_query_for_two_slots(self):
        cache = self.managed()
        await self.bind()
        await self.bind("b", "slot-02")
        self.now = 2
        await cache.refresh()
        self.now = 4
        await self.request("a", "test_run")
        await self.request("b", "test_run")
        self.assertEqual(self.lists, 3)
        self.assertEqual([args["session_id"] for _, args in self.sent], ["S1", "S2"])
        self.now += cache.IDLE
        await cache.refresh()
        self.assertFalse(cache.entries)
        self.assertEqual(self.lists, 3)

    async def test_real_timer_refreshes_and_exits(self):
        cache = self.managed()
        cache.REFRESH = 0.01
        await self.bind()
        self.sessions.clear()
        await asyncio.wait_for(cache.task, 1)
        self.assertFalse(cache.entries)
        self.assertEqual(self.lists, 2)
        self.assertFalse(self.sent)

    async def test_expired_or_dead_pid_must_resolve_again(self):
        cache = self.managed()
        await self.bind()
        self.now += cache.MAX_AGE
        self.sessions[0] = session(self.a, "new")
        await self.request("a", "test_run")
        self.sessions[0] = session(self.a, "replacement", 789)
        with patch.object(Editor, "owned_pid", return_value=None):
            await self.request("a", "test_run")
        self.assertEqual([args["session_id"] for _, args in self.sent], ["new", "replacement"])
        self.assertFalse(cache.entries)

    async def test_stale_refresh_cannot_resurrect_released_slot(self):
        cache = self.managed()
        await self.bind()
        event = asyncio.Event()

        async def delayed(*args):
            event.set()
            await proceed.wait()
            return result({"sessions": self.sessions})

        proceed = asyncio.Event()
        self.router.upstream.call = delayed
        pending = asyncio.create_task(cache.refresh())
        await event.wait()
        with patch.object(Editor, "stop", new_callable=AsyncMock, return_value=True):
            await self.request("a", "workspace_release")
        proceed.set()
        await pending
        self.assertFalse(cache.entries)

    async def test_refresh_conflict_and_failed_lookup_drop_cache(self):
        cache = self.managed()
        await self.bind()
        self.sessions.append(session(self.a, "duplicate"))
        await cache.refresh()
        self.assertTrue((await self.request("a", "test_run"))["isError"])
        self.assertFalse(self.sent)
        self.sessions.pop()
        await self.bind()
        self.router.upstream.call = AsyncMock(side_effect=TimeoutError())
        await cache.refresh()
        self.assertFalse(cache.entries)

    async def test_cached_command_failure_is_never_replayed(self):
        cache = self.managed()
        await self.bind()
        self.router.upstream.call = AsyncMock(return_value=result({"error": "session gone"}, True))
        self.assertTrue((await self.request("a", "test_run"))["isError"])
        self.router.upstream.call.assert_awaited_once()
        self.assertFalse(cache.entries)

    async def test_cached_session_cannot_outlive_reassignment(self):
        cache = self.managed()
        await self.bind()
        self.generation = "claim2"
        self.assertTrue((await self.request("a", "test_run"))["isError"])
        self.assertFalse(cache.entries)
        self.assertFalse(self.sent)

    async def test_importing_editor_rechecked_without_one_second_delay(self):
        editor = Editor(self.pool, "slot-01", self.router.upstream.call)
        editor.find = AsyncMock(
            side_effect=[dict(session(self.a), readiness="importing"), session(self.a)]
        )
        with patch("editors.asyncio.sleep", new_callable=AsyncMock) as sleep:
            await editor.ensure(auto_start=True)
            sleep.assert_awaited_once_with(0.06)
