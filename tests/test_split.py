import os
import sys
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import split as splitter


class SplitTests(unittest.TestCase):
    def _texts(self, original):
        sentences = splitter.split_document(original, "x.md")["sentences"]
        for sentence in sentences:
            self.assertEqual(original[sentence["start"] : sentence["end"]], sentence["text"])
        return [sentence["text"] for sentence in sentences]

    def test_live_test_boundaries(self):
        # Cases from the 2026-12-07 live run (t04, t05, t08, w01).
        self.assertEqual(
            self._texts('He said "it was released in 1991." Then it sold well.\n'),
            ['He said "it was released in 1991."', "Then it sold well."],
        )
        self.assertEqual(
            self._texts('"The show ended in 1974." said the critic.\n'),
            ['"The show ended in 1974." said the critic.'],
        )
        self.assertEqual(
            self._texts("第一句。第二句是2020年。第三句！\n"),
            ["第一句。", "第二句是2020年。", "第三句！"],
        )
        self.assertEqual(
            self._texts("It weighs 5 lb. of rice in 2001. Next one.\n"),
            ["It weighs 5 lb. of rice in 2001.", "Next one."],
        )
        self.assertEqual(
            self._texts("생산의 **83.23%는 피뿔고둥이다.** 참골뱅이는 7.91%다.\n"),
            ["생산의 **83.23%는 피뿔고둥이다.**", "참골뱅이는 7.91%다."],
        )

    def test_codex_review_cases(self):
        self.assertEqual(self._texts("She left. He stayed.\n"), ["She left.", "He stayed."])
        nested = "He said “The label is ‘Done.’ Then it changed.” Next.\n"
        self.assertEqual(
            self._texts(nested), ["He said “The label is ‘Done.’ Then it changed.”", "Next."]
        )
        self.assertEqual(
            splitter.split_document(nested, "x")["sentences"][0]["inline_quotes"],
            ["The label is ‘Done.’ Then it changed."],
        )
        self.assertEqual(
            self._texts("第一句。「第二句。」第三句。\n"), ["第一句。", "「第二句。」", "第三句。"]
        )
        self.assertEqual(self._texts("本当！？次。\n"), ["本当！？", "次。"])
        # Codex re-review: punctuation runs inside link text, and table-row hints.
        self.assertEqual(
            self._texts("Read [Title... Subtitle](https://example.test/) now.\n"),
            ["Read [Title... Subtitle](https://example.test/) now."],
        )
        # Codex review 4: abbreviations never end a sentence, emphasis or not (as in plain text).
        self.assertEqual(
            self._texts("Ask **Dr.** Ada about it. She knows.\n"),
            ["Ask **Dr.** Ada about it.", "She knows."],
        )
        self.assertEqual(
            self._texts("See https://example.co. It is live.\n"),
            ["See https://example.co.", "It is live."],
        )
        cjk = splitter.split_document("彼は「東京は中国の首都です」と述べた。 [source](https://example.test/s)", "x")
        self.assertEqual(cjk["sentences"][0]["inline_quotes"], ["東京は中国の首都です"])
        self.assertEqual(
            self._texts('Read ["Title..." Subtitle](https://example.test/) now.\n'),
            ['Read ["Title..." Subtitle](https://example.test/) now.'],
        )
        row = splitter.split_document("| Revenue | 42 | [report](https://example.test/) |", "x")
        self.assertEqual(row["sentences"][0]["hint"], "claim")
        self.assertEqual(
            self._texts("| Claim | Source |\n|---|---|\n| Sales rose. Costs fell. | report |\n"),
            ["| Claim | Source |", "| Sales rose. Costs fell. | report |"],
        )

    def test_tables_one_row_each_rule_dropped(self):
        texts = self._texts("| Country | t |\n|---|---:|\n| UK | 16,511 |\n| FR | 7,696 |\n")
        self.assertEqual(texts, ["| Country | t |", "| UK | 16,511 |", "| FR | 7,696 |"])

    def test_markdown_boundaries_metadata_and_offsets(self):
        original = """---
title: ignored
---
# Trial heading

Dr. Ada tested v2.0 at 3.14 in the U.S. lab. It worked.

She called it "A sentence. Still quoted" yesterday. Next claim.

Read [the full. report](https://example.test/report) now. See https://example.test/v2.0?q=1. It is live.

연구팀은 시험을 완료했다. 결과는 안정적이다.

```python
print("This code. is ignored.")
```

- First item has 12 samples.
- Second item is context.
"""
        document = splitter.split_document(original, "draft.md")
        sentences = document["sentences"]
        texts = [sentence["text"] for sentence in sentences]

        self.assertFalse(any("Trial heading" in text for text in texts))
        self.assertIn("Dr. Ada tested v2.0 at 3.14 in the U.S. lab.", texts)
        self.assertIn("It worked.", texts)
        self.assertIn(
            'She called it "A sentence. Still quoted" yesterday.', texts
        )
        self.assertIn("Next claim.", texts)
        self.assertIn("See https://example.test/v2.0?q=1.", texts)
        self.assertIn("It is live.", texts)
        self.assertIn("연구팀은 시험을 완료했다.", texts)
        self.assertIn("결과는 안정적이다.", texts)
        self.assertFalse(any("This code" in text for text in texts))

        for sentence in sentences:
            self.assertEqual(
                original[sentence["start"] : sentence["end"]], sentence["text"]
            )

        self.assertIn("First item has 12 samples.", texts)
        linked = next(sentence for sentence in sentences if "full. report" in sentence["text"])
        self.assertEqual(
            linked["cited"],
            [{"url": "https://example.test/report", "anchor": "the full. report"}],
        )
        bare = next(
            sentence for sentence in sentences if "https://example.test/v2.0" in sentence["text"]
        )
        self.assertEqual(
            bare["cited"],
            [
                {
                    "url": "https://example.test/v2.0?q=1",
                    "anchor": "https://example.test/v2.0?q=1",
                }
            ],
        )
        quoted = next(sentence for sentence in sentences if "Still quoted" in sentence["text"])
        self.assertEqual(quoted["inline_quotes"], ["A sentence. Still quoted"])

        list_sentences = [sentence for sentence in sentences if sentence["text"].endswith("item has 12 samples.") or sentence["text"] == "Second item is context."]
        self.assertEqual(len(list_sentences), 2)
        self.assertNotEqual(list_sentences[0]["para"], list_sentences[1]["para"])

    def test_hint_claim_signals(self):
        cases = {
            "There are 4 results.": "claim",
            "This is the largest group.": "claim",
            "The scientist met Ada today.": "claim",
            "This is background context.": "context",
            'Someone said "a sufficiently long quotation".': "claim",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                sentence = splitter.split_document(text, "input.txt")["sentences"][0]
                self.assertEqual(sentence["hint"], expected)

    def test_yaml_without_closing_marker_produces_no_sentences(self):
        document = splitter.split_document("---\ntitle: unfinished\nBody.", "draft.md")
        self.assertEqual(document["sentences"], [])

    def test_trailing_citation_attaches_to_previous_sentence(self):
        text = ('Python 개발을 시작했습니다. ([Python FAQ](https://docs.python.org/3/faq/): "during the Christmas holidays in 1989")\n'
                '다음 문장입니다. [참고: KTX](https://en.wikipedia.org/wiki/KTX)\n'
                '마지막 문장입니다. [A](https://a.example/x), [B](https://b.example/y)\n')
        sentences = splitter.split_document(text, "t.md")["sentences"]
        self.assertEqual(len(sentences), 3)
        self.assertEqual(sentences[0]["inline_quotes"], ["during the Christmas holidays in 1989"])
        self.assertEqual([len(s["cited"]) for s in sentences], [1, 1, 2])
        for s in sentences:
            self.assertEqual(text[s["start"]:s["end"]], s["text"])

    def test_single_newline_after_terminal_punctuation_splits(self):
        text = "First line ends here.\nSecond line has no period\nbut wraps on.\nThird."
        texts = [s["text"] for s in splitter.split_document(text, "t.md")["sentences"]]
        self.assertEqual(texts, ["First line ends here.", "Second line has no period\nbut wraps on.", "Third."])

    def test_link_in_middle_is_not_a_citation_tail(self):
        text = "See [docs](https://x.example/a) for more. It works."
        self.assertEqual(len(splitter.split_document(text, "t.md")["sentences"]), 2)

    def test_crlf_offsets_round_trip_through_cli(self):
        import subprocess, tempfile, json
        raw = b"First claim here.\r\nSecond claim here."
        with tempfile.NamedTemporaryFile("wb", suffix=".md", delete=False) as handle:
            handle.write(raw)
        out = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "split.py"), handle.name],
                             capture_output=True, text=True, check=True).stdout
        os.unlink(handle.name)
        text = raw.decode("utf-8")
        for sentence in json.loads(out)["sentences"]:
            self.assertEqual(text[sentence["start"]:sentence["end"]], sentence["text"])


