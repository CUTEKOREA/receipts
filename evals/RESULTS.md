# Eval results

Reproduce everything below with one command, no network, no model:

```bash
python3 evals/score.py
```

There are two separate measurements. Do not add them up.

## 1. Verifier eval (deterministic)

Does `verify.py`'s matcher accept real quotes and reject fabricated ones? 6 synthetic fixture pages in
`evals/verifier/pages/`, 48 cases in `evals/verifier/cases.json`: exact quotes, whitespace and typography
variants, quotes across inline tags, and fabrications (changed number, changed name, paraphrase, two real
sentences spliced, wrong page, text that exists only inside a `<script>`, added negation, too short).

| kind | passed | cases |
|---|---:|---:|
| across_inline_tags | 4 | 4 |
| altered_name | 4 | 4 |
| altered_number | 4 | 4 |
| exact | 4 | 4 |
| negation_added | 4 | 4 |
| paraphrase | 4 | 4 |
| script_decoy | 4 | 4 |
| spliced | 4 | 4 |
| too_short | 4 | 4 |
| typography_variant | 4 | 4 |
| whitespace_variant | 4 | 4 |
| wrong_page | 4 | 4 |
| **total** | **48** | **48** |

Genuine quotes accepted: 16 · Fabricated quotes caught: 28

This measures the string matcher only. It says nothing about whether an agent picks the right source.

## 2. End-to-end eval (model-dependent)

Three short drafts in `evals/e2e/cases/` with 9 planted errors: one fabricated quote attributed to a real
page, changed years and dates, a changed number, a swapped agency name, an inverted meaning, and an invented
detail. Answer keys are in `evals/e2e/answers/`.

Run 2026-12-07: Codex CLI 0.172.0, model gpt-6.1-sol, reasoning effort medium, network on, in a scratch
folder that held only `SKILL.md`, the scripts and the three drafts. The answer keys were not in that folder
and the run log shows no access to them. One run per case.

The checking agent wrote its `note` and `correction` fields in Korean. They were translated to English
after the run and the HTML re-rendered; verdicts, receipts, statuses and scores are unchanged.

| run | case | planted caught | caught as ⚠️ only | false alarms | clean unsupported | fake receipts |
|---|---|---:|---:|---:|---:|---:|
| 2026-12-07-codex-gpt-6.1-sol | python-sunset-ko | 3/3 | 0 | 0 | 0 | 0 |
| 2026-12-07-codex-gpt-6.1-sol | python-timeline | 3/3 | 0 | 0 | 0 | 0 |
| 2026-12-07-codex-gpt-6.1-sol | webb-facts | 3/3 | 0 | 0 | 0 | 0 |
| **total** |  | **9/9** | **0** | **0** | **0** | **0** |

What this does and does not show:

- One run, one model. It is a direction, not a measurement of a rate. No spread is reported because there is none.
- No baseline arm was run. A strong model with web search may catch these errors without the skill too.
  What the skill adds is that each verdict carries a quote the script found on the cited page: 25 of 25
  receipts in this run were stamped `verified` by `verify.py`.
- The drafts were written by the skill's author, who knew the errors. The checking run did not.

## Baseline comparison: skill vs web search only (live10)

The ten drafts in `evals/live10/cases/` (11 planted errors, one clean control) were checked twice with the
same model (Claude Sonnet): once following `SKILL.md` (2026-12-07, skill commit 86ccce5) and once with only
WebSearch and WebFetch and the instruction to give a URL and an exact quote for every verdict (2026-12-08).
`python3 evals/live10/compare.py` scores the saved results; `--refetch` re-checks the baseline's quotes
with `verify.py`'s matcher against the live pages.

| arm | planted caught | false alarms | quotes that are really on the cited page |
|---|---:|---:|---:|
| skill | 11/11 | 0 | every receipt behind a ✅/❌ is `verified` by the script |
| web search only | 11/11 | 0 | 32 of 55 (17 `not_found`, 1 `too_short`, 5 `fetch_failed`) |

What this shows:

- On these drafts the skill does **not** catch more errors. A current model with web search found all 11.
- The difference is the evidence. 17 of the baseline's 55 quotes are not on the page they cite: search
  snippets, paraphrases, or text "reconstructed" from a garbled page, several admitted as such in the
  agents' own notes. A reader of the baseline output cannot tell which 17 without re-checking every one.
  With the skill, a quote that is not on the page cannot back a verdict.
- One run per arm, one model, 11 errors. The 5 `fetch_failed` are pages that refuse scripted fetches
  (403); those quotes may be genuine.
