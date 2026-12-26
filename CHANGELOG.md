# Changelog

## Unreleased

- **One failed receipt takes away ✅.** A `supported` sentence with any receipt that did not verify becomes `unsupported` with `fake_receipt` or `unverifiable_receipt`; before, one verified receipt was enough. A verified `contradicts` receipt on a `supported` sentence is flagged `conflicting_receipts`.
- **Exit code (behaviour change).** `verify.py` exits 1 also for `unchecked` or `unsupported` sentences, arithmetic mismatches, and quotations whose cited page could not be opened.
- **Short quotations are checked.** A short quotation in the text (12 to 19 characters, CJK counting double) that is on none of its cited pages is now `cited_quote_missing`; before, it passed without a word. Quotations from PDF pages forgive spacing, as receipts do.
- **Keys stay out of the text's URLs.** `verify.py` never fills `${NAME}` for a host that the checked text names, however the link is written.
- **Parts and conflicts.** A `supported` sentence with a part-claim that is not backed becomes `unsupported`. Sentences with `conflicting_receipts` are labelled "conflicting receipts", not "no receipt".
- **Block pages are not fake receipts.** A missing quote on a short page that names a block phrase (bot check, login wall) is `fetch_failed` with `detail` `blocked: …`, so the sentence is ⚠️ `unverifiable_receipt` instead of `fake_receipt`. The short-page heuristic is unchanged.
- **Part-claims.** Optional `claims` (phrase, linked receipt ids, verdict) and receipt `id`. `verify.py` judges each phrase; the sentence verdict is unchanged. The page marks partly backed sentences phrase by phrase. `examples/ktx-ko` uses it.
- **SSRF guard.** Every connection and redirect refuses loopback, private, link-local (169.254.169.254) and reserved addresses and connects to the vetted IP. Blocks are `fetch_failed`. `RECEIPTS_ALLOW_PRIVATE_HOSTS=1` turns it off.
- **Summaries and CI.** `render.py --format md|json` (html stays the default). `.github/workflows/test.yml` runs the tests and evals on push and pull request.
- **Language.** `<html lang>` follows the text or the `language` field; verdicts are written in words beside the emoji. Page wording in Korean, Japanese and Chinese (Simplified) from `scripts/ui_text.py`.
- **Long walls.** Paywalls and login walls of any length are recognised by markup (`isAccessibleForFree` false, password field, login redirect), paywall class names with a wall phrase, or dense wall phrases; hints are saved as `wall_signals`.
- **SSRF behind proxies.** The target host is resolved and checked before a proxied request; the configured proxy is trusted. IPv4-mapped, NAT64, 6to4 and Teredo addresses are judged by their IPv4.
- **CI.** The matrix runs in `python:3.9-slim` / `python:3.13-slim` containers (the Ubuntu 26.04 runner has no Python 3.9 for setup-python), with and without pypdf.

## 0.1.0 — 2026-12-08

First public release.
