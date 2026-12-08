#!/usr/bin/env python3
"""Fetch a source page, save a snapshot, and print useful text lines."""

import argparse
import json
import os
import sys
from typing import Sequence

sys.path.insert(0, os.path.dirname(__file__))

from receipts_lib import fetch_url, suspicion, write_snapshot


def parse_args(argv: Sequence[str] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Fetch and snapshot one receipt URL.")
    parser.add_argument("url", help="http(s) source URL")
    parser.add_argument("--sources", required=True, help="snapshot directory")
    parser.add_argument(
        "--grep",
        action="append",
        default=[],
        metavar="WORD",
        help="print lines containing WORD: plain text, not a regex, case-insensitive (repeatable)",
    )
    parser.add_argument(
        "--context",
        type=int,
        default=0,
        metavar="N",
        help="context lines around grep matches (default: 0)",
    )
    args = parser.parse_args(argv)
    if args.context < 0:
        parser.error("--context must be zero or greater")
    return args


def main(argv: Sequence[str] = None) -> int:
    args = parse_args(argv)
    result = fetch_url(args.url)
    try:
        text_path, _ = write_snapshot(result, args.sources)
    except OSError as error:
        print("fetch.py: {}".format(error), file=sys.stderr)
        return 2

    lines = result.text.splitlines()
    if result.ok and result.content_type and "json" in result.content_type:
        try:  # one-line JSON is unreadable and greps to one huge line; show it indented
            lines = json.dumps(json.loads(result.text), indent=1, ensure_ascii=False).splitlines()
        except ValueError:
            pass
    print(
        "# {} -> {} | {} | {} lines | saved {}".format(
            args.url, result.final_url, result.status, len(lines), text_path
        )
    )
    if not result.ok:
        print(result.detail or "fetch failed")
        if os.path.isfile(text_path) and os.path.getsize(text_path):
            print("kept the earlier good snapshot; this fetch did not replace it")
        return 3
    warning = suspicion(result)
    if warning:
        print("WARNING: {}. Read it before treating the source as silent.".format(warning))

    if args.grep:
        needles = [word.casefold() for word in args.grep]
        selected = set()
        for index, line in enumerate(lines):
            if any(needle in line.casefold() for needle in needles):
                left = max(0, index - args.context)
                right = min(len(lines), index + args.context + 1)
                selected.update(range(left, right))
        indexes = sorted(selected)
    else:
        indexes = list(range(min(120, len(lines))))

    for index in indexes:
        print("L{}: {}".format(index + 1, lines[index]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
