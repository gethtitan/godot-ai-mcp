"""The editor must resolve the installed backend without a launcher environment override."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.integration._self_update_fixture import PLUGIN_ROOT, godot_bin_or_skip

pytestmark = pytest.mark.editor


def test_installer_records_backend_for_independent_editor_and_repeat_is_unchanged(tmp_path):
    project = tmp_path / "game"
    project.mkdir()
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    (project / "project.godot").touch()
    shutil.copytree(PLUGIN_ROOT.parent / "godot_ai_router", project / "addons/godot_ai_router")
    command = [sys.executable, "-B", str(project / "addons/godot_ai_router/install.py"),
               "--client", "all", "--backend-python", sys.executable]
    environment = dict(os.environ, GODOT_AI_EDITOR=godot_bin_or_skip())
    first = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=40)
    assert first.returncode == 0, first.stderr
    record = project / ".godot/godot-ai/backend.json"
    assert json.loads(record.read_text(encoding="utf8")) == {
        "protocol": "2026-07-28", "python": str(Path(sys.executable).resolve())}
    before = {p: p.read_bytes() for p in (record, project / ".codex/config.toml",
                                        project / "opencode.json")}
    second = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=40)
    assert second.returncode == 0, second.stderr
    assert {p: p.read_bytes() for p in before} == before


def test_independently_opened_editor_uses_installed_backend(tmp_path):
    project = tmp_path / "blank"
    project.mkdir()
    (project / "project.godot").write_text("config_version=5\n", encoding="utf8")
    shutil.copytree(PLUGIN_ROOT, project / "addons/godot_ai")
    record = project / ".godot/godot-ai/backend.json"
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({"protocol": "2026-07-28", "python": sys.executable}),
                      encoding="utf8")
    (project / "probe.gd").write_text('''extends SceneTree
const Config := preload("res://addons/godot_ai/client_configurator.gd")
func _initialize() -> void:
    var observations: Array = []
    var trace := func(record: Dictionary) -> void: observations.append(record)
    var command := Config.get_server_command(trace)
    var result := {"command": command, "mode": Config.get_server_launch_mode(),
        "observations": observations}
    var file := FileAccess.open("res://result.json", FileAccess.WRITE)
    file.store_string(JSON.stringify(result))
    file.close()
    quit()
''', encoding="utf8")
    environment = dict(os.environ, GODOT_AI_MODE="user")
    environment.pop("GODOT_AI_VENV_PYTHON", None)
    binary = godot_bin_or_skip()
    imported = subprocess.run([binary, "--headless", "--editor", "--path", str(project),
                               "--import"], env=environment,
                              capture_output=True, text=True, encoding="utf8",
                              errors="replace", timeout=90)
    assert imported.returncode == 0, imported.stdout + imported.stderr
    run = subprocess.run([binary, "--headless", "--editor", "--path", str(project),
                          "--script", "res://probe.gd", "--quit-after", "20"], env=environment,
                         capture_output=True, text=True, encoding="utf8", errors="replace",
                         timeout=50)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "SCRIPT ERROR:" not in run.stdout + run.stderr
    result = json.loads((project / "result.json").read_text(encoding="utf8"))
    assert result["command"] == [sys.executable, "-B", "-m", "godot_ai"]
    assert result["mode"] == "system"
    assert len(result["observations"]) == 1
    assert isinstance(result["observations"][0], dict)
