# receipts.json — data contract (schema `receipts/1`)

One file carries the whole run: `split.py` creates it, the agent fills verdicts and receipts,
`verify.py` stamps what the script could prove, `render.py` draws it, `evals/score.py` grades it.

```json
{
  "schema": "receipts/1",
  "language": "ko",
  "input": {"path": "draft.md", "title": "draft.md", "chars": 1834, "sha256": "…"},
  "checked_at": "2026-12-07",
  "sentences": [
    {
      "id": "s4",
      "para": 1,
      "start": 212, "end": 301,
      "text": "Python was first released in 1991 by Guido van Rossum.",
      "hint": "claim",
      "cited": [{"url": "https://…", "anchor": "first released"}],
      "inline_quotes": ["…"],

      "verdict": "supported",
      "note": "Release date matches the Python 0.9.0 announcement.",
      "correction": null,
      "receipts": [
        {
          "id": "r1",
          "url": "https://www.python.org/doc/essays/foreword/",
          "quote": "…exact words copied from the page…",
          "stance": "supports",

          "status": "verified",
          "snapshot": "sources/3f9a1c0d2b7e.txt",
          "fetched_at": "2026-12-07T12:03:11Z",
          "detail": null
        }
      ],
      "claims": [
        {"text": "first released in 1991", "receipts": ["r1"], "verdict": "supported",
         "note": null, "effective": "supported", "flags": []}
      ],
      "cited_checks": [
        {"url": "https://…", "quote": "…", "status": "not_found"}
      ],
      "effective": "supported",
      "flags": []
    }
  ],
  "summary": {"sentences": 12, "claims": 9, "supported": 5, "unsupported": 2,
              "contradicted": 1, "not_a_claim": 3, "unchecked": 1,
              "receipts": 7, "verified": 6, "not_found": 1, "fetch_failed": 0,
              "partly_backed": 1}
}
```

## Who writes which field

| Field | Written by | Meaning |
|---|---|---|
| `id`, `para`, `start`, `end`, `text`, `hint`, `cited`, `inline_quotes` | `split.py` | Stable sentence IDs (`s1`…) with character offsets into the original file. `hint` is `claim` when the sentence has a digit, a quoted span, a capitalised name mid-sentence, a superlative, or a link; otherwise `context`. It is a hint only. Markdown headings, front matter and fenced code are skipped; each list item starts a new sentence and its marker is not part of `text`; each table row is one entry, never split and the `|---|` rule row is skipped. |
| `archive_url`, `archive_detail` (receipts) | `verify.py --archive` | Wayback Machine copy saved during this run, or why none was saved. Off by default: the URLs go to archive.org and the copies are public |
| `carried_from` | `split.py --previous` | id of the unchanged sentence in the earlier run whose verdict, note, correction, checks and receipts (url, quote or data, stance only) were copied |
| `verdict`, `note`, `correction`, `receipts[].url/quote/stance` or `receipts[].url/data/stance`, `checks[].expr/stated` | the agent | `verdict` ∈ `supported`, `unsupported`, `contradicted`, `not_a_claim`. `stance` ∈ `supports`, `contradicts`. `correction` is required for `contradicted`. |
| `language` (top level) | the agent, optional | BCP 47 tag of the text (`ko`, `en`, `ja`, `zh-Hant`…) for `<html lang>` and the page wording (ko, ja, zh Simplified; anything else gets English wording marked `lang="en"`). Without it `render.py` guesses from the sentences: Korean, Japanese or Chinese by script share, otherwise `en`. |
| `receipts[].id`, `claims[].text/receipts/verdict/note` | the agent, optional | Part-claims, see below. `id` is any string unique within the sentence. |
| `claims[].effective/flags`, `summary.partly_backed` | `verify.py` | Per-phrase verdict over the claim's linked receipts. |
| `receipts[].status/snapshot/fetched_at/detail`, `cited_checks`, `check_results`, `effective`, `flags`, `summary`, `verified_with` (`live-fetch` or `offline-snapshots`; render.py labels offline runs) | `verify.py` | What a script proved. The agent never writes these; `verify.py` overwrites them. |

## Receipt status (set by `verify.py`)

