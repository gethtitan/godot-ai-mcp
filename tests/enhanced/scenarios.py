"""Live comparisons use the same editor and backend on both paths."""

import asyncio
import json
import os
import re
import signal
import subprocess
import uuid

from editors import started
from forwarding import replay
from lab import git
from protocol import check, compare
from transport import ProtocolError


async def catalog(lab, native, codex, hub):
    names = compare(native.catalog, codex.catalog)
    compare(native.catalog, hub.catalog, hub=True)
    count = await replay(lab, names)
    check("Unavailable" in await codex.call("session_activate", fail=True), "Activation exposed")
    await codex.call("editor_state", session_id="wrong", fail=True)
    await hub.call("editor_state", binding_id="unknown", fail=True)
    for client in (native, codex, hub):
        try:
            await client.conn.request("result-integrity/unknown", {})
        except ProtocolError as exc:
            check(exc.error["code"] == -32601, exc.error)
        else:
            raise AssertionError("Unknown method must be a protocol error, not a tool result")
    return {"native": len(names), "forwarded": count, "hidden": ["session_activate"],
            "result_variants_per_tool": 3, "protocol_errors": 3}


async def baseline(lab, native, codex, hub):
    b = await codex.call("workspace_bind", workspace="main")
    s = await native.session(lab.a, "ready")
    check(b["editor_pid"] == s["editor_pid"] and b["managed"], b)
    pin = {"session_id": s["session_id"]}
    for name, args in [
        ("editor_state", {}),
        ("scene_get_hierarchy", {}),
        ("editor_manage", {"op": "state"}),
    ]:
        first = await native.call(name, **pin, **args)
        second = await codex.call(name, **args)
        if name == "scene_get_hierarchy":
            check(first == second and first["nodes"][0]["name"] == "MainA", second)
        else:
            for key in ("current_scene", "is_playing", "readiness", "godot_version"):
                check(first[key] == second[key], key)
            check(first["godot_version"].startswith("4.8"), first["godot_version"])
    log = lab.a / ".git/godot-ai-router/main.log"
    diagnostics = {}
    markers = []
    for client, kwargs, label in [(native, pin, "Direct"), (codex, {}, "Routed")]:
        marker = label + "_" + uuid.uuid4().hex
        markers.append(marker)
        created = await client.call("node_create", type="Node", name=marker, **kwargs)
        check(created["path"].endswith("/" + marker), created)
        offset = log.stat().st_size
        await client.call("scene_save", **kwargs)
        check(
            marker in (lab.a / "MainA.tscn").read_text(encoding="utf-8"),
            f"Missing {marker} disk write",
        )
        lines = log.read_bytes()[offset:].decode("utf8", "replace").splitlines()
        diagnostics[label] = [line for line in lines if "ERROR:" in line]
    check(diagnostics["Direct"] == diagnostics["Routed"], diagnostics)
    await codex.call("scene_manage", op="close", params={"path": "res://MainA.tscn"})
    await native.session(lab.a, "no_scene")
    await native.call("scene_open", path="res://MainA.tscn", **pin)
    await native.session(lab.a, "ready")
    expect = {"MainA", *markers}
    for client, kwargs in [(native, pin), (codex, {})]:
        tree = await client.call("scene_get_hierarchy", **kwargs)
        check({n["name"] for n in tree["nodes"]} == expect, tree)
    return {"same_editor": True, "writes_verified": 2, "reopened": True,
            "unique_nodes": markers, "save_diagnostics": diagnostics}


