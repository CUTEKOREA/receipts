import os
import sys
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import tempfile

from receipts_lib import (
    FetchResult,
    _failure,
    html_to_text,
    match_cited_quote,
    match_quote,
    normalise,
    read_snapshot,
    quote_weight,
    snapshot_name,
    block_reason,
    suspicion,
    write_snapshot,
)


class NormaliseTests(unittest.TestCase):
    def test_cited_quote_short_and_pdf_spacing(self):
        self.assertEqual(match_cited_quote("short phrase", "a short phrase here"), "too_short")
        self.assertEqual(match_cited_quote("short phrase", "something else"), "not_found")
        page = "an exact quo tation from the page"
        self.assertEqual(match_cited_quote("exact quotation from the page", page), "not_found")
        self.assertEqual(match_cited_quote("exact quotation from the page", page, pdf=True), "verified")

    def test_nfkc_quotes_dashes_spaces_and_whitespace(self):
        source = "Ａ\u00a0“one”\u2009‘two’ ‐‑‒–—― −\n\tthree"
        self.assertEqual(normalise(source), 'A "one" \'two\' ------ - three')
        self.assertEqual(normalise("‐‑‒–—―−"), "-------")

    def test_case_and_digits_are_significant(self):
        page = "The Count is 42 and remains unchanged."
        self.assertEqual(
            match_quote("The Count is 42 and remains unchanged.", page), "verified"
        )
        self.assertEqual(
            match_quote("The count is 42 and remains unchanged.", page), "not_found"
        )
        self.assertEqual(
            match_quote("The Count is 43 and remains unchanged.", page), "not_found"
        )

    def test_line_end_hyphen_matches_joined_and_hyphenated(self):
        page = "review found that the coop-\neration agreement was signed\nby a state-\nof-the-art lab"
        self.assertEqual(match_quote("the cooperation agreement was signed by a", page), "verified")
        self.assertEqual(match_quote("the coop-eration agreement was signed by a", page), "verified")
        self.assertEqual(match_quote("signed by a state-of-the-art lab", page), "verified")
        self.assertEqual(match_quote("signed by a stateof-the-art lab", page), "verified")
        # Only a hyphen at a line end is dropped; mid-line hyphens and plain line breaks stay.
        self.assertEqual(match_quote("review found that the coop eration agreement", page), "not_found")
        self.assertEqual(match_quote("a well-known result that was found", "a well-known result that was found"), "verified")
        self.assertEqual(match_quote("a wellknown result that was found", "a well-known result that was found"), "not_found")
        self.assertEqual(match_quote("number 12 3 was recorded twice", "number 12-\n3 was recorded twice"), "not_found")
        ranges = "see pages 12-\n30 of the annual report"
        self.assertEqual(match_quote("see pages 1230 of the annual report", ranges), "not_found")
        self.assertEqual(match_quote("see pages 12-30 of the annual report", ranges), "verified")
        mixed = "the coop-\neration ran from 2019-\n2021 in total"
        self.assertEqual(match_quote("the cooperation ran from 2019-2021 in total", mixed), "verified")
        self.assertEqual(match_quote("the cooperation ran from 20192021 in total", mixed), "not_found")

    def test_mixed_line_end_hyphens_are_a_documented_miss(self):
        # docs/schema.md: one choice for the whole page, so a mixed quote is not found.
        page = "We support inter-\nnational co-\noperation today."
        self.assertEqual(match_quote("We support international co-operation today.", page), "not_found")
        self.assertEqual(match_quote("We support international cooperation today.", page), "verified")
        self.assertEqual(match_quote("We support inter-national co-operation today.", page), "verified")

    def test_soft_hyphen_is_ignored(self):
        self.assertEqual(match_quote("the cooperation agreement was signed", "the coop\u00aderation agreement was signed"), "verified")

    def test_short_quotes_are_rejected_before_matching(self):
        self.assertEqual(match_quote("short phrase", "short phrase"), "too_short")

    def test_html_to_text_drops_active_and_hidden_content(self):
        source = """
        <head><title>Hidden title</title></head>
        <p>Visible <b>inline</b> text.</p>
        <script>script decoy sentence</script>
        <style>style decoy sentence</style>
        <noscript>noscript decoy sentence</noscript>
        <svg><text>svg decoy sentence</text></svg>
        <template>template decoy sentence</template>
        <div>Second&nbsp;line</div>
        """
        text = html_to_text(source)
        self.assertEqual(text, "Visible inline text.\nSecond line")

    def test_snapshot_name_is_stable_sha1_prefix(self):
        self.assertEqual(snapshot_name("https://example.test/"), "3b5eea803b8d")


def _ok(text, content_type="text/html"):
    return FetchResult("https://example.test/a", "https://example.test/a", "ok", content_type,
                       "2026-12-07T00:00:00Z", text, None)


