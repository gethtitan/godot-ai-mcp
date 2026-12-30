"""Install project-local Codex and OpenCode v2 entries."""
import argparse
import codecs
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

import opencode_config
from editors import editor_binary
from workspaces import RoutingError, git

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
HEADER = "[mcp_servers.godot-ai]"


def ports():
    # Read only the two integer fields, never evaluate EditorSettings as code.
    if os.name == "nt" and os.environ.get("APPDATA"):
        settings = Path(os.environ["APPDATA"]) / "Godot/editor_settings-4.8.tres"
        if settings.is_file():
            data = settings.read_text(encoding="utf-8-sig")
            block = re.search(r"(?ms)^godot_ai/v4_endpoint_ports\s*=\s*\{([^}]*)\}", data)
            if block:
                found = dict(re.findall(r'"(http_port|ws_port)"\s*:\s*(\d+)', block[1]))
                if len(found) == 2:
                    return int(found["http_port"]), int(found["ws_port"])
    return 8642, 9500


def template(http, ws, backend_python=None):
    if http == ws or not all(1024 <= port <= 65535 for port in (http, ws)):
        raise ValueError("Select two distinct TCP ports in 1024..65535.")
    backend = Path(backend_python or sys.executable).resolve()
    if not backend.is_file():
        raise ValueError("Select an installed backend Python with --backend-python.")
    text = (HERE / "config.example.toml").read_text(encoding="utf8")
    command = ["-B", "addons/godot_ai_router/router.py", str(backend), "-B", "-m",
               "godot_ai", "attach", "--port", str(http), "--ws-port", str(ws),
               "--disable-telemetry"]
    text = re.sub(r'(?ms)^args = \[.*?^\]', lambda _: "args = " + json.dumps(command), text)
    return text


def validate_backend(python):
    """Inspect the selected environment without starting a backend or editor."""
    try:
        result = subprocess.run(
            [str(Path(python).resolve()), "-I", "-B", "-c",
             "from godot_ai.transport.security import MCP_PROTOCOL_VERSION; "
             "from godot_ai.middleware.modern_protocol import ModernProtocolOnly; "
             "print(MCP_PROTOCOL_VERSION.decode())"],
            capture_output=True, text=True, timeout=30,
        )
        if result.returncode == 0 and result.stdout.strip() == "2026-07-28":
            return
    except (OSError, subprocess.SubprocessError):
        pass
    raise ValueError("Install the MCP 2026-07-28 backend from the candidate source/wheel "
                     "into a dedicated Python environment, then pass its absolute "
                     "Python path with --backend-python. PyPI 4.6.2 is unsupported.")


def configure_editor_backend(root, python):
    """Keep machine-specific launch paths in Godot's untracked local cache."""
    path = Path(root) / ".godot/godot-ai/backend.json"
    if path.resolve() != path or path.is_symlink():
        raise ValueError("Refusing redirected editor backend configuration")
    data = json.dumps({"protocol": "2026-07-28", "python": str(Path(python).resolve())},
                      indent=2) + "\n"
    if path.exists() and path.read_text(encoding="utf8") == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(data.encode("utf8"))
    temporary = Path(out.name)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def merge(text, section):
    """Only edit a simple explicit server table. Verify all other TOML data survives."""
    parsed = tomllib.loads(text)
    servers = parsed.setdefault("mcp_servers", {})
    if not isinstance(servers, dict):
        raise ValueError("Expected a table of MCP servers")
    old = servers.get("godot-ai")
    new = tomllib.loads(section)["mcp_servers"]["godot-ai"]
    if old == new:
        return text
    if old is None:
        result = text + ("\n\n" if text else "") + section
    else:
        start = re.search(r"(?m)^[ \t]*\[mcp_servers\.godot-ai\][ \t]*(?:#.*)?$", text)
        if not start or not isinstance(old, dict):
            raise ValueError("Use an explicit " + HEADER + " table before migrating.")
        tail = text[start.end():]
        boundary = re.search(r"(?m)^[ \t]*\[\[?[^\n]+\][ \t]*(?:#.*)?$", tail)
        end = start.end() + boundary.start() if boundary else len(text)
        # Preserve custom timeouts, env, and other independent options.
        managed = {"command", "args", "url", "bearer_token_env_var", "http_headers",
                   "env_http_headers"}
        old_block = text[start.end():end]
        lines = old_block.splitlines(keepends=True)
        keep = []
        i = 0
        while i < len(lines):
            line = lines[i]
            i += 1
            if not line.strip() or line.lstrip().startswith("#"):
                keep.append(line)
                continue
            while True:
                try:
                    keys = tomllib.loads(line)
                    break
                except tomllib.TOMLDecodeError:
                    if i >= len(lines):
                        raise ValueError("Cannot safely split existing server options.") from None
                    line += lines[i]
                    i += 1
            if not managed.intersection(keys):
                keep.append(line)
        for key in old.keys() - managed:
            new[key] = old[key]
            section = re.sub(r"(?m)^" + re.escape(key) + r"\s*=.*\n", "", section)
        if old == new:
            return text
        result = text[:start.start()] + section.rstrip() + "".join(keep) + "\n" + text[end:]
    servers["godot-ai"] = new
    if tomllib.loads(result) != parsed:
        raise ValueError("Unsupported table layout; no files changed.")
    return result


