# Changelog

## Unreleased

- **Block pages are not fake receipts.** A missing quote on a short page that names a block phrase (bot check, login wall) is `fetch_failed` with `detail` `blocked: …`, so the sentence is ⚠️ `unverifiable_receipt` instead of `fake_receipt`. The short-page heuristic is unchanged.
- **Part-claims.** Optional `claims` (phrase, linked receipt ids, verdict) and receipt `id`. `verify.py` judges each phrase; the sentence verdict is unchanged. The page marks partly backed sentences phrase by phrase. `examples/ktx-ko` uses it.
- **SSRF guard.** Every connection and redirect refuses loopback, private, link-local (169.254.169.254) and reserved addresses and connects to the vetted IP. Blocks are `fetch_failed`. `RECEIPTS_ALLOW_PRIVATE_HOSTS=1` turns it off.
- **Summaries and CI.** `render.py --format md|json` (html stays the default). `.github/workflows/test.yml` runs the tests and evals on push and pull request.
- **Language.** `<html lang>` follows the text or the `language` field; verdicts are written in words beside the emoji.

## 0.1.0 — 2026-12-08

First public release.