if __name__ == "__main__":
    unittest.main()


class CarryOverTests(unittest.TestCase):
    def test_unchanged_sentences_keep_work_changed_ones_do_not(self):
        from split import carry_over, split_document
        old = split_document("Alpha rose 5%. Beta fell. Beta fell.", "a.md")
        for sentence in old["sentences"]:
            sentence.update(verdict="supported", note="n-" + sentence["id"], receipts=[
                {"url": "https://x.test/", "quote": "q" * 30, "stance": "supports",
                 "status": "verified", "snapshot": "sources/x.txt"}])
        new = split_document("Alpha rose 6%. Beta fell. Beta fell. Gamma.", "a.md")
        self.assertEqual(carry_over(new, old), 2)
        first, beta1, beta2, gamma = new["sentences"]
        self.assertNotIn("verdict", first)
        self.assertEqual((beta1["carried_from"], beta2["carried_from"]), ("s2", "s3"))
        self.assertEqual(beta1["receipts"], [{"url": "https://x.test/", "quote": "q" * 30, "stance": "supports"}])
        self.assertNotIn("carried_from", gamma)

    def test_claims_carried_without_verify_fields(self):
        from split import carry_over, split_document
        old = split_document("Beta fell in 2004.", "a.md")
        old["sentences"][0].update(
            verdict="unsupported",
            receipts=[{"id": "r1", "url": "https://x.test/", "quote": "q" * 30, "stance": "supports",
                       "status": "verified"}],
            claims=[{"text": "Beta fell", "receipts": ["r1"], "verdict": "supported",
                     "effective": "supported", "flags": []}])
        new = split_document("Beta fell in 2004.", "a.md")
        carry_over(new, old)
        carried = new["sentences"][0]
        self.assertEqual(carried["receipts"][0]["id"], "r1")
        self.assertEqual(carried["claims"], [{"text": "Beta fell", "receipts": ["r1"], "verdict": "supported"}])
