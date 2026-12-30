"""Godot editor discovery and ownership. Called under the workspace lock."""

import asyncio
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from workspaces import RoutingError

# These sessions can receive calls. Only the backend knows per-tool write guards.
IDLE_STATES = ("ready", "no_scene")
ROUTABLE = (*IDLE_STATES, "playing")


def editor_binary():
    override = os.environ.get("GODOT_AI_EDITOR")
    candidates = []
    if override:
        candidates.append(Path(override))
    else:
        for name in ("godot4", "godot"):
            found = shutil.which(name)
            if found:
                candidates.append(Path(found))
        if os.name == "nt":
            program_files = Path(os.environ.get("ProgramFiles", "C:/Program Files"))
            for folder in (program_files / "Godot", Path(Path(__file__).resolve().anchor)):
                candidates.extend(sorted(folder.glob("Godot_v4.*-stable_win64.exe"), reverse=True))
    for binary in candidates:
        if binary.is_dir():
            binary = binary / binary.name
        if (binary.is_absolute() and binary.is_file()
                and not binary.stem.lower().endswith("_console")
                and (os.name != "nt" or binary.suffix.lower() == ".exe")):
            return binary.resolve()
    raise RoutingError("Set GODOT_AI_EDITOR to the absolute Godot editor path (not console).")


def select_session(sessions, root):
    matches = [
        s for s in sessions if s.get("project_path") and Path(s["project_path"]).resolve() == root
    ]
    if len(matches) > 1:
        raise RoutingError(f"Multiple Godot editors match {root}. Close duplicates first.")
    if matches and (not matches[0].get("session_id") or not matches[0].get("editor_pid")):
        raise RoutingError("Godot returned incomplete session metadata")
    return matches[0] if matches else None


async def list_sessions(invoke):
    result = await invoke("session_manage", {"op": "list"})
    data = result.get("structuredContent") or {}
    if result.get("isError") or not isinstance(data.get("sessions"), list):
        raise RoutingError("Cannot list Godot sessions. Check godot-ai attach and ports 8001/8002.")
    return data["sessions"]


def started(pid):
    """Windows process creation time distinguishes a live editor from a reused PID."""
    import ctypes as c
    from ctypes import wintypes as w

    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = w.HANDLE
    handle = kernel.OpenProcess(0x1000, False, int(pid))
    if not handle:
        if c.get_last_error() == 87:
            return None
        raise c.WinError(c.get_last_error())
    try:
        exit_code = w.DWORD()
        if not kernel.GetExitCodeProcess(w.HANDLE(handle), c.byref(exit_code)):
            raise c.WinError(c.get_last_error())
        if exit_code.value != 259:  # STILL_ACTIVE
            return None
        times = [w.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(w.HANDLE(handle), *(c.byref(t) for t in times)):
            raise c.WinError(c.get_last_error())
        return times[0].dwHighDateTime << 32 | times[0].dwLowDateTime
    finally:
        kernel.CloseHandle(w.HANDLE(handle))


def external_editor(root):
    # A manually started editor can be loading before its plugin registers.
    command = r"""
$ErrorActionPreference='Stop'
Get-CimInstance Win32_Process -Filter "Name LIKE 'Godot%.exe'" | ForEach-Object {
    if ($_.CommandLine -match '(?:^|\s)(?:--editor|-e)(?:\s|$)' -and
        $_.CommandLine -match '--path\s+(?:"([^"]+)"|(\S+))') {
        $p = ($Matches[1] + $Matches[2]).TrimEnd('\','/').Replace('/','\')
        if ($p -eq $env:ROUTER_PROJECT) { Write-Output $_.ProcessId }
    }
}
"""
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
        env={**os.environ, "ROUTER_PROJECT": str(root)},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=12,
        check=True,
    )
    return bool(result.stdout.strip())


