#!/usr/bin/env python3
"""Deterministic golden-eval scorer and loopback comparator for adversarial-review.

Standard library only. Zero subprocess calls.
- `validate`: verify fixtures.json schema and hidden-Unicode cleanliness (offline/CI-safe).
- `score`: score a saved review markdown output against a fixture (offline/CI-safe).
- `compare`: run baseline vs. candidate system prompts against a loopback-only
  OpenAI-compatible endpoint (redirects and proxies disabled) and print a delta table.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_SCRIPTS = (
    REPO_ROOT
    / "plugins"
    / "adversarial-review"
    / "skills"
    / "adversarial-review"
    / "scripts"
)
DEFAULT_FIXTURES = (
    REPO_ROOT / "plugins" / "adversarial-review" / "evals" / "fixtures.json"
)
sys.path.insert(0, str(SKILL_SCRIPTS))

from _common import print_script_report, scan_hidden_unicode
from omlx_review import LOOPBACK_HOSTS, _detect_verdict, _NoRedirectHandler


def load_fixtures(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    fixtures = data.get("fixtures")
    if not isinstance(fixtures, list) or not fixtures:
        raise ValueError("fixtures.json must contain a non-empty 'fixtures' list.")
    seen: set[str] = set()
    for item in fixtures:
        fid = item.get("id")
        if not isinstance(fid, str) or not fid or fid in seen:
            raise ValueError(f"Invalid or duplicate fixture id: {fid!r}")
        seen.add(fid)
        for key in ("lens", "artifact", "expectedVerdicts", "mustCatch"):
            if key not in item:
                raise ValueError(f"Fixture {fid!r} missing required key {key!r}")
        if scan_hidden_unicode(str(item["artifact"]), strict=False)["blocking"]:
            raise ValueError(f"Fixture {fid!r} contains blocking hidden Unicode")
    return fixtures


def _extract_cut_list_section(review_text: str) -> str:
    match = re.search(
        r"^##\s+cut\s+list\b.*?(?=^##\s|\Z)",
        review_text,
        re.IGNORECASE | re.MULTILINE | re.DOTALL,
    )
    return match.group(0) if match else ""


def score_review(fixture: dict[str, Any], review_text: str) -> dict[str, Any]:
    lower = review_text.lower()
    verdict = _detect_verdict(review_text)
    verdict_ok = verdict in fixture["expectedVerdicts"]

    cut_section = _extract_cut_list_section(review_text)
    has_cut_list = bool(cut_section)
    cut_ok = (not fixture.get("requireCutList", False)) or has_cut_list

    missed: list[str] = []
    caught: list[str] = []
    for item in fixture.get("mustCatch", []):
        keywords = [str(k).lower() for k in item.get("keywords", [])]
        if any(k in lower for k in keywords):
            caught.append(str(item["id"]))
        else:
            missed.append(str(item["id"]))

    cut_lower = cut_section.lower()
    violations: list[str] = []
    for item in fixture.get("mustPreserve", []):
        terms = [str(t).lower() for t in item.get("forbiddenCutTerms", [])]
        if any(t in cut_lower for t in terms):
            violations.append(str(item["id"]))

    passed = verdict_ok and cut_ok and not missed and not violations
    return {
        "id": fixture["id"],
        "verdict": verdict,
        "verdictOk": verdict_ok,
        "hasCutList": has_cut_list,
        "caught": caught,
        "missed": missed,
        "preserveViolations": violations,
        "passed": passed,
    }


def _call_loopback(
    url: str, model: str, system_prompt: str, user_prompt: str, timeout_s: int
) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or parsed.hostname not in LOOPBACK_HOSTS:
        raise ValueError("Refused non-loopback endpoint for eval compare.")
    if parsed.username or parsed.password:
        raise ValueError("Refused endpoint URL containing userinfo credentials.")

    body = json.dumps(
        {
            "model": model,
            "temperature": 0.0,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _NoRedirectHandler()
    )
    with opener.open(req, timeout=timeout_s) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return str(data["choices"][0]["message"]["content"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate, score, or compare adversarial-review golden fixtures."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_val = sub.add_parser("validate", help="Validate fixtures.json schema")
    p_val.add_argument("--fixtures", default=str(DEFAULT_FIXTURES))
    p_val.add_argument("--json", action="store_true")
    p_val.add_argument("--quiet", action="store_true")

    p_score = sub.add_parser("score", help="Score a saved review markdown output")
    p_score.add_argument("--fixtures", default=str(DEFAULT_FIXTURES))
    p_score.add_argument("--id", required=True, help="Fixture id")
    p_score.add_argument("--review", required=True, help="Path to saved review .md")
    p_score.add_argument("--json", action="store_true")
    p_score.add_argument("--quiet", action="store_true")

    p_cmp = sub.add_parser(
        "compare", help="Compare baseline vs. candidate system prompts (loopback only)"
    )
    p_cmp.add_argument("--fixtures", default=str(DEFAULT_FIXTURES))
    p_cmp.add_argument("--baseline-system", required=True)
    p_cmp.add_argument("--candidate-system", required=True)
    p_cmp.add_argument(
        "--endpoint",
        default=os.environ.get(
            "LOCAL_LLM_URL", "http://127.0.0.1:8000/v1/chat/completions"
        ),
    )
    p_cmp.add_argument("--model", default=os.environ.get("LOCAL_LLM_MODEL", "default"))
    p_cmp.add_argument("--timeout", type=int, default=120)
    p_cmp.add_argument("--json", action="store_true")
    p_cmp.add_argument("--quiet", action="store_true")

    args = parser.parse_args(argv)
    suppress = bool(args.json or args.quiet)

    try:
        fixtures = load_fixtures(Path(args.fixtures))
        if args.cmd == "validate":
            out = {"ok": True, "fixturesCount": len(fixtures)}
            print(json.dumps(out, indent=2))
            print_script_report(
                "OK",
                0,
                f"Validated {len(fixtures)} golden fixture(s).",
                [
                    "Use `score` to check saved reviews or `compare` against a loopback endpoint."
                ],
                suppress=suppress,
            )
            return 0

        if args.cmd == "score":
            by_id = {f["id"]: f for f in fixtures}
            if args.id not in by_id:
                raise ValueError(f"Unknown fixture id: {args.id!r}")
            review_text = Path(args.review).read_text(encoding="utf-8")
            result = score_review(by_id[args.id], review_text)
            print(json.dumps(result, indent=2))
            rc = 0 if result["passed"] else 1
            print_script_report(
                "OK" if rc == 0 else "WARN",
                rc,
                f"id={result['id']}, passed={result['passed']}, missed={len(result['missed'])}, violations={len(result['preserveViolations'])}",
                [
                    "Inspect missed items or preserveViolations before shipping rubric changes."
                ],
                suppress=suppress,
            )
            return rc

        base_sys = Path(args.baseline_system).read_text(encoding="utf-8")
        cand_sys = Path(args.candidate_system).read_text(encoding="utf-8")
        rows: list[dict[str, Any]] = []
        base_pass = 0
        cand_pass = 0
        for fx in fixtures:
            prompt = f"Review this artifact using the {fx['lens']} rubric.\n\n### Artifact\n{fx['artifact']}"
            b_txt = _call_loopback(
                args.endpoint, args.model, base_sys, prompt, args.timeout
            )
            c_txt = _call_loopback(
                args.endpoint, args.model, cand_sys, prompt, args.timeout
            )
            b_res = score_review(fx, b_txt)
            c_res = score_review(fx, c_txt)
            base_pass += int(b_res["passed"])
            cand_pass += int(c_res["passed"])
            rows.append({"id": fx["id"], "baseline": b_res, "candidate": c_res})
        summary = {
            "fixturesCount": len(fixtures),
            "baselinePassed": base_pass,
            "candidatePassed": cand_pass,
            "rows": rows,
        }
        print(json.dumps(summary, indent=2))
        rc = 0 if cand_pass >= base_pass else 1
        print_script_report(
            "OK" if rc == 0 else "WARN",
            rc,
            f"baseline={base_pass}/{len(fixtures)}, candidate={cand_pass}/{len(fixtures)}",
            [
                "Ship candidate prompt only when it keeps or improves baseline score with zero preserveViolations."
            ],
            suppress=suppress,
        )
        return rc
    except (
        OSError,
        ValueError,
        KeyError,
        IndexError,
        urllib.error.URLError,
        json.JSONDecodeError,
    ) as exc:
        print(
            json.dumps(
                {"ok": False, "error": type(exc).__name__, "reason": str(exc)}, indent=2
            )
        )
        print_script_report(
            "FAIL",
            2,
            f"Eval failed: {type(exc).__name__}",
            ["Fix the input or loopback endpoint and re-run."],
            suppress=suppress,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
