"""Disposable real HTTP peer (or stdio Attach) for long-call contract checks."""

import asyncio
import sys

from fastmcp import Context, FastMCP

if sys.argv[1] == "backend":
    mcp = FastMCP("progress-recording-peer")
    active, cancelled, completed = set(), [], []

    @mcp.tool
    async def wait(ctx: Context, label: str, seconds: float) -> dict:
        active.add(label)
        try:
            await ctx.session.report_progress(0, message=label)
            await asyncio.sleep(seconds)
            await ctx.session.report_progress(1, message=label)
            completed.append(label)
            return {"label": label}
        except asyncio.CancelledError:
            cancelled.append(label)
            raise
        finally:
            active.discard(label)

    @mcp.tool
    async def status() -> dict:
        return {"active": sorted(active), "cancelled": cancelled, "completed": completed}

    mcp.run(transport="streamable-http", host="127.0.0.1", port=int(sys.argv[2]),
            show_banner=False)
else:
    from godot_ai import __version__
    from godot_ai.attach.ensure import BackendStatus
    from godot_ai.attach.proxy import create_attach_proxy
    from godot_ai.protocol.attach import ATTACH_PROTOCOL_VERSION

    async def ready():
        return BackendStatus("progress-peer", __version__, ATTACH_PROTOCOL_VERSION, 9500,
                             (), "external", "0" * 64, "fixture")

    proxy = create_attach_proxy(f"http://127.0.0.1:{sys.argv[2]}/mcp", ready, ready,
                                lambda: "t" * 32)
    proxy.run(show_banner=False)