async def states(lab, native, codex, hub):
    pin = {"session_id": (await native.session(lab.a, "ready"))["session_id"]}
    path = "res://MainA.tscn"
    for client, kwargs in [(native, pin), (codex, {})]:
        await client.call("scene_manage", op="close", params={"path": path}, **kwargs)
        await native.session(lab.a, "no_scene")
        check((await codex.call("workspace_status"))["readiness"] == "no_scene", "Missing no_scene")
        refusal = await client.call(
            "node_create", type="Node", name="NoSceneWrite", fail=True, **kwargs
        )
        check("EDITOR_NOT_READY" in refusal or "NO_SCENE" in refusal, refusal)
        await asyncio.wait_for(client.call("scene_open", path=path, **kwargs), 12)
        await native.session(lab.a, "ready")
    await codex.call("project_run", autosave=False)
    await native.session(lab.a, "playing")
    status = await codex.call("workspace_status")
    check(status["readiness"] == "playing", status)
    for _ in range(30):
        state = await native.call("editor_state", **pin)
        if state["game_status"]["helper_live"]:
            break
        await asyncio.sleep(0.5)
    check(state["game_status"]["helper_live"], "Game helper did not connect")
    for client, kwargs in [(native, pin), (codex, {})]:
        state = await asyncio.wait_for(client.call("editor_state", **kwargs), 10)
        check(state["is_playing"] and state["game_status"]["helper_live"], state)
        await client.call("game_manage", op="debug_status", **kwargs)
        tree = await client.call("game_manage", op="get_scene_tree", params={"depth": 2}, **kwargs)
        check("MainA" in json.dumps(tree), "Wrong running game")
        await client.call("editor_screenshot", source="game", **kwargs)
        refusal = await client.call(
            "node_create", type="Node", name="MustNotExist", fail=True, **kwargs
        )
        check("EDITOR_NOT_READY" in refusal or "EDITOR_PLAYING" in refusal, refusal)
    await codex.call("game_manage", op="suspend")
    await codex.call("game_manage", op="debug_status")
    await codex.call("game_manage", op="resume")
    await codex.call("project_manage", op="stop")
    await native.session(lab.a, "ready")
    check("MustNotExist" not in str(await codex.call("scene_get_hierarchy")), "Write guard failed")
    await native.call("project_run", autosave=False, **pin)
    await native.session(lab.a, "playing")
    check((await codex.call("workspace_release"))["stopped"], "Last release left editor running")
    return {"states": ["ready", "no_scene", "playing", "suspended", "ready"], "game_images": 2}


