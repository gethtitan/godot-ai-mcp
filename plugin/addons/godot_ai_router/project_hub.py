"""Multi-project stdio adapter for MCP clients without per-conversation metadata."""

import asyncio
import copy
import json
import secrets
import sys
from pathlib import Path

from router import Router, local_tool, result
from transport import Attach, serve
from workspaces import Pool, RoutingError

LIST = "workspace_projects"
INSTRUCTIONS = (
    "Use workspace_projects to match the current working directory to a registered Git project. "
    "Call workspace_bind(project=..., workspace='main' or 'slot-NN') once per conversation. "
    "Pass its binding_id to all subsequent tools, including workspace_release. "
    "Omit session_id. Release before switching projects or worktrees."
)


def read_projects(path):
    entries = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(entries, dict) or not all(
        isinstance(name, str) and name and isinstance(root, str) and Path(root).is_absolute()
        for name, root in entries.items()
    ):
        raise RoutingError("Invalid project registry. Expected aliases and absolute Git roots.")
    return {name: Path(root) for name, root in entries.items()}


def describe(page, first):
    page = copy.deepcopy(page)
    if first:
        page["tools"].insert(0, local_tool(LIST, "List registered project names and Git roots."))
    for tool in page["tools"]:
        if tool["name"] == LIST:
            continue
        schema = tool["inputSchema"]
        if tool["name"] == "workspace_bind":
            tool["description"] = INSTRUCTIONS
            key, hint = "project", "Exact name from workspace_projects. Never guess a path."
        else:
            key, hint = "binding_id", "Use the binding_id returned by this chat's workspace_bind."
        if key in schema.setdefault("properties", {}):
            raise RoutingError(f"Reserved argument {key} in {tool['name']}")
        schema["properties"][key] = {"type": "string", "description": hint}
        schema.setdefault("required", []).append(key)
    return page


class ProjectHub:
    def __init__(self, registry, upstream):
        self.registry = registry
        self.catalog = Router(None, upstream)
        self.routers = {}
        self.bindings = {}

    def get_router(self, root):
        if not (root / "project.godot").is_file() or root.resolve() != root:
            raise RoutingError("Project moved or missing. Check the registered root.")
        if root not in self.routers:
            pool = Pool(root)
            if pool.main != root:
                raise RoutingError("Register the main Git worktree, then select a slot by name.")
            self.routers[root] = Router(pool, self.catalog.upstream, identity_namespace="hub:")
        return self.routers[root]

    def listen(self, params):
        return self.catalog.listen(params)

    async def handle(self, method, params):
        if method != "tools/call":
            response = await self.catalog.handle(method, params)
            if method == "server/discover":
                response["instructions"] = INSTRUCTIONS
            if method == "tools/list":
                return describe(response, not params.get("cursor"))
            return response
        try:
            return await self.route(params)
        except (OSError, ValueError, RoutingError) as exc:
            return result({"error": str(exc)}, True)

    async def route(self, params):
        name = params["name"]
        args = dict(params.get("arguments") or {})
        if name == LIST:
            return result(
                {
                    "projects": [
                        {"project": alias, "root": str(root)}
                        for alias, root in read_projects(self.registry).items()
                    ]
                }
            )
        if name == "workspace_bind":
            alias = args.pop("project", None)
            if not isinstance(alias, str) or set(args) != {"workspace"}:
                raise RoutingError("Supply project and workspace from this conversation.")
            root = read_projects(self.registry).get(alias)
            if root is None:
                raise RoutingError("Unknown project. Call workspace_projects.")
            router = self.get_router(root)
            key = secrets.token_hex(16)
            self.bindings[key] = (alias, root, router)
        else:
            key = args.pop("binding_id", None)
            if not isinstance(key, str) or key not in self.bindings:
                raise RoutingError("Unknown binding_id. Call workspace_bind first.")
            alias, root, router = self.bindings[key]
            if name != "workspace_release" and read_projects(self.registry).get(alias) != root:
                raise RoutingError("Registration changed. Release and bind again.")
        router.allowed = self.catalog.allowed
        try:
            response = await self.invoke(router, key, name, args, params.get("_meta"))
            if name == "workspace_bind":
                if response.get("isError"):
                    await self.release(key)
                else:
                    return result(
                        {**response["structuredContent"], "project": alias, "binding_id": key}
                    )
            if name == "workspace_release" and not response.get("isError"):
                self.bindings.pop(key, None)
            if name == "workspace_status" and not response.get("isError"):
                return result({**response["structuredContent"], "project": alias})
            return response
        except (Exception, asyncio.CancelledError):
            if name == "workspace_bind":
                await self.release(key)
            raise

    async def invoke(self, router, key, name, args, meta=None):
        # Only the Hub's opaque binding chooses identity. Forward the request's
        # progress token, never caller-supplied Codex/OpenCode identity metadata.
        routed_meta = {"threadId": key}
        token = (meta or {}).get("progressToken")
        if type(token) in (str, int):
            routed_meta["progressToken"] = token
        return await router.handle(
            "tools/call", {"name": name, "arguments": args, "_meta": routed_meta}
        )

    async def release(self, key):
        binding = self.bindings.pop(key, None)
        if binding:
            await self.invoke(binding[2], key, "workspace_release", {})

    async def close(self):
        await asyncio.gather(
            *(self.release(k) for k in list(self.bindings)), return_exceptions=True
        )
        for router in self.routers.values():
            await router.cache.close()
        await self.catalog.cache.close()


async def main():
    registry = Path(sys.argv[1]).resolve()
    upstream = Attach(sys.argv[2:])
    await upstream.start()
    hub = ProjectHub(registry, upstream)
    try:
        await serve(hub.handle)
    finally:
        await hub.close()
        await upstream.close()


if __name__ == "__main__":
    asyncio.run(main())
