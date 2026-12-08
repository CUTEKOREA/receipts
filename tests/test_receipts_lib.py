import os
import sys
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from receipts_lib import html_to_text, match_quote, normalise, snapshot_name


class NormaliseTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