async def isolation(lab, native, codex, hub, opencode):
    compare(native.catalog, opencode.catalog)
    check(
        {p["project"] for p in (await hub.call("workspace_projects"))["projects"]} == {"a", "b"},
        "Wrong registry",
    )
    await codex.call("workspace_bind", workspace="slot-01", fail=True)
    lab.prepare(lab.a, "SlotA", "2D", slot=True)
    lab.prepare(lab.b, "MainB", "3D")
    lab.prepare(lab.b, "SlotB", "3D", slot=True)
    a = await codex.call("workspace_bind", workspace="main")
    slot = await codex.call("workspace_bind", workspace="slot-01", thread="beta")
    peer = await hub.call("workspace_bind", project="a", workspace="slot-01")
    check(peer["editor_pid"] == slot["editor_pid"], "Shared editor not reused")
    # Reuse the same IDs as Codex but deliberately reverse the worktrees.
    for thread, workspace, expected in (("alpha", "slot-01", slot), ("beta", "main", a)):
        bound = await opencode.call("workspace_bind", workspace=workspace, thread=thread)
        check(bound["editor_pid"] == expected["editor_pid"], bound)
    other = await hub.call("workspace_bind", project="b", workspace="slot-01")
    main_b = await hub.call("workspace_bind", project="b", workspace="main")
    check(len({x["editor_pid"] for x in (a, slot, other, main_b)}) == 4, "Unexpected PID reuse")
    targets = [
        (codex, {}, "MainA"),
        (codex, {"thread": "beta"}, "SlotA"),
        (hub, {"binding_id": peer["binding_id"]}, "SlotA"),
        (hub, {"binding_id": other["binding_id"]}, "SlotB"),
        (hub, {"binding_id": main_b["binding_id"]}, "MainB"),
        (opencode, {}, "SlotA"),
        (opencode, {"thread": "beta"}, "MainA"),
    ]

    async def verify(client, kwargs, label):
        tree = await client.call("scene_get_hierarchy", **kwargs)
        check(tree["nodes"][0]["name"] == label, tree)
        check(tree["nodes"][0]["type"] == ("Node2D" if label.endswith("A") else "Node3D"), tree)

    await asyncio.gather(*(verify(*t) for t in targets))

    rejected_identities = []
    for label, meta in (
        ("missing", {}),
        ("parent-only", {"sessionId": "alpha"}),
        ("conflicting-codex", {"threadId": "alpha",
                               "x-codex-turn-metadata": {"thread_id": "beta"}}),
        ("empty-codex", {"threadId": "",
                         "x-codex-turn-metadata": {"thread_id": "alpha"}}),
        ("cross-client", {"threadId": "alpha", "ai.opencode/sessionID": "alpha"}),
        ("forged-hub", {"threadId": "hub:" + peer["binding_id"]}),
        ("unbound", {"threadId": "unbound-identity"}),
    ):
        refusal = await codex.conn.request("tools/call", {
            "name": "node_create", "arguments": {"type": "Node", "name": "RejectedIdentity"},
            "_meta": meta,
        })
        check(refusal.get("isError"), f"Accepted {label} identity")
        rejected_identities.append(label)
    await codex.call("node_create", type="Node", name="RejectedIdentity",
                     session_id="forged-editor", fail=True)
    await hub.call("node_create", type="Node", name="RejectedIdentity", fail=True)
    await hub.call("node_create", type="Node", name="RejectedIdentity",
                   binding_id="forged-binding", fail=True)

    # Every client writes a distinct marker, including both projects' slot-01.
    # Independent native sessions verify the exact marker set and saved scene.
    marker_names = ["MarkerCodexMainA", "MarkerCodexSlotA", "MarkerHubSharedSlotA",
                    "MarkerHubSlotB", "MarkerHubMainB", "MarkerOpenCodeSlotA",
                    "MarkerOpenCodeMainA"]

    async def write_marker(client, kwargs, label, marker):
        await client.call("node_create", type="Node", name=marker, **kwargs)
        await client.call("scene_save", **kwargs)

    await asyncio.gather(*(write_marker(*target, marker)
                           for target, marker in zip(targets, marker_names)))
    await asyncio.sleep(2)
    await asyncio.gather(*(verify(*t) for t in targets))
    readbacks = []
    for root, label, expected in [
        (lab.a, "MainA", ["MarkerCodexMainA", "MarkerOpenCodeMainA"]),
        (lab.b, "MainB", ["MarkerHubMainB"]),
        (lab.base / "Game A-slots/slot-01", "SlotA",
         ["MarkerCodexSlotA", "MarkerHubSharedSlotA", "MarkerOpenCodeSlotA"]),
        (lab.base / "Game B-slots/slot-01", "SlotB", ["MarkerHubSlotB"]),
    ]:
        sid = (await native.session(root, "ready"))["session_id"]
        tree = await native.call("scene_get_hierarchy", session_id=sid)
        markers = [n["name"] for n in tree["nodes"] if n["name"].startswith("Marker")]
        check(sorted(markers) == expected, tree)
        check("RejectedIdentity" not in {n["name"] for n in tree["nodes"]}, tree)
        disk = (root / f"{label}.tscn").read_text(encoding="utf8")
        check(all(name in disk for name in expected), f"Missing saved markers in {label}")
        check(not any(name in disk for name in set(marker_names) - set(expected)),
              f"Cross-project marker saved in {label}")
        readbacks.append({"root": label, "project_path": str(root), "markers": sorted(markers),
                          "saved": True})
    for client, kwargs, label in targets[5:]:
        released = await client.call("workspace_release", **kwargs)
        check(not released["stopped"], label)
        await client.call("editor_state", fail=True, **kwargs)
    shared = await codex.call("workspace_release", thread="beta")
    check(not shared["stopped"] and shared["remaining"] == 1, shared)
    await verify(*targets[2])
    await codex.call("editor_state", thread="beta", fail=True)
    for client, kwargs, label in targets[2:5]:
        check((await client.call("workspace_release", **kwargs))["stopped"], label)
        await client.call("editor_state", fail=True, **kwargs)
    await verify(*targets[0])
    check((await codex.call("workspace_release"))["stopped"], "Main still running")
    slot_path = lab.base / "Game A-slots/slot-01"
    git(slot_path, "switch", "--detach", "main")
    await codex.call("workspace_bind", workspace="slot-01", thread="beta", fail=True)
    git(lab.base / "Game B-slots/slot-01", "switch", "--detach", "main")
    observations = []
    for (client, kwargs, label), binding in zip(
        targets, (a, slot, peer, other, main_b, slot, a)
    ):
        observations.append({"client": client.kind, "identity": kwargs.get("thread", "alpha")
                             if client.kind != "hub" else "explicit-binding",
                             "root": label, "editor_pid": binding["editor_pid"]})
    return {"projects": 2, "editors": 4, "bindings": 7, "concurrent_reads": 14,
            "concurrent_writes": 7, "binding_observations": observations,
            "native_readbacks": readbacks, "rejected_identities": rejected_identities}


