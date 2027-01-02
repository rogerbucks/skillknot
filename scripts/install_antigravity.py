#!/usr/bin/env python3
# no-report
"""Copies this checkout's skills, reviewer agents, and plugin bundles into Antigravity's folders.

Usage: ./scripts/install-antigravity.sh
Writes: ~/.gemini/config/skills/<skill>/, ~/.gemini/config/agents/<agent>.md, and (for plugins
shipping antigravity/plugin.json) ~/.gemini/config/plugins/<plugin>/. Any copy that differs is
first moved to ~/.local/state/skillknot/backups/<time>/. Nothing is deleted, and nothing else is
touched.

Each folder is replaced whole, so an update never mixes old and new files. Placeholders for the
skill folder and plugin folder are filled in with the installed paths.
"""

import argparse
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR_VARIABLE = "${CLAUDE_SKILL_DIR}"
PLUGIN_DIR_VARIABLE = "${ANTIGRAVITY_PLUGIN_DIR}"
PARTS = ("SKILL.md", "references", "scripts")


def skill_files(source, dest):
    """Returns {relative path: bytes} for one skill, as it should look once installed at dest."""
    files = {}
    for part in PARTS:
        top = source / part
        for path in [top] if top.is_file() else sorted(top.rglob("*")):
            relative = path.relative_to(source)
            if (
                not path.is_file()
                or path.suffix == ".pyc"
                or "__pycache__" in relative.parts
            ):
                continue
            data = path.read_bytes()
            if path.suffix == ".md":
                data = data.replace(SKILL_DIR_VARIABLE.encode(), str(dest).encode())
            files[relative.as_posix()] = data
    return files


def plugin_bundle_files(plugin, dest):
    """Returns {relative path: bytes} for a full Antigravity plugin bundle installed at dest."""
    files = {}
    ag_dir = plugin / "antigravity"
    for path in sorted(ag_dir.rglob("*")):
        relative = path.relative_to(ag_dir)
        if (
            not path.is_file()
            or path.suffix == ".pyc"
            or "__pycache__" in relative.parts
        ):
            continue
        data = path.read_bytes()
        if path.suffix in (".json", ".md"):
            data = data.replace(PLUGIN_DIR_VARIABLE.encode(), str(dest).encode())
        files[relative.as_posix()] = data

    for skill in sorted((plugin / "skills").glob("*/SKILL.md")):
        skill_dest = dest / "skills" / skill.parent.name
        for rel, data in skill_files(skill.parent, skill_dest).items():
            files[f"skills/{skill.parent.name}/{rel}"] = data
    return files


def installed_files(dest):
    if dest.is_file():
        return {"": dest.read_bytes()}
    return {
        path.relative_to(dest).as_posix(): path.read_bytes()
        for path in dest.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }


def install(files, dest, backup):
    """Puts files at dest whole. Returns what it did: added, updated, unchanged or skipped."""
    if dest.is_symlink():
        return "skipped"  # someone linked it on purpose; following it could edit a checkout
    exists = dest.exists()
    if exists and installed_files(dest) == files:
        return "unchanged"
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Build outside the live folder, so the tool never sees a half-written skill or plugin.
    backup.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=backup.parent) as staging:
        built = Path(staging) / "new"
        for relative, data in files.items():
            target = built / relative if relative else built
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        if exists:
            backup.mkdir(parents=True, exist_ok=True)
            shutil.move(str(dest), str(backup / dest.name))
        try:
            shutil.move(str(built), str(dest))
        except OSError:
            if exists and not dest.exists():
                shutil.move(str(backup / dest.name), str(dest))
            raise
    return "updated" if exists else "added"


def main(argv=None, root=ROOT, home=None):
    parser = argparse.ArgumentParser(description="Install the skills into Antigravity.")
    parser.add_argument(
        "-f",
        "--force",
        action="store_true",
        help="no longer needed; updates always apply",
    )
    parser.parse_args(argv)
    home = home or Path.home()
    config = home / ".gemini" / "config"
    state = home / ".local" / "state" / "skillknot" / "backups"
    backup = state / time.strftime("%Y%m%d-%H%M%S")
    for number in range(1, 1000):
        if not backup.exists():
            break
        backup = state / f"{backup.name.split('_')[0]}_{number}"

    work = []
    plugins_dir = root / "plugins"
    for plugin in sorted(plugins_dir.glob("*")) if plugins_dir.is_dir() else []:
        if not plugin.is_dir():
            continue
        if (plugin / "antigravity" / "plugin.json").is_file():
            dest = config / "plugins" / plugin.name
            work.append((plugin_bundle_files(plugin, dest), dest, backup / "plugins"))
            continue
        for skill in sorted((plugin / "skills").glob("*/SKILL.md")):
            dest = config / "skills" / skill.parent.name
            work.append((skill_files(skill.parent, dest), dest, backup / "skills"))
        for agent in sorted((plugin / "antigravity" / "agents").glob("*.md")):
            dest = config / "agents" / agent.name
            work.append(({"": agent.read_bytes()}, dest, backup / "agents"))

    results = []
    for files, dest, kept in work:
        result = install(files, dest, kept)
        results.append(result)
        print(f"{result}: {dest}")
    if "updated" in results:
        print(f"The copies that were replaced are in {backup}")
    if "skipped" in results:
        print("Skipped items are links, so they were left alone.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
