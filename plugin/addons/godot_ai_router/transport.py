"""Line-delimited MCP stdio. Multiplex calls so separate worktrees can run concurrently."""

import asyncio
import itertools
import json
import sys
import threading

from protocol_trace import record
from workspaces import RoutingError

VERSION = "2026-07-28"
VERSION_KEY = "io.modelcontextprotocol/protocolVersion"
CAPABILITIES_KEY = "io.modelcontextprotocol/clientCapabilities"


class ProtocolError(Exception):
    """An upstream JSON-RPC error, distinct from a tool execution failure."""

    def __init__(self, error):
        self.error = error
        super().__init__(error.get("message", "Upstream protocol error"))


def _request_params(params):
    return {
        **params,
        "_meta": {**params.get("_meta", {}), VERSION_KEY: VERSION, CAPABILITIES_KEY: {}},
    }


def _complete_result(message):
    result = message.get("result")
    if not isinstance(result, dict) or result.get("resultType") != "complete":
        raise RoutingError("Invalid upstream MCP resultType. Expected 'complete'.")
    return result


def emit(message):
    sys.stdout.buffer.write(json.dumps(message, ensure_ascii=False).encode() + b"\n")
    sys.stdout.buffer.flush()


class Attach:
    def __init__(self, command):
        self.command = command
        self.ids = itertools.count(1)
        self.pending = {}
        self.subscriptions = {}
        self.progress_tokens = {}

    async def start(self):
        self.proc = await asyncio.create_subprocess_exec(
            *self.command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            limit=128 * 1024 * 1024,
        )
        self.reader = asyncio.create_task(self.read())

    async def read(self):
        try:
            async for line in self.proc.stdout:
                msg = json.loads(line)
                if "method" in msg:
                    sid = (msg.get("params", {}).get("_meta") or {}).get(
                        "io.modelcontextprotocol/subscriptionId"
                    )
                    queue = self.subscriptions.get(sid)
                    if queue is not None:
                        try:
                            queue.put_nowait(msg)
                        except asyncio.QueueFull:
                            # End a slow stream rather than block unrelated callers.
                            self.subscriptions.pop(sid, None)
                            while not queue.empty():
                                queue.get_nowait()
                            queue.put_nowait(RoutingError("Subscription backlog full. Re-listen."))
                        continue
                    if "id" in msg:
                        self.send(
                            {"id": msg["id"], "error": {"code": -32601, "message": "Unsupported"}}
                        )
                    elif msg["method"] == "notifications/progress":
                        params = msg.get("params", {})
                        token = params.get("progressToken")
                        if type(token) is int and token in self.progress_tokens:
                            future = self.pending.get(token)
                            if future is not None and not future.done():
                                emit({**msg, "params": {
                                    **params, "progressToken": self.progress_tokens[token],
                                }})
                    continue
                queue = self.subscriptions.get(msg.get("id"))
                if queue is not None:
                    if queue.full():
                        while not queue.empty():
                            queue.get_nowait()
                        queue.put_nowait(RoutingError("Subscription backlog full. Re-listen."))
                    else:
                        queue.put_nowait(msg)
                    continue
                future = self.pending.get(msg.get("id"))
                if future and not future.done():
                    future.set_result(msg)
        finally:
            for queue in self.subscriptions.values():
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(RoutingError("Subscription lost. Re-listen and refresh tools."))
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(
                        RoutingError("Godot AI attach disconnected. Reconnect MCP.")
                    )

    def send(self, msg):
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", **msg}).encode() + b"\n")

    async def request(self, method, params, timeout=330):
        if self.reader.done():
            raise RoutingError("Godot AI attach exited. Reconnect MCP.")
        key = next(self.ids)
        future = self.pending[key] = asyncio.get_running_loop().create_future()
        try:
            params = _request_params(params)
            progress_token = params["_meta"].get("progressToken")
            if type(progress_token) in (str, int):
                self.progress_tokens[key] = progress_token
                params["_meta"]["progressToken"] = key
            self.send({"id": key, "method": method, "params": params})
            msg = await asyncio.wait_for(future, timeout)
            if "error" in msg:
                raise ProtocolError(msg["error"])
            result = _complete_result(msg)
            boundary = (
                "client-router"
                if any(str(arg).endswith(("router.py", "project_hub.py")) for arg in self.command)
                else "router-attach"
            )
            record(boundary, method, params["_meta"][VERSION_KEY], "complete")
            return result
        except (TimeoutError, asyncio.CancelledError):
            self.send({"method": "notifications/cancelled", "params": {"requestId": key}})
            raise
        finally:
            self.progress_tokens.pop(key, None)
            del self.pending[key]

    async def listen(self, params):
        if self.reader.done():
            raise RoutingError("Godot AI attach exited. Reconnect MCP.")
        if len(self.subscriptions) >= 128:
            raise RoutingError("Subscription limit reached. Close an existing subscription.")
        key = next(self.ids)
        queue = asyncio.Queue(maxsize=128)
        self.subscriptions[key] = queue
        try:
            self.send(
                {"id": key, "method": "subscriptions/listen", "params": _request_params(params)}
            )
            while True:
                message = await queue.get()
                if isinstance(message, Exception):
                    raise message
                if "error" in message:
                    raise ProtocolError(message["error"])
                if "result" in message:
                    _complete_result(message)
                    yield message
                    return
                yield message
        finally:
            self.subscriptions.pop(key, None)
            self.send({"method": "notifications/cancelled", "params": {"requestId": key}})

    async def call(self, name, args, meta=None):
        params = {"name": name, "arguments": args}
        if meta and "progressToken" in meta:
            params["_meta"] = {"progressToken": meta["progressToken"]}
        return await self.request("tools/call", params, 12 if name == "session_manage" else 330)

    async def close(self):
        self.proc.stdin.close()
        try:
            await asyncio.wait_for(self.proc.wait(), 5)
        except TimeoutError:
            self.proc.terminate()
            await self.proc.wait()
        await self.reader


