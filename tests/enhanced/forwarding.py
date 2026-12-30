"""Replay each discovered name against a recording upstream, never a live writer."""

from project_hub import ProjectHub
from protocol import check
from router import Router, result
from workspaces import Pool


class Recorder:
    def __init__(self, root, names):
        self.session = {
            "session_id": "pinned",
            "project_path": str(root),
            "editor_pid": 123,
            "readiness": "ready",
        }
        self.tools = [
            {"name": name, "inputSchema": {"properties": {"session_id": {}}}}
            for name in names
        ]
        self.calls = []
        self.response = None

    async def request(self, method, params):
        return {"tools": self.tools}

    async def call(self, name, args, meta=None):
        if name == "session_manage" and args.get("op") == "list":
            return result({"sessions": [self.session]})
        self.calls.append((name, args))
        return self.response if self.response is not None else result({"echo": args})


async def replay(lab, names):
    recorder = Recorder(lab.a, names)
    allowed = set(names) - {"session_activate"}
    for hub_mode in (False, True):
        router = ProjectHub(lab.registry, recorder) if hub_mode else Router(Pool(lab.a), recorder)
        (router.catalog if hub_mode else router).allowed = allowed

        async def invoke(name, raw=False, **args):
            msg = await router.handle(
                "tools/call", dict(name=name, arguments=args, _meta={"threadId": "probe"})
            )
            if raw:
                return msg
            check(not msg["isError"], msg)
            return msg["structuredContent"]

        bound = await invoke(
            "workspace_bind", workspace="main", **({"project": "a"} if hub_mode else {})
        )
        key = {"binding_id": bound["binding_id"]} if hub_mode else {}
        try:
            for name in sorted(allowed):
                args = {
                    "op": "probe",
                    "params": {"unicode": "进度", "flag": False, "values": [0, None, {}]},
                }
                recorder.calls.clear()
                reply = await invoke(name, **args, **key)
                expected = dict(args, session_id="pinned")
                check(recorder.calls == [(name, expected)] and reply == {"echo": expected}, name)
                for is_error in (False, True):
                    recorder.response = {
                        "resultType": "complete",
                        "content": [
                            {"type": "text", "text": "文本 result\nwith newline"},
                            {"type": "image", "mimeType": "image/png", "data":
                             "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
                             "/x8AAwMCAO+a7ioAAAAASUVORK5CYII="},
                        ],
                        "structuredContent": {"nested": [False, None, {"value": "进度"}]},
                        "isError": is_error,
                        "_meta": {"example/result": {"cursor": 0}},
                    }
                    recorder.calls.clear()
                    reply = await invoke(name, raw=True, **args, **key)
                    check(reply == recorder.response, f"Result changed: {name}, error={is_error}")
                    check(recorder.calls == [(name, expected)], f"Duplicate call: {name}")
                recorder.response = None
        finally:
            await invoke("workspace_release", **key)
            if hub_mode:
                await router.close()
            else:
                await router.cache.close()
    return len(allowed)
