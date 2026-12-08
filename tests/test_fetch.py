import functools
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from receipts_lib import fetch_url, snapshot_paths, write_snapshot


class FixtureHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=FIXTURES, **kwargs)

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        if self.path == "/forbidden":
            self.send_error(403)
            return
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/page.html")
            self.end_headers()
            return
        super().do_GET()


class FetchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:{}".format(cls.server.server_port)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def test_fetch_html_redirect_and_snapshot(self):
        result = fetch_url(self.base + "/redirect")
        self.assertTrue(result.ok)
        self.assertTrue(result.final_url.endswith("/page.html"))
        self.assertIn("The verified fixture sentence", result.text)
        self.assertNotIn("decoy sentence", result.text)
        with tempfile.TemporaryDirectory() as sources:
            text_path, metadata_path = write_snapshot(result, sources)
            self.assertTrue(os.path.isfile(text_path))
            with open(metadata_path, "r", encoding="utf-8") as handle:
                metadata = json.load(handle)
            self.assertEqual(metadata["status"], "ok")
            self.assertEqual(len(metadata["sha256"]), 64)

    def test_pdf_and_http_error_are_fetch_failed(self):
        pdf = fetch_url(self.base + "/document.pdf")
        self.assertEqual(pdf.status, "fetch_failed")
        self.assertIn("application/pdf", pdf.detail)
        js_only = fetch_url(self.base + "/js-only.html")
        self.assertEqual(js_only.status, "fetch_failed")
        self.assertIn("JS-only", js_only.detail)
        forbidden = fetch_url(self.base + "/forbidden")
        self.assertEqual(forbidden.status, "fetch_failed")
        self.assertEqual(forbidden.detail, "HTTP 403")

    def test_non_http_scheme_is_not_opened(self):
        result = fetch_url("file:///etc/passwd")
        self.assertEqual(result.status, "fetch_failed")
        self.assertEqual(result.detail, "unsupported URL scheme")

    def test_fetch_cli_grep_and_failure_exit(self):
        with tempfile.TemporaryDirectory() as sources:
            command = [
                sys.executable,
                os.path.join(ROOT, "scripts", "fetch.py"),
                self.base + "/page.html",
                "--sources",
                sources,
                "--grep",
                "verified fixture",
            ]
            completed = subprocess.run(
                command, cwd=ROOT, text=True, capture_output=True, check=False
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertIn("| ok |", completed.stdout)
            self.assertRegex(completed.stdout, r"L\d+: The verified fixture")
            text_path, _ = snapshot_paths(self.base + "/page.html", sources)
            self.assertTrue(os.path.isfile(text_path))

            failed = subprocess.run(
                [
                    sys.executable,
                    os.path.join(ROOT, "scripts", "fetch.py"),
                    self.base + "/forbidden",
                    "--sources",
                    sources,
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(failed.returncode, 3)
            self.assertIn("HTTP 403", failed.stdout)

    def test_meta_charset_without_header_charset(self):
        result = fetch_url(self.base + "/euc-kr.html")
        self.assertEqual(result.status, "ok")
        self.assertIn("한글 인용문이 실제로 존재하는", result.text)

    def test_escape_codec_label_is_not_used_to_decode(self):
        from receipts_lib import match_quote
        result = fetch_url(self.base + "/escape-codec.html")
        self.assertEqual(match_quote("A fabricated quotation never published.", result.text), "not_found")

    def test_data_charset_attribute_is_ignored(self):
        result = fetch_url(self.base + "/data-charset.html")
        self.assertIn("한글 인용문이 실제로 존재하는", result.text)

    def test_charset_inside_another_attribute_is_ignored(self):
        from receipts_lib import match_quote
        result = fetch_url(self.base + "/attr-charset.html")
        self.assertEqual(match_quote("A fabricated quotation never published.", result.text), "not_found")

    def test_windows_1255_meta_charset_decodes(self):
        result = fetch_url(self.base + "/hebrew.html")
        self.assertIn("זהו ציטוט אמיתי", result.text)

    def test_first_duplicate_charset_attribute_wins(self):
        result = fetch_url(self.base + "/dup-charset.html")
        self.assertIn("The café serves", result.text)

    def test_bad_byte_does_not_switch_to_utf8(self):
        from receipts_lib import match_quote
        body = b"The caf\xc3\xa9 serves delicious coffee every morning.\x81"
        self.assertNotIn("café", body.decode("windows-1252", errors="replace"))
        import unittest.mock as mock, io
        class Response(io.BytesIO):
            headers = __import__("email.message", fromlist=["Message"]).Message()
            def geturl(self): return "https://example.test/"
            def __enter__(self): return self
            def __exit__(self, *a): return False
        response = Response(body)
        response.headers["Content-Type"] = "text/plain; charset=windows-1252"
        with mock.patch("urllib.request.urlopen", return_value=response):
            result = fetch_url("https://example.test/")
        self.assertEqual(match_quote("The café serves delicious coffee every morning.", result.text), "not_found")


if __name__ == "__main__":
    unittest.main()
