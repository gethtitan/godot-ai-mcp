import hashlib
import json
import os
import runpy
import subprocess
import sys
import tempfile
import tomllib
import unittest
import zipfile
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plugin/addons/godot_ai_router"))

import opencode_config
from desktop import merge_profile, register
from install import install, template
from recover import backend_command
from workspaces import Pool, RoutingError

ROOT = Path(__file__).resolve().parents[2]


class Distribution(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "game"
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        self.pool = Pool(self.root)
        self.cfg = self.root / ".codex/config.toml"
        self.cfg.parent.mkdir()
        self.section = template(8140, 8141)
        self.output = StringIO()
        self.enterContext(redirect_stdout(self.output))

    def test_harness_filtered_git_environment(self):
        env = dict(os.environ, GIT_CONFIG_COUNT="1")
        env.pop("GIT_CONFIG_KEY_0", None)
        with patch("workspaces.os.environ", env):
            self.assertEqual(Pool(self.root).main, self.root)
            self.assertEqual(os.environ["GIT_CONFIG_COUNT"], "1")

    def test_desktop_patch(self):
        original = b"- id: existing\r\n  config: {}\r\n"
        entry = {"id": "mcp-godot-ai", "name": "@deepseek-ai/dsh-mcp-client"}
        changed = merge_profile(original, entry)
        self.assertTrue(changed.startswith(original))
        self.assertEqual(merge_profile(changed, entry), changed)
        self.assertEqual(merge_profile(changed, None), original)
        with self.assertRaises(ValueError):
            merge_profile(b"- id: mcp-godot-ai\n", entry)

    def test_desktop_registry(self):
        path = self.root.parent / "projects.json"
        with self.assertRaises(ValueError):
            register(path, "game", self.root)
        (self.root / "project.godot").touch()
        cfg = self.root / "addons/godot_ai/plugin.cfg"
        cfg.parent.mkdir(parents=True)
        cfg.write_bytes((ROOT / "plugin/addons/godot_ai/plugin.cfg").read_bytes())
        register(path, "game", self.root)
        self.assertEqual(json.loads(path.read_bytes()), {"game": str(self.root)})
        with self.assertRaises(ValueError):
            register(path, "alias", self.root)
        register(path, "game", None)
        self.assertEqual(json.loads(path.read_bytes()), {})

    def test_migrate(self):
        original = (
            b'[mcp_servers.godot-ai]\r\nurl = "secret"\r\ntool_timeout_sec = 800\r\n'
            b'[mcp_servers.alt]\r\ncommand = "other"\r\n'
        )
        self.cfg.write_bytes(original)
        install(self.root, self.section, dry_run=True)
        with self.assertRaises(ValueError):
            install(self.root, self.section)
        self.assertEqual(original, self.cfg.read_bytes())
        install(self.root, self.section, replace=True)
        data = tomllib.loads(self.cfg.read_text(encoding="utf-8"))["mcp_servers"]
        self.assertEqual(data["alt"], {"command": "other"})
        self.assertEqual(data["godot-ai"]["tool_timeout_sec"], 800)
        self.assertNotIn("url", data["godot-ai"])
        self.assertIn("8141", data["godot-ai"]["args"])
        install(self.root, self.section, replace=True)
        backups = list((self.pool.state / "backups").iterdir())
        self.assertEqual([b.read_bytes() for b in backups], [original])
        self.assertNotIn("secret", self.output.getvalue())

    def test_fresh(self):
        install(self.root, self.section, dry_run=True)
        self.assertFalse(self.cfg.exists())
        install(self.root, self.section)
        install(self.root, self.section)
        self.assertEqual(self.cfg.read_text(encoding="utf-8"), self.section)
        with self.assertRaises(ValueError):
            template(8140, 8140)

    def test_opencode_fresh_all_and_repeat(self):
        cfg = self.root / "opencode.json"
        install(self.root, self.section, client="all", dry_run=True)
        self.assertFalse(cfg.exists() or self.cfg.exists())
        install(self.root, self.section, client="all")
        raw = cfg.read_bytes()
        server = json.loads(raw)["mcp"]["servers"]["godot-ai"]
        codex = tomllib.loads(self.section)["mcp_servers"]["godot-ai"]
        self.assertEqual(server["command"], [codex["command"], *codex["args"]])
        self.assertEqual(server["protocol"], "legacy")
        self.assertEqual(backend_command(self.root, "opencode:alpha"),
                         backend_command(self.root, "alpha"))
        self.assertEqual(server["timeout"], dict(startup=60000, catalog=60000, execution=450000))
        install(self.root, self.section, client="all")
        self.assertEqual(cfg.read_bytes(), raw)
        self.assertFalse((self.pool.state / "backups").exists())

    def test_opencode_jsonc_migration(self):
        cfg = self.root / ".opencode/opencode.jsonc"
        cfg.parent.mkdir()
        original = (
            b'\xef\xbb\xbf{ // keep\r\n"model":"x/y", "mcp":{/* keep */"servers":{'
            b'"other":{"command":["//foo,}","/*bar*/",]},'
            b'"godot-ai":{"url":"secret"},},},}\r\n'
        )
        cfg.write_bytes(original)
        with self.assertRaises(ValueError):
            install(self.root, self.section, client="all")
        self.assertFalse(self.cfg.exists())
        self.assertEqual(cfg.read_bytes(), original)
        install(self.root, self.section, client="opencode", replace=True)
        raw = cfg.read_bytes()
        self.assertTrue(raw.startswith(original.split(b'"godot-ai"')[0]))
        self.assertNotIn("secret", self.output.getvalue())
        self.assertEqual(next((self.pool.state / "backups").glob("*.jsonc")).read_bytes(), original)
        install(self.root, self.section, client="opencode")
        self.assertEqual(cfg.read_bytes(), raw)
        self.assertFalse(self.cfg.exists())

    def test_opencode_preserves_local_settings_and_recovers_without_codex(self):
        path = self.root / "opencode.jsonc"
        old = dict(type="local", command=["old"], timeout={"execution": 900000},
                   environment={"TOKEN": "private"})
        path.write_text("// settings\n" + json.dumps({"mcp": {"servers": {"godot-ai": old}}}),
                        encoding="utf-8")
        install(self.root, self.section, client="opencode", replace=True)
        self.assertFalse(self.cfg.exists())
        self.assertEqual(backend_command(self.root, "opencode:alpha")[0], "uvx")
        _, config = opencode_config.parse(path.read_text(encoding="utf-8"))
        server = config["mcp"]["servers"]["godot-ai"]
        self.assertEqual(server["environment"], old["environment"])
        self.assertEqual(server["timeout"]["execution"], 900000)
        self.assertNotIn("private", self.output.getvalue())
        install(self.root, self.section, client="opencode")

    def test_opencode_insert_and_invalid(self):
        entry = opencode_config.server(self.section)
        for text in ('{"model":"x"}', '{"mcp":{"timeout":{}}}', '{"mcp":{"servers":{}}}'):
            updated, existing = opencode_config.merge(text, entry)
            self.assertFalse(existing)
            self.assertEqual(json.loads(updated)["mcp"]["servers"]["godot-ai"], entry)
        for text in ('{"mcp":1}', '{"mcp":{}, "mcp":{}}', '{,}', '[]', '{"mcp":{"servers":[]}}'):
            with self.assertRaises(ValueError):
                opencode_config.merge(text, entry)
        for name in ("opencode.json", "opencode.jsonc"):
            (self.root / name).write_text("{}")
        with self.assertRaises(ValueError):
            install(self.root, self.section, client="opencode")

    def test_dynamic_slots(self):
        slot = self.root.parent / "game-slots/slot-11"
        backup = self.root.parent / "backup/slot-12"
        with patch("workspaces.git", return_value=f"worktree {backup}\0\0") as git:
            self.assertEqual(self.pool.path("main"), self.root)
            git.assert_not_called()
            with self.assertRaises(RoutingError):
                self.pool.path("slot-12")
            git.return_value += f"worktree {slot}\0\0"
            self.assertEqual(self.pool.path("slot-11"), slot)
            git.reset_mock()
            self.assertEqual(self.pool.path("slot-11"), slot)
            git.assert_not_called()
            self.pool.config.write_text('[slots]\nslot-11="../backup/slot-12"')
            with self.assertRaisesRegex(RoutingError, "Ambiguous"):
                self.pool.path("slot-11")

    def test_custom_container(self):
        self.pool.config.write_text('containers=["../custom"]\n[slots]\nslot-02="../legacy"')
        paths = [self.root.parent / p for p in ("custom/slot-01", "legacy", "custom/slot-03")]
        records = "\0\0".join(f"worktree {p}" for p in paths) + "\0prunable stale\0\0"
        with patch("workspaces.git", return_value=records):
            self.assertEqual(self.pool.path("slot-01"), paths[0])
            self.assertEqual(self.pool.path("slot-02"), paths[1])
            with self.assertRaises(RoutingError):
                self.pool.path("slot-03")

    def test_package(self):
        build = runpy.run_path(str(ROOT / "script/custom-release.py"))["build"]
        archive = build(self.root, 1)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        self.assertEqual(
            archive.with_suffix(".zip.sha256").read_text(encoding="utf-8").split()[0], digest
        )
        with zipfile.ZipFile(archive) as z:
            self.assertIsNone(z.testzip())
            for name in ("INSTALL.md", "desktop.py", "project_hub.py", "opencode_config.py"):
                self.assertIn(f"addons/godot_ai_router/{name}", z.namelist())
            self.assertTrue(
                all(
                    name.startswith(("addons/godot_ai/", "addons/godot_ai_router/"))
                    for name in z.namelist()
                )
            )
        self.assertEqual(hashlib.sha256(build(self.root, 1).read_bytes()).hexdigest(), digest)