| status | when |
|---|---|
| `verified` | The quote (weight ≥ 20 after normalisation; see `too_short`) appears in the text `verify.py` itself fetched from `url`. |
| `not_found` | The page was fetched, the quote is not on it. Treated as a fabricated or retyped receipt. |
| `fetch_failed` | The page could not be fetched or read (403, timeout, unsupported type, JS-only, PDF without pypdf, scanned PDF or one that needs a password to open, an encoding the verifier refuses, an address the SSRF guard refuses). Not evidence either way. `detail` says why. Also used instead of `not_found` when the quote is missing from a page that looks like a bot check, login wall or paywall; `detail` then starts with `blocked:`. That is: fewer than 400 visible characters *and* a block phrase ("captcha", "verify you are human", "sign in to continue"…); or, at any length, markup saying so (`isAccessibleForFree` false in JSON-LD or microdata, a password field, a redirect that ended on a login or subscribe path), paywall class or id names together with a wall phrase ("subscribe to continue", "already a subscriber", "구독자 전용"…), or two or more wall phrases at one or more per 1000 visible characters. The markup hints are saved in the snapshot metadata as `wall_signals`. A quote found on such a page still verifies. |
| `too_short` | Quote weight below 20 after normalisation, where Hangul, kana and CJK ideographs (supplementary planes included) count 2 and every other character, punctuation included, 1 (10 Korean syllables, or 20 Latin characters). Cannot prove anything. |

Normalisation for matching: Unicode NFKC, curly quotes → straight, en/em dashes and minus → `-`,
non-breaking spaces → space, soft hyphens (U+00AD) removed, all whitespace runs → one space, trimmed.
Case and digits stay significant.

Line-end hyphens: where a line ends in `-` between two word characters (`coop-⏎eration`), the page
also matches with the line break removed and the hyphen kept (`coop-eration`, `12-30`) and, only when
both neighbours are letters, with the hyphen dropped too (`cooperation`). A digit range such as
`12-⏎30` never matches `1230`. The quote itself is never rewritten.
The choice applies to the whole page at once: the page is tried with every line-end hyphen kept,
or with every letter-to-letter one dropped. A quote that needs one dropped and another kept
(`international co-operation` against `inter-⏎national co-⏎operation`) is `not_found`; quote a
shorter span that crosses only one of them.

## How `verify.py` reads a fetched page

Accepted types: `text/html`, `application/xhtml+xml`, `text/plain`, `application/json`,
`application/pdf`, and `application/octet-stream` when the body starts with `%PDF-`. Size limit 5 MB,
25 MB for PDFs.

