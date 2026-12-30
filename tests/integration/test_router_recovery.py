"""Recovery observed through real Router and Attach stdio boundaries."""

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROUTER = Path(__file__).resolve().parents[2] / "plugin/addons/godot_ai_router"
VERSION = "2026-07-28"

BACKEND = '''
import json, os, sys
from pathlib import Path
root = Path(sys.argv[1])
for line in sys.stdin:
    msg = json.loads(line)
    with (root / "requests.jsonl").open("a") as log:
        log.write(json.dumps(msg) + "\\n")
    params = msg["params"]
    name = params.get("name")
    if msg["method"] == "tools/list":
        result = {"tools": [{"name": name, "inputSchema": {
            "type": "object", "properties": {"session_id": {"type": "string"}}
        }} for name in ("node_create", "scene_get_hierarchy")]}
    elif name == "session_manage":
        state = json.loads((root / "editor.json").read_text(encoding="utf-8"))
        result = {"structuredContent": {"sessions": state}, "isError": False}
    elif name == "node_create":
        with (root / "nodes.txt").open("a") as nodes:
            nodes.write(params["arguments"]["name"] + "\\n")
        os._exit(0)  # mutation committed; no response was delivered
    else:
        result = {"structuredContent": {
            "nodes": (root / "nodes.txt").read_text(encoding="utf-8").splitlines(),
            "session_id": params["arguments"]["session_id"]}, "isError": False}
    result["resultType"] = "complete"
    print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}), flush=True)
'''

HARNESS = '''
import asyncio, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from router import Router
from transport import Attach, serve
from workspaces import Pool
async def main():
    backend = Attach([sys.executable, sys.argv[3], sys.argv[2]])
    await backend.start()
    router = Router(Pool(Path(sys.argv[2])), backend)
    try:
        await serve(router.handle)
    finally:
        await router.cache.close()
        await backend.close()
asyncio.run(main())
'''


class Caller:
    def __init__(self, process):
        self.process = process
        self.key = 0

    async def request(self, method, **params):
        self.key += 1
        params["_meta"] = {
            "threadId": "recovery-thread",
            "io.modelcontextprotocol/protocolVersion": VERSION,
            "io.modelcontextprotocol/clientCapabilities": {},
        }
        self.process.stdin.write((json.dumps({
            "jsonrpc": "2.0", "id": self.key, "method": method, "params": params,
        }) + "\n").encode())
        await self.process.stdin.drain()
        response = json.loads(await asyncio.wait_for(self.process.stdout.readline(), 10))
        assert response["id"] == self.key
        assert "error" not in response, response
        return response["result"]

    async def call(self, tool, **arguments):
        return await self.request("tools/call", name=tool, arguments=arguments)


@pytest.fixture
def recovery_project(tmp_path):
    (tmp_path / "project.godot").write_text('config_version=5\n')
    (tmp_path / "nodes.txt").write_text("")
    (tmp_path / "backend.py").write_text(BACKEND)
    for args in (("init", "-b", "recovery"), ("add", "project.godot"),
                 ("-c", "user.name=Test", "-c", "user.email=test@example.com",
                  "commit", "-m", "fixture"), ("switch", "-c", "fixture")):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)
    return tmp_path


async def start_router(root):
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-c", HARNESS, str(ROUTER), str(root), str(root / "backend.py"),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
    )
    caller = Caller(proc)
    await caller.request("tools/list")
    return caller


async def close_router(caller):
    caller.process.stdin.close()
    await asyncio.wait_for(caller.process.wait(), 10)
    assert caller.process.returncode == 0


def editor(root, sid="original"):
    (root / "editor.json").write_text(json.dumps([
        {"project_path": str(root), "editor_pid": 123, "session_id": sid, "readiness": "ready"},
    ]))


async def test_lost_write_receipt_survives_router_restart_without_replay(recovery_project):
    root = recovery_project
    editor(root)
    caller = await start_router(root)
    try:
        assert not (await caller.call("workspace_bind", workspace="main"))["isError"]
        response = await caller.call("node_create", name="OnlyOnce")
        assert response["isError"]
        error = response["structuredContent"]["error"]
        assert error["code"] == "TRANSPORT_OUTCOME_UNKNOWN"
        assert error["data"]["retryable"] is False
        assert "scene_get_hierarchy" in error["data"]["hint"]
    finally:
        await close_router(caller)
    editor(root, "replacement")
    caller = await start_router(root)
    try:
        readback = await caller.call("scene_get_hierarchy")
        assert readback["structuredContent"] == {
            "nodes": ["OnlyOnce"], "session_id": "replacement",
        }
        assert not (await caller.call("workspace_release"))["structuredContent"]["stopped"]
        assert (await caller.call("workspace_status"))["structuredContent"] == {"bound": False}
    finally:
        await close_router(caller)
    requests = [json.loads(line) for line in
                (root / "requests.jsonl").read_text(encoding="utf-8").splitlines()]
    assert sum(msg["params"].get("name") == "node_create" for msg in requests) == 1
    assert all(msg["method"] != "initialize" for msg in requests)
    assert all(msg["params"]["_meta"]["io.modelcontextprotocol/protocolVersion"] == VERSION
               for msg in requests)


async def test_external_editor_offline_requires_explicit_rebinding(recovery_project, monkeypatch):
    root = recovery_project
    monkeypatch.setenv("GODOT_AI_EDITOR", str(root / "must-not-launch.exe"))
    editor(root)
    caller = await start_router(root)
    try:
        assert not (await caller.call("workspace_bind", workspace="main"))["isError"]
        (root / "editor.json").write_text(json.dumps([
            {"project_path": str(root / "other-workspace"), "editor_pid": 456,
             "session_id": "other-workspace", "readiness": "ready"},
        ]))
        response = await caller.call("scene_get_hierarchy")
        assert response["isError"]
        assert "workspace_bind" in json.dumps(response["structuredContent"])
        status = await caller.call("workspace_status")
        assert status["structuredContent"]["readiness"] == "offline"
        editor(root, "external-reconnected")
        assert not (await caller.call("workspace_bind", workspace="main"))["isError"]
        assert (await caller.call("scene_get_hierarchy"))["structuredContent"]["session_id"] == (
            "external-reconnected"
        )
        assert not (await caller.call("workspace_release"))["structuredContent"]["stopped"]
    finally:
        await close_router(caller)
