"""Unit tests for the loopback-only adversarial-review local runner (omlx_review.py).

Run from the repo root: python3 -m unittest discover -s scripts
"""

from __future__ import annotations

import http.server
import io
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = (
    Path(__file__).resolve().parent.parent
    / "plugins"
    / "adversarial-review"
    / "skills"
    / "adversarial-review"
    / "scripts"
)
sys.path.insert(0, str(SCRIPTS_DIR))

import _common
import omlx_review


def _capture_main(fn, argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = fn(argv)
    return code, buf.getvalue()


class _LoopbackHandler(http.server.BaseHTTPRequestHandler):
    mode = "ok_review"
    redirect_target = "https://example.invalid/exfil"
    last_body = ""

    def log_message(self, format, *args):
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        _LoopbackHandler.last_body = self.rfile.read(length).decode("utf-8")
        if self.mode == "redirect":
            self.send_response(302)
            self.send_header("Location", self.redirect_target)
            self.end_headers()
            return
        if self.mode == "ok_review_cut_list":
            content = (
                "READY\n\n"
                "| Severity · Location | Issue | Concrete Fix |\n"
                "| --- | --- | --- |\n"
                "| Low · a.py:1 | Unused variable | Remove it |\n\n"
                "## Cut List\n\n"
                "| Location | Removable Block | Loss If Deleted |\n"
                "| --- | --- | --- |\n"
                "| a.py:1 | Unused variable | None |\n"
            )
        else:
            content = (
                "FIX BEFORE SHIPPING\n\n"
                "| Severity · Location | Issue | Concrete Fix |\n"
                "| --- | --- | --- |\n"
                "| Blocker · draft.md:1 | Secret leaked in private fixture | Rotate and redact |\n"
            )
        payload = json.dumps({"choices": [{"message": {"content": content}}]}).encode(
            "utf-8"
        )
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


class _TrapProxyHandler(http.server.BaseHTTPRequestHandler):
    hits = 0

    def log_message(self, format, *args):
        return

    def do_POST(self):
        _TrapProxyHandler.hits += 1
        self.send_response(502)
        self.end_headers()

    def do_CONNECT(self):
        _TrapProxyHandler.hits += 1
        self.send_response(502)
        self.end_headers()


def _run_with_trap_proxy(test_case: unittest.TestCase, fn):
    proxy_server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _TrapProxyHandler)
    proxy_port = proxy_server.server_address[1]
    proxy_thread = threading.Thread(target=proxy_server.serve_forever, daemon=True)
    proxy_thread.start()
    try:
        _TrapProxyHandler.hits = 0
        proxy_url = f"http://127.0.0.1:{proxy_port}"
        proxy_env = {
            "HTTP_PROXY": proxy_url,
            "HTTPS_PROXY": proxy_url,
            "ALL_PROXY": proxy_url,
            "http_proxy": proxy_url,
            "https_proxy": proxy_url,
            "all_proxy": proxy_url,
            "NO_PROXY": "",
            "no_proxy": "",
        }
        with mock.patch.dict(os.environ, proxy_env, clear=False):
            result = fn()
        test_case.assertEqual(_TrapProxyHandler.hits, 0)
        return result
    finally:
        proxy_server.shutdown()
        proxy_server.server_close()


class OmlxReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_detect_verdict_anchored(self):
        self.assertEqual(omlx_review._detect_verdict("READY\n\nDetails"), "READY")
        self.assertEqual(
            omlx_review._detect_verdict("Verdict: FIX BEFORE SHIPPING\n"),
            "FIX BEFORE SHIPPING",
        )
        self.assertEqual(omlx_review._detect_verdict("**BLOCKED**\n"), "BLOCKED")
        self.assertEqual(
            omlx_review._detect_verdict("Not BLOCKED — looks fine\n"), "UNSPECIFIED"
        )
        self.assertEqual(
            omlx_review._detect_verdict("Intro text\nBLOCKED later\n"), "UNSPECIFIED"
        )

    def test_output_never_replaces_an_input(self):
        inp = self.root / "draft.md"
        inp.write_text("keep me\n", encoding="utf-8")
        res, code = omlx_review.run_local_review(
            input_path=inp, out_path=inp, lens="comms"
        )
        self.assertEqual((res["code"], code), ("OUTPUT_IS_INPUT", 2))
        self.assertEqual(inp.read_text(encoding="utf-8"), "keep me\n")

    def test_omlx_runner_zero_echo_redirect_prune_and_symlink(self):
        inp = self.root / "draft.md"
        out_report = self.root / "review.md"
        sentinel = "TOP_SECRET_LOCAL_SENTINEL_XYZ"
        inp.write_text(f"Confidential note: {sentinel}\n", encoding="utf-8")

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _LoopbackHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{port}/v1/chat/completions"
            _LoopbackHandler.mode = "ok_review"
            rc, stdout = _capture_main(
                omlx_review.main,
                [
                    "--input",
                    str(inp),
                    "--out",
                    str(out_report),
                    "--lens",
                    "code",
                    "--endpoint",
                    url,
                ],
            )
            self.assertEqual(rc, 0)
            self.assertIn("FIX BEFORE SHIPPING", stdout)
            self.assertIn("=== SCRIPT REPORT ===", stdout)
            self.assertNotIn(sentinel, stdout)
            self.assertNotIn("Rotate and redact", stdout)
            self.assertTrue(out_report.is_file())
            self.assertEqual(stat.S_IMODE(os.stat(out_report).st_mode), 0o600)
            self.assertIn("Rotate and redact", out_report.read_text(encoding="utf-8"))

            _LoopbackHandler.mode = "redirect"
            res_red, code_red = omlx_review.run_local_review(
                input_path=inp, out_path=out_report, lens="code", endpoint=url
            )
            self.assertEqual(code_red, 2)
            self.assertEqual(res_red["code"], "REDIRECT_BLOCKED")

            _LoopbackHandler.mode = "ok_review"
            res_p, code_p = _run_with_trap_proxy(
                self,
                lambda: omlx_review.run_local_review(
                    input_path=inp, out_path=out_report, lens="code", endpoint=url
                ),
            )
            self.assertEqual(code_p, 0)
            self.assertTrue(res_p["ok"])
            self.assertFalse(res_p["prune"])
            default_sys = json.loads(_LoopbackHandler.last_body)["messages"][0][
                "content"
            ]
            self.assertIn("legacy fallback", default_sys)
            self.assertNotIn("Cut List", default_sys)

            # Prune mode warns when model omits '## Cut List'
            rc_miss, stdout_miss = _capture_main(
                omlx_review.main,
                [
                    "--input",
                    str(inp),
                    "--out",
                    str(out_report),
                    "--lens",
                    "comms",
                    "--prune",
                    "--endpoint",
                    url,
                ],
            )
            self.assertEqual(rc_miss, 0)
            self.assertIn("hasCutList=false", stdout_miss)
            self.assertIn("Status: WARN", stdout_miss)
            prune_sys = json.loads(_LoopbackHandler.last_body)["messages"][0]["content"]
            self.assertIn("Cut List", prune_sys)
            self.assertIn("Loss If Deleted", prune_sys)

            # Prune mode with --json suppresses SCRIPT REPORT and verifies hasCutList=True
            _LoopbackHandler.mode = "ok_review_cut_list"
            rc_json, stdout_json = _capture_main(
                omlx_review.main,
                [
                    "--input",
                    str(inp),
                    "--out",
                    str(out_report),
                    "--lens",
                    "code",
                    "--prune",
                    "--json",
                    "--endpoint",
                    url,
                ],
            )
            self.assertEqual(rc_json, 0)
            self.assertNotIn("=== SCRIPT REPORT ===", stdout_json)
            parsed_json = json.loads(stdout_json)
            self.assertTrue(parsed_json["prune"])
            self.assertTrue(parsed_json["hasCutList"])

            # Hidden unicode bypass surfaces hiddenCharsBypassed warning
            bad = self.root / "bad.md"
            bad.write_text("hi\U000e0041there\n", encoding="utf-8")
            rc_bp, stdout_bp = _capture_main(
                omlx_review.main,
                [
                    "--input",
                    str(bad),
                    "--out",
                    str(out_report),
                    "--lens",
                    "code",
                    "--allow-hidden-chars",
                    "--endpoint",
                    url,
                ],
            )
            self.assertEqual(rc_bp, 0)
            self.assertIn("hiddenCharsBypassed=true", stdout_bp)
            self.assertIn("Status: WARN", stdout_bp)
        finally:
            server.shutdown()
            server.server_close()

        # Non-loopback refused, output symlink refused, write_private_file symlink refused
        res_nl, code_nl = omlx_review.run_local_review(
            input_path=inp,
            out_path=out_report,
            lens="code",
            endpoint="https://example.org/v1/chat/completions",
        )
        self.assertEqual(code_nl, 2)
        self.assertEqual(res_nl["code"], "NON_LOOPBACK_REFUSED")

        target = self.root / "target.md"
        target.write_text("keep me\n", encoding="utf-8")
        sym_out = self.root / "sym_out.md"
        sym_out.symlink_to(target)
        res_sym, code_sym = omlx_review.run_local_review(
            input_path=inp,
            out_path=sym_out,
            lens="code",
            endpoint="http://127.0.0.1:1/v1/chat/completions",
        )
        self.assertEqual(code_sym, 2)
        self.assertEqual(res_sym["code"], "OUTPUT_SYMLINK_REFUSED")
        with self.assertRaises(OSError):
            _common.write_private_file(sym_out, "overwrite")
        self.assertEqual(target.read_text(encoding="utf-8"), "keep me\n")

        res_h, code_h = omlx_review.run_local_review(
            input_path=bad,
            out_path=out_report,
            lens="code",
            endpoint="http://127.0.0.1:1/v1/chat/completions",
        )
        self.assertEqual(code_h, 2)
        self.assertEqual(res_h["code"], "BLOCKED_HIDDEN_CHARS")

    def test_ai_lens_and_output_discipline(self):
        self.assertIn("ai", omlx_review.LENS_PROMPTS)
        for lens, prompt in omlx_review.LENS_PROMPTS.items():
            self.assertIn(omlx_review.REVIEWER_OUTPUT_DISCIPLINE, prompt, lens)

        inp = self.root / "SKILL.md"
        inp.write_text("# demo\n\nPlain skill.\n", encoding="utf-8")
        out_report = self.root / "ai_review.md"

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _LoopbackHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{port}/v1/chat/completions"
            _LoopbackHandler.mode = "ok_review"
            rc, _ = _capture_main(
                omlx_review.main,
                [
                    "--input",
                    str(inp),
                    "--out",
                    str(out_report),
                    "--lens",
                    "ai",
                    "--endpoint",
                    url,
                ],
            )
            self.assertEqual(rc, 0)
            sent_sys = json.loads(_LoopbackHandler.last_body)["messages"][0]["content"]
            self.assertIn("<=6 KB", sent_sys)
            self.assertIn(
                "script -> local loopback -> fast model -> frontier model", sent_sys
            )
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
