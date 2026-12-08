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

from receipts_lib import fetch_url, match_quote, snapshot_paths, write_snapshot

try:
    import pypdf  # noqa: F401

    HAVE_PYPDF = True
except ImportError:
    HAVE_PYPDF = False


def fetch_bytes(body, content_type):
    """fetch_url against a fake response carrying exactly these bytes and this Content-Type."""
    import email.message
    import io
    import unittest.mock as mock

    class Response(io.BytesIO):
        headers = email.message.Message()

        def geturl(self):
            return "https://example.test/"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    response = Response(body)
    response.headers = email.message.Message()
    response.headers["Content-Type"] = content_type
    with mock.patch("urllib.request.urlopen", return_value=response):
        return fetch_url("https://example.test/")


class FixtureHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=FIXTURES, **kwargs)

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        if self.path == "/forbidden":
            self.send_error(403)
            return
        if self.path == "/download":
            with open(os.path.join(FIXTURES, "text.pdf"), "rb") as handle:
                body = handle.read()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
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

    def test_empty_html_detail_names_what_the_server_sent(self):
        # A bot-check page served for a .pdf URL: 200 text/html with only a <script>.
        body = b'<html><head><script src="/check.js"></script></head><body></body></html>'
        result = fetch_bytes(body, "text/html")
        self.assertEqual(result.status, "fetch_failed")
        self.assertIn("text/html", result.detail)
        self.assertIn("{} bytes".format(len(body)), result.detail)
        self.assertIn("JS-only", result.detail)
        self.assertIn("bot check", result.detail)

    def test_broken_pdf_and_http_error_are_fetch_failed(self):
        pdf = fetch_url(self.base + "/document.pdf")
        self.assertEqual(pdf.status, "fetch_failed")
        self.assertIn("unreadable PDF" if HAVE_PYPDF else "pip install pypdf", pdf.detail)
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
        # 0xA5 is undefined in ISO-8859-3, so the body has a real decoding error.
        body = b"The caf\xc3\xa9 serves delicious coffee every morning.\xa5"
        import unittest.mock as mock, io
        class Response(io.BytesIO):
            headers = __import__("email.message", fromlist=["Message"]).Message()
            def geturl(self): return "https://example.test/"
            def __enter__(self): return self
            def __exit__(self, *a): return False
        response = Response(body)
        response.headers["Content-Type"] = "text/plain; charset=iso-8859-3"
        with mock.patch("urllib.request.urlopen", return_value=response):
            result = fetch_url("https://example.test/")
        self.assertEqual(match_quote("The café serves delicious coffee every morning.", result.text), "not_found")


    # WHATWG Encoding: label table, sniff order, standard decoders.
    def test_latin1_header_decodes_as_windows_1252(self):
        result = fetch_bytes(b"Price: \x80 12 per unit, as listed on the page.", "text/plain; charset=iso-8859-1")
        self.assertEqual(match_quote("Price: \u20ac 12 per unit, as listed", result.text), "verified")

    def test_bom_beats_http_header(self):
        body = "\ufeffThe café serves delicious coffee every morning.".encode("utf-8")
        result = fetch_bytes(body, "text/plain; charset=windows-1252")
        self.assertEqual(match_quote("The café serves delicious coffee every morning.", result.text), "verified")

    def test_meta_utf16_reads_as_utf8(self):
        body = '<meta charset="utf-16"><p>The café serves delicious coffee every morning.</p>'.encode("utf-8")
        result = fetch_bytes(body, "text/html")
        self.assertEqual(match_quote("The café serves delicious coffee every morning.", result.text), "verified")

    def test_header_label_is_trimmed_and_case_folded(self):
        body = "<p>한글 인용문이 실제로 존재하는 문장입니다.</p>".encode("euc-kr")
        result = fetch_bytes(body, 'text/html; charset=" KS_C_5601-1987 "')
        self.assertIn("한글 인용문이 실제로 존재하는", result.text)

    def test_replacement_and_iso_2022_jp_fail(self):
        result = fetch_bytes(b"<p>Some text that is long enough here.</p>", "text/html; charset=iso-2022-kr")
        self.assertEqual(result.status, "fetch_failed")
        self.assertIn("replacement", result.detail)
        result = fetch_bytes(b"<meta charset=iso-2022-jp><p>Some text that is long enough.</p>", "text/html")
        self.assertEqual(result.status, "fetch_failed")
        self.assertIn("ISO-2022-JP", result.detail)

    def test_meta_after_first_1024_bytes_is_ignored(self):
        body = b"<p>" + b"x" * 1100 + b'</p><meta charset="koi8-r"><p>caf\xc3\xa9 serves coffee every day here</p>'
        result = fetch_bytes(body, "text/html")
        self.assertEqual(match_quote("café serves coffee every day here", result.text), "verified")

    def test_charset_star_parameter_is_not_charset(self):
        body = "<meta charset=utf-8><p>The café serves delicious coffee every morning.</p>".encode("utf-8")
        result = fetch_bytes(body, "text/html; charset*=utf-8''windows-1252")
        self.assertEqual(match_quote("The café serves delicious coffee every morning.", result.text), "verified")
        self.assertEqual(match_quote("The cafÃ© serves delicious coffee every morning.", result.text), "not_found")

    def test_big5_uses_the_whatwg_index(self):
        result = fetch_bytes(b"The reported symbol is \xa1\xe3 in this source.", "text/plain; charset=big5")
        self.assertEqual(match_quote("The reported symbol is \u223c in this source.", result.text), "not_found")
        self.assertEqual(match_quote("The reported symbol is ~ in this source.", result.text), "verified")

    def test_broken_chunked_body_is_fetch_failed(self):
        import socket
        import threading

        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)

        def serve():
            connection, _ = listener.accept()
            connection.recv(4096)
            connection.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nTransfer-Encoding: chunked\r\n\r\nnothex\r\n"
            )
            connection.close()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        try:
            result = fetch_url("http://127.0.0.1:{}/".format(listener.getsockname()[1]))
        finally:
            listener.close()
            thread.join(timeout=2)
        self.assertEqual(result.status, "fetch_failed")

    # PDF: optional pypdf.
    @unittest.skipUnless(HAVE_PYPDF, "pypdf not installed")
    def test_pdf_text_is_extracted_and_matched(self):
        for path in ("/text.pdf", "/download"):
            with self.subTest(path=path):
                result = fetch_url(self.base + path)
                self.assertEqual(result.status, "ok", result.detail)
                for quote in [
                    "review found that the cooperation agreement was signed in early 2021.",
                    "The mission carries a state-of-the-art infrared instrument suite.",
                    "This sentence is split across two lines of the page to test whitespace joins.",
                ]:
                    self.assertEqual(match_quote(quote, result.text), "verified", quote)
                self.assertEqual(match_quote("the cooperation agreement was signed in late 2021.", result.text), "not_found")

    @unittest.skipUnless(HAVE_PYPDF, "pypdf not installed")
    def test_scanned_pdf_is_fetch_failed(self):
        result = fetch_url(self.base + "/scanned.pdf")
        self.assertEqual(result.status, "fetch_failed")
        self.assertIn("no text layer", result.detail)

    @unittest.skipUnless(HAVE_PYPDF, "pypdf not installed")
    def test_encrypted_pdf_is_fetch_failed(self):
        import io
        from pypdf import PdfReader, PdfWriter

        writer = PdfWriter(clone_from=PdfReader(os.path.join(FIXTURES, "text.pdf")))
        writer.encrypt(user_password="secret", algorithm="RC4-128")
        buffer = io.BytesIO()
        writer.write(buffer)
        result = fetch_bytes(buffer.getvalue(), "application/pdf")
        self.assertEqual(result.status, "fetch_failed")
        self.assertIn("encrypted", result.detail)

    @unittest.skipUnless(HAVE_PYPDF, "pypdf not installed")
    def test_pdf_with_only_an_owner_password_is_read(self):
        # Anyone can open it (browsers do); only a PDF that needs a password to open fails.
        import io
        from pypdf import PdfReader, PdfWriter

        writer = PdfWriter(clone_from=PdfReader(os.path.join(FIXTURES, "text.pdf")))
        writer.encrypt(user_password="", owner_password="owner", algorithm="RC4-128")
        buffer = io.BytesIO()
        writer.write(buffer)
        result = fetch_bytes(buffer.getvalue(), "application/pdf")
        self.assertEqual(result.status, "ok", result.detail)

    def test_pdf_without_pypdf_says_how_to_install(self):
        import unittest.mock as mock

        with open(os.path.join(FIXTURES, "text.pdf"), "rb") as handle:
            body = handle.read()
        with mock.patch.dict(sys.modules, {"pypdf": None}):
            result = fetch_bytes(body, "application/pdf")
        self.assertEqual(result.status, "fetch_failed")
        self.assertIn("pip install pypdf", result.detail)

    def test_pdf_size_limit_is_25_mb_and_html_stays_5_mb(self):
        big = b"%PDF-1.4\n" + b" " * (6 * 1024 * 1024)
        self.assertNotIn("exceeds", fetch_bytes(big, "application/pdf").detail or "")
        self.assertIn("exceeds 25 MB", fetch_bytes(b"%PDF-" + b" " * (25 * 1024 * 1024), "application/pdf").detail)
        self.assertIn("exceeds 5 MB", fetch_bytes(b" " * (6 * 1024 * 1024), "text/html").detail)

    def test_octet_stream_without_pdf_magic_is_rejected(self):
        result = fetch_bytes(b"binary blob that is not a pdf", "application/octet-stream")
        self.assertIn("unsupported content type", result.detail)


if __name__ == "__main__":
    unittest.main()
