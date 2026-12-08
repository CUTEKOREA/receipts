import email.message
import io
import os
import sys
import tempfile
import unittest
import unittest.mock as mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import verify  # noqa: E402
from receipts_lib import FetchResult, archive_url  # noqa: E402
from render import render_document  # noqa: E402

COPY = "https://web.archive.org/web/20261208010203/https://x.test/p"
QUOTE = "the quick brown fox jumps over the lazy dog"


def _response(final):
    class Response(io.BytesIO):
        def geturl(self):
            return final

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    response = Response(b"")
    response.headers = email.message.Message()
    return response


class ArchiveTests(unittest.TestCase):
    def test_archive_url(self):
        with mock.patch("urllib.request.urlopen", return_value=_response(COPY)) as urlopen:
            self.assertEqual(archive_url("https://x.test/p"), (COPY, None))
        self.assertEqual(urlopen.call_args[0][0].full_url, "https://web.archive.org/save/https://x.test/p")
        with mock.patch("urllib.request.urlopen") as urlopen:
            copy, detail = archive_url("https://api.test/q?key=${KEY}")
        urlopen.assert_not_called()
        self.assertIsNone(copy)
        self.assertIn("API key", detail)

    def _run(self, archive):
        page = FetchResult("https://x.test/p", "https://x.test/p", "ok", "text/html", "2026-12-08T00:00:00Z",
                           "Yes, " + QUOTE + ".", None)
        document = {"schema": "receipts/1", "sentences": [
            {"id": "s1", "text": "A fox jumped.", "verdict": "supported",
             "receipts": [{"url": "https://x.test/p", "quote": QUOTE, "stance": "supports"}]}]}
        with tempfile.TemporaryDirectory() as temporary, \
                mock.patch.object(verify, "fetch_url", return_value=page), \
                mock.patch.object(verify, "archive_url", return_value=(COPY, None)) as archiver:
            document, _, exit_problem = verify.verify_document(
                document, os.path.join(temporary, "s"), os.path.join(temporary, "r.json"), archive=archive)
        return document, archiver, exit_problem

    def test_off_by_default_and_recorded_when_on(self):
        document, archiver, _ = self._run(False)
        archiver.assert_not_called()
        self.assertNotIn("archive_url", document["sentences"][0]["receipts"][0])
        document, archiver, exit_problem = self._run(True)
        archiver.assert_called_once_with("https://x.test/p")
        self.assertEqual(document["sentences"][0]["receipts"][0]["archive_url"], COPY)
        self.assertFalse(exit_problem)
        self.assertIn('href="{}"'.format(COPY), render_document(document))


if __name__ == "__main__":
    unittest.main()
