import os
import sys
import tempfile
import unittest
import unittest.mock as mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import verify  # noqa: E402
from receipts_lib import FetchResult, match_quote_pdf_spacing  # noqa: E402

PAGE = "Global sal es of tuna rose to 5.2 mi llion tonnes in 2023,\nledby Thai land and Ecuador."
REAL = "Global sales of tuna rose to 5.2 million tonnes in 2023"
FAKE = "Global sales of tuna fell to 5.2 million tonnes in 2023"


def _result(content_type):
    return FetchResult("https://x.test/r", "https://x.test/r", "ok", content_type, "2026-12-08T00:00:00Z", PAGE, None)


class PdfSpacingTests(unittest.TestCase):
    def test_spacing_only(self):
        self.assertTrue(match_quote_pdf_spacing(REAL, PAGE))
        self.assertTrue(match_quote_pdf_spacing("led by Thailand and Ecuador", PAGE))
        self.assertFalse(match_quote_pdf_spacing(FAKE, PAGE))
        self.assertFalse(match_quote_pdf_spacing("sales of tuna", PAGE))  # still needs the minimum length

    def _verify(self, content_type, quote):
        document = {"schema": "receipts/1", "sentences": [
            {"id": "s1", "text": "Tuna sales rose.", "verdict": "supported",
             "receipts": [{"url": "https://x.test/r", "quote": quote, "stance": "supports"}]}]}
        with tempfile.TemporaryDirectory() as temporary, \
                mock.patch.object(verify, "fetch_url", return_value=_result(content_type)):
            document, _, _ = verify.verify_document(
                document, os.path.join(temporary, "s"), os.path.join(temporary, "r.json"))
        return document["sentences"][0]["receipts"][0]

    def test_verify_uses_it_for_pdf_only(self):
        receipt = self._verify("application/pdf", REAL)
        self.assertEqual(receipt["status"], "verified")
        self.assertIn("ignoring spaces", receipt["detail"])
        self.assertEqual(self._verify("text/html", REAL)["status"], "not_found")
        self.assertEqual(self._verify("application/pdf", FAKE)["status"], "not_found")


if __name__ == "__main__":
    unittest.main()


class PdfDigitsTests(unittest.TestCase):
    def test_spaces_between_digits_are_kept(self):
        page = "Recorded sample readings were 12 34 and 56 units."
        self.assertFalse(match_quote_pdf_spacing("Recorded sample readings were 1234 and 56 units.", page))
        self.assertTrue(match_quote_pdf_spacing("Recorded sam ple readings were 12 34 and 56 units.", page))
