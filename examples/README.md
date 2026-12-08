# Examples

Three real AI answers, written by a model from memory (no web access), run through the skill on 2026-12-07.
Each folder: `input.md` (unchanged answer), `receipts.json` (full run), `receipts.html` (the page), `summary.txt`.

| Example | What it shows |
|---|---|
| [jwst-llm-answer](jwst-llm-answer/receipts.html) | A mostly correct English answer. One claim stays ⚠️ because its primary source is a PDF the verifier cannot read. |
| [python-history-ko](python-history-ko/receipts.html) | A Korean answer that quotes the Python FAQ. The quoted words are not on that page; `verify.py` flags it before any model reads the source. |
| [ktx-ko](ktx-ko/receipts.html) | A Korean answer citing Wikipedia. One sentence mixes a backed route with an unbacked detail and stays ⚠️. |

Re-run one (fetches the pages again; `sources/` is not committed because it holds third-party page text):

```bash
python3 scripts/verify.py examples/ktx-ko/receipts.json --sources examples/ktx-ko/sources
python3 scripts/render.py examples/ktx-ko/receipts.json -o examples/ktx-ko/receipts.html --title "$(cat examples/ktx-ko/title.txt)"
```
