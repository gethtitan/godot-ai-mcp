"""Project MCP entry point. Stdio is reserved for protocol traffic."""

import asyncio
import copy
import json
import sys
from pathlib import Path

from editors import Editor
from session_cache import SessionCache
from transport import Attach, serve
from workspaces import Pool, RoutingError, caller


def local_tool(name, description, properties=None):
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties or {},
            "additionalProperties": False,
            "required": ["workspace"] if properties else [],
        },
    }


LOCAL = [
    local_tool(
        "workspace_bind",
        "Bind once. Reuse an editor (ready, playing, no_scene), or start a headless editor.",
        {"workspace": {"type": "string", "description": "main or the assigned slot-NN"}},
    ),
    local_tool(
        "workspace_status", "Check this conversation's workspace and editor without starting one."
    ),
    local_tool(
        "workspace_restart", "Restart only a router-owned headless editor after a preload change."
    ),
    local_tool(
        "workspace_release",
        "Unbind this conversation. Quit the managed editor only after the last release.",
    ),
]
LOCAL_NAMES = {t["name"] for t in LOCAL}


def result(data, error=False):
    return {
        "resultType": "complete",
        "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
        "isError": error,
        "structuredContent": data,
    }


def catalog(tools):
    exposed = []
    for tool in copy.deepcopy(tools):
        if tool["name"] == "session_activate":
            continue  # Changes a shared backend default, never a thread-local selection.
        schema = tool["inputSchema"]
        if "session_id" not in schema.get("properties", {}):
            continue  # A future unscoped upstream tool needs explicit review.
        del schema["properties"]["session_id"]
        if "required" in schema:
            schema["required"] = [k for k in schema["required"] if k != "session_id"]
        description = tool.get("description", "")
        tool["description"] = "\n".join(
            line for line in description.splitlines() if not line.strip().startswith("session_id:")
        )
        exposed.append(tool)
    return exposed


