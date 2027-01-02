#!/usr/bin/env python3
"""Hook that stops the cloud reviewer from starting until preflight has cleared its material.

Usage (as a PreToolUse hook): python3 review_gate.py --format claude|antigravity
Reads the hook event on stdin and prints a decision. Standard library only, no network, no
subprocess, writes nothing. Self-contained, so a person can install a copy outside the skill.

It acts only on the `adversarial-reviewer` subagent. That call must carry the line
`Receipt: <id>` from `preflight.py --receipt`, and the receipt must be recent, for a cloud tier,
and match the files as they are now. It guards against a skipped step, not against an agent that
sets out to forge a receipt. Hooks in both tools let a call through when the hook itself crashes,
so every failure in here is caught and turned into a refusal.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

REVIEWER = "adversarial-reviewer"
RECEIPT_DIR = Path.home() / ".local" / "state" / "skillknot" / "receipts"
RECEIPT_RE = re.compile(r"\bReceipt:\s*([0-9a-f]{32})\b")
CLOUD_TIERS = ("tier2_trusted", "tier3_public")
MAX_AGE_S = 3600


def reviewer_prompts(raw: str) -> list[str]:
    """Return the prompt of each reviewer about to start. Unknown shapes count as one prompt."""
    try:
        event = json.loads(raw)
        if not isinstance(event, dict):
            raise TypeError("event")
        if "tool_input" in event:
            inp = event["tool_input"]
            if not isinstance(inp, dict):
                raise TypeError("tool_input")
            calls: Any = [inp]
            keys = ("subagent_type", "prompt")
        else:
            args = event["toolCall"]["args"]
            if isinstance(args, str):
                args = json.loads(args)
            if not isinstance(args, dict):
                raise TypeError("args")
            if "Subagents" in args:
                calls = args["Subagents"]
                if isinstance(calls, str):
                    calls = json.loads(calls)
            elif "TypeName" in args:
                calls = [args]
            else:
                raise KeyError("Subagents")
            keys = ("TypeName", "Prompt")
        if not isinstance(calls, list) or not all(isinstance(c, dict) for c in calls):
            raise TypeError("calls")
        return [
            str(call.get(keys[1]) or "")
            for call in calls
            if str(call.get(keys[0]) or "").rsplit(":", 1)[-1] == REVIEWER
        ]
    except (ValueError, KeyError, TypeError, AttributeError):
        return [raw] if REVIEWER in raw else []


def refusal(prompt: str, receipt_dir: Path, now: float) -> str | None:
    """Return why this review may not start, or None when its receipt is good."""
    match = RECEIPT_RE.search(prompt)
    if not match:
        return "no `Receipt: <id>` line from preflight.py --receipt"
    try:
        receipt: dict[str, Any] = json.loads(
            (receipt_dir / f"{match.group(1)}.json").read_text(encoding="utf-8")
        )
        age = now - float(receipt["createdAt"])
        files = receipt["files"]
        if receipt["tier"] not in CLOUD_TIERS:
            return "its receipt is not for a cloud tier"
        if not 0 <= age <= MAX_AGE_S:
            return "its receipt is more than an hour old"
        if not files:
            return "its receipt covers no files"
        for item in files:
            data = Path(item["path"]).read_bytes()
            if hashlib.sha256(data).hexdigest() != item["sha256"]:
                return "a file changed after preflight"
    except FileNotFoundError:
        return "its receipt, or a file the receipt covers, is missing"
    except (OSError, ValueError, KeyError, TypeError):
        return "its receipt could not be read"
    return None


def decide(raw: str, receipt_dir: Path, now: float) -> str | None:
    for prompt in reviewer_prompts(raw):
        why = refusal(prompt, receipt_dir, now)
        if why:
            return (
                f"adversarial-review: the reviewer was stopped because {why}. Run preflight.py "
                "with --receipt on exactly the files to review, then put its receipt line in the "
                "prompt. If preflight does not give a cloud tier, use the local runner instead."
            )
    return None


def render(style: str, reason: str | None) -> str:
    if style == "antigravity":
        out: dict[str, Any] = {"decision": "deny" if reason else "allow"}
        if reason:
            out["reason"] = reason
        return json.dumps(out)
    if reason is None:
        return ""  # Leave the normal permission rules in charge.
    return json.dumps(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Gate the cloud reviewer on a receipt."
    )
    parser.add_argument("--format", choices=("claude", "antigravity"), required=True)
    args = parser.parse_args(argv)
    try:
        reason = decide(sys.stdin.read(), RECEIPT_DIR, time.time())
    except Exception as exc:  # noqa: BLE001
        reason = f"adversarial-review: the review gate failed ({type(exc).__name__})."
    text = render(args.format, reason)
    if text:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
