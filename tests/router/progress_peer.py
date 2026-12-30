"""Recorded stdio peer and relay used by the progress/cancellation contract tests."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plugin/addons/godot_ai_router"))

from transport import Attach, emit, serve


async def main():
    if sys.argv[1] == "relay":
        attach = Attach([sys.executable, "-u", __file__, "backend"])
        await attach.start()
        try:
            await serve(lambda method, params: attach.request(method, params))
        finally:
            await attach.close()
        return

    async def handle(method, params):
        args = params.get("arguments", {})
        token = params.get("_meta", {}).get("progressToken")

        def progress(value):
            if token is not None:
                emit({"jsonrpc": "2.0", "method": "notifications/progress", "params": {
                    "progressToken": token, "progress": value, "message": args.get("label"),
                }})

        progress(0)
        try:
            await asyncio.sleep(args.get("seconds", 0))
        except asyncio.CancelledError:
            # Simulate a frame already queued by the downstream transport.
            progress(99)
            raise
        progress(1)
        return {
            "resultType": "complete",
            "content": [],
            "structuredContent": {"label": args.get("label")},
        }

    await serve(handle)


if __name__ == "__main__":
    asyncio.run(main())
