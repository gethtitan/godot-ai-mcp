"""Manage a user-owned DeepSeek Harness Desktop MCP entry and trusted Git roots."""

import argparse
import json
import os
import sys
import tempfile
import tomllib
from pathlib import Path

from editors import editor_binary
from install import HERE, configure_editor_backend, ports, template, validate_backend
from project_hub import read_projects
from workspaces import RoutingError, git

START = "# BEGIN godot-ai-router desktop"
END = "# END godot-ai-router desktop"
MODULES = (
    "editors", "project_hub", "router", "session_cache", "transport", "workspaces",
    "protocol_trace",
)


def store(path, data, original, backup_dir=None):
    if path.is_symlink() or path.resolve() != path:
        raise ValueError(f"Refusing redirected file {path}")
    if data == original:
        return
    path.parent.mkdir(exist_ok=True, parents=True)
    if original and backup_dir:
        backup_dir.mkdir(exist_ok=True, parents=True)
        with tempfile.NamedTemporaryFile(dir=backup_dir, suffix=path.suffix, delete=False) as bak:
            bak.write(original)
            print("Backup:", bak.name)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(data)
    temp = Path(out.name)
    try:
        if (path.read_bytes() if path.exists() else b"") != original:
            raise ValueError("File changed while editing. Retry.")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def merge_profile(original, entry):
    text = original.decode("utf-8-sig")
    if text.count(START) != text.count(END) or text.count(START) > 1:
        raise ValueError("Incomplete or duplicate desktop entry")
    if START in text:
        start = text.index(START)
        end = text.index(END, start) + len(END)
        if not text[start:end].splitlines()[1].startswith("- insert: "):
            raise ValueError("Desktop entry changed. Inspect the profile before replacing it.")
        text = text[:start] + text[end:].lstrip("\r\n")
    elif entry is None:
        return original
    if entry is not None:
        lines = [s for s in text.splitlines() if s.strip() and not s.lstrip().startswith("#")]
        if lines and not lines[0].startswith("- "):
            raise ValueError("Expected a YAML patch list")
        if "mcp-godot-ai" in text or "serverName: godot-ai" in text:
            raise ValueError("A different Godot AI entry already exists")
        nl = "\r\n" if b"\r\n" in original else "\n"
        if text and not text.endswith("\n"):
            text += nl
        text += nl.join((START, "- insert: " + json.dumps([entry], ensure_ascii=False), END, ""))
    return text.encode("utf-8-sig" if original.startswith(b"\xef\xbb\xbf") else "utf-8")


def register(registry, name, root):
    old = registry.read_bytes() if registry.exists() else b""
    projects = read_projects(registry) if old else {}
    backend_python = None
    if not name.strip():
        raise ValueError("Provide a project name")
    if root is None:
        if name not in projects:
            raise ValueError("Unknown project")
        del projects[name]
    else:
        root = root.resolve()
        if name in projects and projects[name] != root:
            raise ValueError("Remove the old registration before changing the root")
        if any(path == root and alias != name for alias, path in projects.items()):
            raise ValueError("This Git root already has a name")
        if not (root / "project.godot").is_file() or not (root / ".git").is_dir():
            raise ValueError("Choose a Godot project at the main Git worktree root")
        common = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
        if Path(common).resolve() != root / ".git":
            raise ValueError("Unexpected Git common directory")
        cfg = Path("addons/godot_ai/plugin.cfg")
        version = tomllib.loads((root / cfg).read_text(encoding="utf8"))["plugin"]["version"]
        expected = tomllib.loads((HERE.parent / "godot_ai/plugin.cfg").read_text(encoding="utf8"))[
            "plugin"
        ]["version"]
        if version != expected:
            raise ValueError(f"{name} needs Godot AI {expected}, found {version}")
        backend = registry.parent / "backend.json"
        if backend.is_file():
            backend_python = json.loads(backend.read_text(encoding="utf8"))["python"]
            configure_editor_backend(root, backend_python)
        projects[name] = root
    data = json.dumps(projects, default=str, ensure_ascii=False, indent=2) + "\n"
    store(registry, data.encode("utf8"), old)
    if backend_python:
        print(f"Verified editor backend: {name} ({root}) -> {backend_python}")


def configure(home, remove=False, backend_python=None):
    profile = home / "profiles/desktop/cordis.patch.yml"
    base = home / "godot-ai-router"
    original = profile.read_bytes() if profile.exists() else b""
    registry = base / "projects.json"
    projects = read_projects(registry) if not remove and registry.exists() else {}
    entry = None
    if not remove:
        if not profile.parent.is_dir():
            raise ValueError("Start DeepSeek Harness Desktop once before installing")
        section = template(*ports(), backend_python=backend_python)
        server = tomllib.loads(section)["mcp_servers"]["godot-ai"]
        entry = {
            "id": "mcp-godot-ai",
            "name": "@deepseek-ai/dsh-mcp-client",
            "config": {
                "transport": "stdio",
                "serverName": "godot-ai",
                "cwd": str(base),
                "command": sys.executable,
                "args": [
                    "-B",
                    str(base / "project_hub.py"),
                    str(base / "projects.json"),
                    *server["args"][2:],
                ],
                "env": {"GODOT_AI_EDITOR": str(editor_binary())},
                "startupTimeoutMs": 90000,
                "toolCallTimeoutMs": 450000,
            },
        }
    updated = merge_profile(original, entry)
    if not remove:
        backend = json.dumps({"python": str(Path(backend_python or sys.executable).resolve())})
        path = base / "backend.json"
        store(path, backend.encode("utf8"), path.read_bytes() if path.exists() else b"")
        for module in MODULES:
            src = HERE / (module + ".py")
            path = base / src.name
            store(path, src.read_bytes(), path.read_bytes() if path.exists() else b"")
        if not (base / "projects.json").exists():
            store(base / "projects.json", b"{}\n", b"")
    store(profile, updated, original, base / "backups")
    print("Desktop profile:", profile)
    if projects:
        print("Project editor backends are not migrated automatically. Before restarting editors, "
              "run desktop.py add NAME ROOT for each project below, using the exact name/root "
              "after verifying it is trusted. Check each 'Verified editor backend' result. "
              "Remove stale or untrusted registrations with desktop.py remove NAME.")
        for name, root in projects.items():
            print(f"Re-register project: {name} ({root})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    setup = commands.add_parser("install")
    setup.add_argument("--backend-python", type=Path, default=Path(sys.executable),
                       help="Python environment containing the MCP 2026-07-28 backend")
    for name in ("uninstall", "list"):
        commands.add_parser(name)
    add = commands.add_parser("add")
    add.add_argument("name")
    add.add_argument("root", type=Path)
    commands.add_parser("remove").add_argument("name")
    args = parser.parse_args()
    home = Path(os.environ.get("DSH_HOME") or Path.home() / ".dsh").resolve()
    registry = home / "godot-ai-router/projects.json"
    try:
        if args.action in ("install", "uninstall"):
            if args.action == "install":
                validate_backend(args.backend_python)
            configure(home, args.action == "uninstall", getattr(args, "backend_python", None))
            if args.action == "install":
                configure_editor_backend(HERE.parents[1], args.backend_python)
        elif args.action == "list":
            for name, root in read_projects(registry).items():
                print(name, root)
        else:
            register(registry, args.name, getattr(args, "root", None))
    except (OSError, ValueError, RoutingError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