class Editor:
    def __init__(self, pool, name, invoke):
        self.root = pool.path(name)
        self.owner = pool.state / (name + ".json")
        self.log = pool.state / (name + ".log")
        self.invoke = invoke

    def owned_pid(self):
        if not self.owner.exists():
            return None
        record = json.loads(self.owner.read_text(encoding="utf-8"))
        pid = record["pid"]
        if record["created"] and started(pid) == record["created"]:
            return pid
        self.owner.unlink(missing_ok=True)
        return None

    def launch(self):
        binary = editor_binary()
        # Start the editor itself so the tracked PID is the plugin's editor_pid.
        with self.log.open("wb") as output:
            proc = subprocess.Popen(
                [binary, "--headless", "--editor", "--path", self.root],
                cwd=self.root,
                env={**os.environ, "GODOT_AI_ALLOW_HEADLESS": "1"},
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        record = {"pid": proc.pid, "created": started(proc.pid)}
        tmp = self.owner.with_suffix(".tmp")
        tmp.write_text(json.dumps(record), encoding="utf-8")
        tmp.replace(self.owner)
        return proc

    async def find(self):
        return select_session(await list_sessions(self.invoke), self.root)

    async def ensure(self, auto_start):
        deadline = time.monotonic() + 90
        delay = 0.06
        launched = None
        checked = False
        ready_pid = None
        while True:
            session = await self.find()
            if not session and not auto_start:
                raise RoutingError(
                    "The bound editor is offline. Reopen the same project's editor, or call "
                    "workspace_bind with the same workspace to explicitly start a managed editor. "
                    "No tool was dispatched."
                )
            if session and session.get("readiness") in ROUTABLE:
                if launched and launched.pid != session["editor_pid"]:
                    raise RoutingError(
                        "Another editor appeared during startup. Check for duplicates."
                    )
                # During startup the plugin can briefly advertise ready before
                # the first scan starts importing. Confirm a second sample.
                if not launched or ready_pid == session["editor_pid"]:
                    return session
                ready_pid = session["editor_pid"]
            else:
                ready_pid = None
            if launched and launched.poll() is not None:
                raise RoutingError(f"Godot exited during startup. See {self.log}")
            if not session and not checked and auto_start:
                checked = True
                if not self.owned_pid() and not await asyncio.to_thread(external_editor, self.root):
                    launched = self.launch()
            if time.monotonic() >= deadline:
                raise RoutingError(
                    f"No ready session for {self.root}. Check plugin, ports and {self.log}"
                )
            # Between tests a running editor can report importing for a single
            # frame. Recheck briefly, then back off. Keep cold starts at 1 Hz.
            await asyncio.sleep(delay if session and not launched else 1)
            delay = min(1, delay * 2)

    async def stop(self):
        pid = self.owned_pid()
        if not pid:
            return False
        # A completed test may briefly leave the editor marked busy or importing.
        stop_requested = False
        for _ in range(30):
            session = await self.find()
            if self.owned_pid() != pid:
                return False
            if session and session["editor_pid"] != pid:
                raise RoutingError("Editor PID changed. Refusing to stop another process.")
            if session and session.get("readiness") in IDLE_STATES:
                break
            if session and session.get("readiness") == "playing" and not stop_requested:
                reply = await self.invoke(
                    "project_manage", {"op": "stop", "session_id": session["session_id"]}
                )
                if reply.get("isError"):
                    raise RoutingError("Could not stop managed game. Check workspace_status.")
                stop_requested = True
            await asyncio.sleep(1)
        else:
            raise RoutingError(
                "Owned editor is not ready. Check workspace_status and retry release."
            )
        result = await self.invoke(
            "editor_manage", {"op": "quit", "params": {}, "session_id": session["session_id"]}
        )
        if result.get("isError"):
            raise RoutingError("Editor refused quit. Check for unsaved changes.")
        for _ in range(60):
            await asyncio.sleep(0.25)
            if not self.owned_pid() and not await self.find():
                return True
        raise RoutingError("Editor has not exited. Check for unsaved changes.")