**Character encoding** follows the [WHATWG Encoding Standard](https://encoding.spec.whatwg.org/) and
the HTML encoding sniffing algorithm, in this order:

1. Byte order mark (UTF-8, UTF-16BE, UTF-16LE). It wins over everything and is stripped.
2. The `charset` parameter of the HTTP `Content-Type` header, parsed with the WHATWG MIME
   Sniffing algorithm (the first `charset` wins; `charset*` is a different parameter and is ignored).
3. HTML only: the standard *prescan* of the first 1024 bytes for `<meta charset>` or
   `<meta http-equiv="content-type" content="…charset=…">` (then an `<?xml encoding>` declaration).
   A meta UTF-16 label means UTF-8; `x-user-defined` means windows-1252.
4. UTF-8.

A label counts only if it is one of the 228 labels in the standard's table
(`scripts/whatwg/encodings.json`, matched after trimming ASCII whitespace and lowercasing ASCII);
anything else is ignored and the next step runs. `latin1`, `ascii` and `iso-8859-1` mean windows-1252,
as in browsers. Legacy encodings (single-byte, GBK/gb18030, Big5, EUC-JP, Shift_JIS, EUC-KR,
x-user-defined) decode with the standard's decoder algorithms over its own index tables
(`scripts/whatwg/indexes.json`), not Python's codecs, whose tables differ in places. UTF-8 and
UTF-16 use Python's codecs. Bytes that do not decode become U+FFFD; the declared encoding is never swapped
for another. Two encodings are refused with `fetch_failed`: `replacement` (labels such as
`iso-2022-kr`, `hz-gb-2312`) and the stateful `ISO-2022-JP`.

**PDF** text is extracted with [pypdf](https://pypi.org/project/pypdf/) when it is installed
(`pip install pypdf`). Without it a PDF is `fetch_failed` with `detail` "PDF text extraction needs
pypdf: pip install pypdf". A PDF with fewer than 20 visible characters per page on average has no
usable text layer (a scan) and is `fetch_failed`; so is an unreadable PDF or one that needs a
password to open. A PDF with only an owner password (printing or copying restrictions) opens for
anyone and is read normally. Characters in the Unicode private use area (font-specific glyphs) are read
as spaces. PDF text layers often drop or insert spaces ("sal es", "ofthe"), so when a quote is not found
exactly on a PDF source, it is compared again with all whitespace removed from both sides; a match there
is `verified` with `detail` "matched ignoring spaces (PDF text layer)". Only spacing is forgiven: every
letter, digit and punctuation mark must still match in order. HTML and text sources never get this.

## Effective verdict (set by `verify.py`, shown by `render.py`)

| agent `verdict` | receipts after verify | `effective` | icon | flag |
|---|---|---|---|---|
| `supported` | ≥ 1 `supports` receipt `verified`, no receipt failed, no `contradicts` receipt `verified` | `supported` | ✅ | |
| `supported` | a `contradicts` receipt `verified` | `unsupported` | ⚠️ | `conflicting_receipts` |
| `contradicted` | ≥ 1 `contradicts` receipt `verified` | `contradicted` | ❌ | |
| `supported` | any receipt not `verified` (one failed part leaves the claim unbacked), or none given | `unsupported` | ⚠️ | see below |
| `contradicted` | no `contradicts` receipt `verified` | `unsupported` | ⚠️ | see below |
| `unsupported` | any | `unsupported` | ⚠️ | |
| `not_a_claim` | any | `not_a_claim` | · | |
| missing | any | `unchecked` | ⚠️ | `unchecked` |

Whatever the verdict, a sentence with a receipt that did not verify is flagged: `fake_receipt` when any of
them is `not_found`, else `unverifiable_receipt` (also used when a `supported` / `contradicted` sentence has
no qualifying receipt at all).

`verify.py` exits 0 only when every receipt is `verified`, no sentence is `unchecked` or `unsupported`, and
there is no `cited_quote_missing`, unverified cited quote, `math_mismatch` or `invalid` check. A `contradicted` sentence whose receipts verified does not
change the exit code: read `summary.contradicted`.

Independent of the agent: if a sentence has `cited` URLs and `inline_quotes`, `verify.py` checks each
inline quote against each cited URL and records `cited_checks`. If every cited page was fetched and the
quote is on none of them, the sentence gets flag `cited_quote_missing` and its `effective` verdict can be
no better than `unsupported`. A quotation too short for a receipt is looked up too: absent, it is `not_found` like any
other; present, it is `too_short`, which raises no flag. PDF pages forgive spacing, as for receipts. If no page that opened has the quote and at least one cited page could not be fetched (a `too_short` quote is not a match), the
sentence gets `unverifiable_receipt`, with the same cap and exit code 1. This catches a draft that puts words in a source's mouth before any model reads it.

**Data receipts** carry `data: {"path": [...], "value": "…"}` instead of `quote` (exactly one of the
two). `verify.py` fetches the URL (JSON, or CSV read as row objects keyed by the header), walks `path`
(string = key or column, integer = list index, object = the single element whose fields equal it) and
compares with `value`: numbers at the precision `value` is written with, text after normalisation.
It records the value found as `actual`; a different value or a path that does not resolve is
`not_found` with `detail`. `${NAME}` in a URL is filled from the environment at fetch time and written
back as `${NAME}` everywhere (URL, snapshot text, metadata); an unset variable is `fetch_failed`, and so is
any `${NAME}` URL whose host the checked text names (never filled, never fetched; headings are not in the
file, so a host named only there is not seen).
`text/csv` is an accepted type.

Also independent of the sources: each `checks` entry is recomputed into `check_results` with
`status` `consistent`, `mismatch` or `invalid` and the `computed` value. `expr` may hold numbers and
`+ - * / ( )` only, and every number in it must appear in some sentence's text or in a verified quote
(constants 1, 100, 1000, 10⁶, 10⁹ excepted); `stated` must be written in the sentence and is compared at
its own precision (half a unit in its last place). Any `mismatch` sets `effective` to `contradicted`
with flag `math_mismatch`. A `mismatch` or an `invalid` check makes `verify.py` exit 1. `summary.checks` counts the three.

## Part-claims (optional `claims`)

A sentence that carries several facts can list them as `claims`. Each is a phrase copied exactly from
the sentence `text`, the `id`s of the receipts that bear on it (`[]` for none), and the agent's `verdict`
for that phrase alone (`supported`, `unsupported`, `contradicted`). `verify.py` refuses a phrase that is
not in the sentence, an unknown id, a duplicate receipt id or an unknown verdict (exit 2).

`verify.py` applies the effective-verdict table above to each claim over its linked receipts and writes
`claims[].effective` and `claims[].flags`. Claims never raise the sentence's own
`effective`, but a `supported` sentence with a claim that is not `supported` becomes `unsupported`. A sentence whose `effective` is not `supported` but that has at
least one `supported` claim is *partly backed*: `summary.partly_backed` counts these, and `render.py`
shows "Partly backed" with each phrase marked in the text and listed in the card with its receipts.
Files without `claims` behave as before.

A receipt proves only that the words are on the page. Whether those words back the sentence is the
agent's judgement, shown next to the quote so a reader can check it in one glance.
