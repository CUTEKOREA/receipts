import glob
import json
import os
import re
import subprocess
import sys
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from receipts_lib import html_to_text


class ScoreTests(unittest.TestCase):
    def test_verifier_only_passes(self):
        completed = subprocess.run(
            [sys.executable, os.path.join(ROOT, "evals", "score.py"), "--verifier-only"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr + completed.stdout)
        self.assertIn("| **total** | **48** | **48** |", completed.stdout)

    def test_fixture_contract(self):
        verifier = os.path.join(ROOT, "evals", "verifier")
        pages = sorted(glob.glob(os.path.join(verifier, "pages", "*.html")))
        self.assertEqual(len(pages), 6)
        for page in pages:
            with open(page, "r", encoding="utf-8") as handle:
                words = re.findall(r"\b[\w’-]+\b", html_to_text(handle.read()))
            self.assertGreaterEqual(len(words), 300, page)
            self.assertLessEqual(len(words), 800, page)
        with open(os.path.join(verifier, "cases.json"), "r", encoding="utf-8") as handle:
            cases = json.load(handle)
        self.assertGreaterEqual(len(cases), 40)
        self.assertEqual(
            {case["kind"] for case in cases},
            {
                "exact",
                "whitespace_variant",
                "typography_variant",
                "across_inline_tags",
                "altered_number",
                "altered_name",
                "paraphrase",
                "spliced",
                "wrong_page",
                "script_decoy",
                "too_short",
                "negation_added",
            },
        )

    def test_ambiguous_answer_key_match_raises(self):
        sys.path.insert(0, os.path.join(ROOT, "evals"))
        import score
        with self.assertRaises(ValueError):
            score._find_sentence([{"text": "960 kilometers, more"}, {"text": "960 kilometers"}], "960 kilometers")


if __name__ == "__main__":
    unittest.main()
