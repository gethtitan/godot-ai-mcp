"""Short-lived, process-local hints. Never start an editor from the refresh task."""

import asyncio
import time
from dataclasses import dataclass

from editors import ROUTABLE, list_sessions, select_session
from workspaces import Lease, RoutingError


@dataclass
class Entry:
    lease: Lease
    session: dict
    checked: float
    used: float


class SessionCache:
    REFRESH = 1.5
    MAX_AGE = 3.0
    IDLE = 12.0

    def __init__(self, pool, upstream, clock=time.monotonic):
        self.pool = pool
        self.upstream = upstream
        self.clock = clock
        self.entries = {}
        self.task = None

    def discard(self, name):
        self.entries.pop(name, None)

    def clear(self):
        self.entries.clear()

    def remember(self, lease, session, editor):
        # External GUI sessions have no trusted process birth time. Always
        # resolve those through the live registry, even on a busy thread.
        if editor.owned_pid() != session["editor_pid"]:
            self.discard(lease.name)
            return
        now = self.clock()
        self.entries[lease.name] = Entry(lease, session, now, now)
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self._run())

    def get(self, lease, editor):
        entry = self.entries.get(lease.name)
        if entry is None:
            return None
        now = self.clock()
        if (
            entry.lease != lease
            or now - entry.checked >= self.MAX_AGE
            or now - entry.used >= self.IDLE
            or editor.owned_pid() != entry.session["editor_pid"]
        ):
            self.discard(lease.name)
            return None
        entry.used = now
        return entry.session

    async def refresh(self):
        now = self.clock()
        for name, entry in list(self.entries.items()):
            if now - entry.used >= self.IDLE:
                self.discard(name)
        if not self.entries:
            return
        # One list call for all slots. A late response must not resurrect a
        # released lease or overwrite a foreground lookup after a restart.
        snapshot = self.entries.copy()
        try:
            sessions = await list_sessions(self.upstream.call)
        except (RoutingError, OSError):
            sessions = []
        for name, entry in snapshot.items():
            if self.entries.get(name) is not entry:
                continue
            try:
                current = select_session(sessions, self.pool.path(name))
            except (RoutingError, OSError, TypeError, AttributeError):
                current = None
            if (
                not current
                or current.get("readiness") not in ROUTABLE
                or current["editor_pid"] != entry.session["editor_pid"]
                or current["session_id"] != entry.session["session_id"]
            ):
                self.discard(name)
            else:
                entry.session = current
                entry.checked = now

    async def _run(self):
        while self.entries:
            await asyncio.sleep(self.REFRESH)
            await self.refresh()

    async def close(self):
        self.clear()
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
