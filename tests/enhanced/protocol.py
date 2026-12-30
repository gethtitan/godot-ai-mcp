"""Independent MCP client and contract comparisons for the enhanced adapter."""

import asyncio
import copy
import json
import os
import sys
import time

from lab import ROUTER
from transport import Attach


def check(condition, message):
    if not condition:
        raise AssertionError(str(message)[:500])


class Client:
    def __init__(self, lab, kind):
        self.kind = kind
        cmd = lab.backend
        if kind == "codex":
            cmd = [sys.executable, "-B", lab.a / "addons/godot_ai_router/router.py", *cmd]
        elif kind == "opencode":
            cfg = json.loads((lab.a / "opencode.json").read_bytes())
            entry = cfg["mcp"]["servers"]["godot-ai"]
            # The simulator always sends modern requests. The installer migration
            # has a separate gate; this suite exercises its generated command.
            cmd = entry["command"]
            cmd[2] = lab.a / cmd[2]
            if os.environ.get("GODOT_AI_TEST_LOCAL_BACKEND") == "1":
                cmd = [sys.executable, "-B", cmd[2], *lab.backend]
        elif kind == "hub":
            cmd = [sys.executable, "-B", ROUTER / "project_hub.py", lab.registry, *cmd]
        self.conn = Attach(cmd)
        self.events = []
        self.catalog = {}

    async def start(self):
        await self.conn.start()
        await self.conn.request("server/discover", {}, 100)
        params = {}
        while True:
            page = await self.conn.request("tools/list", params, 100)
            for tool in page["tools"]:
                name = tool["name"]
                check(name not in self.catalog, f"Duplicate tool {name}")
                self.catalog[name] = tool
            if not page.get("nextCursor"):
                break
            params = {"cursor": page["nextCursor"]}

    async def call(self, name, /, thread="alpha", fail=False, **args):
        params = {"name": name, "arguments": args}
        if self.kind == "codex":
            params["_meta"] = {"threadId": thread}
        elif self.kind == "opencode":
            params["_meta"] = {"ai.opencode/sessionID": thread}
        start = time.monotonic()
        reply = await self.conn.request("tools/call", params, 115)
        check(reply.get("resultType") == "complete", "Expected complete MCP resultType")
        elapsed = round(time.monotonic() - start, 2)
        err = bool(reply.get("isError"))
        data = reply.get("structuredContent") or {}
        event = dict(tool=name, op=args.get("op"), seconds=elapsed, error=err)
        self.events.append(event)
        print(self.kind, name, args.get("op", ""), elapsed, "error" if err else "", flush=True)
        check(err == fail, f"{name}: {str(reply.get('content'))[:380]}")
        if err:
            return str(reply.get("content"))
        if name == "editor_screenshot":
            import base64
            import io

            from PIL import Image

            blocks = [b for b in reply["content"] if b["type"] == "image"]
            check(blocks, "Missing screenshot")
            image = base64.b64decode(blocks[0]["data"], validate=True)
            try:
                with Image.open(io.BytesIO(image)) as decoded:
                    decoded.load()
                    check(decoded.width > 0 and decoded.height > 0, "Empty screenshot")
                    check(
                        Image.MIME.get(decoded.format) == blocks[0]["mimeType"],
                        "Screenshot MIME does not match decoded image",
                    )
            except OSError as exc:
                raise AssertionError(f"Cannot decode screenshot: {exc}") from exc
            return blocks[0]["mimeType"]
        return data

    async def session(self, path, state=None, timeout=45):
        deadline = time.monotonic() + timeout
        while True:
            result = await self.call("session_manage", op="list")
            from pathlib import Path

            matches = [s for s in result["sessions"] if Path(s["project_path"]).resolve() == path]
            check(len(matches) <= 1, "Duplicate editor")
            if matches and (not state or matches[0]["readiness"] == state):
                return matches[0]
            check(time.monotonic() < deadline, f"Cannot find {state} editor for {path}")
            await asyncio.sleep(1)


def compare(native, routed, hub=False):
    local = {"workspace_bind", "workspace_release", "workspace_restart", "workspace_status"}
    if hub:
        local.add("workspace_projects")
    check("session_activate" in native, "Review changed backend activation contract")
    expected = (set(native) - {"session_activate"}) | local
    check(expected == set(routed), f"Tool mismatch: {expected ^ set(routed)}")
    for name, tool in native.items():
        if name == "session_activate":
            continue
        original = copy.deepcopy(tool["inputSchema"])
        check("session_id" in original["properties"], f"Unscoped native tool {name}")
        del original["properties"]["session_id"]
        actual = copy.deepcopy(routed[name]["inputSchema"])
        if hub:
            binding = actual["properties"].pop("binding_id")
            check(binding["type"] == "string", name)
            actual["required"].remove("binding_id")
        for schema in (actual, original):
            schema["required"] = sorted(k for k in schema.get("required", []) if k != "session_id")
        check(actual == original, f"Input schema mismatch: {name}")
        for key in ("outputSchema", "annotations"):
            check(tool.get(key) == routed[name].get(key), f"{key} mismatch: {name}")
    if hub:
        check("project" in routed["workspace_bind"]["inputSchema"]["required"], "Missing project")
    return sorted(native)
