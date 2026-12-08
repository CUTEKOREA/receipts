# receipts.json — data contract (schema `receipts/1`)

One file carries the whole run: `split.py` creates it, the agent fills verdicts and receipts,
`verify.py` stamps what the script could prove, `render.py` draws it, `evals/score.py` grades it.

```json
{
  "schema": "receipts/1",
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
          "url": "https://www.python.org/doc/essays/foreword/",
          "quote": "…exact words copied from the page…",
          "stance": "supports",

          "status": "verified",
          "snapshot": "sources/3f9a1c0d2b7e.txt",
          "fetched_at": "2026-12-07T12:03:11Z",
          "detail": null
        }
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
              "receipts": 7, "verified": 6, "not_found": 1, "fetch_failed": 0}
}
```

## Who writes which field

| Field | Written by | Meaning |
|---|---|---|
| `id`, `para`, `start`, `end`, `text`, `hint`, `cited`, `inline_quotes` | `split.py` | Stable sentence IDs (`s1`…) with character offsets into the original file. `hint` is `claim` when the sentence has a digit, a quoted span, a capitalised name mid-sentence, a superlative, or a link; otherwise `context`. It is a hint only. |
| `verdict`, `note`, `correction`, `receipts[].url/quote/stance` | the agent | `verdict` ∈ `supported`, `unsupported`, `contradicted`, `not_a_claim`. `stance` ∈ `supports`, `contradicts`. `correction` is required for `contradicted`. |
| `receipts[].status/snapshot/fetched_at/detail`, `cited_checks`, `effective`, `flags`, `summary`, `verified_with` (`live-fetch` or `offline-snapshots`; render.py labels offline runs) | `verify.py` | What a script proved. The agent never writes these; `verify.py` overwrites them. |

## Receipt status (set by `verify.py`)

| status | when |
|---|---|
| `verified` | The quote (≥ 20 chars after normalisation) appears in the text `verify.py` itself fetched from `url`. |
| `not_found` | The page was fetched, the quote is not on it. Treated as a fabricated or retyped receipt. |
| `fetch_failed` | The page could not be fetched or is not text/HTML (403, timeout, PDF, JS-only). Not evidence either way. `detail` says why. |
| `too_short` | Quote shorter than 20 normalised characters. Cannot prove anything. |

Normalisation for matching: Unicode NFKC, curly quotes → straight, en/em dashes and minus → `-`,
non-breaking spaces → space, all whitespace runs → one space, trimmed. Case and digits stay significant.

## Effective verdict (set by `verify.py`, shown by `render.py`)

| agent `verdict` | receipts after verify | `effective` | icon | flag |
|---|---|---|---|---|
| `supported` | ≥ 1 `supports` receipt `verified` | `supported` | ✅ | |
| `contradicted` | ≥ 1 `contradicts` receipt `verified` | `contradicted` | ❌ | |
| `supported` / `contradicted` | none verified, ≥ 1 `not_found` | `unsupported` | ⚠️ | `fake_receipt` |
| `supported` / `contradicted` | none verified, only `fetch_failed`/`too_short`/none | `unsupported` | ⚠️ | `unverifiable_receipt` |
| `unsupported` | any | `unsupported` | ⚠️ | |
| `not_a_claim` | any | `not_a_claim` | · | |
| missing | any | `unchecked` | ⚠️ | `unchecked` |

Independent of the agent: if a sentence has `cited` URLs and `inline_quotes`, `verify.py` checks each
inline quote against each cited URL and records `cited_checks`. If every cited page was fetched and the
quote is on none of them, the sentence gets flag `cited_quote_missing` and its `effective` verdict can be
no better than `unsupported`. This catches a draft that puts words in a source's mouth before any model reads it.

A receipt proves only that the words are on the page. Whether those words back the sentence is the
agent's judgement, shown next to the quote so a reader can check it in one glance.
