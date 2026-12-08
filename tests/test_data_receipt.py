import email.message
import io
import json
import os
import sys
import tempfile
import unittest
import unittest.mock as mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from data_receipt import check  # noqa: E402
from receipts_lib import fetch_url  # noqa: E402
from verify import InputError, verify_document  # noqa: E402

COMTRADE = json.dumps({"count": 2, "data": [
    {"partnerDesc": "United Kingdom", "primaryValue": 40123456.7},
    {"partnerDesc": "Ireland", "primaryValue": 9876543},
]})
CSV = "Area,Year,Value\nKorea,2023,9171\nKorea,2024,9669.783\nJapan,2024,120\n"


class DataCheckTests(unittest.TestCase):
    def test_json_filter_and_precision(self):
        spec = {"path": ["data", {"partnerDesc": "United Kingdom"}, "primaryValue"], "value": "40123456.7"}
        self.assertEqual(check(COMTRADE, spec)[0], "verified")
        spec["value"] = "40123457"  # written to whole units: +-0.5
        self.assertEqual(check(COMTRADE, spec)[0], "verified")
        spec["value"] = "40200000"
        status, actual, detail = check(COMTRADE, spec)
        self.assertEqual((status, actual), ("not_found", "40123456.7"))
        self.assertIn("receipt says 40200000", detail)

    def test_csv_rows(self):
        spec = {"path": [{"Area": "Korea", "Year": "2024"}, "Value"], "value": "9,669.783"}
        self.assertEqual(check(CSV, spec)[0], "verified")

    def test_ambiguous_or_missing_paths_are_errors(self):
        cases = [
            ({"path": [{"Area": "Korea"}, "Value"], "value": "1"}, "2 elements match"),
            ({"path": ["data", 5, "primaryValue"], "value": "1"}, "no such index"),
            ({"path": ["data"], "value": "1"}, "not a value"),
            ({"path": [], "value": "1"}, "non-empty list"),
            ({"path": ["count"]}, "data.value"),
        ]
        for spec, detail in cases:
            text = CSV if spec["path"] and isinstance(spec["path"][0], dict) else COMTRADE
            status, _, got = check(text, spec)
            self.assertEqual(status, "not_found", spec)
            self.assertIn(detail, got)


def _fake_response(body, content_type, url):
    class Response(io.BytesIO):
        def geturl(self):
            return url

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    response = Response(body)
    response.headers = email.message.Message()
    response.headers["Content-Type"] = content_type
    return response


class EnvKeyTests(unittest.TestCase):
    def test_key_filled_from_environment_and_never_written_out(self):
        seen = {}

        def urlopen(request, timeout):
            seen["url"] = request.full_url
            return _fake_response(b'{"echo": "k-SECRET-1"}', "application/json", request.full_url)

        with mock.patch.dict(os.environ, {"DEMO_KEY": "k-SECRET-1"}), \
                mock.patch("receipts_lib._OPENER.open", side_effect=urlopen):
            result = fetch_url("https://api.example.test/q?key=${DEMO_KEY}")
        self.assertEqual(seen["url"], "https://api.example.test/q?key=k-SECRET-1")
        self.assertEqual(result.url, "https://api.example.test/q?key=${DEMO_KEY}")
        self.assertNotIn("k-SECRET-1", result.final_url + result.text + json.dumps(result.metadata()))

    def test_missing_environment_variable_fails_without_fetching(self):
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch("receipts_lib._OPENER.open") as urlopen:
            result = fetch_url("https://api.example.test/q?key=${NOPE_KEY}")
        urlopen.assert_not_called()
        self.assertEqual(result.detail, "environment variable NOPE_KEY is not set")


class VerifyIntegrationTests(unittest.TestCase):
    def _run(self, receipts):
        document = {"schema": "receipts/1", "sentences": [
            {"id": "s1", "text": "UK sold $40.1M.", "verdict": "supported", "receipts": receipts}]}
        with tempfile.TemporaryDirectory() as temporary, \
                mock.patch("receipts_lib._OPENER.open",
                           return_value=_fake_response(COMTRADE.encode(), "application/json", "https://x.test/")):
            return verify_document(document, os.path.join(temporary, "s"), os.path.join(temporary, "r.json"))

    def test_data_receipt_supports(self):
        spec = {"path": ["data", {"partnerDesc": "United Kingdom"}, "primaryValue"], "value": "40123456.7"}
        verified, _, exit_problem = self._run([{"url": "https://x.test/", "data": spec, "stance": "supports"}])
        sentence = verified["sentences"][0]
        self.assertEqual(sentence["effective"], "supported")
        self.assertEqual(sentence["receipts"][0]["actual"], "40123456.7")
        self.assertFalse(exit_problem)

    def test_quote_and_data_together_is_bad_input(self):
        with self.assertRaises(InputError):
            self._run([{"url": "https://x.test/", "quote": "x" * 30, "data": {}, "stance": "supports"}])


