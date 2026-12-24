"""Shared worktree leases. No project paths supplied by an MCP caller are executed."""

import asyncio
import hashlib
import os
import re
import sqlite3
import subprocess
import time
from contextlib import asynccontextmanager, closing, contextmanager
from dataclasses import dataclass
from pathlib import Path


class RoutingError(Exception):
    pass


def caller(meta):
    # sessionId is shared by parent and children. A turn ID changes on follow-up.
    nested = meta.get("x-codex-turn-metadata") or {}
    top, inner = meta.get("threadId"), nested.get("thread_id")
    if top and inner and top != inner:
        raise RoutingError("Conflicting Codex thread identifiers")
    thread = top or inner
    if not isinstance(thread, str) or not thread.strip():
        raise RoutingError("Missing Codex threadId. Cannot choose a workspace safely.")
    return thread


def git(path, *args):
    result = subprocess.run(
        ["git", "-C", str(path), *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        timeout=10,
    )
    if result.returncode:
        raise RoutingError(f"Git check failed in {path}: {result.stderr.strip()}")
    return result.stdout.strip()


@dataclass(frozen=True)
class Lease:
    name: str
    branch: str
    checkout: str


def checkout_stamp(git_dir):
    # A return and a new claim may use the same branch. Ordinary commits do not
    # change the position of the latest checkout entry in Git's HEAD reflog.
    history = git_dir / "logs" / "HEAD"
    if not history.is_file():
        raise RoutingError("Missing HEAD reflog, cannot verify the worktree assignment")
    data = history.read_bytes()
    offset = data.rfind(b"\tcheckout: moving from ")
    line = data[offset:].split(b"\n", 1)[0]
    return str(offset) + ":" + hashlib.sha256(line).hexdigest()


def git_layout(path, common, git_dir):
    # Never infer an assignment from time alone. Verify the actual Git pointers
    # and HEAD on every hit, including removal/relinking of a worktree.
    dot = path / ".git"
    if dot == git_dir == common and dot.is_dir():
        return (dot.stat().st_ino,)
    return (
        dot.read_bytes(),
        (git_dir / "commondir").read_bytes(),
        (git_dir / "gitdir").read_bytes(),
    )


class Pool:
    def __init__(self, root):
        self.common = Path(
            git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
        ).resolve()
        self.main = self.common.parent
        self.state = self.common / "godot-ai-router"
        self._verified = {}
        self.state.mkdir(exist_ok=True)
        with self.database() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS leases "
                "(thread TEXT PRIMARY KEY, name TEXT, branch TEXT, checkout TEXT)"
            )

    @contextmanager
    def database(self):
        with closing(sqlite3.connect(self.state / "leases.db", timeout=5)) as db, db:
            yield db

    def path(self, name):
        if name == "main":
            return self.main
        if not isinstance(name, str) or not re.fullmatch(r"slot-[0-9]{2,}", name):
            raise RoutingError("Expected main or slot-NN")
        return self.main.parent / (self.main.name + "-slots") / name

    def current(self, name):
        path = self.path(name)
        if not (path / "project.godot").is_file() or path.resolve() != path:
            raise RoutingError(f"Invalid worktree: {path}")
        cached = self._verified.get(name)
        if cached:
            directory, layout, lease = cached
            if (
                git_layout(path, self.common, directory) == layout
                and (directory / "HEAD").read_bytes().strip()
                == b"ref: refs/heads/" + lease.branch.encode()
                and checkout_stamp(directory) == lease.checkout
            ):
                return lease
            del self._verified[name]
        info = git(
            path,
            "rev-parse",
            "--path-format=absolute",
            "--show-toplevel",
            "--git-common-dir",
            "--absolute-git-dir",
            "--abbrev-ref",
            "HEAD",
        ).splitlines()
        root, common, git_dir, branch = info
        if Path(root).resolve() != path or Path(common).resolve() != self.common:
            raise RoutingError("Workspace does not belong to this worktree pool")
        if branch == "HEAD":
            raise RoutingError(f"{name} is detached. Claim the slot on a task branch first.")
        directory = Path(git_dir)
        lease = Lease(name, branch, checkout_stamp(directory))
        self._verified[name] = (directory, git_layout(path, self.common, directory), lease)
        return lease

    def lookup(self, thread):
        with self.database() as db:
            row = db.execute(
                "SELECT name,branch,checkout FROM leases WHERE thread=?", (thread,)
            ).fetchone()
        return Lease(*row) if row else None

    def assign(self, thread, lease):
        with self.database() as db:
            db.execute(
                "DELETE FROM leases WHERE name=? AND (branch<>? OR checkout<>?)",
                (lease.name, lease.branch, lease.checkout),
            )
            db.execute(
                "INSERT OR IGNORE INTO leases VALUES(?,?,?,?)",
                (thread, lease.name, lease.branch, lease.checkout),
            )
            if (
                db.execute("SELECT name FROM leases WHERE thread=?", (thread,)).fetchone()[0]
                != lease.name
            ):
                raise RoutingError("Already bound elsewhere. Call workspace_release first.")

    def forget(self, thread):
        with self.database() as db:
            db.execute("DELETE FROM leases WHERE thread=?", (thread,))

    def peers(self, thread, lease):
        with self.database() as db:
            return db.execute(
                "SELECT count(*) FROM leases WHERE thread<>? AND name=? "
                "AND branch=? AND checkout=?",
                (thread, lease.name, lease.branch, lease.checkout),
            ).fetchone()[0]

    @asynccontextmanager
    async def lock(self, name):
        # Per-worktree OS lock, released automatically on process exit. Never hold
        # the shared leases database transaction while waiting on an editor.
        self.path(name)
        with (self.state / (name + ".lock")).open("a+b") as f:
            end = time.monotonic() + 30
            while True:
                try:
                    if os.name == "nt":
                        import msvcrt

                        f.seek(0)
                        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl

                        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() >= end:
                        raise RoutingError(f"{name} busy. Retry after its current tool finishes.")
                    await asyncio.sleep(0.2)
            yield
