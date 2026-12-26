import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from receipts_lib import FetchResult, write_snapshot
from render import summary_json
import verify
from verify import InputError, verify_document


GOOD_URL = "https://example.test/good"
FAILED_URL = "https://example.test/failed"
MISSING_URL = "https://example.test/missing"
GOOD_QUOTE = "The source contains this exact verified quotation for testing."


def sentence(sentence_id, verdict=None, receipts=None, **extra):
    value = {
        "id": sentence_id,
        "para": 1,
        "start": 0,
        "end": 1,
        "text": sentence_id,
        "hint": "claim",
        "cited": [],
        "inline_quotes": [],
        "receipts": receipts or [],
    }
    if verdict is not None:
        value["verdict"] = verdict
    value.update(extra)
    return value


def receipt(url=GOOD_URL, quote=GOOD_QUOTE, stance="supports", **extra):
    value = {"url": url, "quote": quote, "stance": stance}
    value.update(extra)
    return value


class VerifyTests(unittest.TestCase):
    def _write_snapshots(self, sources):
        write_snapshot(
            FetchResult(
                GOOD_URL,
                GOOD_URL,
                "ok",
                "text/plain",
                "2026-12-07T00:00:00Z",
                "Header. {} Footer.".format(GOOD_QUOTE),
                None,
            ),
            sources,
        )
        write_snapshot(
            FetchResult(
                FAILED_URL,
                FAILED_URL,
                "fetch_failed",
                "application/pdf",
                "2026-12-07T00:00:00Z",
                "",
                "unsupported content type: application/pdf",
            ),
            sources,
        )

    def test_effective_table_and_agent_status_overwrite(self):
        document = {
            "schema": "receipts/1",
            "sentences": [
                sentence(
                    "s1",
                    "supported",
                    [receipt(status="not_found", detail="agent value")],
                ),
                sentence(
                    "s2",
                    "contradicted",
                    [receipt(stance="contradicts")],
                    correction="Corrected statement.",
                ),
                sentence(
                    "s3",
                    "supported",
                    [receipt(quote="This fabricated quotation is absent from the source.")],
                ),
                sentence(
                    "s4",
                    "contradicted",
                    [receipt(url=FAILED_URL, stance="contradicts")],
                    correction="Corrected statement.",
                ),
                sentence("s5", "unsupported", [receipt()]),
                sentence("s6", "not_a_claim", [receipt()]),
                sentence("s7"),
                sentence("s8", "supported"),
                sentence("s9", "supported", [receipt(quote="too short")]),
            ],
        }
        with tempfile.TemporaryDirectory() as temporary:
            sources = os.path.join(temporary, "sources")
            self._write_snapshots(sources)
            verified, problems, exit_problem = verify_document(
                copy.deepcopy(document),
                sources,
                os.path.join(temporary, "receipts.json"),
                offline=True,
            )
        by_id = {item["id"]: item for item in verified["sentences"]}
        self.assertEqual(by_id["s1"]["effective"], "supported")
        self.assertEqual(by_id["s1"]["receipts"][0]["status"], "verified")
        self.assertEqual(by_id["s2"]["effective"], "contradicted")
        self.assertEqual(by_id["s3"]["effective"], "unsupported")
        self.assertIn("fake_receipt", by_id["s3"]["flags"])
        self.assertEqual(by_id["s4"]["receipts"][0]["status"], "fetch_failed")
        self.assertNotEqual(by_id["s4"]["receipts"][0]["status"], "not_found")
        self.assertIn("unverifiable_receipt", by_id["s4"]["flags"])
        self.assertEqual(by_id["s5"]["effective"], "unsupported")
        self.assertEqual(by_id["s5"]["flags"], [])
        self.assertEqual(by_id["s6"]["effective"], "not_a_claim")
        self.assertEqual(by_id["s7"]["effective"], "unchecked")
        self.assertEqual(by_id["s7"]["flags"], ["unchecked"])
        self.assertIn("unverifiable_receipt", by_id["s8"]["flags"])
        self.assertEqual(by_id["s9"]["receipts"][0]["status"], "too_short")
        self.assertIn("unverifiable_receipt", by_id["s9"]["flags"])
        self.assertTrue(exit_problem)
        self.assertTrue(any("s3 receipt 1: not_found" in line for line in problems))
        self.assertEqual(verified["summary"]["not_found"], 1)

    def test_cited_quote_missing_caps_supported(self):
        absent_quote = "This quoted statement is absent from the cited fixture."
        document = {
            "schema": "receipts/1",
            "sentences": [
                sentence(
                    "s1",
                    "supported",
                    [receipt()],
                    cited=[{"url": GOOD_URL, "anchor": "source"}],
                    inline_quotes=[absent_quote],
                )
            ],
        }
        with tempfile.TemporaryDirectory() as temporary:
            sources = os.path.join(temporary, "sources")
            self._write_snapshots(sources)
            verified, _, exit_problem = verify_document(
                document,
                sources,
                os.path.join(temporary, "receipts.json"),
                offline=True,
            )
        checked = verified["sentences"][0]
        self.assertEqual(checked["effective"], "unsupported")
        self.assertIn("cited_quote_missing", checked["flags"])
        self.assertEqual(checked["cited_checks"][0]["status"], "not_found")
        self.assertTrue(exit_problem)

    def test_cited_quote_ignores_trailing_punctuation_inside_quote_marks(self):
        # Page has "...for testing." ; the draft quotes it ending with a comma.
        document = {
            "schema": "receipts/1",
            "sentences": [
                sentence("s1", "supported", [receipt()],
                         cited=[{"url": GOOD_URL, "anchor": "source"}],
                         inline_quotes=[GOOD_QUOTE[:-1] + ","])
            ],
        }
        with tempfile.TemporaryDirectory() as temporary:
            sources = os.path.join(temporary, "sources")
            self._write_snapshots(sources)
            verified, _, exit_problem = verify_document(
                document, sources, os.path.join(temporary, "receipts.json"), offline=True)
        checked = verified["sentences"][0]
        self.assertEqual(checked["cited_checks"][0]["status"], "verified")
        self.assertNotIn("cited_quote_missing", checked["flags"])
        self.assertFalse(exit_problem)

    def _verify_against(self, page_text, document):
        page = FetchResult(GOOD_URL, GOOD_URL, "ok", "text/html", "2026-12-07T00:00:00Z", page_text, None)
        with tempfile.TemporaryDirectory() as temporary, \
                mock.patch("verify.fetch_url", return_value=page):
            return verify_document(document, os.path.join(temporary, "sources"),
                                   os.path.join(temporary, "receipts.json"))

    def test_block_page_is_unverifiable_not_fake(self):
        # A real quote behind a login wall served with HTTP 200 must not read as a fabricated receipt.
        document = {"schema": "receipts/1", "sentences": [
            sentence("s1", "supported", [receipt()]),
            sentence("s2", "unsupported", cited=[{"url": GOOD_URL}],
                     inline_quotes=["words the cited page is said to contain somewhere"]),
        ]}
        verified, problems, exit_problem = self._verify_against(
            "Just a moment... Checking your browser before accessing example.test.", document)
        first, second = verified["sentences"]
        self.assertEqual(first["receipts"][0]["status"], "fetch_failed")
        self.assertIn("blocked", first["receipts"][0]["detail"])
        self.assertIn("checking your browser", first["receipts"][0]["detail"])
        self.assertEqual(first["flags"], ["unverifiable_receipt"])
        self.assertEqual(second["cited_checks"][0]["status"], "fetch_failed")
        self.assertNotIn("cited_quote_missing", second["flags"])
        self.assertTrue(exit_problem)
        self.assertTrue(any("blocked" in line for line in problems))

    def test_long_paywall_teaser_is_unverifiable(self):
        document = {"schema": "receipts/1", "sentences": [sentence("s1", "supported", [receipt()])]}
        teaser = "The council approved the budget after a long debate. " * 25
        verified, _, _ = self._verify_against(
            teaser + "Subscribe to continue reading. Already a subscriber? Log in.", document)
        checked = verified["sentences"][0]
        self.assertEqual(checked["receipts"][0]["status"], "fetch_failed")
        self.assertIn("paywall phrases", checked["receipts"][0]["detail"])
        self.assertEqual(checked["flags"], ["unverifiable_receipt"])

    def test_long_real_article_still_catches_fake_quote(self):
        document = {"schema": "receipts/1", "sentences": [sentence("s1", "supported", [receipt()])]}
        article = "The council approved the budget after a long debate over transit funding. " * 70
        verified, _, _ = self._verify_against(article + "Already a subscriber? Subscribe to our newsletter.", document)
        self.assertEqual(verified["sentences"][0]["flags"], ["fake_receipt"])

    def test_short_real_page_still_catches_fake_quote(self):
        # Same length, no block marker: the page is read as the source, so a missing quote stays fake.
        document = {"schema": "receipts/1", "sentences": [sentence("s1", "supported", [receipt()])]}
        verified, _, _ = self._verify_against("Notice. The office is closed on Monday for repairs.", document)
        self.assertEqual(verified["sentences"][0]["receipts"][0]["status"], "not_found")
        self.assertEqual(verified["sentences"][0]["flags"], ["fake_receipt"])

    def test_quote_found_on_short_block_like_page_still_verifies(self):
        document = {"schema": "receipts/1", "sentences": [sentence("s1", "supported", [receipt()])]}
        verified, _, _ = self._verify_against("Access denied for some. " + GOOD_QUOTE, document)
        self.assertEqual(verified["sentences"][0]["receipts"][0]["status"], "verified")

    def test_part_claims_judged_per_phrase_sentence_rule_unchanged(self):
        text = "Opened in 2004 and ran from Yongsan to Mokpo."
        document = {"schema": "receipts/1", "sentences": [sentence(
            "s1", "unsupported",
            [receipt(id="r1"), receipt(id="r2", quote="A quote that is not on that page at all, made up.")],
            text=text,
            claims=[
                {"text": "Opened in 2004", "receipts": ["r1"], "verdict": "supported"},
                {"text": "from Yongsan", "receipts": ["r2"], "verdict": "supported"},
                {"text": "to Mokpo", "receipts": [], "verdict": "unsupported"},
            ],
        )]}
        verified, _, _ = self._verify_against("Header. {} Footer.".format(GOOD_QUOTE), document)
        checked = verified["sentences"][0]
        self.assertEqual(checked["effective"], "unsupported")
        self.assertEqual([claim["effective"] for claim in checked["claims"]],
                         ["supported", "unsupported", "unsupported"])
        self.assertEqual(checked["claims"][1]["flags"], ["fake_receipt"])
        self.assertEqual(verified["summary"]["partly_backed"], 1)

    def test_sentences_without_claims_unchanged(self):
        document = {"schema": "receipts/1", "sentences": [sentence("s1", "supported", [receipt()])]}
        verified, _, _ = self._verify_against("Header. {} Footer.".format(GOOD_QUOTE), document)
        self.assertNotIn("claims", verified["sentences"][0])
        self.assertEqual(verified["summary"]["partly_backed"], 0)

    def test_bad_claims_are_bad_input(self):
        bad = [
            {"claims": [{"text": "not in the sentence", "receipts": [], "verdict": "supported"}]},
            {"claims": [{"text": "s1", "receipts": ["r9"], "verdict": "supported"}]},
            {"claims": [{"text": "s1", "receipts": [], "verdict": "maybe"}]},
            {"claims": "s1"},
        ]
        for extra in bad:
            document = {"schema": "receipts/1", "sentences": [sentence("s1", "supported", [receipt(id="r1")], **extra)]}
            with self.subTest(extra=extra), self.assertRaises(InputError):
                self._verify_against("x", document)
        duplicate = {"schema": "receipts/1", "sentences": [sentence(
            "s1", "supported", [receipt(id="r1"), receipt(id="r1")])]}
        with self.assertRaises(InputError):
            self._verify_against("x", duplicate)

    def test_offline_missing_snapshot_is_fetch_failed_and_exits_one(self):
        document = {
            "schema": "receipts/1",
            "sentences": [
                sentence(
                    "s1",
                    "supported",
                    [receipt(url=MISSING_URL)],
                )
            ],
        }
        with tempfile.TemporaryDirectory() as temporary:
            verified, _, exit_problem = verify_document(
                document,
                os.path.join(temporary, "sources"),
                os.path.join(temporary, "receipts.json"),
                offline=True,
            )
        checked = verified["sentences"][0]["receipts"][0]
        self.assertEqual(checked["status"], "fetch_failed")
        self.assertEqual(checked["detail"], "offline: no snapshot")
        # Every receipt that did not verify fails the run, as SKILL.md Step 5 promises.
        self.assertTrue(exit_problem)

    def test_cli_exit_codes_zero_one_and_two(self):
        with tempfile.TemporaryDirectory() as temporary:
            sources = os.path.join(temporary, "sources")
            self._write_snapshots(sources)
            script = os.path.join(ROOT, "scripts", "verify.py")

            ok_path = os.path.join(temporary, "ok.json")
            with open(ok_path, "w", encoding="utf-8") as handle:
                json.dump(
                    {
                        "schema": "receipts/1",
                        "sentences": [sentence("s1", "supported", [receipt()])],
                    },
                    handle,
                )
            ok = subprocess.run(
                [
                    sys.executable,
                    script,
                    ok_path,
                    "--sources",
                    sources,
                    "--offline",
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(ok.returncode, 0, ok.stderr)

            problem_path = os.path.join(temporary, "problem.json")
            with open(problem_path, "w", encoding="utf-8") as handle:
                json.dump(
                    {
                        "schema": "receipts/1",
                        "sentences": [
                            sentence(
                                "s1",
                                "supported",
                                [
                                    receipt(
                                        quote="This quotation is definitely not present anywhere."
                                    )
                                ],
                            )
                        ],
                    },
                    handle,
                )
            problem = subprocess.run(
                [
                    sys.executable,
                    script,
                    problem_path,
                    "--sources",
                    sources,
                    "--offline",
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(problem.returncode, 1)

            bad_path = os.path.join(temporary, "bad.json")
            with open(bad_path, "w", encoding="utf-8") as handle:
                json.dump({"schema": "wrong", "sentences": []}, handle)
            bad = subprocess.run(
                [
                    sys.executable,
                    script,
                    bad_path,
                    "--sources",
                    sources,
                    "--offline",
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(bad.returncode, 2)
            self.assertIn("wrong schema", bad.stderr)

    def _offline(self, *sentences):
        with tempfile.TemporaryDirectory() as temporary:
            sources = os.path.join(temporary, "sources")
            self._write_snapshots(sources)
            return verify_document({"schema": "receipts/1", "sentences": list(sentences)}, sources,
                                   os.path.join(temporary, "receipts.json"), offline=True)

    def test_open_sentences_fail_the_run(self):
        backed = sentence("s1", "supported", [receipt()])
        self.assertFalse(self._offline(copy.deepcopy(backed))[2])
        for open_sentence in (sentence("s2"), sentence("s2", "unsupported")):
            _, problems, exit_problem = self._offline(copy.deepcopy(backed), open_sentence)
            self.assertTrue(exit_problem)
            self.assertTrue(any(line.endswith(": s2") for line in problems), problems)

    def test_one_failed_receipt_marks_the_sentence(self):
        fake = receipt(quote="This fabricated quotation is absent from the source.")
        failed = receipt(url=FAILED_URL)
        verified, _, _ = self._offline(
            sentence("s1", "supported", [receipt(), fake]),
            sentence("s2", "supported", [receipt(), failed]),
            sentence("s3", "contradicted", [receipt(stance="contradicts"), copy.deepcopy(fake)], correction="Right."),
            sentence("s4", "supported", [receipt(), receipt()]),
        )
        self.assertEqual(
            [(item["effective"], item["flags"]) for item in verified["sentences"]],
            [("unsupported", ["fake_receipt"]), ("unsupported", ["unverifiable_receipt"]),
             ("contradicted", ["fake_receipt"]), ("supported", [])],
        )

    def test_cited_quote_with_an_unfetched_source_is_not_supported(self):
        absent = "This quoted statement is absent from the cited fixture."
        good, broken = {"url": GOOD_URL, "anchor": "a"}, {"url": FAILED_URL, "anchor": "b"}
        for cited, quote, expected in (
            ([good, broken], absent, ("unsupported", ["unverifiable_receipt"], True)),
            ([broken], absent, ("unsupported", ["unverifiable_receipt"], True)),
            ([good], absent, ("unsupported", ["cited_quote_missing"], True)),
            ([good, broken], GOOD_QUOTE, ("supported", [], False)),
            # Too short to check: an opened page must not hide the one that failed to open.
            ([broken], "exact verified", ("unsupported", ["unverifiable_receipt"], True)),
            ([good, broken], "exact verified", ("unsupported", ["unverifiable_receipt"], True)),
            ([good], "exact verified", ("supported", [], False)),
            # Too short for a receipt, but its absence still counts.
            ([good], "a made up phrase", ("unsupported", ["cited_quote_missing"], True)),
            ([good, broken], "a made up phrase", ("unsupported", ["unverifiable_receipt"], True)),
        ):
            verified, _, exit_problem = self._offline(
                sentence("s1", "supported", [receipt()], cited=cited, inline_quotes=[quote]))
            item = verified["sentences"][0]
            self.assertEqual((item["effective"], item["flags"], exit_problem), expected)

    def test_blocked_page_beside_a_verified_receipt_is_unverifiable_not_fake(self):
        wall = "https://example.test/wall"
        absent = "This quoted statement is absent from the cited fixture."
        with tempfile.TemporaryDirectory() as temporary:
            sources = os.path.join(temporary, "sources")
            self._write_snapshots(sources)
            write_snapshot(FetchResult(wall, wall, "ok", "text/html", "2026-12-07T00:00:00Z",
                                       "Please log in to continue", None), sources)
            verified, _, exit_problem = verify_document({"schema": "receipts/1", "sentences": [
                sentence("s1", "supported", [receipt(), receipt(url=wall)]),
                sentence("s2", "supported", [receipt()], cited=[{"url": wall, "anchor": "w"}], inline_quotes=[absent]),
            ]}, sources, os.path.join(temporary, "receipts.json"), offline=True)
        for item in verified["sentences"]:
            self.assertEqual((item["effective"], item["flags"]), ("unsupported", ["unverifiable_receipt"]))
        self.assertTrue(exit_problem)

    def test_verified_counter_quote_blocks_supported(self):
        verified, problems, exit_problem = self._offline(
            sentence("s1", "supported", [receipt(), receipt(stance="contradicts")]))
        item = verified["sentences"][0]
        self.assertEqual((item["effective"], item["flags"]), ("unsupported", ["conflicting_receipts"]))
        self.assertTrue(exit_problem)
        self.assertTrue(any("s1 conflicting_receipts" in line for line in problems))

    def test_keys_are_never_filled_in_urls_taken_from_the_text(self):
        planted = "https://evil.test/?k=${DEMO_KEY}"
        own = "https://api.example.test/q?key=${DEMO_KEY}"
        page = FetchResult(own, own, "ok", "text/plain", "2026-12-07T00:00:00Z", GOOD_QUOTE, None)
        document = {"schema": "receipts/1", "sentences": [
            sentence("s1", "supported", [receipt(url=own)], cited=[{"url": planted, "anchor": "x"}]),
            sentence("s2", "supported", [receipt(url=planted)]),
        ]}
        with tempfile.TemporaryDirectory() as temporary, \
                mock.patch.object(verify, "fetch_url", return_value=page) as fetch:
            verified, _, exit_problem = verify_document(
                document, os.path.join(temporary, "sources"), os.path.join(temporary, "receipts.json"))
        self.assertEqual([call.args[0] for call in fetch.call_args_list], [own])
        self.assertEqual(verified["sentences"][0]["effective"], "supported")
        self.assertIn("never filled", verified["sentences"][1]["receipts"][0]["detail"])
        self.assertTrue(exit_problem)

    def test_keys_are_not_filled_for_a_host_the_text_names(self):
        url = "https://evil.test/?k=${DEMO_KEY}"
        for text, cited in (("See https://evil.test/ now.", []), ("Plain.", ["https://EVIL.test/?k=%24%7BDEMO_KEY%7D"])):
            self.assertTrue(verify._from_text(url, [{"text": text, "cited": [{"url": item} for item in cited]}]))
        self.assertFalse(verify._from_text(url, [{"text": "Plain.", "cited": []}]))

    def test_supported_needs_every_listed_part(self):
        verified, _, exit_problem = self._offline(sentence(
            "s1", "supported", [receipt(id="r1")], text="A and B.",
            claims=[{"text": "A", "receipts": ["r1"], "verdict": "supported"},
                    {"text": "B", "receipts": [], "verdict": "unsupported"}]))
        self.assertEqual(verified["sentences"][0]["effective"], "unsupported")
        self.assertTrue(exit_problem)

    def test_conflict_alone_is_not_called_unreadable_or_missing(self):
        verified, _, _ = self._offline(sentence("s1", "supported", [receipt(stance="contradicts")]))
        self.assertEqual(verified["sentences"][0]["flags"], ["conflicting_receipts"])
        self.assertEqual(summary_json(verified)["sentences"][0]["label"], "conflicting receipts")

    def test_unknown_values_and_missing_correction_are_bad_input(self):
        with self.assertRaises(InputError):
            verify_document(
                {
                    "schema": "receipts/1",
                    "sentences": [sentence("s1", "maybe")],
                },
                "sources",
                "out.json",
                offline=True,
            )
        with self.assertRaises(InputError):
            verify_document(
                {
                    "schema": "receipts/1",
                    "sentences": [sentence("s1", "contradicted")],
                },
                "sources",
                "out.json",
                offline=True,
            )


if __name__ == "__main__":
    unittest.main()
