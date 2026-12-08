import os
import sys
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from render import render_document


class RenderTests(unittest.TestCase):
    def test_escapes_all_json_strings_and_rejects_unsafe_urls(self):
        document = {
            "schema": "receipts/1",
            "input": {"title": "<script>title attack</script>"},
            "checked_at": "2026-12-07",
            "sentences": [
                {
                    "id": "s1",
                    "para": 1,
                    "text": '<script>sentence attack</script> [source label](javascript:alert(1))',
                    "effective": "unsupported",
                    "flags": ["fake_receipt"],
                    "note": '<img src=x onerror="note attack">',
                    "receipts": [
                        {
                            "url": "javascript:alert(1)",
                            "quote": "<script>quote attack</script>",
                            "stance": "supports",
                            "status": "not_found",
                            "fetched_at": "2026-12-07T00:00:00Z",
                            "detail": None,
                        }
                    ],
                    "cited_checks": [],
                },
                {
                    "id": "s2",
                    "para": 1,
                    "text": "Framing only.",
                    "effective": "not_a_claim",
                    "flags": [],
                    "receipts": [],
                    "cited_checks": [],
                },
                {
                    "id": "s3",
                    "para": 2,
                    "text": "A supported sentence.",
                    "effective": "supported",
                    "flags": [],
                    "receipts": [
                        {
                            "url": "https://example.test/source",
                            "quote": "A supported sentence appears on this source page.",
                            "stance": "supports",
                            "status": "verified",
                            "fetched_at": "2026-12-07T00:00:00Z",
                            "detail": None,
                        }
                    ],
                    "cited_checks": [],
                },
            ],
        }
        rendered = render_document(document)
        self.assertIn("&lt;script&gt;title attack&lt;/script&gt;", rendered)
        self.assertIn("&lt;script&gt;sentence attack&lt;/script&gt;", rendered)
        self.assertIn("&lt;script&gt;quote attack&lt;/script&gt;", rendered)
        self.assertIn("&lt;img src=x onerror=&quot;note attack&quot;&gt;", rendered)
        self.assertNotIn('href="javascript:', rendered)
        self.assertIn("javascript:alert(1)", rendered)
        self.assertIn(
            'href="https://example.test/source" rel="noopener noreferrer" target="_blank"',
            rendered,
        )
        for sentence_id in ("s1", "s2", "s3"):
            self.assertIn('id="s-{}"'.format(sentence_id), rendered)
            self.assertIn('id="r-{}"'.format(sentence_id), rendered)
        self.assertNotIn("[source label]", rendered)
        self.assertIn("source label", rendered)

    def test_blocked_receipt_says_why(self):
        document = {"schema": "receipts/1", "sentences": [{
            "id": "s1", "para": 1, "text": "A claim.", "effective": "unsupported",
            "flags": ["unverifiable_receipt"], "cited_checks": [],
            "receipts": [{"url": "https://example.test/a", "quote": "x" * 30, "stance": "supports",
                          "status": "fetch_failed",
                          "detail": "blocked: short page (40 characters) mentioning \"captcha\": bot check or login page"}],
        }]}
        rendered = render_document(document)
        self.assertIn("not the source page (short page (40 characters) mentioning", rendered)
        self.assertIn("could not be fetched or read", rendered)
        self.assertNotIn("NOT on page", rendered)

    def test_partly_backed_sentence_shows_parts(self):
        document = {"schema": "receipts/1", "sentences": [{
            "id": "s2", "para": 1, "text": "KTX opened in 2004 and ran from **Yongsan** to Mokpo.",
            "effective": "unsupported", "flags": [], "cited_checks": [],
            "claims": [
                {"text": "opened in 2004", "receipts": ["r1"], "verdict": "supported", "effective": "supported"},
                {"text": "from **Yongsan**", "receipts": [], "verdict": "unsupported", "effective": "unsupported",
                 "note": "no page says so"},
            ],
            "receipts": [{"id": "r1", "url": "https://example.test/a", "quote": "x" * 30,
                          "stance": "supports", "status": "verified"}],
        }]}
        rendered = render_document(document)
        self.assertIn('<span class="part v-supported">opened in 2004</span>', rendered)
        self.assertIn('<span class="part v-unsupported">from Yongsan</span>', rendered)
        self.assertIn("Partly backed", rendered)
        self.assertIn("partly backed: 1 of 2 parts", rendered)
        self.assertIn("<q>opened in 2004</q> · receipts r1", rendered)
        self.assertIn("no receipt · no page says so", rendered)
        self.assertIn('<span class="rid">r1</span>', rendered)

    def _summary_document(self):
        return {"schema": "receipts/1", "input": {"title": "t"}, "checked_at": "2026-12-08",
                "summary": {"receipts": 2, "verified": 1, "not_found": 1, "fetch_failed": 0},
                "sentences": [
                    {"id": "s1", "para": 1, "text": "Fine | piped [link](https://x.test/).", "effective": "supported",
                     "flags": []},
                    {"id": "s2", "para": 1, "text": "Wrong year.", "effective": "contradicted", "flags": [],
                     "correction": "It was 1991."},
                    {"id": "s3", "para": 2, "text": "Made up.", "effective": "unsupported",
                     "flags": ["fake_receipt"]},
                    {"id": "s4", "para": 2, "text": "Opinion.", "effective": "not_a_claim", "flags": []},
                ]}

    def test_json_summary(self):
        from render import summary_json
        data = summary_json(self._summary_document())
        self.assertEqual(data["counts"]["claims"], 3)
        self.assertEqual(data["receipts"]["not_found"], 1)
        self.assertEqual([row["label"] for row in data["sentences"]],
                         ["backed", "contradicted", "no receipt", "not a claim"])
        self.assertEqual([problem["id"] for problem in data["problems"]], ["s2", "s3"])
        self.assertIn("Correction: It was 1991.", data["problems"][0]["reasons"])
        self.assertIn("the quoted words are not on the cited page", data["problems"][1]["reasons"])

    def test_markdown_summary(self):
        from render import summary_markdown
        text = summary_markdown(self._summary_document())
        self.assertIn("3 claims · ✅ 1 backed · ⚠️ 1 no receipt · ❌ 1 contradicted", text)
        self.assertIn("| ✅ | s1 | backed | Fine \\| piped link. |", text)
        self.assertIn("- ❌ **s2** contradicted — Wrong year. — Correction: It was 1991.", text)
        self.assertNotIn("s4 **", text)

    def test_cli_formats(self):
        import json as json_module
        import subprocess
        import tempfile
        script = os.path.join(ROOT, "scripts", "render.py")
        with tempfile.TemporaryDirectory() as temporary:
            path = os.path.join(temporary, "r.json")
            with open(path, "w", encoding="utf-8") as handle:
                json_module.dump(self._summary_document(), handle)
            out = subprocess.run([sys.executable, script, path, "--format", "json"],
                                 capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(out.returncode, 0)
            self.assertEqual(json_module.loads(out.stdout)["schema"], "receipts-summary/1")
            out = subprocess.run([sys.executable, script, path, "--format", "md", "-o",
                                  os.path.join(temporary, "s.md")], capture_output=True, text=True)
            self.assertEqual(out.returncode, 0)
            self.assertTrue(os.path.isfile(os.path.join(temporary, "s.md")))
            out = subprocess.run([sys.executable, script, path], capture_output=True, text=True)
            self.assertEqual(out.returncode, 2)

    def test_html_lang_from_field_or_text(self):
        from render import page_language

        def doc(*texts, **extra):
            value = {"schema": "receipts/1", "sentences": [
                {"id": "s{}".format(index), "para": 1, "text": text, "effective": "supported", "flags": []}
                for index, text in enumerate(texts, 1)]}
            value.update(extra)
            return value

        self.assertEqual(page_language(doc("KTX는 2004년에 개통했습니다. [KTX](https://en.wikipedia.org/wiki/KTX)")), "ko")
        self.assertEqual(page_language(doc("Python was released in 1991.")), "en")
        self.assertEqual(page_language(doc("Pythonは1991年に公開された。")), "ja")
        self.assertEqual(page_language(doc("Python 于1991年发布。")), "zh")
        self.assertEqual(page_language(doc("Python was released.", language="ko-KR")), "ko-KR")
        self.assertEqual(page_language(doc("Python was released.", language='"><script>')), "en")
        rendered = render_document(doc("KTX는 2004년에 개통했습니다.", "Python was released in 1991."))
        self.assertIn('<html lang="ko">', rendered)
        self.assertIn("<footer><p>receipts로 만듦</p>", rendered)  # page wording follows the text
        self.assertNotIn('lang="en"', rendered)
        french = render_document(doc("Python est sorti en 1991.", language="fr"))
        self.assertIn('<html lang="fr">', french)
        self.assertIn('<footer lang="en"><p>Made with receipts</p>', french)  # no French table: English, marked

    def test_page_wording_per_language(self):
        import re as re_module
        from render import ui_language
        from ui_text import UI_TEXT, _KEYS
        self.assertEqual([ui_language(tag) for tag in ("ko-KR", "ja", "zh", "zh-Hans", "zh-Hant", "zh-TW", "fr", "en")],
                         ["ko", "ja", "zh", "zh", "en", "en", "en", "en"])
        placeholders = re_module.compile(r"{[^}]*}")
        for code, table in UI_TEXT.items():
            for key in _KEYS:
                with self.subTest(language=code, key=key):
                    self.assertEqual(len(placeholders.findall(key)), len(placeholders.findall(table[key])))
        document = {"schema": "receipts/1", "language": "ja", "sentences": [
            {"id": "s1", "para": 1, "text": "Pythonは1991年。", "effective": "unsupported", "flags": ["fake_receipt"],
             "claims": [{"text": "1991年", "effective": "supported", "receipts": ["r1"]}],
             "receipts": [{"id": "r1", "url": "https://x.test/", "quote": "q" * 30, "stance": "supports",
                           "status": "not_found"}]}]}
        rendered = render_document(document)
        for words in ("要確認", "一部根拠あり: 1句中1句に検証済みレシートあり", "ページにない", "引用した文言が引用先のページにない"):
            self.assertIn(words, rendered)
        self.assertNotIn("Needs attention", rendered)
        # Machine summaries keep English labels whatever the page language.
        from render import summary_json
        self.assertEqual(summary_json(document)["problems"][0]["label"], "partly backed")

    def test_verdicts_shown_as_text(self):
        document = {"schema": "receipts/1", "sentences": [
            {"id": "s1", "para": 1, "text": "Backed.", "effective": "supported", "flags": []},
            {"id": "s2", "para": 1, "text": "Wrong.", "effective": "contradicted", "flags": []},
            {"id": "s3", "para": 1, "text": "Bare.", "effective": "unsupported", "flags": []},
        ]}
        rendered = render_document(document)
        for label in ("backed", "contradicted", "no receipt"):
            self.assertIn('<span class="vlabel">{}</span>'.format(label), rendered)
            self.assertIn('aria-label="{}"'.format(label), rendered)

    def test_wrong_schema_is_bad_input(self):
        with self.assertRaises(ValueError):
            render_document({"schema": "other", "sentences": []})

    def test_unchecked_claim_counts_as_no_receipt(self):
        rendered = render_document(
            {
                "schema": "receipts/1",
                "sentences": [
                    {
                        "id": "s1",
                        "para": 1,
                        "text": "Unchecked claim.",
                        "effective": "unchecked",
                        "flags": ["unchecked"],
                    }
                ],
            }
        )
        self.assertIn("1 claims · 0 backed · 1 no receipt · 0 contradicted", rendered)

    def test_attention_line_markdown_and_cited_rows(self):
        page = render_document({
            "schema": "receipts/1",
            "sentences": [
                {"id": "s1", "para": 1, "text": "It is **94.5%** of `catch`.", "effective": "contradicted",
                 "flags": [], "correction": "It is **95.7%**.",
                 "cited_checks": [
                     {"url": "https://a.test/", "quote": "quoted words here ok", "status": "verified"},
                     {"url": "https://b.test/", "quote": "quoted words here ok", "status": "not_found"},
                 ]},
                {"id": "s2", "para": 1, "text": "No flag here.", "effective": "contradicted", "flags": []},
            ],
        })
        self.assertIn("It is 94.5% of catch.", page)
        self.assertNotIn("**", page)
        self.assertIn("— Correction: It is 95.7%.", page)
        self.assertNotIn("No flag here.</a> —", page)
        self.assertNotIn("NOT on the cited page", page)

    def test_intraword_underscores_kept(self):
        from render import _sentence_text
        self.assertEqual(
            _sentence_text("The flag user__quota__enabled is __off__."),
            "The flag user__quota__enabled is off.",
        )

    def test_offline_run_is_labelled(self):
        from render import render_document
        page = render_document({"schema": "receipts/1", "verified_with": "offline-snapshots", "sentences": []})
        self.assertIn("Offline check", page)
        page = render_document({"schema": "receipts/1", "verified_with": "live-fetch", "sentences": []})
        self.assertNotIn("Offline check", page)


if __name__ == "__main__":
    unittest.main()


class TextFragmentTests(unittest.TestCase):
    def test_fragment_links(self):
        from render import text_fragment_url
        self.assertEqual(text_fragment_url("https://a.test/p", "net sales fell 3-4%, mostly"),
                         "https://a.test/p#:~:text=net%20sales%20fell%203%2D4%25%2C%20mostly")
        self.assertEqual(text_fragment_url("https://a.test/p#top", "one two"), "https://a.test/p#top:~:text=one%20two")
        long = text_fragment_url("https://a.test/p", "a b c d e f g h i j k l")
        self.assertTrue(long.endswith("#:~:text=a%20b%20c%20d%20e,h%20i%20j%20k%20l"))
        self.assertEqual(text_fragment_url("https://a.test/r.PDF", "one two"), "")
        self.assertEqual(text_fragment_url("https://a.test/q?k=${KEY}", "one two"), "")


class TextFragmentReplaceTests(unittest.TestCase):
    def test_existing_directive_replaced(self):
        from render import text_fragment_url
        self.assertEqual(text_fragment_url("https://x.test/p#:~:text=old", "new quote"), "https://x.test/p#:~:text=new%20quote")