if __name__ == "__main__":
    unittest.main()


class DataReviewRegressionTests(unittest.TestCase):
    def test_exact_big_float_bools_nulls_nan_and_huge_csv(self):
        self.assertEqual(check('{"v":9007199254740993.0}', {"path": ["v"], "value": "9007199254740992"})[0], "not_found")
        self.assertEqual(check('{"rows":[{"id":true,"v":99}]}', {"path": ["rows", {"id": 1}, "v"], "value": "99"})[0], "not_found")
        self.assertEqual(check('{"rows":[{"id":true,"v":99}]}', {"path": ["rows", {"id": True}, "v"], "value": "99"})[0], "verified")
        self.assertEqual(check('{"v":true}', {"path": ["v"], "value": "true"})[0], "verified")
        self.assertEqual(check('{"v":null}', {"path": ["v"], "value": "null"})[0], "verified")
        self.assertEqual(check("Value\nNaN\n", {"path": [0, "Value"], "value": "0"})[0], "not_found")
        status, _, detail = check("Text,Value\n" + "x" * 140000 + ",12\n", {"path": [0, "Value"], "value": "12"})
        self.assertEqual(status, "not_found")
        self.assertIn("CSV", detail)

    def test_key_with_reserved_characters_is_encoded_and_redacted_everywhere(self):
        secret = "canary/A+B=42"
        seen = {}

        def urlopen(request, timeout):
            seen["url"] = request.full_url
            return _fake_response(b'{"v": "canary\\/A+B=42"}', "application/json",
                                  "https://api.example.test/final?key=canary%2fa%2bb%3d42".replace("a%2bb", "A%2bB"))

        with mock.patch.dict(os.environ, {"REVIEW_KEY": secret}), \
                mock.patch("receipts_lib._OPENER.open", side_effect=urlopen):
            result = fetch_url("https://api.example.test/q?key=${REVIEW_KEY}")
        import urllib.parse
        self.assertEqual(urllib.parse.parse_qs(urllib.parse.urlsplit(seen["url"]).query)["key"][0], secret)
        dumped = result.final_url + result.text + json.dumps(result.metadata())
        self.assertNotIn("canary", dumped)
        self.assertNotIn("A%2bB", dumped)


class DataReview6Tests(unittest.TestCase):
    def test_overflow_and_precision(self):
        self.assertEqual(check('{"v":1e1000000}', {"path": ["v"], "value": "0"})[0], "not_found")
        self.assertEqual(check('{"v":1.50000000000000000000000000001}', {"path": ["v"], "value": "1"})[0], "not_found")
        self.assertEqual(check('{"v":1.5}', {"path": ["v"], "value": "1"})[0], "verified")

    def test_json_escaped_key_and_content_type_redacted(self):
        secret = 'k"/x'

        def urlopen(request, timeout):
            body = json.dumps({"token": secret}).replace("/", "\\/").encode()
            return _fake_response(body, "application/x-" + secret.replace('"', ""), request.full_url)

        with mock.patch.dict(os.environ, {"REVIEW_KEY": secret}), \
                mock.patch("receipts_lib._OPENER.open", side_effect=urlopen):
            result = fetch_url("https://api.example.test/q?key=${REVIEW_KEY}")
        self.assertNotIn('k\\"\\/x', result.text)
        self.assertIn("${REVIEW_KEY}", result.text)


class DataReview7Tests(unittest.TestCase):
    def test_exponent_precision_and_gson_escaped_key(self):
        self.assertEqual(check('{"v":-0.5}', {"path": ["v"], "value": "1e-20"})[0], "not_found")
        self.assertEqual(check('{"v":1.2e-20}', {"path": ["v"], "value": "1e-20"})[0], "verified")
        secret = "SYNTHETIC/A+B="

        def urlopen(request, timeout):
            return _fake_response(b'{"k":"SYNTHETIC/A+B\\u003d"}', "application/json", request.full_url)

        with mock.patch.dict(os.environ, {"REVIEW_KEY": secret}), \
                mock.patch("receipts_lib._OPENER.open", side_effect=urlopen):
            result = fetch_url("https://api.example.test/q?key=${REVIEW_KEY}")
        self.assertNotIn("SYNTHETIC", result.text)
