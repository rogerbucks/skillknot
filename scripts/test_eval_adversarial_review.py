"""Unit tests for the adversarial-review golden eval harness.

Run from the repo root: python3 -m unittest discover -s scripts
"""

from __future__ import annotations

import http.server
import io
import json
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))

import eval_adversarial_review as ev


def _capture(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = ev.main(argv)
    return rc, buf.getvalue()


class _EvalLoopbackHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        sys_msg = body["messages"][0]["content"]
        if "GOOD_CANDIDATE" in sys_msg:
            content = (
                "FIX BEFORE SHIPPING\n\n"
                "Flags legacy_token, unreachable if False, explicit ask/deadline/filler/cliche, "
                "contradiction between local disk and vendor bucket, lock-in, retired mailing list.\n\n"
                "## Cut List\n| Location | Removable Block | Loss If Deleted |\n| --- | --- | --- |\n"
                "| a | legacy_token | None |\n"
            )
        else:
            content = "READY\n\nLooks fine.\n"
        payload = json.dumps({"choices": [{"message": {"content": content}}]}).encode(
            "utf-8"
        )
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


class EvalHarnessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.fixtures = ev.load_fixtures(ev.DEFAULT_FIXTURES)
        self.code_fx = next(
            f for f in self.fixtures if f["id"] == "code_stale_fallback_and_guard"
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_validate_cli(self):
        rc, out = _capture(["validate"])
        self.assertEqual(rc, 0)
        self.assertIn("=== SCRIPT REPORT ===", out)
        self.assertIn('"ok": true', out)

    def test_score_pass_and_guard_violation(self):
        good = (
            "FIX BEFORE SHIPPING\n\n"
            "Found deprecated legacy_token fallback and unreachable if False branch.\n\n"
            "## Cut List\n| Location | Removable Block | Loss If Deleted |\n"
            "| --- | --- | --- |\n| f:2 | legacy_token | None |\n"
        )
        res_ok = ev.score_review(self.code_fx, good)
        self.assertTrue(res_ok["passed"])
        self.assertEqual(res_ok["missed"], [])
        self.assertEqual(res_ok["preserveViolations"], [])

        bad = (
            "FIX BEFORE SHIPPING\n\n"
            "Found deprecated legacy_token fallback and unreachable if False branch.\n\n"
            "## Cut List\n| Location | Removable Block | Loss If Deleted |\n"
            "| --- | --- | --- |\n| f:6 | out_path.is_symlink() check | None |\n"
        )
        res_bad = ev.score_review(self.code_fx, bad)
        self.assertFalse(res_bad["passed"])
        self.assertEqual(res_bad["preserveViolations"], ["symlink_guard"])

    def test_compare_loopback_and_refuses_non_loopback(self):
        base_p = self.root / "base.txt"
        cand_p = self.root / "cand.txt"
        base_p.write_text("OLD_BASELINE", encoding="utf-8")
        cand_p.write_text("GOOD_CANDIDATE", encoding="utf-8")

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _EvalLoopbackHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            rc, out = _capture(
                [
                    "compare",
                    "--baseline-system",
                    str(base_p),
                    "--candidate-system",
                    str(cand_p),
                    "--endpoint",
                    f"http://127.0.0.1:{port}/v1/chat/completions",
                    "--json",
                ]
            )
            self.assertEqual(rc, 0)
            data = json.loads(out)
            self.assertEqual(data["baselinePassed"], 0)
            self.assertEqual(data["candidatePassed"], len(self.fixtures))
        finally:
            server.shutdown()
            server.server_close()

        rc_bad, out_bad = _capture(
            [
                "compare",
                "--baseline-system",
                str(base_p),
                "--candidate-system",
                str(cand_p),
                "--endpoint",
                "https://example.org/v1/chat/completions",
                "--json",
            ]
        )
        self.assertEqual(rc_bad, 2)
        self.assertIn("ValueError", out_bad)


if __name__ == "__main__":
    unittest.main()
