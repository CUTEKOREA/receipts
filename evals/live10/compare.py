#!/usr/bin/env python3
"""Score the live10 comparison: the same 10 inputs checked with the skill and with web search only.

    python3 evals/live10/compare.py            # offline: scores saved results
    python3 evals/live10/compare.py --refetch  # also re-checks the baseline's quotes against live pages

Layout: evals/live10/key.json, cases/tNN/input.md, skill/tNN.receipts.json, baseline/tNN.result.json,
baseline/quote_checks.json (written by --refetch). A planted error counts as caught when the sentence
containing its marker ends `contradicted`; a false alarm is any other sentence that ends `contradicted`.
"""

import argparse
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))

from verify import verify_document  # noqa: E402


def load(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def rows_skill(case):
    document = load(os.path.join(HERE, "skill", case + ".receipts.json"))
    return [(s["text"], s.get("effective")) for s in document["sentences"]]


def rows_baseline(case):
    result = load(os.path.join(HERE, "baseline", case + ".result.json"))
    return [(row.get("text") or "", row.get("verdict")) for row in result]


def score(rows, planted):
    caught = sum(
        1 for marker in planted
        if any(marker in text and verdict == "contradicted" for text, verdict in rows)
    )
    false_alarms = sum(
        1 for text, verdict in rows
        if verdict == "contradicted" and not any(marker in text for marker in planted)
    )
    supported = sum(1 for _, verdict in rows if verdict == "supported")
    return caught, false_alarms, supported


def refetch_baseline_quotes(cases):
    """Run verify.py's matcher on every quote the baseline gave, against the live page."""
    out = {}
    for case in cases:
        result = load(os.path.join(HERE, "baseline", case + ".result.json"))
        sentences = []
        for index, row in enumerate(result, 1):
            if row.get("verdict") in ("supported", "contradicted") and row.get("url") and row.get("quote"):
                sentences.append({
                    "id": "s{}".format(index), "text": row.get("text") or "", "verdict": "unsupported",
                    "receipts": [{"url": row["url"], "quote": row["quote"], "stance": "supports"}],
                })
        with tempfile.TemporaryDirectory() as temporary:
            document, _, _ = verify_document(
                {"schema": "receipts/1", "sentences": sentences},
                os.path.join(temporary, "sources"), os.path.join(temporary, "r.json"),
            )
        out[case] = [s["receipts"][0]["status"] for s in document["sentences"]]
    with open(os.path.join(HERE, "baseline", "quote_checks.json"), "w", encoding="utf-8") as handle:
        json.dump(out, handle, indent=1)
        handle.write("\n")
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--refetch", action="store_true")
    args = parser.parse_args(argv)
    key = load(os.path.join(HERE, "key.json"))
    cases = sorted(case for case in key if case.startswith("t"))
    checks = refetch_baseline_quotes(cases) if args.refetch else load(
        os.path.join(HERE, "baseline", "quote_checks.json"))
    totals = {"skill": [0, 0, 0], "baseline": [0, 0, 0]}
    planted_total = 0
    print("| case | planted | skill caught | skill false alarms | baseline caught | baseline false alarms |")
    print("|---|---:|---:|---:|---:|---:|")
    for case in cases:
        planted = [item["has"] for item in key[case]["planted"]]
        planted_total += len(planted)
        skill = score(rows_skill(case), planted)
        base = score(rows_baseline(case), planted)
        for arm, values in (("skill", skill), ("baseline", base)):
            totals[arm] = [a + b for a, b in zip(totals[arm], values)]
        print("| {} | {} | {} | {} | {} | {} |".format(case, len(planted), skill[0], skill[1], base[0], base[1]))
    print("| **total** | **{}** | **{}** | **{}** | **{}** | **{}** |".format(
        planted_total, totals["skill"][0], totals["skill"][1], totals["baseline"][0], totals["baseline"][1]))
    statuses = [status for case in cases for status in checks.get(case, [])]
    verified = statuses.count("verified")
    print()
    print("Baseline quotes (supported/contradicted sentences that gave a URL and quote): {}".format(len(statuses)))
    for name in ("verified", "not_found", "too_short", "fetch_failed"):
        print("  {}: {}".format(name, statuses.count(name)))
    print("Skill receipts are verified by construction: an unverified one cannot back a verdict.")
    return 0 if statuses or not args.refetch else 1


if __name__ == "__main__":
    sys.exit(main())
