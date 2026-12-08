# receipts

**Every sentence gets a receipt.**

Check an AI answer, article, research note, or marketing draft sentence by sentence. Get one HTML page with verdicts, source links, and exact quotes checked against pages fetched by a script.

[한국어](README.ko.md)

![receipts on an AI answer](docs/hero.png)

**Before**
```text
Python 3.0 launched on December 3, 2008, introducing substantial changes; its release notes state, “Python 3.0 is intentionally backwards incompatible.” ([What’s New in Python 3.0](https://docs.python.org/3/whatsnew/3.0.html))
```

**After**
```text
⚠️ s5
flags: cited_quote_missing · The date is right, but the quoted sentence is invented: the release notes say Python 3.0 "is the first ever intentionally backwards incompatible Python release".
```

## Install

```bash
npx skills add CUTEKOREA/receipts
```

Or clone into your agent’s skills directory:

```bash
git clone https://github.com/CUTEKOREA/receipts ~/.claude/skills/receipts
```

For Codex, use `~/.codex/skills/receipts` as the destination.

`npx skills add <local path> --agent claude-code` was tested and installs `.claude/skills/receipts/SKILL.md`.

Requires an agent with web search and Python 3.9+ with network access. The scripts use only the standard library by default; reading PDF sources optionally uses [pypdf](https://pypi.org/project/pypdf/) (BSD, pure Python):

```bash
pip install pypdf   # optional: lets receipts check quotes in PDF sources
```

## Use

```text
receipts this: <paste text>
```

```text
fact-check draft.md with receipts
```

Open `receipts-out/receipts.html`. Each sentence gets a verdict; its source quote is one click away, and "show on page" opens the source scrolled to the quote. The skill flags the text without rewriting it.

For a pull-request comment or a chat message, `render.py receipts.json --format md` prints a short Markdown summary (one row per sentence, then the sentences that need attention); `--format json` prints the same as JSON for CI. `verify.py` exit codes are unchanged, and `.github/workflows/test.yml` runs the tests and evals on every push and pull request.

## How a receipt works

1. **Split.** A script separates the text into sentences.
2. **Find.** The agent searches for a primary source for each claim.
3. **Copy.** The agent copies an exact, contiguous quote from the fetched source.
4. **Verify.** `verify.py` fetches the URL again itself and checks whether the quote exists on that page.

**The agent picks the quote. A script decides whether it exists.**

A fabricated quote cannot count as a verified receipt. If no receipt verifies and a quote is missing from its fetched page, the verdict becomes ⚠️ with `fake_receipt`—a fake receipt.

The script also checks quotations already in the input. A quotation absent from every successfully fetched cited page gets `cited_quote_missing` and cannot receive ✅.

**Data receipts.** A figure that comes from a database has no sentence to quote. The agent can give the API query and the path to the value instead; the script runs the query itself and compares. API keys stay in environment variables.

**Archived copies (opt-in).** `verify.py --archive` saves each verified source to the Wayback Machine and links the copy, so the receipt survives the page changing. It sends the URLs to archive.org and the copies are public, so it is off by default.

**Edited drafts.** `split.py --previous old.json` keeps the work on sentences that did not change, so only new or edited sentences need checking. Every receipt is still re-fetched.

**Arithmetic.** When a sentence says "these four are 94.5% of the total" and the numbers listed before it add up to 95.7%, the script recomputes it and the sentence gets ❌ `math_mismatch`, no source needed.

**SSRF guard.** Receipt URLs come from the text being checked, so the fetcher refuses internal addresses (loopback, private networks, cloud metadata) on the first request and on every redirect, and records why as `fetch_failed`.

**Language and verdict words.** The page's `<html lang>` follows the text (a `language` field in receipts.json wins; otherwise Korean, Japanese or Chinese is detected from the script), and the page wording (headings, verdicts, stamps, footer) is written in Korean, Japanese or Chinese when the text is. Every verdict is also written in words next to its emoji, and screen readers read the word.

**Part-claims.** A sentence with several facts can list its phrases as `claims`, each tied to the receipts behind it. The sentence verdict follows the same rules as before (half backed stays ⚠️), but the page marks it "Partly backed" and colours each phrase by its own verdict, so a backed part no longer looks as bare as the unbacked one.

## Verdicts

| Mark | Meaning |
|---|---|
| ✅ | The agent judges the claim supported, and the script verified a supporting quote. |
| ⚠️ | Unsupported or unchecked; also used when receipts cannot be verified or an input quotation is missing from its cited pages. |
| ❌ | The agent judges the claim contradicted, and the script verified a contradicting quote. |
| · | Not a factual claim: opinion, prediction, framing, or a question. |

A ⚠️ sentence whose `claims` include a backed phrase is shown as **partly backed**. See [the schema](docs/schema.md) for the exact rules and [CHANGELOG.md](CHANGELOG.md) for what changed.

## Examples

Real AI answers written from memory without web access, then checked with receipts. The answers came from Codex (`gpt-6.1-sol`); Claude Code (Opus 5.5) checked them on 2026-12-07.

| Input | Sentences | ✅ | ⚠️ | ❌ | HTML |
|---|---:|---:|---:|---:|---|
| English Python history answer; a fabricated release-note quote | 6 | 5 | 1 | 0 | [Open](examples/python-history-en/receipts.html) |
| English Webb answer; a cost figure checked against a PDF primary source | 6 | 6 | 0 | 0 | [Open](examples/jwst-llm-answer/receipts.html) |
| Korean Python history answer; a quote missing from the FAQ | 6 | 5 | 1 | 0 | [Open](examples/python-history-ko/receipts.html) |
| Korean KTX answer; a sentence mixing backed and unbacked details | 6 | 5 | 1 | 0 | [Open](examples/ktx-ko/receipts.html) |

[Inputs and run details](examples/README.md)

## Evals

These are separate measurements. Do not add them together.

| Measurement | Scope | Recorded result |
|---|---|---|
| Deterministic verifier eval | 6 synthetic fixture pages, 48 cases | **48/48** passed; genuine quotes accepted: **16**; fabricated quotes caught: **28** |
| Planted-error end-to-end eval | Three drafts, 9 planted errors | **9/9** caught; caught as ⚠️ only: **0**; false alarms: **0**; clean unsupported: **0**; fake receipts: **0** |

The verifier eval tests string matching, not the agent’s source selection. It is deterministic: no model, no network, same result on every run.

The end-to-end evaluation ran on **2026-12-07**, using **Codex CLI 0.172.0**, **gpt-6.1-sol**, reasoning effort **medium**, with network access. Each case ran **once**. The checking run had no access to the answer keys.

All **25 of 25** receipts in that run were stamped `verified`.

One run, one model: this does not establish an accuracy rate. The skill’s author wrote the planted-error drafts; the checking run did not know the errors.

**Against web search alone.** Ten more drafts (11 planted errors) were checked by the same model (Claude Sonnet) with the skill and with only web search plus an instruction to quote every source. Both arms caught **11/11** with **0** false alarms, so the skill did not catch more errors. The difference was the evidence: re-checked against the live pages, **17 of the 55** quotes in the web-search-only output were not on the page they cited (search snippets, paraphrases, text reconstructed from garbled pages). With the skill, a quote that is not on the page cannot back a verdict. One run per arm (`python3 evals/live10/compare.py`).

Reproduce scoring without network access or a model:

```bash
python3 evals/score.py
```

[Full results and limitations](evals/RESULTS.md)

## How is this different?

Comparison recorded on **2026-12-07**; star counts are from the GitHub API on that date.

| Project | What it does well | Where receipts differs |
|---|---|---|
| [conorbronsdon/fact-check](https://github.com/conorbronsdon/fact-check) (0★) | Careful refute-first claim log, planted-error evals, a quote checker against a local transcript. | Its source URLs are not re-checked after a run (its PROOF.md says so). receipts re-fetches every cited URL and checks the quote is on the page. |
| [SerhiiKorniienko/bullshit-detector](https://github.com/SerhiiKorniienko/bullshit-detector) (164★) | Claim-by-claim checks of videos, articles and PDFs, an HTML report card, a published eval. | Its sources are links, not checked quotes, and its eval is model-judged. receipts' verifier eval is deterministic. |
| [himanshu5trpth/citation-receipts](https://github.com/himanshu5trpth/citation-receipts) (4★) | Character-verified excerpts for citations in LaTeX/Markdown manuscripts, offline HTML matrix. | You supply the source files; nothing is fetched from a URL. receipts works on any pasted text and fetches the sources itself. |
| [NousResearch hermes-agent grounded-citations](https://hermes-agent.nousresearch.com/docs/user-guide/skills/bundled/research/research-grounded-citations) | Rejects quotes that are not verbatim in the evidence text. | The agent saves the evidence file itself, so the evidence can be wrong. receipts' `verify.py` fetches the page fresh and ignores agent-saved copies. |
| [MetamoL/verified-research](https://github.com/MetamoL/verified-research) (0★) | A research skill: every claim in the answer it writes carries a verbatim footnote quote that a script checks against the fetched source; PDFs via optional pdfminer.six. | It governs answers the agent writes itself. receipts audits text you already have: every sentence of the pasted text gets a verdict, a source and a checked quote, rendered as one HTML page. |
| [OrenSegal/cited](https://github.com/OrenSegal/cited) (0★) | Re-fetches the pages an existing draft cites and flags claims whose words, numbers or names are not on them; HTML certificate, JSON, deterministic benchmark. | It checks claims that already cite a URL, by word containment. receipts also finds a primary source for uncited sentences and checks an exact copied quote, not overlapping vocabulary. |

[Comparison source](docs/positioning.md)

## Limits

- A matching quote proves that the words appear on the fetched page. It does not prove the claim is true.
- Sentence splitting is a heuristic. Unusual punctuation, nested quotes or Markdown can split a sentence in the wrong place. A wrong split can separate a quotation from the link it cites, and then `cited_quote_missing` is not raised for it. Receipts you add are still checked.
- Figures you computed yourself from a database (no page states them) stay ⚠️: there is no sentence on the web to quote.
- Whether the quote supports or contradicts the sentence is the model’s judgment, shown beside the evidence.
- JS-only pages, login barriers, scanned PDFs, PDFs that need a password to open, and PDFs without pypdf installed can produce `fetch_failed`. If no usable primary source can be verified, the claim stays ⚠️.
- A login, paywall or bot-check page served with HTTP 200 is recognised by signal, not length: a short page (under 400 visible characters) naming a block phrase; or a page of any length whose markup says so (`isAccessibleForFree` false, a password field, a redirect that ended on a login or subscribe path), whose paywall class names come with a wall phrase, or with two or more wall phrases at one or more per 1000 characters. Then a missing quote is `fetch_failed` (`blocked: …`) and the sentence is ⚠️ `unverifiable_receipt`, not `fake_receipt`. A wall with none of these signals (for example one that serves the full article to scripts but cuts it in the browser, or words its prompt in a way the phrase list lacks) is still read as the page. The phrase list covers English, Korean, Japanese and Chinese.
- Page encodings are detected the way browsers do it (WHATWG: byte order mark, then HTTP charset, then `<meta>` in the first 1024 bytes, then UTF-8). Details and the exact rules are in [docs/schema.md](docs/schema.md#how-verifypy-reads-a-fetched-page).
- `fetch.py` prints a `WARNING:` for short pages that look like a bot check or login wall and for JSON with no results. It is a heuristic: it can miss a block page and can flag a short real page.
- The SSRF guard refuses loopback, private, link-local (cloud metadata such as 169.254.169.254) and reserved addresses, also inside IPv4-mapped, NAT64, 6to4 and Teredo addresses, on every hop. Direct connections go to the address it checked, so DNS rebinding cannot slip in. Through an HTTP(S) proxy the target is resolved and checked before the request leaves, but the proxy resolves it again (the address cannot be pinned through a proxy), and a name only the proxy can resolve is passed on unchecked. `RECEIPTS_ALLOW_PRIVATE_HOSTS=1` turns the guard off (for intranet sources you mean to check).
- Page wording comes in English, Korean, Japanese and Chinese (Simplified). Other languages, Traditional Chinese included, get English wording marked `lang="en"`; the page language is guessed only for Korean, Japanese and Chinese, so give other texts a `language` field. Details from `verify.py` (`HTTP 403`, `blocked: …`) stay in English, and `--format md|json` summaries are English.
- The CI workflow (`.github/workflows/test.yml`) has only been checked locally: its YAML parsed, and its exact commands run on a clean copy of the committed tree in fresh virtual environments for Python 3.9 and 3.13, with and without pypdf, on macOS (no `act` or Docker was available). Its first run on GitHub's Ubuntu runners happens after a push.
- Verification applies to the page fetched on the day of the run. Pages can change.

## License

[MIT](LICENSE)
