"""Shared worktree leases. No project paths supplied by an MCP caller are executed."""

import asyncio
import hashlib
import os
import re
import sqlite3
import subprocess
import time
import tomllib
from contextlib import asynccontextmanager, closing, contextmanager
from dataclasses import dataclass
from pathlib import Path


class RoutingError(Exception):
    pass


def caller(meta):
    # sessionId is shared by parent and children. A turn ID changes on follow-up.
    if not isinstance(meta, dict):
        raise RoutingError("Invalid MCP metadata.")
    nested = meta.get("x-codex-turn-metadata", {})
    if not isinstance(nested, dict):
        raise RoutingError("Invalid Codex metadata.")
    if "ai.opencode/sessionID" in meta:
        if "threadId" in meta or "thread_id" in nested:
            raise RoutingError("Conflicting OpenCode and Codex identifiers.")
        session = meta["ai.opencode/sessionID"]
        if not isinstance(session, str) or not session.strip():
            raise RoutingError("Invalid OpenCode sessionID.")
        return "opencode:" + session
    top, inner = meta.get("threadId"), nested.get("thread_id")
    for present, value in (("threadId" in meta, top), ("thread_id" in nested, inner)):
        if present and (not isinstance(value, str) or not value.strip()):
            raise RoutingError("Invalid Codex thread identifier.")
    if "threadId" in meta and "thread_id" in nested and top != inner:
        raise RoutingError("Conflicting Codex thread identifiers")
    thread = top or inner
    if (
        not isinstance(thread, str) or not thread.strip()
        or thread.startswith(("opencode:", "hub:"))
    ):
        raise RoutingError("Expected a Codex threadId or ai.opencode/sessionID.")
    return thread


def git(path, *args):
    # Harness can strip GIT_CONFIG_KEY_* while leaving an orphaned count.
    # Scope the repair to local layout queries. Leave valid overrides intact.
    env = os.environ.copy()
    if "GIT_CONFIG_KEY_0" not in env and args[:1] in (("rev-parse",), ("worktree",)):
        env.pop("GIT_CONFIG_COUNT", None)
    result = subprocess.run(
        ["git", "-C", str(path), *args],
        stdin=subprocess.DEVNULL,
        env=env,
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
        self._slots = {}
        self._stamp = None
        self.config = self.main / ".codex/godot-ai-router.toml"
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

    def _pool_stamp(self):
        def stat(path):
            try:
                s = path.stat()
                return s.st_ino, s.st_mtime_ns, s.st_size
            except FileNotFoundError:
                return None

        return stat(self.common / "worktrees"), stat(self.config)

    def discover(self):
        stamp = self._pool_stamp()
        try:
            settings = tomllib.loads(self.config.read_text("utf-8-sig"))
        except FileNotFoundError:
            settings = {}
        except ValueError as exc:
            raise RoutingError(f"Invalid {self.config}: {exc}") from exc
        roots = settings.get("containers", [str(self.main.parent / (self.main.name + "-slots"))])
        aliases = settings.get("slots", {})
        if not isinstance(roots, list) or not isinstance(aliases, dict):
            raise RoutingError("Expected containers array and slots table")

        def absolute(value):
            if not isinstance(value, str) or not value:
                raise RoutingError("Expected a non-empty path relative to the main worktree")
            return (self.main / value).resolve()

        containers = {absolute(v) for v in roots}
        mapping = {}
        for key, path in aliases.items():
            if not re.fullmatch(r"slot-[0-9]{2,}", key):
                raise RoutingError(f"Invalid slot alias: {key}")
            target = absolute(path)
            if target in mapping or target == self.main:
                raise RoutingError("Duplicate slot path or alias for main")
            mapping[target] = key
        entries = git(self.main, "worktree", "list", "--porcelain", "-z")
        slots = {}
        for record in entries.split("\0\0"):
            fields = record.split("\0")
            if not fields[0].startswith("worktree ") or any(
                f == "bare" or f.startswith("prunable") for f in fields
            ):
                continue
            path = Path(fields[0][9:])
            if path == self.main or path.resolve() != path:
                continue
            name = mapping.get(path)
            if name is None and path.parent in containers:
                name = path.name
            if not name or not re.fullmatch(r"slot-[0-9]{2,}", name):
                continue
            if name in slots:
                raise RoutingError(f"Ambiguous worktree: {name}")
            slots[name] = path
        self._verified.clear()
        self._slots = slots
        self._stamp = stamp

    @staticmethod
    def validate_name(name):
        if name != "main" and (
            not isinstance(name, str) or not re.fullmatch(r"slot-[0-9]{2,}", name)
        ):
            raise RoutingError("Expected main or slot-NN")

    def path(self, name):
        if name == "main":
            return self.main
        self.validate_name(name)
        if name not in self._slots or self._stamp != self._pool_stamp():
            self.discover()
        if name not in self._slots:
            raise RoutingError(f"Unregistered workspace: {name}. Check the worktree pool.")
        return self._slots[name]

    def current(self, name):
        path = self.path(name)
        if not (path / "project.godot").is_file() or path.resolve() != path:
            raise RoutingError(f"Invalid worktree: {path}")
        cached = self._verified.get(name)
        if cached:
            directory, layout, lease = cached
            try:
                same_layout = git_layout(path, self.common, directory) == layout
            except FileNotFoundError:
                same_layout = False
            if (
                same_layout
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
        stamp = checkout_stamp(directory)
        if name != "main":
            registered = (directory / "gitdir").read_text(encoding="utf8").strip()
            if (directory / registered).resolve() != path / ".git":
                raise RoutingError("Worktree registration changed. Bind again.")
            stamp = str(path) + ":" + stamp
        lease = Lease(name, branch, stamp)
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
        self.validate_name(name)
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