def plan(root, section, client):
    path = (root / ".codex/config.toml" if client == "codex"
            else opencode_config.config_path(root))
    if (path.is_symlink() or path.resolve() != path or
            (path.parent.exists() and path.parent.resolve() != path.parent)):
        raise ValueError(f"Refusing to edit a redirected {client} configuration.")
    original = path.read_bytes() if path.exists() else b""
    old = original.decode("utf-8-sig").replace("\r\n", "\n")
    if client == "opencode":
        entry = opencode_config.server(section)
        new, existing = opencode_config.merge(old, entry)
        header = "mcp.servers.godot-ai"
        effective = opencode_config.parse(new)[1]["mcp"]["servers"]["godot-ai"]
        preview = json.dumps({k: effective[k] for k in entry}, indent=2)
    else:
        new = merge(old, section)
        existing = "godot-ai" in tomllib.loads(old).get("mcp_servers", {})
        header, preview = HEADER, section
    if old == new:
        print("Already configured:", path)
        return
    # Do not log old command arguments or credentials.
    print("Replace" if existing else "Add", header, "in", path)
    if existing and client == "codex":
        previous = tomllib.loads(old)["mcp_servers"]["godot-ai"]
        desired = tomllib.loads(new)["mcp_servers"]["godot-ai"]
        print("Changed keys:", sorted(k for k in previous.keys() | desired.keys()
                                    if previous.get(k) != desired.get(k)))
    print(preview)
    return path, original, new, existing


def write_config(root, path, original, new):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        common = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        backups = common / "godot-ai-router/backups"
        backups.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=backups, suffix=path.suffix, delete=False) as backup:
            backup.write(original)
            print("Backup:", backup.name)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        if original.startswith(codecs.BOM_UTF8):
            out.write(codecs.BOM_UTF8)
        out.write(new.replace("\n", "\r\n" if b"\r\n" in original else "\n").encode("utf8"))
    temp = Path(out.name)
    try:
        if (path.read_bytes() if path.exists() else b"") != original:
            raise ValueError("Configuration changed during install. Retry.")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def install(root, section, replace=False, dry_run=False, client="codex"):
    clients = ("codex", "opencode") if client == "all" else (client,)
    changes = [change for name in clients if (change := plan(root, section, name))]
    if dry_run:
        return
    if not replace and any(existing for _, _, _, existing in changes):
        raise ValueError("Review the proposed entry. Re-run with --replace to migrate.")
    for path, original, new, _ in changes:
        write_config(root, path, original, new)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client", choices=("codex", "opencode", "all"), default="codex")
    parser.add_argument("--replace", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--port", type=int)
    parser.add_argument("--ws-port", type=int)
    parser.add_argument("--backend-python", type=Path, default=Path(sys.executable),
                        help="Python environment containing the MCP 2026-07-28 backend")
    args = parser.parse_args()
    try:
        if not (ROOT / "project.godot").is_file() or Path(
            git(ROOT, "rev-parse", "--show-toplevel")
        ).resolve() != ROOT:
            raise ValueError("Install both addons into a Godot project at the Git root.")
        if not shutil.which("python"):
            raise ValueError("Put python on PATH.")
        validate_backend(args.backend_python)
        binary = editor_binary()
        version = subprocess.check_output([binary, "--version"], text=True, timeout=12).strip()
        if not re.match(r"4\.(?:[7-9]|\d{2,})\.", version):
            raise ValueError("Godot 4.7+ required, got " + version)
        print("Godot:", binary, version)
        http, ws = ports()
        section = template(args.port if args.port is not None else http,
                           args.ws_port if args.ws_port is not None else ws, args.backend_python)
        install(ROOT, section, args.replace, args.dry_run, args.client)
        if not args.dry_run:
            configure_editor_backend(ROOT, args.backend_python)
    except (RoutingError, OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