async def serve(handler):
    loop = asyncio.get_running_loop()
    incoming = asyncio.Queue()
    tasks = {}

    def read_input():
        for line in sys.stdin.buffer:
            loop.call_soon_threadsafe(incoming.put_nowait, line)
        loop.call_soon_threadsafe(incoming.put_nowait, None)

    async def reply(key, method, params):
        try:
            meta = params.get("_meta") if isinstance(params, dict) else None
            error = None
            if (
                not isinstance(meta, dict)
                or not isinstance(meta.get(VERSION_KEY), str)
                or not isinstance(meta.get(CAPABILITIES_KEY), dict)
            ):
                error = {
                    "code": -32602,
                    "message": "Every request requires MCP 2026-07-28 version "
                    "and object clientCapabilities metadata.",
                }
            elif meta[VERSION_KEY] != VERSION:
                error = {
                    "code": -32022,
                    "message": "Upgrade the client to MCP 2026-07-28; "
                    "legacy negotiation is unsupported.",
                    "data": {"supported": [VERSION], "requested": meta[VERSION_KEY]},
                }
            if error is not None:
                emit({"jsonrpc": "2.0", "id": key, "error": error})
                return
            if method == "subscriptions/listen":
                stream = handler.__self__.listen(params)
                try:
                    async for message in stream:
                        message = dict(message)
                        field = "params" if "method" in message else "result"
                        if field in message:
                            body = dict(message[field])
                            body["_meta"] = {
                                **body.get("_meta", {}),
                                "io.modelcontextprotocol/subscriptionId": key,
                            }
                            message[field] = body
                        if "id" in message:
                            message["id"] = key
                        emit(message)
                finally:
                    await stream.aclose()
                return
            result = await handler(method, params)
            emit({"jsonrpc": "2.0", "id": key, "result": result})
        except ProtocolError as exc:
            emit({"jsonrpc": "2.0", "id": key, "error": exc.error})
        except Exception as exc:
            emit(
                {
                    "jsonrpc": "2.0",
                    "id": key,
                    "error": {
                        "code": -32601 if isinstance(exc, NotImplementedError) else -32603,
                        "message": str(exc) or type(exc).__name__,
                    },
                }
            )

    def forget(key, task):
        if tasks.get(key) is task:
            tasks.pop(key, None)

    threading.Thread(target=read_input, daemon=True).start()
    while (line := await incoming.get()) is not None:
        try:
            msg = json.loads(line)
            method, params = msg["method"], msg.get("params") or {}
        except (ValueError, KeyError, TypeError):
            emit(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": "Invalid request"},
                }
            )
            continue
        if method == "notifications/cancelled":
            request_id = params.get("requestId")
            task = tasks.get(request_id) if type(request_id) in (str, int) else None
            if task:
                task.cancel()
        elif "id" in msg:
            key = msg["id"]
            if type(key) not in (str, int) or (key in tasks and not tasks[key].done()):
                emit({"jsonrpc": "2.0", "id": None, "error": {
                    "code": -32600, "message": "Invalid or already active request ID",
                }})
                continue
            task = tasks[key] = asyncio.create_task(reply(key, method, params))
            # A cancellation before reply's first step never enters its try/finally.
            task.add_done_callback(lambda done, key=key: forget(key, done))
    pending = list(tasks.values())
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
