"""Repeatable minimal modern chain against a disposable Godot 4.8 project."""

import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugin/addons/godot_ai_router"))
sys.path.insert(0, str(ROOT / "tests/enhanced"))

from lab import Lab  # noqa: E402
from protocol import Client, check  # noqa: E402


async def main():
    os.environ["GODOT_AI_TEST_LOCAL_BACKEND"] = "1"
    lab = Lab()
    trace = lab.base / "protocol.jsonl"
    os.environ["GODOT_AI_PROTOCOL_TRACE"] = str(trace)
    report = {"completed": False, "cleanup_errors": [], "engine": lab.version}
    direct, router, hub = (Client(lab, kind) for kind in ("direct", "codex", "hub"))
    clients = [direct, router, hub]
    binding = None
    try:
        lab.prepare(lab.a, "ModernRoot", "2D")
        tests = lab.a / "tests"
        tests.mkdir()
        (tests / "test_modern_chain.gd").write_text(
            '@tool\nextends McpTestSuite\n\n'
            'func suite_name() -> String:\n\treturn "modern_chain"\n\n'
            'func test_live_scene() -> void:\n'
            '\tvar root := EditorInterface.get_edited_scene_root()\n'
            '\tassert_true(root != null, "Expected a loaded scene")\n'
            '\tif root != null:\n\t\tassert_eq(str(root.name), "ModernRoot")\n',
            encoding="utf8",
        )
        for client in clients:
            await client.start()
        bound = await router.call("workspace_bind", workspace="main")
        session = await direct.session(lab.a, "ready")
        check(bound["editor_pid"] == session["editor_pid"], "Router selected another editor")
        tree = await router.call("scene_get_hierarchy")
        native = await direct.call("scene_get_hierarchy", session_id=session["session_id"])
        check(tree == native and tree["nodes"][0]["name"] == "ModernRoot", tree)
        binding = await hub.call("workspace_bind", project="a", workspace="main")
        check(binding["editor_pid"] == session["editor_pid"], "Hub selected another editor")
        hub_tree = await hub.call("scene_get_hierarchy", binding_id=binding["binding_id"])
        check(hub_tree == tree, "Hub scene differs")
        live_tests = await router.call("test_run", suite="modern_chain")
        check(live_tests["failed"] == 0 and live_tests["passed"] == 1, live_tests)
        await hub.call("workspace_release", binding_id=binding["binding_id"])
        binding = None
        released = await router.call("workspace_release")
        check(released["stopped"], "Last release did not stop the managed editor")
        check(not (await direct.call("session_manage", op="list"))["sessions"], "Session leaked")
        events = [json.loads(line) for line in trace.read_text(encoding="utf8").splitlines()]
        for boundary in ("client-router", "router-attach", "attach-http"):
            observed = [event for event in events if event["boundary"] == boundary]
            check(observed, f"No evidence for {boundary}")
            check(all(event["version"] == "2026-07-28" for event in observed), observed)
            check(not any(event["method"] == "initialize" for event in observed), observed)
        report.update(
            completed=True,
            editor_pid=session["editor_pid"],
            root="ModernRoot",
            protocol="2026-07-28",
            trace=str(trace),
            events=len(events),
        )
    finally:
        if binding:
            try:
                await hub.call("workspace_release", binding_id=binding["binding_id"])
            except Exception as exc:
                report["cleanup_errors"].append(str(exc))
        if getattr(router.conn, "proc", None):
            try:
                await router.call("workspace_release")
            except Exception as exc:
                report["cleanup_errors"].append(str(exc))
        for client in reversed(clients):
            if getattr(client.conn, "proc", None):
                await client.conn.close()
        report["completed"] &= not bool(report["cleanup_errors"])
        path = lab.base / "modern-report.json"
        path.write_text(json.dumps(report, indent=2), encoding="utf8")
        print("Report:", path, flush=True)
    check(report["completed"], report)


if __name__ == "__main__":
    asyncio.run(main())
