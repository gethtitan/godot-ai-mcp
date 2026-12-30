"""Modern subscriptions across the real HTTP backend and attach proxy."""

import asyncio
import socket
from contextlib import asynccontextmanager
from types import SimpleNamespace

import uvicorn
from fastmcp import Client
from fastmcp.server.middleware import Middleware
from mcp.shared.subscriptions import ToolsListChanged

from godot_ai.attach.proxy import create_attach_proxy
from godot_ai.server import GodotAIFastMCP


@asynccontextmanager
async def backend():
    server = GodotAIFastMCP("dynamic-catalog")
    server._transport_capabilities = SimpleNamespace(http="c" * 32)
    counts = {"active": 0}

    class CountSubscriptions(Middleware):
        async def on_request(self, context, call_next):
            if context.method != "subscriptions/listen":
                return await call_next(context)
            counts["active"] += 1
            try:
                return await call_next(context)
            finally:
                counts["active"] -= 1

    server.add_middleware(CountSubscriptions())

    @server.tool
    def subscriptions_count(session_id: str = "") -> dict:
        return dict(counts)

    @server.tool
    def original(session_id: str = "") -> dict:
        return {"value": "original"}

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        port = sock.getsockname()[1]
        runner = uvicorn.Server(uvicorn.Config(server.http_app(), log_level="error"))
        task = asyncio.create_task(runner.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(10):
                while not runner.started:
                    await asyncio.sleep(0.01)
            yield server, f"http://127.0.0.1:{port}/mcp"
        finally:
            runner.should_exit = True
            await asyncio.wait_for(task, 10)


async def test_attach_subscribers_observe_added_removed_and_refreshed_catalog():
    async with asyncio.timeout(20), backend() as (server, url):

        async def ready():
            return SimpleNamespace(instance_id="one")

        proxy = create_attach_proxy(url, ready, ready, lambda: "c" * 32)
        async with (
            Client(proxy, mode="2026-07-28") as first,
            Client(proxy, mode="2026-07-28") as second,
        ):
            async with (
                first.listen(tools_list_changed=True) as a,
                second.listen(tools_list_changed=True) as b,
            ):
                assert a.honored.tools_list_changed and b.honored.tools_list_changed

                @server.tool
                def added(session_id: str = "") -> dict:
                    return {"value": "added"}

                await server.notify_tools_changed()
                assert isinstance(await anext(a), ToolsListChanged)
                assert isinstance(await anext(b), ToolsListChanged)
                assert (await first.call_tool("added")).data == {"value": "added"}
            # Closing either stream must free it without poisoning re-subscription.
            async with second.listen(tools_list_changed=True) as remaining:
                server.local_provider.remove_tool("added")
                await server.notify_tools_changed()
                assert isinstance(await anext(remaining), ToolsListChanged)
                assert "added" not in {tool.name for tool in await second.list_tools()}
                assert (await second.call_tool("original")).data == {"value": "original"}


async def test_router_and_hub_stdio_forward_independent_subscriptions(tmp_path):
    import sys
    from pathlib import Path

    from fastmcp.client.transports import StdioTransport

    root = Path(__file__).resolve().parents[2]
    bridge = tmp_path / "attach_fixture.py"
    bridge.write_text(
        "import sys\nfrom types import SimpleNamespace\n"
        "from godot_ai.attach.proxy import create_attach_proxy\n"
        "async def ready(): return SimpleNamespace(instance_id='one')\n"
        "create_attach_proxy(sys.argv[1], ready, ready, lambda: 'c'*32).run(show_banner=False)\n",
        encoding="utf-8",
    )
    registry = tmp_path / "projects.json"
    registry.write_text("{}", encoding="utf-8")
    async with asyncio.timeout(40), backend() as (server, url):
        from godot_ai.services.custom_tool_service import CustomToolService

        changes = CustomToolService(notify_tools_changed=server.notify_tools_changed)
        for entry in ("router.py", "project_hub.py"):
            args = [str(root / "plugin/addons/godot_ai_router" / entry)]
            if entry == "project_hub.py":
                args.append(str(registry))
            args.extend([sys.executable, str(bridge), url])
            transport = StdioTransport(sys.executable, args, cwd=str(root), keep_alive=False)
            from fastmcp.client.transports import StreamableHttpTransport

            observer_transport = StreamableHttpTransport(
                url,
                headers={"Authorization": "Bearer " + "c" * 32},
            )
            async with (
                Client(transport, mode="2026-07-28") as client,
                Client(observer_transport, mode="2026-07-28") as observer,
            ):
                async with client.listen(tools_list_changed=True) as first:
                    async with client.listen(tools_list_changed=True) as second:

                        @server.tool
                        def session_manage(op: str, session_id: str = "") -> dict:
                            return {"sessions": [], "op": op}

                        await changes.notify_tools_change()
                        assert isinstance(await anext(first), ToolsListChanged)
                        assert isinstance(await anext(second), ToolsListChanged)
                    # Observe backend stream cleanup through its public fixture tool.
                    async with asyncio.timeout(5):
                        while (await observer.call_tool("subscriptions_count")).data != {
                            "active": 1
                        }:
                            await asyncio.sleep(0.01)
                    # The other stream still delivers after a sibling closes.
                    await changes.notify_tools_change()
                    assert isinstance(await anext(first), ToolsListChanged)
                    tools = await client.list_tools()
                    names = {t.name for t in tools}
                    assert "session_manage" in names
                    routed = next(t for t in tools if t.name == "session_manage")
                    assert "session_id" not in routed.input_schema["properties"]
                    if entry == "router.py":
                        # No discover, no directory precondition, no scene binding
                        # is needed for the explicitly allowed session list read.
                        response = await client.call_tool("session_manage", {"op": "list"})
                        assert response.data == {"sessions": [], "op": "list"}
                    server.local_provider.remove_tool("session_manage")
                    await changes.notify_tools_change()
                    assert isinstance(await anext(first), ToolsListChanged)
                    assert "session_manage" not in {t.name for t in await client.list_tools()}
                    assert "session_activate" not in names
                async with asyncio.timeout(5):
                    while (await observer.call_tool("subscriptions_count")).data != {"active": 0}:
                        await asyncio.sleep(0.01)
