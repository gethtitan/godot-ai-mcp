import hashlib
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

from install import install, template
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
            self.assertIn("addons/godot_ai_router/INSTALL.md", z.namelist())
            self.assertTrue(
                all(
                    name.startswith(("addons/godot_ai/", "addons/godot_ai_router/"))
                    for name in z.namelist()
                )
            )
        self.assertEqual(hashlib.sha256(build(self.root, 1).read_bytes()).hexdigest(), digest)
