"""Opt-in HTTP protocol evidence, excluding capabilities and request payloads."""

import json
import os


async def record_response(response):
    path = os.environ.get("GODOT_AI_PROTOCOL_TRACE")
    if path and response.request.headers.get("mcp-method"):
        event = {
            "boundary": "attach-http",
            "method": response.request.headers.get("mcp-method"),
            "version": response.request.headers.get("mcp-protocol-version"),
            "outcome": response.status_code,
        }
        with open(path, "a", encoding="utf8") as stream:
            stream.write(json.dumps(event) + "\n")
