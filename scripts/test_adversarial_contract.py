"""Deterministic Layer 1 contract tests for adversarial-review.

Catches doc/code drift, mismatched headers or verdict keywords, and reintroduced
legacy fallbacks without calling any LLM or network.

Run from the repo root: python3 -m unittest discover -s scripts
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = (
    REPO_ROOT / "plugins" / "adversarial-review" / "skills" / "adversarial-review"
)
SKILL_MD = SKILL_DIR / "SKILL.md"
OMLX_PY = SKILL_DIR / "scripts" / "omlx_review.py"
COMMON_PY = SKILL_DIR / "scripts" / "_common.py"

sys.path.insert(0, str(SKILL_DIR / "scripts"))
import omlx_review


class AdversarialContractTests(unittest.TestCase):
    def setUp(self):
        self.skill_text = SKILL_MD.read_text(encoding="utf-8")
        self.omlx_text = OMLX_PY.read_text(encoding="utf-8")
        self.common_text = COMMON_PY.read_text(encoding="utf-8")

    def test_documented_omlx_flags_exist_in_parser(self):
        # Extract flags shown on the scripts/omlx_review.py invocation line in SKILL.md
        match = re.search(
            r"scripts/omlx_review\.py([^\n]*(?:\n[^\n`]*)*?)\`", self.skill_text
        )
        self.assertIsNotNone(match, "SKILL.md should document scripts/omlx_review.py")
        doc_flags = set(re.findall(r"--[a-z][a-z0-9-]*", match.group(1)))
        self.assertTrue({"--input", "--lens", "--voice-file", "--prune"} <= doc_flags)
        for flag in sorted(doc_flags):
            self.assertIn(
                f'"{flag}"',
                self.omlx_text,
                f"Flag {flag} documented in SKILL.md is missing from omlx_review.py",
            )

    def test_verdict_keywords_and_headers_match(self):
        for verdict in ("READY", "FIX BEFORE SHIPPING", "BLOCKED"):
            self.assertIn(verdict, self.skill_text)
            for lens, prompt in omlx_review.LENS_PROMPTS.items():
                self.assertIn(
                    verdict, prompt, f"Lens {lens!r} missing verdict {verdict!r}"
                )

        severity_header = "Severity · Location | Issue | Concrete Fix"
        self.assertIn(severity_header, self.skill_text)
        for lens, prompt in omlx_review.LENS_PROMPTS.items():
            self.assertIn(severity_header, prompt, f"Lens {lens!r} header drift")

        cut_header = "Location | Removable Block | Loss If Deleted"
        self.assertIn(cut_header, self.skill_text)
        self.assertIn("## Cut List", omlx_review.PRUNE_MODE_INSTRUCTION)
        self.assertIn(cut_header, omlx_review.PRUNE_MODE_INSTRUCTION)

    def test_cut_compress_rubric_shared_and_doc_aligned(self):
        for lens, prompt in omlx_review.LENS_PROMPTS.items():
            self.assertIn(
                omlx_review.CUT_COMPRESS_RUBRIC,
                prompt,
                f"Lens {lens!r} should include CUT_COMPRESS_RUBRIC",
            )
            self.assertIn(
                omlx_review.REVIEWER_OUTPUT_DISCIPLINE,
                prompt,
                f"Lens {lens!r} should include REVIEWER_OUTPUT_DISCIPLINE",
            )
        # Ensure SKILL.md does not reintroduce the old contradiction claiming normal reviews skip pruning
        self.assertNotIn("stay lean", self.skill_text.lower())
        self.assertIn(
            "Inline cut/compress findings run on every review", self.skill_text
        )
        self.assertIn("### Lens D:", self.skill_text)
        self.assertIn("ai", omlx_review.LENS_PROMPTS)

    def test_code_review_checks_shared_and_doc_aligned(self):
        expected = (
            "breaks something that already works",
            "repeats code that already exists",
            "leaves a security gap",
            "fails quietly, so nobody notices",
            "solves something differently from the rest of the codebase",
        )
        self.assertEqual(omlx_review.CODE_REVIEW_CHECK_ITEMS, expected)
        lens_a = self.skill_text.split("### Lens A:", 1)[1].split("### Lens B:", 1)[0]
        for item in expected:
            self.assertIn(item, lens_a)
            self.assertIn(item, omlx_review.LENS_PROMPTS["code"])

    def test_no_legacy_vendor_env_fallbacks_or_symlink_regressions(self):
        for env_name in ("OMLX_URL", "OMLX_MODEL"):
            self.assertNotIn(env_name, self.omlx_text)
        self.assertIn("LOCAL_LLM_URL", self.omlx_text)
        self.assertIn("LOCAL_LLM_MODEL", self.omlx_text)
        self.assertIn("out_path.is_symlink()", self.omlx_text)
        self.assertIn("O_NOFOLLOW", self.common_text)


if __name__ == "__main__":
    unittest.main()
