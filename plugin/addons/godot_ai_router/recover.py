"""Operator recovery when the original conversation cannot run workspace_release."""

import argparse
import asyncio
import tomllib
from pathlib import Path

import opencode_config
from editors import Editor
from transport import Attach
from workspaces import Pool, RoutingError

ROOT = Path(__file__).resolve().parents[2]


def backend_command(root, thread):
    try:
        if thread.startswith("opencode:"):
            path = opencode_config.config_path(root)
            _, config = opencode_config.parse(path.read_text(encoding="utf-8-sig"))
            args = config["mcp"]["servers"]["godot-ai"]["command"]
        else:
            config = tomllib.loads((root / ".codex/config.toml").read_text(encoding="utf-8-sig"))
            args = config["mcp_servers"]["godot-ai"]["args"]
        if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
            raise ValueError("Expected command arguments")
        return args[args.index("uvx") :]
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise RoutingError("Check the original project's godot-ai configuration.") from exc


async def recover(pool, thread, branch):
    lease = pool.lookup(thread)
    if not lease or lease.branch != branch:
        raise RoutingError("No binding matches that thread and branch.")
    async with pool.lock(lease.name):
        if pool.lookup(thread) != lease:
            raise RoutingError("Binding changed. Inspect the list again.")
        # Stale checkouts must never shut down an editor in a later assignment.
        try:
            current = pool.current(lease.name)
        except RoutingError:
            current = None
        stopped = False
        if current == lease and not pool.peers(thread, lease):
            backend = Attach(backend_command(ROOT, thread))
            await backend.start()
            try:
                await backend.request(
                    "initialize",
                    {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "godot-ai-router-recovery", "version": "1.0"},
                    },
                )
                backend.send({"method": "notifications/initialized"})
                await backend.request("tools/list", {})
                stopped = await Editor(pool, lease.name, backend.call).stop()
            finally:
                await backend.close()
        pool.forget(thread)
        print(f"Released {lease.name} ({branch}). Managed editor stopped: {stopped}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", metavar="THREAD")
    parser.add_argument("--branch")
    args = parser.parse_args()
    pool = Pool(ROOT)
    if not args.release and not args.branch:
        with pool.database() as db:
            for row in db.execute("SELECT name,branch,thread FROM leases ORDER BY name"):
                print(*row)
    elif args.release and args.branch:
        try:
            asyncio.run(recover(pool, args.release, args.branch))
        except RoutingError as exc:
            parser.error(str(exc))
    else:
        parser.error("Supply both --release THREAD and --branch BRANCH.")
