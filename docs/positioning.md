# How receipts differs (checked 2026-12-07, star counts from the GitHub API that day)

| Project | What it does well | Where receipts differs |
|---|---|---|
| [conorbronsdon/fact-check](https://github.com/conorbronsdon/fact-check) (0★) | Careful refute-first claim log, planted-error evals, a quote checker against a local transcript. | Its source URLs are not re-checked after a run (its PROOF.md says so). receipts re-fetches every cited URL and checks the quote is on the page. |
| [SerhiiKorniienko/bullshit-detector](https://github.com/SerhiiKorniienko/bullshit-detector) (164★) | Claim-by-claim checks of videos, articles and PDFs, an HTML report card, a published eval. | Its sources are links, not checked quotes, and its eval is model-judged. receipts' verifier eval is deterministic. |
| [himanshu5trpth/citation-receipts](https://github.com/himanshu5trpth/citation-receipts) (4★) | Character-verified excerpts for citations in LaTeX/Markdown manuscripts, offline HTML matrix. | You supply the source files; nothing is fetched from a URL. receipts works on any pasted text and fetches the sources itself. |
| [NousResearch hermes-agent grounded-citations](https://hermes-agent.nousresearch.com/docs/user-guide/skills/bundled/research/research-grounded-citations) | Rejects quotes that are not verbatim in the evidence text. | The agent saves the evidence file itself, so the evidence can be wrong. receipts' `verify.py` fetches the page fresh and ignores agent-saved copies. |

The combination is the point: every sentence covered, the script holds the evidence, and one HTML page anyone can open.
