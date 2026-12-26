# Build spec v1 — scripts, renderer, evals, tests

Read first: `docs/schema.md` (the data contract — the single source of truth) and `SKILL.md` (how the agent calls the scripts).

## Global constraints
- Python 3.9+ standard library by default. PDF text extraction optionally uses `pypdf` (see docs/schema.md). No build step.
- Every script: `argparse`, `--help`, UTF-8 everywhere, exit codes `0` ok · `1` content problem found · `2` bad input/usage.
- Shared code goes in `scripts/receipts_lib.py` (normalise, snapshot naming, fetch, html→text). Scripts import it by path-relative import (`sys.path.insert(0, os.path.dirname(__file__))`).
- HTTP: `urllib.request` with User-Agent `Mozilla/5.0 (compatible; receipts-skill/0.1; +https://github.com/)`, timeout 20 s, follow redirects, max 5 MB (25 MB for PDF). Accept `text/html`, `text/plain`, `application/xhtml+xml`, `application/json`, `application/pdf` (and `%PDF-` bodies served as `application/octet-stream`); anything else (images) → `fetch_failed` with `detail` naming the content type. Encoding and PDF rules: docs/schema.md. HTTP errors and timeouts → `fetch_failed` with `detail` (e.g. `HTTP 403`). Never raise to the user on a single bad URL.
- html→text: `html.parser.HTMLParser`; drop `script style noscript svg template head`; block tags (`p div li h1-h6 br tr td th section article blockquote pre dt dd figcaption`) end a line; unescape entities; collapse spaces inside a line; drop empty lines.
- `normalise(s)` exactly as `docs/schema.md` says (NFKC, curly quotes → straight, ‐‑‒–—― and U+2212 → `-`, NBSP/thin spaces → space, whitespace runs → one space, strip). Case and digits significant. Quote match = `normalise(quote) in normalise(page_text)`. Quotes shorter than 20 chars after normalise → `too_short`.
- Snapshot name: `sha1(url).hexdigest()[:12]` → `<sources>/<name>.txt` (page text) + `<name>.json` (`url`, `final_url`, `status`, `content_type`, `fetched_at` ISO-8601 UTC, `sha256` of the text, `detail`).

## 1. `scripts/split.py INPUT [-o OUT]` (default OUT: stdout)
- Reads Markdown or plain text. Produces the `receipts/1` skeleton with `input`, `checked_at` (today), `sentences` (only splitter fields filled; agent fields absent).
- Paragraphs = blocks separated by blank lines. Skip fenced code blocks and YAML front matter (they produce no sentences). Markdown headings become one sentence each with `hint: "context"`. List items are each their own paragraph.
- Sentence boundaries: `.`, `!`, `?`, `。`, `！`, `？` followed by whitespace/end, plus Korean endings (`다.`, `요.`, `죠.`, `까?`) — the generic rule covers them. Do NOT split on decimals (`3.14`, `v2.0`), version strings, common abbreviations (`e.g.`, `i.e.`, `etc.`, `vs.`, `Mr.`, `Mrs.`, `Dr.`, `St.`, `U.S.`, `U.K.`, `Inc.`, `Ltd.`, `Co.`, `Jr.`, `No.`, `approx.`, single capital initials like `J.`), URLs, or inside a quoted span or a Markdown link.
- `start`/`end` are character offsets into the original file text so that `text == original[start:end]` (stripped of leading/trailing whitespace only by moving the offsets).
- `cited`: Markdown links `[anchor](http…)` and bare `http(s)://` URLs inside the sentence → `{url, anchor}`; strip trailing `).,;` from bare URLs. If a paragraph's links appear only in its last sentence (common footnote style), they stay on that sentence only.
- `inline_quotes`: spans inside `"…"`, `“…”`, `「…」`, `『…』` with ≥ 12 chars.
- `hint: "claim"` if the sentence has a digit, a link, an inline quote, a superlative (`first|only|largest|biggest|fastest|most|least|best|worst|최초|유일|최대|최고`), or a capitalised word that is not the first word; else `context`.
- IDs `s1..sN` in document order.

## 2. `scripts/fetch.py URL --sources DIR [--grep WORD ...] [--context N]`
- Fetches (always fresh), writes the snapshot, prints a header line `# <url> -> <final_url> | <status> | <n> lines | saved <path>`.
- With `--grep`: prints every line containing any WORD (case-insensitive) as `L<lineno>: <line>` plus N lines of context (default 0). Without `--grep`: prints the first 120 lines. Long lines are printed in full (the agent copies quotes from them).
- Exit 3 if fetch failed (print `detail`).

## 3. `scripts/verify.py RECEIPTS --sources DIR [--offline] [-o OUT]` (default: rewrite RECEIPTS in place)
- Default mode fetches every unique URL once **fresh** (ignore existing snapshots, overwrite them). `--offline` only reads existing snapshots; a missing snapshot → `fetch_failed` with `detail: "offline: no snapshot"`.
- For each receipt set `status`, `snapshot` (path relative to the receipts file), `fetched_at`, `detail` per `docs/schema.md`.
- For each sentence with `cited` and `inline_quotes`: fill `cited_checks` (one row per quote × url) and the `cited_quote_missing` flag rule from the schema.
- Compute `effective` and `flags` exactly per the table in `docs/schema.md`; compute `summary`.
- Ignore and overwrite any agent-written `status/effective/flags/summary`.
- Prints one line per problem (`s7 receipt 1: not_found — https://…`) and a final summary line.
- Exit 0 only when nothing is left open (the list is under the effective-verdict table in `docs/schema.md`); exit 1 otherwise; 2 on bad input (bad JSON, wrong `schema`, unknown verdict/stance value — name the sentence id).

