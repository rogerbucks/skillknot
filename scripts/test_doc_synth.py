"""Tests for the document-synthesis helper script.

Run from the repo root: python3 -m unittest discover -s scripts
"""

import json
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

HELPER_DIR = (
    Path(__file__).resolve().parent.parent
    / "plugins"
    / "document-synthesis"
    / "skills"
    / "document-synthesis"
    / "scripts"
)
sys.path.insert(0, str(HELPER_DIR))
import doc_synth


def make_simple_pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin1")
    compressed = zlib.compress(stream)
    return (
        b"%PDF-1.4\n1 0 obj\n<< /Length "
        + str(len(compressed)).encode("ascii")
        + b" /Filter /FlateDecode >>\nstream\n"
        + compressed
        + b"\nendstream\nendobj\n%%EOF\n"
    )


class DocSynthPipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.in_dir = self.root / "docs"
        self.out_dir = self.root / "run"
        self.in_dir.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_preflight_dedups_extracts_pdf_and_flags_pending_ocr(self):
        (self.in_dir / "alpha.md").write_text(
            "# Alpha\n\nSolar batteries cut peak load by 30 percent.\n\nGrid fees still rise.\n",
            encoding="utf-8",
        )
        (self.in_dir / "alpha-copy.md").write_text(
            "# Alpha\n\nSolar batteries cut peak load by 30 percent.\n\nGrid fees still rise.\n",
            encoding="utf-8",
        )
        (self.in_dir / "report.pdf").write_bytes(
            make_simple_pdf("Annual savings reached 4200 dollars.")
        )
        (self.in_dir / "scan.pdf").write_bytes(
            b"%PDF-1.4\n% image-only placeholder\n%%EOF\n"
        )
        (self.in_dir / "sketch.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")

        rc = doc_synth.main(
            [
                "preflight",
                "--input",
                str(self.in_dir),
                "--out-dir",
                str(self.out_dir),
                "--quiet",
            ]
        )
        self.assertEqual(rc, 0)
        manifest = json.loads(
            (self.out_dir / "manifest.json").read_text(encoding="utf-8")
        )
        self.assertEqual(manifest["counts"]["ready_docs"], 2)
        self.assertEqual(manifest["counts"]["duplicates"], 1)
        self.assertEqual(manifest["counts"]["pending_ocr"], 2)
        self.assertEqual(manifest["counts"]["blocked_privacy"], 0)

    def test_preflight_fails_closed_on_privacy_and_hidden_chars(self):
        (self.in_dir / "public.md").write_text("Clean note.\n", encoding="utf-8")
        (self.in_dir / "secret-notes.md").write_text(
            "Do not upload.\n", encoding="utf-8"
        )
        (self.in_dir / "tagged.md").write_text(
            "---\nprivacy_tier: tier1_private\n---\n\nPrivate body.\n",
            encoding="utf-8",
        )
        (self.in_dir / "hidden.md").write_text("Normal\u202eText\n", encoding="utf-8")

        rc = doc_synth.main(
            [
                "preflight",
                "--input",
                str(self.in_dir),
                "--out-dir",
                str(self.out_dir),
                "--quiet",
            ]
        )
        self.assertEqual(rc, 2)
        manifest = json.loads(
            (self.out_dir / "manifest.json").read_text(encoding="utf-8")
        )
        self.assertEqual(manifest["counts"]["blocked_privacy"], 2)
        self.assertEqual(manifest["counts"]["blocked_hidden_chars"], 1)

    def test_preflight_blocks_cf_hidden_chars_and_allows_zwj_emoji(self):
        (self.in_dir / "clean.md").write_text(
            "Plain readable note.\n", encoding="utf-8"
        )
        (self.in_dir / "emoji.md").write_text(
            "Family: \U0001f468\u200d\U0001f469\u200d\U0001f467\n",
            encoding="utf-8",
        )

        rc_clean = doc_synth.main(
            [
                "preflight",
                "--input",
                str(self.in_dir),
                "--out-dir",
                str(self.out_dir),
                "--quiet",
            ]
        )
        self.assertEqual(rc_clean, 0)
        clean_manifest = json.loads(
            (self.out_dir / "manifest.json").read_text(encoding="utf-8")
        )
        self.assertEqual(clean_manifest["counts"]["ready_docs"], 2)
        self.assertEqual(clean_manifest["counts"]["blocked_hidden_chars"], 0)

        (self.in_dir / "zwsp.md").write_text("Hi\u200bthere\n", encoding="utf-8")
        (self.in_dir / "rlo.md").write_text("Normal\u202eText\n", encoding="utf-8")

        rc_blocked = doc_synth.main(
            [
                "preflight",
                "--input",
                str(self.in_dir),
                "--out-dir",
                str(self.out_dir),
                "--quiet",
            ]
        )
        self.assertEqual(rc_blocked, 2)
        blocked_manifest = json.loads(
            (self.out_dir / "manifest.json").read_text(encoding="utf-8")
        )
        self.assertEqual(blocked_manifest["counts"]["ready_docs"], 2)
        self.assertEqual(blocked_manifest["counts"]["blocked_hidden_chars"], 2)
        blocked_files = {
            item["file"] for item in blocked_manifest["blocked_hidden_chars"]
        }
        self.assertEqual(blocked_files, {"zwsp.md", "rlo.md"})

    def test_wave_record_verify_and_low_trust_render(self):
        (self.in_dir / "a.md").write_text(
            "Claim A: Solar lowers daytime cost.\n", encoding="utf-8"
        )
        (self.in_dir / "b.md").write_text(
            "Claim B: Upfront battery cost is high.\n", encoding="utf-8"
        )

        self.assertEqual(
            doc_synth.main(
                [
                    "preflight",
                    "--input",
                    str(self.in_dir),
                    "--out-dir",
                    str(self.out_dir),
                    "--quiet",
                ]
            ),
            0,
        )
        manifest = json.loads(
            (self.out_dir / "manifest.json").read_text(encoding="utf-8")
        )
        doc_a, doc_b = manifest["docs"][0], manifest["docs"][1]
        span_a = doc_a["spans"][0]["span_id"]
        span_b = doc_b["spans"][0]["span_id"]

        wave1_res, rc = doc_synth.cmd_wave(
            doc_synth.build_parser().parse_args(
                ["wave", "--out-dir", str(self.out_dir), "--limit", "1"]
            )
        )
        self.assertEqual(rc, 0)
        self.assertEqual(wave1_res["selected"], 1)
        self.assertEqual(wave1_res["remaining_after"], 1)

        wave_payload = [
            {
                "source_id": doc_a["source_id"],
                "title": doc_a["title"],
                "summary": "Solar lowers cost.",
                "claims": [
                    {
                        "statement": "Solar lowers daytime cost.",
                        "confidence": "high",
                        "span_id": span_a,
                        "quote": "Solar lowers daytime cost.",
                    },
                    {
                        "statement": "Invented claim.",
                        "confidence": "low",
                        "span_id": "sp_fake_999",
                        "quote": "fake",
                    },
                ],
                "entities": ["Solar"],
                "open_questions": [],
                "needs_escalation": False,
            },
            {
                "source_id": doc_b["source_id"],
                "title": doc_b["title"],
                "summary": "Battery cost is high.",
                "claims": [
                    {
                        "statement": "Upfront battery cost is high.",
                        "confidence": "high",
                        "span_id": span_b,
                        "quote": "Upfront battery cost is high.",
                    }
                ],
                "entities": ["Battery"],
                "open_questions": ["What is the payback period?"],
                "needs_escalation": False,
            },
        ]
        wave_file = self.out_dir / "wave1.json"
        wave_file.write_text(json.dumps(wave_payload), encoding="utf-8")

        rec_res, rc = doc_synth.cmd_record(
            doc_synth.build_parser().parse_args(
                ["record", "--out-dir", str(self.out_dir), "--input", str(wave_file)]
            )
        )
        self.assertEqual(rc, 0)
        self.assertEqual(rec_res["recorded"], 2)
        self.assertEqual(rec_res["invalid_spans"], 1)

        # Next wave should now be empty
        wave2_res, _ = doc_synth.cmd_wave(
            doc_synth.build_parser().parse_args(
                ["wave", "--out-dir", str(self.out_dir)]
            )
        )
        self.assertEqual(wave2_res["selected"], 0)

        synthesis = {
            "title": "Energy Storage Synthesis",
            "executive_summary": "Solar lowers daytime costs while batteries add upfront spend.",
            "themes": [
                {
                    "name": "Daytime savings",
                    "summary": "Solar generation reduces daytime grid bills.",
                    "confidence": "high",
                    "citations": [{"source_id": doc_a["source_id"], "span_id": span_a}],
                },
                {
                    "name": "Hallucinated theme",
                    "summary": "Not supported by any real span.",
                    "confidence": "low",
                    "citations": [
                        {"source_id": "ref_doesnotexist", "span_id": "sp_bad"}
                    ],
                },
            ],
            "tensions": [
                {
                    "topic": "Battery payback",
                    "case_for": "Lowers daytime bill.",
                    "case_against": "High upfront capital cost.",
                    "citations": [
                        {"source_id": doc_a["source_id"], "span_id": span_a},
                        {"source_id": doc_b["source_id"], "span_id": span_b},
                    ],
                }
            ],
            "open_questions": ["What is the payback period?"],
            "connectors": [],
        }
        synth_file = self.out_dir / "synthesis.json"
        synth_file.write_text(json.dumps(synthesis), encoding="utf-8")

        ver_res, rc = doc_synth.cmd_verify(
            doc_synth.build_parser().parse_args(
                [
                    "verify",
                    "--out-dir",
                    str(self.out_dir),
                    "--synthesis",
                    str(synth_file),
                ]
            )
        )
        self.assertEqual(rc, 0)
        self.assertEqual(ver_res["stats"]["verified_themes"], 1)
        self.assertEqual(ver_res["stats"]["ungrounded_items"], 1)
        self.assertEqual(ver_res["stats"]["verified_citations"], 3)

        ren_res, rc = doc_synth.cmd_render(
            doc_synth.build_parser().parse_args(
                ["render", "--out-dir", str(self.out_dir), "--topic", "energy"]
            )
        )
        self.assertEqual(rc, 0)
        preview = Path(ren_res["preview_path"]).read_text(encoding="utf-8")
        self.assertIn("source_kind: ai_synthesis", preview)
        self.assertIn("trust_status: not checked", preview)
        self.assertIn("Ungrounded claims (needs human check)", preview)
        self.assertIn("Hallucinated theme", preview)

        bundle = json.loads(Path(ren_res["bundle_path"]).read_text(encoding="utf-8"))
        self.assertEqual(bundle["landing_mode"], "low_trust_source_first")
        self.assertEqual(bundle["synthesis_source"]["trust_status"], "not checked")
        self.assertEqual(len(bundle["optional_graph_expansion"]["notes"]), 1)

    def test_reads_existing_vault_sources_directly(self):
        vault = self.root / "research"
        (vault / "sources").mkdir(parents=True)
        (vault / "extracted").mkdir(parents=True)
        (vault / "extracted" / "abc-ref_1.txt").write_text(
            "Line one finding.\n\nLine two detail.\n", encoding="utf-8"
        )
        (vault / "sources" / "ref_1.json").write_text(
            json.dumps(
                {
                    "id": "ref_1",
                    "title": "Vault Source 1",
                    "topic": "demo",
                    "control": {"privacy_tier": "tier2_research", "sha256": "a" * 64},
                    "representations": {
                        "original": "media/doc.pdf",
                        "text": "extracted/abc-ref_1.txt",
                    },
                    "spans": [
                        {
                            "span_id": "sp_vault_1",
                            "source_file": "extracted/abc-ref_1.txt",
                            "start_line": 1,
                            "end_line": 1,
                            "label": "Line one finding.",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

        res, rc = doc_synth.cmd_preflight(
            doc_synth.build_parser().parse_args(
                ["preflight", "--input", str(vault), "--out-dir", str(self.out_dir)]
            )
        )
        self.assertEqual(rc, 0)
        self.assertEqual(res["counts"]["ready_docs"], 1)
        manifest = json.loads(
            (self.out_dir / "manifest.json").read_text(encoding="utf-8")
        )
        self.assertEqual(manifest["input_mode"], "vault_sources")
        self.assertEqual(manifest["docs"][0]["spans"][0]["span_id"], "sp_vault_1")


if __name__ == "__main__":
    unittest.main()