class Router:
    def __init__(self, pool, upstream, *, identity_namespace=""):
        self.pool = pool
        self.upstream = upstream
        self.cache = SessionCache(pool, upstream)
        self.allowed = set()
        self.identity_namespace = identity_namespace

    def listen(self, params):
        return self.upstream.listen(params)

    async def handle(self, method, params):
        if method == "server/discover":
            return {
                "resultType": "complete",
                "ttlMs": 0,
                "cacheScope": "private",
                "supportedVersions": ["2026-07-28"],
                "capabilities": {"tools": {"listChanged": True}},
                "instructions": "Call workspace_bind once per conversation. Omit session_id. "
                "Release before returning a slot.",
            }
        if method == "ping":
            return {"resultType": "complete"}
        if method == "tools/list":
            page = await self.upstream.request(method, params)
            remote = catalog(page["tools"])
            page["tools"] = remote if params.get("cursor") else LOCAL + remote
            return page
        if method != "tools/call":
            raise NotImplementedError(method)
        try:
            return await self.route(
                params["name"], params.get("arguments") or {}, params.get("_meta") or {}
            )
        except (RoutingError, OSError, TimeoutError) as exc:
            return result(
                {
                    "error": str(exc)
                    or "Timeout. Check the editor before retrying. Calls are never replayed."
                },
                True,
            )

    async def route(self, name, args, meta):
        if name not in LOCAL_NAMES:
            # Authorization comes from a fresh complete backend catalog, never
            # from which pages this caller (or another concurrent caller) read.
            names = set()
            page_params = {}
            seen = set()
            while True:
                page = await self.upstream.request("tools/list", page_params)
                names.update(tool["name"] for tool in catalog(page["tools"]))
                cursor = page.get("nextCursor")
                if not cursor:
                    break
                if cursor in seen:
                    raise RoutingError("Backend repeated a tools cursor")
                seen.add(cursor)
                page_params = {"cursor": cursor}
            if name not in names:
                raise RoutingError(f"Unavailable tool: {name}. Refresh the MCP tools list.")
        if "session_id" in args:
            raise RoutingError("Omit session_id. Use workspace_bind to select a worktree.")
        if name == "session_manage" and args.get("op") == "list":
            self.cache.clear()
            return await self.upstream.call(name, args, meta)
        thread = self.identity_namespace + caller(meta)
        binding = self.pool.lookup(thread)
        if name == "workspace_bind":
            target = args.get("workspace")
            if binding and binding.name != target:
                raise RoutingError("Call workspace_release before changing workspace")
        elif not binding:
            if name in ("workspace_release", "workspace_status"):
                return result({"bound": False})
            raise RoutingError(
                "Unbound conversation. Call workspace_bind(workspace='main' or 'slot-NN') first."
            )
        else:
            target = binding.name
        async with self.pool.lock(target):
            if name in LOCAL_NAMES:
                self.cache.discard(target)
            if self.pool.lookup(thread) != binding:
                raise RoutingError("Binding changed while waiting. Check workspace_status.")
            try:
                if name == "workspace_bind" and target != "main":
                    self.pool.discover()
                lease = self.pool.current(target)
            except RoutingError:
                self.cache.discard(target)
                self.pool.forget(thread)
                raise
            if binding and lease != binding:
                self.cache.discard(target)
                self.pool.forget(thread)
                raise RoutingError(
                    "Worktree was reassigned. Old binding removed. Verify your assignment."
                )
            editor = Editor(self.pool, target, self.upstream.call)
            info = {"workspace": target, "branch": lease.branch}
            if name == "workspace_release":
                peers = self.pool.peers(thread, lease)
                stopped = False if peers else await editor.stop()
                self.pool.forget(thread)
                return result({**info, "bound": False, "stopped": stopped, "remaining": peers})
            if name == "workspace_status":
                s = await editor.find()
                return result(
                    {
                        **info,
                        "bound": True,
                        "readiness": s["readiness"] if s else "offline",
                        "editor_pid": s["editor_pid"] if s else None,
                    }
                )
            if name == "workspace_restart":
                if self.pool.peers(thread, lease):
                    raise RoutingError(
                        "Editor is shared. Release other bindings before restarting."
                    )
                if not await editor.stop() and await editor.find():
                    raise RoutingError("External editor. Restart it manually.")
            if name == "workspace_bind":
                self.pool.assign(thread, lease)
            session = self.cache.get(lease, editor)
            if session is None:
                # Starting an editor is an explicit lifecycle action. A tool
                # call must not silently replace an offline external editor.
                session = await editor.ensure(
                    auto_start=name in ("workspace_bind", "workspace_restart")
                )
                if self.pool.current(target) != lease or self.pool.lookup(thread) != lease:
                    raise RoutingError(
                        "Assignment changed during editor startup. Check workspace_status."
                    )
                self.cache.remember(lease, session, editor)
            if name in ("workspace_bind", "workspace_restart"):
                return result(
                    {
                        **info,
                        "bound": True,
                        "readiness": session["readiness"],
                        "editor_pid": session["editor_pid"],
                        "managed": editor.owned_pid() == session["editor_pid"],
                    }
                )
            if name == "editor_manage" and args.get("op") == "quit":
                raise RoutingError(
                    "Use workspace_release or workspace_restart for managed editors."
                )
            # Never retry a project operation. A lost response may follow a successful edit.
            try:
                response = await self.upstream.call(
                    name, dict(args, session_id=session["session_id"]), meta
                )
            except (RoutingError, OSError, TimeoutError):
                self.cache.discard(target)
                return result({"error": {
                    "code": "TRANSPORT_OUTCOME_UNKNOWN",
                    "message": f"The response to {name!r} was lost; the outcome is unknown.",
                    "data": {
                        "retryable": False,
                        "workspace": target,
                        "hint": "The call was not replayed. Reconnect MCP if necessary, then "
                        f"use workspace_bind(workspace={target!r}) for the same target. "
                        "Read scene_get_hierarchy or node_get_properties to check scene edits; "
                        "use filesystem_manage(op='read_text') for file writes, or "
                        "test_manage(op='results_get') for tests. Inspect the result before "
                        "deciding whether another write is safe.",
                    },
                }}, True)
            except (Exception, asyncio.CancelledError):
                self.cache.discard(target)
                raise
            if response.get("isError") or name == "editor_reload_plugin":
                self.cache.discard(target)
            return response


async def main():
    pool = Pool(Path(__file__).resolve().parents[2])
    upstream = Attach(sys.argv[1:])
    await upstream.start()
    router = Router(pool, upstream)
    try:
        await serve(router.handle)
    finally:
        await router.cache.close()
        await upstream.close()


if __name__ == "__main__":
    asyncio.run(main())
