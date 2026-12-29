"""Replay each discovered name against a recording upstream, never a live writer."""

from project_hub import ProjectHub
from protocol import check
from router import Router, result
from workspaces import Pool


class Recorder:
    def __init__(self, root):
        self.session = {
            "session_id": "pinned",
            "project_path": str(root),
            "editor_pid": 123,
            "readiness": "ready",
        }
        self.calls = []

    async def call(self, name, args, meta=None):
        if name == "session_manage" and args.get("op") == "list":
            return result({"sessions": [self.session]})
        self.calls.append((name, args))
        return result({"echo": args})


async def replay(lab, names):
    recorder = Recorder(lab.a)
    allowed = set(names) - {"session_activate"}
    for hub_mode in (False, True):
        router = ProjectHub(lab.registry, recorder) if hub_mode else Router(Pool(lab.a), recorder)
        (router.catalog if hub_mode else router).allowed = allowed

        async def invoke(name, **args):
            msg = await router.handle(
                "tools/call", dict(name=name, arguments=args, _meta={"threadId": "probe"})
            )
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
        finally:
            await invoke("workspace_release", **key)
            if hub_mode:
                await router.close()
            else:
                await router.cache.close()
    return len(allowed)
