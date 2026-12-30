"""Real 35-second checkpointed Godot test with request-scoped progress evidence."""

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

from fastmcp import Client as McpClient
from fastmcp.client.transports import StdioTransport

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugin/addons/godot_ai_router"))
sys.path.insert(0, str(ROOT / "tests/enhanced"))

from lab import Lab  # noqa: E402
from protocol import Client, check  # noqa: E402


async def main(entry="router"):
    os.environ["GODOT_AI_TEST_LOCAL_BACKEND"] = "1"
    lab = Lab()
    lab.prepare(lab.a, "LongRoot", "2D")
    tests = lab.a / "tests"
    tests.mkdir()
    (tests / "test_modern_long.gd").write_text(
        '@tool\nextends McpTestSuite\n\n'
        'var checkpoint := Callable()\n\n'
        'func suite_name() -> String:\n\treturn "modern_long"\n\n'
        'func suite_setup(ctx: Dictionary) -> void:\n'
        '\tcheckpoint = ctx.get("test_run_checkpoint", Callable())\n\n'
        'func test_checkpointed_wait() -> void:\n'
        '\tassert_true(checkpoint.is_valid(), "Live checkpoint must survive")\n'
        '\tvar deadline := Time.get_ticks_msec() + 35000\n'
        '\twhile Time.get_ticks_msec() < deadline:\n'
        '\t\tif checkpoint.is_valid():\n'
        '\t\t\tassert_eq(checkpoint.call(), "")\n'
        '\t\tOS.delay_msec(20)\n'
        '\tassert_true(EditorInterface.get_edited_scene_root() != null)\n', encoding="utf8")
    module = "project_hub" if entry == "hub" else "router"
    command = ["-B", str(lab.a / f"addons/godot_ai_router/{module}.py")]
    if entry == "hub":
        command.append(str(lab.registry))
    command.extend(map(str, lab.backend))
    router = McpClient(StdioTransport(sys.executable, command, env=dict(os.environ)),
                       mode="2026-07-28", timeout=100)
    direct = Client(lab, "direct")
    meta = {"threadId": "long-call"} if entry == "router" else {}
    call_args = {}
    report = {"completed": False, "cleanup_errors": [], "engine": lab.version,
              "entry": entry, "progress": []}
    bound = False

    async def progress(value, total, message):
        report["progress"].append({"progress": value, "total": total, "message": message})

    try:
        await direct.start()
        async with router:
            try:
                binding = await router.call_tool("workspace_bind", {
                    "workspace": "main", **({"project": "a"} if entry == "hub" else {}),
                }, meta=meta)
                if entry == "hub":
                    call_args = {"binding_id": binding.data["binding_id"]}
                bound = True
                started = time.monotonic()
                result = await router.call_tool("test_run", {"suite": "modern_long", **call_args},
                                                meta=meta, progress_handler=progress)
                report["seconds"] = round(time.monotonic() - started, 2)
                report["result"] = result.data
                check(report["seconds"] >= 35, "Long test returned prematurely")
                check(result.data["passed"] == 1 and result.data["failed"] == 0, result.data)
                check(len(report["progress"]) >= 3, "Long test did not preserve request progress")
                check(all(p["message"] and "waiting" in p["message"].lower()
                          for p in report["progress"]), report["progress"])
                report["completed"] = True
            finally:
                if bound:
                    try:
                        await router.call_tool("workspace_release", call_args, meta=meta)
                    except Exception as exc:
                        report["cleanup_errors"].append(str(exc))
                    bound = False
                try:
                    check(not (await direct.call("session_manage", op="list"))["sessions"],
                          "Session leaked after releasing the long test")
                except Exception as exc:
                    report["cleanup_errors"].append(str(exc))
    finally:
        if getattr(direct.conn, "proc", None):
            try:
                await direct.conn.close()
            except Exception as exc:
                report["cleanup_errors"].append(str(exc))
        report["completed"] &= not bool(report["cleanup_errors"])
        path = lab.base / "long-report.json"
        path.write_text(json.dumps(report, indent=2), encoding="utf8")
        print("Report:", path, flush=True)
    check(report["completed"], report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entry", choices=("router", "hub"), default="router")
    asyncio.run(main(parser.parse_args().entry))
