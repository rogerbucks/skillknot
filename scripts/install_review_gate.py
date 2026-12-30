#!/usr/bin/env python3
"""Turns the adversarial-review gate on or off, for Claude Code, Antigravity or both.

Usage: python3 scripts/install_review_gate.py [--tool claude|antigravity] [--uninstall]
Writes: a copy of review_gate.py in ~/.local/share/skillknot, and one PreToolUse hook in
~/.claude/settings.json and ~/.gemini/config/hooks.json. Each settings file is copied to
<name>.skillknot-backup first, and every other setting is kept

A hook can stop a session's work, so no plugin installs this one: a person runs this. The hook runs
the copy, so a later push never changes what runs here until a person runs this again.
"""

import argparse
import json
import shlex
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = (
    ROOT / "plugins/adversarial-review/skills/adversarial-review/scripts/review_gate.py"
)
NAME = "skillknot-review-gate"
MATCHERS = {"claude": "Agent|Task", "antigravity": "invoke_subagent"}


def settings_path(tool, home):
    if tool == "claude":
        return home / ".claude" / "settings.json"
    return home / ".gemini" / "config" / "hooks.json"


def group(tool, script):
    command = f"python3 {shlex.quote(str(script))} --format {tool}"
    return {
        "matcher": MATCHERS[tool],
        "hooks": [{"type": "command", "command": command, "timeout": 15}],
    }


def is_ours(entry, script):
    return any(
        str(script) in hook.get("command", "") for hook in entry.get("hooks", [])
    )


def merged(tool, settings, script, on):
    """Returns settings with exactly one gate hook, or none, and everything else as it was."""
    settings = json.loads(json.dumps(settings))
    if tool == "antigravity":
        settings.pop(NAME, None)
        if on:
            settings[NAME] = {"PreToolUse": [group(tool, script)]}
        return settings
    hooks = settings.get("hooks", {})
    kept = [e for e in hooks.get("PreToolUse", []) if not is_ours(e, script)]
    if on:
        kept.append(group(tool, script))
    if kept:
        settings.setdefault("hooks", {})["PreToolUse"] = kept
    elif "PreToolUse" in hooks:
        del settings["hooks"]["PreToolUse"]
        if not settings["hooks"]:
            del settings["hooks"]
    return settings


def apply(tool, home, on):
    path = settings_path(tool, home)
    script = home / ".local" / "share" / "skillknot" / "review_gate.py"
    old = {}
    if path.exists():
        try:
            old = json.loads(path.read_text(encoding="utf-8") or "{}")
        except ValueError:
            old = None
        if not isinstance(old, dict):
            return f"{path} is not plain JSON, so it was left alone", False
    try:
        new = merged(tool, old, script, on)
    except (AttributeError, TypeError):
        return f"{path} has hooks in a shape this does not know, left alone", False
    if on:
        script.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(SOURCE, script)
    if new != old:
        if path.exists():
            shutil.copy2(path, path.with_name(path.name + ".skillknot-backup"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(new, indent=2) + "\n", encoding="utf-8")
    return f"{tool}: the review gate is {'on' if on else 'off'} in {path}", True


def main(argv=None, home=None):
    parser = argparse.ArgumentParser(description="Turn the review gate on or off.")
    parser.add_argument("--tool", choices=sorted(MATCHERS), help="only this tool")
    parser.add_argument("--uninstall", action="store_true", help="turn it off")
    args = parser.parse_args(argv)
    good = True
    for tool in [args.tool] if args.tool else sorted(MATCHERS):
        message, done = apply(tool, home or Path.home(), not args.uninstall)
        print(message, file=sys.stdout if done else sys.stderr)
        good = good and done
    if good:
        print("Restart the tool to pick this up.")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
