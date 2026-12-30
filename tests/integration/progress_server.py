"""Disposable real HTTP peer (or stdio Attach) for long-call contract checks."""

import asyncio
import os
import sys
from pathlib import Path

from fastmcp import Context, FastMCP

if sys.argv[1] == "backend":
    mcp = FastMCP("progress-recording-peer")
    active, cancelled, completed = set(), [], []

    @mcp.tool
    async def wait(ctx: Context, label: str, seconds: float, session_id: str = "") -> dict:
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

    @mcp.tool
    async def session_manage(op: str = "list", session_id: str = "") -> dict:
        return {"sessions": [{"project_path": os.environ["PROGRESS_PROJECT_ROOT"],
                              "session_id": "progress-editor", "editor_pid": 123,
                              "readiness": "ready"}]}

    mcp.run(transport="streamable-http", host="127.0.0.1", port=int(sys.argv[2]),
            show_banner=False)
elif sys.argv[1] == "hub":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]
                           / "plugin/addons/godot_ai_router"))
    from project_hub import ProjectHub
    from transport import Attach, serve

    async def hub():
        attach = Attach([sys.executable, __file__, "attach", sys.argv[3]])
        await attach.start()
        project_hub = ProjectHub(Path(sys.argv[2]), attach)
        try:
            await serve(project_hub.handle)
        finally:
            await project_hub.close()
            await attach.close()

    asyncio.run(hub())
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
