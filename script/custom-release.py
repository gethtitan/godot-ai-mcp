"""Package the enhanced branch from tracked add-on files only."""
import argparse
import hashlib
import re
import subprocess
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "plugin/addons/"
ADDONS = ("godot_ai", "godot_ai_router")


def build(output: Path, revision: int):
    if revision < 1:
        raise ValueError("Revision must be positive")
    paths = subprocess.check_output(
        ["git", "ls-files", "-z", "--", *(PREFIX + d + "/" for d in ADDONS)], cwd=ROOT
    ).decode("utf-8").split("\0")
    files = {}
    for rel in sorted(filter(None, paths)):
        path = ROOT / rel
        if path.resolve() != path or not path.is_file() or "__pycache__" in path.parts:
            raise ValueError(f"Invalid package source {rel}")
        files[rel.removeprefix("plugin/")] = path.read_bytes()
    for required in ("godot_ai/plugin.gd", "godot_ai_router/router.py",
                     "godot_ai_router/.gdignore", "godot_ai_router/install.py",
                     "godot_ai_router/desktop.py", "godot_ai_router/project_hub.py",
                     "godot_ai_router/opencode_config.py",
                     "godot_ai_router/config.example.toml"):
        if "addons/" + required not in files:
            raise ValueError(f"Missing {required}")
    version = tomllib.loads(files["addons/godot_ai/plugin.cfg"].decode())["plugin"]["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Invalid upstream version")
    files["addons/godot_ai_router/LICENSE"] = (ROOT / "LICENSE").read_bytes()
    files["addons/godot_ai_router/INSTALL.md"] = (ROOT / "docs/router/INSTALL.md").read_bytes()
    output.mkdir(parents=True, exist_ok=True)
    archive = output / f"godot-ai-enhanced-{version}-r{revision}.zip"
    with zipfile.ZipFile(archive, "w") as package:
        for name, payload in sorted(files.items()):
            package.writestr(zipfile.ZipInfo(name), payload, compress_type=zipfile.ZIP_DEFLATED)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(".zip.sha256").write_text(
        f"{digest}  {archive.name}\n", encoding="ascii", newline="\n"
    )
    return archive


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    parser.add_argument("--revision", type=int, default=1)
    args = parser.parse_args()
    print(build(args.output, args.revision))
