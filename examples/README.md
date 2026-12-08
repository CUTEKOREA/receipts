# Examples

Four real AI answers, written by a model from memory (no web access), run through the skill on 2026-12-07. The checking agent was Claude Code (Opus 5.5) in the session that built the skill, following SKILL.md; the answers came from a different model (Codex, gpt-6.1-sol).
Each folder: `input.md` (unchanged answer), `receipts.json` (full run), `receipts.html` (the page), `summary.txt`.

| Example | What it shows |
|---|---|
| [python-history-en](python-history-en/receipts.html) | An English answer that quotes Python's release notes. The quoted sentence does not exist; `verify.py` flags it with no model involved. A second quote that only differs by a trailing period passes. |
| [jwst-llm-answer](jwst-llm-answer/receipts.html) | A mostly correct English answer. One claim stays ⚠️ because its primary source is a PDF the verifier cannot read. |
| [python-history-ko](python-history-ko/receipts.html) | A Korean answer that quotes the Python FAQ. The quoted words are not on that page; `verify.py` flags it before any model reads the source. |
| [ktx-ko](ktx-ko/receipts.html) | A Korean answer citing Wikipedia. One sentence mixes backed facts with an unbacked detail: it stays ⚠️, and its `claims` show it as partly backed, phrase by phrase (re-verified 2026-12-08). |

Re-run one (fetches the pages again; `sources/` is not committed because it holds third-party page text):

```bash
python3 scripts/verify.py examples/ktx-ko/receipts.json --sources examples/ktx-ko/sources
python3 scripts/render.py examples/ktx-ko/receipts.json -o examples/ktx-ko/receipts.html --title "$(cat examples/ktx-ko/title.txt)"
```
