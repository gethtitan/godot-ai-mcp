"""Edit only mcp.servers.godot-ai, keeping unrelated JSONC text intact."""

import json
import re
import tomllib


def config_path(root):
    candidates = [
        root / folder / name
        for folder in ("", ".opencode")
        for name in ("opencode.json", "opencode.jsonc")
    ]
    found = [p for p in candidates if p.exists() or p.is_symlink()]
    if len(found) > 1:
        raise ValueError("Multiple OpenCode project configs. Consolidate them before installing.")
    return found[0] if found else candidates[0]


def server(section):
    cfg = tomllib.loads(section)["mcp_servers"]["godot-ai"]
    return {
        "type": "local",
        "command": [cfg["command"], *cfg["args"]],
        "protocol": "2026-07-28",
        "timeout": {
            "startup": cfg["startup_timeout_sec"] * 1000,
            "catalog": 60000,
            "execution": cfg["tool_timeout_sec"] * 1000,
        },
    }


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate OpenCode config key.")
    return obj


# Mask comments and trailing commas without moving JSON token offsets.
STRING = r'"(?:[^"\\]|\\.)*"'
TOKEN = re.compile(STRING + r"|//[^\r\n]*|/\*.*?\*/", re.S)


def parse(text):
    clean = TOKEN.sub(lambda m: m[0] if m[0][0] == '"' else " " * len(m[0]), text)

    # Skip strings here too: a shell argument can contain literal ",}".
    def trailing(match):
        if match[0] != ",":
            return match[0]
        pos = match.start() - 1
        while pos >= 0 and clean[pos].isspace():
            pos -= 1
        return " " if pos >= 0 and clean[pos] not in "{[," else ","

    clean = re.sub(STRING + r"|,(?=\s*[\]}])", trailing, clean)
    return clean, json.loads(clean, object_pairs_hook=unique)


def member(clean, start, key):
    """Find a direct child's value span in a validated object."""
    decode = json.JSONDecoder().raw_decode
    pos = start + 1
    while True:
        pos = clean.index('"', pos)
        name, pos = decode(clean, pos)
        pos = clean.index(":", pos) + 1
        while clean[pos].isspace():
            pos += 1
        _, end = decode(clean, pos)
        if name == key:
            return pos, end
        pos = end


def merge(text, entry):
    text = text if text.strip() else "{}\n"
    clean, expected = parse(text)
    keys = ("mcp", "servers", "godot-ai")
    if not isinstance(expected, dict):
        raise ValueError("Expected an OpenCode configuration object.")
    start = clean.index("{")
    if isinstance(expected.get("mcp"), dict) and "godot-ai" in expected["mcp"]:
        raise ValueError("Check for legacy MCP configuration before installing OpenCode v2.")
    obj = expected
    for i, key in enumerate(keys):
        indent = "  " * (i + 1)
        if key not in obj:
            value = entry
            for child in reversed(keys[i + 1 :]):
                value = {child: value}
            block = json.dumps(value, indent=2).replace("\n", "\n" + indent)
            insert = "\n" + indent + json.dumps(key) + ": " + block
            insert += "," if obj else "\n" + indent[:-2]
            updated = text[: start + 1] + insert + text[start + 1 :]
            obj[key] = value
            existing = False
            break
        start, end = member(clean, start, key)
        if key == "godot-ai":
            previous = obj[key]
            if isinstance(previous, dict) and previous.get("type") == "local":
                entry = {**previous, **entry}
                if isinstance(previous.get("timeout"), dict):
                    entry["timeout"] = {**entry["timeout"], **previous["timeout"]}
            if obj[key] == entry:
                return text, True
            block = json.dumps(entry, indent=2).replace("\n", "\n" + indent)
            updated = text[:start] + block + text[end:]
            obj[key] = entry
            existing = True
            break
        obj = obj[key]
        if not isinstance(obj, dict):
            raise ValueError(f"Expected an object for OpenCode {key}.")
    if parse(updated)[1] != expected:
        raise ValueError("Could not safely update OpenCode configuration.")
    return updated, existing