async def recovery(lab, native, codex, hub):
    external = subprocess.Popen(
        [lab.binary, "--headless", "--editor", "--path", lab.a],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    try:
        s = await native.session(lab.a, "ready", 60)
        check(s["editor_pid"] == external.pid, "External PID mismatch")
        b = await codex.call("workspace_bind", workspace="main")
        check(not b["managed"], b)
        await codex.call("workspace_restart", fail=True)
        check(not (await codex.call("workspace_release"))["stopped"], "External editor closed")
        check(external.poll() is None, "External editor lost")
        await codex.call("workspace_bind", workspace="main")
    finally:
        if external.poll() is None:
            external.kill()
        external.wait(10)
    for _ in range(40):
        if (await codex.call("workspace_status"))["readiness"] == "offline":
            break
        await asyncio.sleep(0.5)
    else:
        raise AssertionError("Crashed session stayed registered")
    refused = await codex.call("editor_state", fail=True)
    check("workspace_bind" in refused and "offline" in refused, refused)
    check((await codex.call("workspace_status"))["readiness"] == "offline",
          "A regular tool silently restarted the external editor")
    rebound = await codex.call("workspace_bind", workspace="main")
    check(rebound["managed"], "Explicit rebind did not start a managed editor")
    restored = await codex.call("editor_state")
    check(restored["current_scene"] == "res://MainA.tscn", restored)
    after = await native.session(lab.a, "ready")
    check(after["session_id"] != s["session_id"], "Stale session reused")
    from godot_ai.attach.ensure import probe_backend

    original_backend = await probe_backend(lab.http)
    backend_log = lab.base / f"LOCALAPPDATA/godot-ai/runtime/backend-{lab.http}.log"
    backend_pids = re.findall(r"Started server process \[(\d+)\]",
                              backend_log.read_text(encoding="utf-8", errors="replace"))
    check(original_backend is not None and backend_pids, "Missing disposable backend identity")
    os.kill(int(backend_pids[-1]), signal.SIGTERM)
    # A discovery request can recover the backend, but cannot select an editor.
    await native.conn.request("server/discover", {})
    reconnected = await native.session(lab.a, "ready", 60)
    replacement_backend = await probe_backend(lab.http)
    check(replacement_backend.instance_id != original_backend.instance_id,
          "Backend instance did not change")
    check(reconnected["editor_pid"] == after["editor_pid"]
          and reconnected["session_id"] == after["session_id"],
          "Backend recovery changed the editor target")
    check((await codex.call("editor_state"))["current_scene"] == "res://MainA.tscn",
          "Backend recovery changed the routed scene")
    # Kill only the managed editor returned for this disposable project.
    os.kill(after["editor_pid"], signal.SIGTERM)
    for _ in range(40):
        if (await codex.call("workspace_status"))["readiness"] == "offline":
            break
        await asyncio.sleep(0.5)
    else:
        raise AssertionError("Managed crashed session stayed registered")
    refused = await codex.call("editor_state", fail=True)
    check("workspace_bind" in refused, refused)
    recovered = await codex.call("workspace_bind", workspace="main")
    after_crash = await native.session(lab.a, "ready")
    check(recovered["managed"] and after_crash["editor_pid"] != after["editor_pid"], recovered)
    check(after_crash["session_id"] != after["session_id"], "Managed stale session reused")
    check((await codex.call("editor_state"))["current_scene"] == "res://MainA.tscn",
          "Managed crash recovery changed the target")
    fresh = await codex.call("workspace_restart")
    check(fresh["managed"] and fresh["editor_pid"] != after_crash["editor_pid"], fresh)
    check(not started(after_crash["editor_pid"]), "Old editor still running")
    await codex.call("scene_manage", op="close", params={"path": "res://MainA.tscn"})
    await native.session(lab.a, "no_scene")
    check((await codex.call("workspace_release"))["stopped"], "Empty editor not released")
    return {"external_preserved": True, "offline_requires_rebind": True,
            "crash_recovered": True, "backend_recovered": True,
            "managed_crash_recovered": True, "restart_verified": True}