class SnapshotAndSuspicionTests(unittest.TestCase):
    def test_failed_refetch_keeps_good_snapshot(self):
        with tempfile.TemporaryDirectory() as sources:
            write_snapshot(_ok("x" * 500), sources)
            write_snapshot(_failure("https://example.test/a", "HTTP 503"), sources)
            kept = read_snapshot("https://example.test/a", sources)
            self.assertTrue(kept.ok)
            self.assertEqual(kept.text, "x" * 500)

    def test_failed_fetch_is_saved_when_nothing_good_exists(self):
        with tempfile.TemporaryDirectory() as sources:
            write_snapshot(_failure("https://example.test/a", "HTTP 503"), sources)
            self.assertEqual(read_snapshot("https://example.test/a", sources).detail, "HTTP 503")

    def test_block_reason_needs_short_page_and_marker(self):
        self.assertIn("bot check", block_reason(_ok("Please sign in to continue reading.")))
        self.assertIsNone(block_reason(_ok("Notice: the office is closed on Monday.")))
        self.assertIsNone(block_reason(_ok("Access denied was the court's phrase. " * 20)))
        self.assertIsNone(block_reason(_ok('{"error": "access denied"}', "application/json")))
        self.assertIsNone(block_reason(_failure("https://example.test/a", "HTTP 403")))

    def test_long_walls_by_signal_not_length(self):
        from receipts_lib import FetchResult, login_redirect, wall_signals

        def page(text, signals=()):
            return FetchResult("https://n.test/a", "https://n.test/a", "ok", "text/html",
                               "2026-12-08T00:00:00Z", text, None, list(signals))

        article = "The council approved the budget after a long debate over transit funding. " * 70
        teaser = "The council approved the budget after a long debate. " * 25
        # Real long articles: a newsletter line, a lone subscriber prompt, paywall markup without a wall phrase.
        self.assertIsNone(block_reason(page(article + "Subscribe to our newsletter.")))
        self.assertIsNone(block_reason(page(article + "Already a subscriber? Log in.")))
        self.assertIsNone(block_reason(page(article, ["paywall markup"])))
        self.assertIsNone(block_reason(page(article + " To continue reading, see page 2. " * 2)))
        # Walls.
        self.assertIn("isAccessibleForFree=false", block_reason(page(article, ["isAccessibleForFree=false"])))
        self.assertIn("login page", block_reason(page(article, ["redirected to a login page (/login)"])))
        self.assertIn("paywall markup", block_reason(page(article + "Subscribe to continue.", ["paywall markup"])))
        self.assertIn("paywall phrases", block_reason(page(
            teaser + "Subscribe to continue reading. Already a subscriber? Log in to read the rest.")))
        self.assertIn("paywall phrases", block_reason(page("회의 결과를 보도했다. " * 80 + "구독자 전용 기사입니다. 로그인 후 이용하세요.")))

        self.assertEqual(wall_signals('<script type="application/ld+json">{"isAccessibleForFree": "False"}</script>'),
                         ["isAccessibleForFree=false"])
        self.assertEqual(wall_signals('<meta itemprop="isAccessibleForFree" content="false">'),
                         ["isAccessibleForFree=false"])
        self.assertEqual(wall_signals('<script>{"isAccessibleForFree": true}</script><div class="article-body">'), [])
        self.assertEqual(wall_signals('<form><input name=p type="password"></form><div id="paywall-modal">'),
                         ["password field", "paywall markup"])
        self.assertEqual(login_redirect("https://n.test/news/1", "https://n.test/account/login?next=/news/1"),
                         ["redirected to a login page (/account/login)"])
        self.assertEqual(login_redirect("https://n.test/login-help", "https://n.test/login-help"), [])
        self.assertEqual(login_redirect("https://n.test/a", "https://n.test/blog/signing-in-tips"), [])

    def test_wall_signals_survive_snapshot(self):
        from receipts_lib import FetchResult, read_snapshot, write_snapshot
        result = FetchResult("https://n.test/a", "https://n.test/a", "ok", "text/html", "2026-12-08T00:00:00Z",
                             "text", None, ["password field"])
        with tempfile.TemporaryDirectory() as sources:
            write_snapshot(result, sources)
            self.assertEqual(read_snapshot("https://n.test/a", sources).signals, ["password field"])

    def test_suspicion(self):
        self.assertIn("bot check", suspicion(_ok("Just a moment... Checking your browser")))
        self.assertIn("no results", suspicion(_ok('{"count": 0, "data": []}', "application/json")))
        self.assertIsNone(suspicion(_ok('{"data": [{"v": 1}]}' + " " * 10, "application/json")))
        self.assertIsNone(suspicion(_ok("A real article. " * 60)))
        self.assertIsNone(suspicion(_failure("https://example.test/a", "HTTP 403")))


class MinimumLengthTests(unittest.TestCase):
    def test_cjk_counts_double(self):
        page = "세계 골뱅이 생산의 83.23%는 피뿔고둥이다. 東京は日本の首都です。"
        self.assertEqual(quote_weight("피뿔고둥이다"), 12)
        self.assertEqual(match_quote("생산의 83.23%는 피뿔고둥", page), "verified")
        self.assertEqual(match_quote("東京は日本の首都です", page), "verified")
        self.assertEqual(match_quote("피뿔고둥이다", page), "too_short")
        self.assertEqual(match_quote("short english quote", page), "too_short")
        self.assertEqual(quote_weight(normalise("𠮷野家は東京の会社だ")), 20)
        self.assertEqual(quote_weight(normalise("売上はゼロです。。。")), 17)


if __name__ == "__main__":
    unittest.main()
