"""Disposable Windows lab. Never attach to the user's projects or default ports."""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ROUTER = ROOT / "plugin/addons/godot_ai_router"


def git(path, *args):
    return subprocess.check_output(
        [
            "git",
            "-C",
            path,
            "-c",
            "user.email=fixture@example.invalid",
            "-c",
            "user.name=Fixture",
            "-c",
            "commit.gpgSign=false",
            "-c",
            "core.hooksPath=NUL",
            *args,
        ],
        text=True,
        encoding="utf8",
    ).strip()


def ports():
    with socket.socket() as a, socket.socket() as b:
        a.bind(("127.0.0.1", 0))
        b.bind(("127.0.0.1", 0))
        return a.getsockname()[1], b.getsockname()[1]


class Lab:
    def __init__(self):
        from editors import editor_binary
        from install import template

        if sys.platform != "win32":
            raise RuntimeError("The live lab needs Windows and Godot 4.8")
        self.binary = editor_binary()
        self.version = subprocess.check_output([self.binary, "--version"], text=True).strip()
        if not self.version.startswith("4.8."):
            raise RuntimeError(f"Expected Godot 4.8, got {self.version}")
        if not shutil.which("uvx"):
            raise RuntimeError("Put uvx on PATH")
        self.base = Path(tempfile.mkdtemp(prefix="godot-enhanced-")).resolve()
        print("Lab:", self.base, self.version, flush=True)
        self.a = self.base / "Game A"
        self.b = self.base / "Game B"
        self.registry = self.base / "projects.json"
        self.registry.write_text(json.dumps({"a": str(self.a), "b": str(self.b)}), encoding="utf8")
        self.http, self.ws = ports()
        cfg = tomllib.loads(template(self.http, self.ws))["mcp_servers"]["godot-ai"]
        self.backend = cfg["args"][2:]
        if os.environ.get("GODOT_AI_TEST_LOCAL_BACKEND") == "1":
            self.backend = [sys.executable, "-B", "-m", "godot_ai", "attach",
                            "--port", str(self.http), "--ws-port", str(self.ws),
                            "--disable-telemetry"]
            # A backend crash also exercises the plugin's launch/reprobe path.
            # Keep that path on this source interpreter, not a published uvx build.
            os.environ["GODOT_AI_VENV_PYTHON"] = sys.executable
        for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
            os.environ.pop(key, None)
        # This runner executes in a dedicated process. Keep the uv package cache shared.
        os.environ.setdefault("UV_CACHE_DIR", str(Path(os.environ["LOCALAPPDATA"]) / "uv/cache"))
        for key in ("APPDATA", "LOCALAPPDATA", "CODEX_HOME", "DSH_HOME", "HOME", "USERPROFILE"):
            directory = self.base / key
            directory.mkdir()
            os.environ[key] = str(directory)
        os.environ.update(
            GODOT_AI_EDITOR=str(self.binary),
            GODOT_AI_DISABLE_TELEMETRY="true",
            GODOT_AI_ALLOW_HEADLESS="1",
            PYTHONDONTWRITEBYTECODE="1",
        )
        settings = self.base / "APPDATA/Godot/editor_settings-4.8.tres"
        settings.parent.mkdir()
        settings.write_text(
            '[gd_resource type="EditorSettings" format=3]\n\n[resource]\n'
            "godot_ai/auto_reconfigure_clients = false\n"
            'godot_ai/v4_endpoint_ports = {\n"http_port": %d,\n"ws_port": %d\n}\n'
            % (self.http, self.ws),
            encoding="utf8",
        )

    def prepare(self, root, label, dimension, slot=False):
        path = root
        if slot:
            path = self.base / (root.name + "-slots") / "slot-01"
            git(root, "worktree", "add", "-q", "-b", "test-slot", str(path))
        else:
            root.mkdir()
            git(root, "init", "-q", "-b", "main")
            git(root, "commit", "--allow-empty", "-qm", "Fixture")
        for name in ("godot_ai", "godot_ai_router"):
            shutil.copytree(
                ROUTER.parent / name,
                path / "addons" / name,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
        (path / "project.godot").write_text(
            'config_version=5\n[application]\nconfig/name="%s"\nrun/main_scene="res://%s.tscn"\n'
            'config/features=PackedStringArray("4.8")\n[autoload]\n'
            '_mcp_game_helper="*res://addons/godot_ai/runtime/game_helper.gd"\n'
            '[editor_plugins]\nenabled=PackedStringArray("res://addons/godot_ai/plugin.cfg")\n'
            '[rendering]\nrenderer/rendering_method="gl_compatibility"\n' % (label, label),
            encoding="utf8",
        )
        (path / f"{label}.tscn").write_text(
            '[gd_scene format=3]\n\n[node name="%s" type="Node%s"]\n' % (label, dimension),
            encoding="utf8",
        )
        with (self.base / f"{label}.log").open("w") as log:
            subprocess.run(
                [self.binary, "--headless", "--import", "--path", path],
                stdout=log,
                stderr=log,
                check=True,
                timeout=120,
            )
        print("Imported", label, flush=True)
        return path