## 4. `scripts/render.py RECEIPTS -o OUT.html [--title T]`
One self-contained HTML file (no external fonts, scripts, images, or CDNs). Must look good at 375 px and 1280 px, light and dark (`prefers-color-scheme`).
- Header: title (input title), date checked, a one-line verdict summary (`13 claims · 8 backed · 3 no receipt · 2 contradicted`), and a thin stacked bar of the same counts. Legend: ✅ backed by a verified receipt · ⚠️ no verified receipt · ❌ contradicted by a verified receipt.
- "Needs attention" list right under the header: every ❌ then ⚠️ claim sentence (not `not_a_claim`), linking to its card. Show flags in plain words: `fake_receipt` → "the quoted words are not on the cited page", `cited_quote_missing` → "the text quotes a source that does not contain those words", `unverifiable_receipt` → "source could not be fetched or read (see the receipt)", `conflicting_receipts` → "a verified receipt contradicts this sentence", `unchecked` → "not checked".
- Body: the original text, paragraph by paragraph, every sentence a link (`<a href="#r-sN" class="s v-supported">`) tinted by `effective` (green/amber/red low-alpha background or underline; `not_a_claim` untinted) followed by a small marker ✅/⚠️/❌. Markdown link syntax shows as its anchor text.
- Under each paragraph, one `<details id="r-sN">` card per sentence of that paragraph that is a claim: verdict, note, correction (if any), then each receipt: the quote in a `<blockquote>`, the source domain as a link (`rel="noopener noreferrer" target="_blank"`), and a stamp "found on page · fetched <date>" for `verified`, "NOT on page" for `not_found`, "could not fetch: <detail>" otherwise. Also show `cited_checks` rows that failed.
- Small inline JS: clicking a sentence opens its card and scrolls to it; works without JS via the anchor.
- Footer: "Made with receipts" and one sentence: "A receipt proves the quoted words were on the page when it was fetched; whether they back the sentence is the checker's judgement."
- Security: HTML-escape every string from the JSON. Only `http:`/`https:` URLs become `href`; anything else is shown as text.
- Style: system font stack, 16 px base, max text width ~70ch, no gradients, no glows, no uppercase tracked labels, no emoji other than the three verdict markers. Colours as CSS variables on `:root` with a dark override.

## 5. `evals/score.py [--verifier-only]`
Two parts, printed as Markdown tables to stdout.
1. **Verifier eval (deterministic).** `evals/verifier/pages/*.html` fixtures + `evals/verifier/cases.json`: list of `{id, page, quote, expect, kind}` where `expect` ∈ `verified|not_found|too_short`. Run the same html→text + match code `verify.py` uses (import from `receipts_lib`), no network. Report per `kind` and totals: genuine quotes accepted, fabricated quotes caught, mismatches listed. Exit 1 if any case disagrees with `expect`.
2. **End-to-end eval.** For each `evals/e2e/cases/<name>.md` with key `evals/e2e/answers/<name>.json` (`{"planted":[{"match":"<unique substring of the sentence>","expect":"contradicted|unsupported","kind":"..."}],"clean":["<substring>",...]}`), score every run file `evals/e2e/runs/*/<name>.receipts.json`: planted caught (effective is `contradicted` or `unsupported` for planted with expect `unsupported`; `contradicted` strictly for expect `contradicted`, and report "caught as ⚠️ only" separately), false alarms (clean sentence with effective `contradicted`), clean sentences left `unsupported`, fake receipts (`fake_receipt` flags). Sentences are matched by substring, not id. Print one row per run × case and a total row. Missing runs → print "no runs yet" (not an error).
- Create the fixtures yourself: **6 pages** (short synthetic articles, 300–800 words each, with curly quotes, NBSP, em dashes, a table, a list, a `<script>` block containing a decoy sentence) and **≥ 40 cases** covering kinds: `exact`, `whitespace_variant`, `typography_variant` (curly vs straight, dash variants), `across_inline_tags` (quote spans `<b>`/`<a>` inside a paragraph), `altered_number`, `altered_name`, `paraphrase`, `spliced` (two real sentences joined), `wrong_page`, `script_decoy` (text only in `<script>`), `too_short`, `negation_added`.

## 6. Tests — `tests/` (`python3 -m unittest discover -s tests`)
Offline only. Fetch tests start `http.server` on `127.0.0.1:0` in a thread serving `tests/fixtures/` (incl. PDFs generated by `tests/fixtures/make_pdfs.py` and one 403 path via a tiny handler).
- split: English with decimals/abbreviations/URLs, Korean paragraph (`…했다. …이다.` → 2 sentences), quotes containing periods, Markdown links, code fence ignored, offsets round-trip (`original[start:end] == text`).
- normalise/match: each schema normalisation rule; case stays significant.
- verify: effective table (every row of the schema table), fake receipt flagged, fetch_failed ≠ not_found, `cited_quote_missing`, `--offline`, exit codes 0/1/2, agent-written `status` overwritten.
- render: escapes `<script>` in sentence/quote/note, `javascript:` URL not linked, output contains every sentence id.
- score: `evals/score.py --verifier-only` exits 0.

## Do NOT
- Do not add dependencies, CI files, package.json, or a pip package.
- Do not edit `SKILL.md`, `docs/schema.md`, `docs/build-spec.md`, `README*`, `.gitignore`.
- Do not commit. The main agent reads the diff and commits.
- If the spec and the schema disagree, or a rule here is impossible or ambiguous, do not guess silently: implement the safer reading and list it under "Decided by me" in your final message, together with every default you chose that the spec did not state.
