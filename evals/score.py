#!/usr/bin/env python3
"""Run deterministic verifier fixtures and optional end-to-end run scoring."""

import argparse
import glob
import json
import os
import sys
from collections import defaultdict
from typing import Any, Dict, List, Sequence, Tuple


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from receipts_lib import html_to_text, match_quote, match_quote_pdf_spacing


EXPECTS = {"verified", "not_found", "too_short"}


def parse_args(argv: Sequence[str] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Score verifier fixtures and end-to-end receipts runs."
    )
    parser.add_argument(
        "--verifier-only",
        action="store_true",
        help="run only deterministic verifier fixtures",
    )
    return parser.parse_args(argv)


def _load_json(path: str) -> Any:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def verifier_eval() -> Tuple[bool, List[Dict[str, str]]]:
    base = os.path.join(ROOT, "evals", "verifier")
    cases = _load_json(os.path.join(base, "cases.json"))
    if not isinstance(cases, list):
        raise ValueError("evals/verifier/cases.json must contain a list")
    page_cache = {}
    rows = []
    by_kind: Dict[str, List[bool]] = defaultdict(list)
    genuine_accepted = 0
    fabricated_caught = 0
    for case in cases:
        for field in ("id", "page", "quote", "expect", "kind"):
            if field not in case:
                raise ValueError("verifier case missing {}".format(field))
        if case["expect"] not in EXPECTS:
            raise ValueError(
                "{} has invalid expect {}".format(case["id"], case["expect"])
            )
        page_path = os.path.join(base, "pages", case["page"])
        if page_path not in page_cache:
            with open(page_path, "r", encoding="utf-8") as handle:
                page_cache[page_path] = html_to_text(handle.read())
        actual = match_quote(case["quote"], page_cache[page_path])
        if (case["expect"] == "not_found" and actual == "not_found"
                and match_quote_pdf_spacing(case["quote"], page_cache[page_path])):
            actual = "verified (PDF spacing)"  # a fabrication must fail the looser PDF match too
        passed = actual == case["expect"]
        by_kind[case["kind"]].append(passed)
        if case["expect"] == "verified" and actual == "verified":
            genuine_accepted += 1
        if case["expect"] == "not_found" and actual == "not_found":
            fabricated_caught += 1
        if not passed:
            rows.append(
                {
                    "id": str(case["id"]),
                    "kind": str(case["kind"]),
                    "expect": str(case["expect"]),
                    "actual": actual,
                }
            )

    print("## Verifier eval")
    print("| kind | passed | cases |")
    print("|---|---:|---:|")
    for kind in sorted(by_kind):
        outcomes = by_kind[kind]
        print("| {} | {} | {} |".format(kind, sum(outcomes), len(outcomes)))
    total = sum(len(outcomes) for outcomes in by_kind.values())
    passed_total = sum(sum(outcomes) for outcomes in by_kind.values())
    print("| **total** | **{}** | **{}** |".format(passed_total, total))
    print()
    print(
        "Genuine quotes accepted: {} · Fabricated quotes caught: {}".format(
            genuine_accepted, fabricated_caught
        )
    )
    if rows:
        print()
        print("### Mismatches")
        print("| id | kind | expected | actual |")
        print("|---|---|---|---|")
        for row in rows:
            print(
                "| {id} | {kind} | {expect} | {actual} |".format(**row)
            )
    return not rows, rows


def _find_sentence(sentences: List[Dict[str, Any]], substring: str) -> Dict[str, Any]:
    hits = [s for s in sentences if substring in str(s.get("text", ""))]
    if len(hits) > 1:
        raise ValueError("answer key match {!r} hits {} sentences".format(substring, len(hits)))
    return hits[0] if hits else {}


def _score_run(
    run_path: str, case_name: str, answer: Dict[str, Any]
) -> Dict[str, Any]:
    document = _load_json(run_path)
    sentences = document.get("sentences", [])
    caught = 0
    caught_warning = 0
    planted_total = 0
    for planted in answer.get("planted", []):
        planted_total += 1
        sentence = _find_sentence(sentences, planted["match"])
        effective = sentence.get("effective")
        if planted["expect"] == "contradicted":
            if effective == "contradicted":
                caught += 1
            elif effective == "unsupported":
                caught_warning += 1
        elif effective in {"unsupported", "contradicted"}:
            caught += 1

    false_alarms = 0
    clean_unsupported = 0
    for substring in answer.get("clean", []):
        sentence = _find_sentence(sentences, substring)
        if sentence.get("effective") == "contradicted":
            false_alarms += 1
        if sentence.get("effective") == "unsupported":
            clean_unsupported += 1
    fake_receipts = sum(
        1
        for sentence in sentences
        if "fake_receipt" in sentence.get("flags", [])
    )
    return {
        "run": os.path.basename(os.path.dirname(run_path)),
        "case": case_name,
        "caught": caught,
        "planted": planted_total,
        "warning": caught_warning,
        "false_alarms": false_alarms,
        "clean_unsupported": clean_unsupported,
        "fake_receipts": fake_receipts,
    }


def e2e_eval() -> None:
    cases_dir = os.path.join(ROOT, "evals", "e2e", "cases")
    answers_dir = os.path.join(ROOT, "evals", "e2e", "answers")
    runs_dir = os.path.join(ROOT, "evals", "e2e", "runs")
    markdown_cases = sorted(glob.glob(os.path.join(cases_dir, "*.md")))
    rows = []
    for markdown_path in markdown_cases:
        case_name = os.path.splitext(os.path.basename(markdown_path))[0]
        answer_path = os.path.join(answers_dir, case_name + ".json")
        if not os.path.isfile(answer_path):
            raise ValueError("missing answer key for {}".format(case_name))
        answer = _load_json(answer_path)
        run_pattern = os.path.join(runs_dir, "*", case_name + ".receipts.json")
        for run_path in sorted(glob.glob(run_pattern)):
            rows.append(_score_run(run_path, case_name, answer))

    print()
    print("## End-to-end eval")
    if not rows:
        print("no runs yet")
        return
    print(
        "| run | case | planted caught | caught as ⚠️ only | false alarms | "
        "clean unsupported | fake receipts |"
    )
    print("|---|---|---:|---:|---:|---:|---:|")
    for row in rows:
        print(
            "| {run} | {case} | {caught}/{planted} | {warning} | "
            "{false_alarms} | {clean_unsupported} | {fake_receipts} |".format(
                **row
            )
        )
    totals = {
        key: sum(row[key] for row in rows)
        for key in (
            "caught",
            "planted",
            "warning",
            "false_alarms",
            "clean_unsupported",
            "fake_receipts",
        )
    }
    print(
        "| **total** |  | **{caught}/{planted}** | **{warning}** | "
        "**{false_alarms}** | **{clean_unsupported}** | "
        "**{fake_receipts}** |".format(**totals)
    )


def main(argv: Sequence[str] = None) -> int:
    args = parse_args(argv)
    try:
        passed, _ = verifier_eval()
        if not args.verifier_only:
            e2e_eval()
        return 0 if passed else 1
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError, TypeError) as error:
        print("score.py: {}".format(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
