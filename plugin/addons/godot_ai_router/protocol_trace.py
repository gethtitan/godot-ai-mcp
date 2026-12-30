"""Opt-in, payload-free protocol evidence for isolated acceptance runs."""

import json
import os


def record(boundary, method, version, outcome):
    path = os.environ.get("GODOT_AI_PROTOCOL_TRACE")
    if path:
        event = dict(boundary=boundary, method=method, version=version, outcome=outcome)
        with open(path, "a", encoding="utf8") as stream:
            stream.write(json.dumps(event) + "\n")
