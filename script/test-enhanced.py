"""Run the Godot 4.8 Router compatibility lab (Windows)."""

import argparse
import asyncio
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin/addons/godot_ai_router"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests/enhanced"))
from install import install, template
from lab import Lab
from protocol import Client, check
from scenarios import baseline, catalog, isolation, recovery, states

GROUPS = (catalog, baseline, states, isolation, recovery)


async def finish(clients):
    errors = []
    for client in reversed(clients):
        if getattr(client.conn, "proc", None) is None:
            continue
        if client.kind in ("codex", "opencode"):
            for thread in ("alpha", "beta"):
                try:
                    status = await client.call("workspace_status", thread=thread)
                    if status.get("bound"):
                        await client.call("workspace_release", thread=thread)
                except Exception as exc:
                    errors.append(f"{thread}: {exc}")
        try:
            await client.conn.close()
        except Exception as exc:
            errors.append(f"{client.kind}: {exc}")
    return errors


def leaks(lab):
    for root in (lab.a, lab.b):
        state = root / ".git/godot-ai-router"
        if (state / "leases.db").is_file():
            with closing(sqlite3.connect(state / "leases.db")) as db:
                if db.execute("SELECT count(*) FROM leases").fetchone()[0]:
                    yield f"Leftover binding: {root.name}"
            for owner in state.glob("*.json"):
                yield f"Leftover owner: {owner.name}"


async def main(suite):
    lab = Lab()
    report = {"engine": lab.version, "groups": {}, "completed": False}
    clients = [Client(lab, k) for k in ("direct", "codex", "hub")]
    native, codex, hub = clients
    path = lab.base / "report.json"
    try:
        lab.prepare(lab.a, "MainA", "2D")
        if suite in ("all", "isolation"):
            install(lab.a, template(lab.http, lab.ws, backend_python=lab.backend[0]),
                    client="opencode")
            clients.append(Client(lab, "opencode"))
        async with asyncio.TaskGroup() as tasks:
            for client in clients:
                tasks.create_task(client.start())
        for case in GROUPS:
            name = case.__name__
            if suite not in ("all", name):
                continue
            print("RUN", name, flush=True)
            try:
                if suite == "states":
                    await codex.call("workspace_bind", workspace="main")
                participants = clients if case is isolation else (native, codex, hub)
                details = await case(lab, *participants)
                if suite == "baseline":
                    await codex.call("workspace_release")
            except Exception as e:
                report["groups"][name] = {"passed": False, "reason": str(e)[:400]}
                raise
            report["groups"][name] = {"passed": True, **details}
            print("PASS", name, details, flush=True)
        check(not (await native.call("session_manage", op="list"))["sessions"], "Leaked session")
        report["completed"] = True
    finally:
        errors = await finish(clients)
        errors.extend(leaks(lab))
        report["cleanup_errors"] = errors
        report["completed"] &= not bool(errors)
        report["calls"] = {c.kind: c.events for c in clients}
        report["tools"] = {
            n: {
                "routed": n in codex.catalog,
                "hub": n in hub.catalog,
                "successful_calls": [
                    c.kind
                    for c in clients
                    if any(e["tool"] == n and not e["error"] for e in c.events)
                ],
            }
            for n in native.catalog
        }
        path.write_text(json.dumps(report, indent=2), encoding="utf8")
        print("Report:", path, flush=True)
    check(not errors, errors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=["all", *(g.__name__ for g in GROUPS)], default="all")
    asyncio.run(main(parser.parse_args().suite))
