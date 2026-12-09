#!/usr/bin/env python3
"""Split Markdown or plain text into a receipts/1 skeleton."""

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import date
from typing import Dict, Iterable, List, Sequence, Tuple

sys.path.insert(0, os.path.dirname(__file__))

from receipts_lib import normalise, quote_weight  # noqa: E402


URL_RE = re.compile(r"https?://[^\s<>\"]+")
MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
INLINE_QUOTE_PATTERNS = (
    re.compile(r'"([^"\n]+)"'),
    re.compile(r"“([^”\n]+)”"),
    re.compile(r"「([^」\n]+)」"),
    re.compile(r"『([^』\n]+)』"),
)
COMMON_ABBREVIATIONS = (
    "e.g.",
    "i.e.",
    "etc.",
    "vs.",
    "Mr.",
    "Mrs.",
    "Dr.",
    "St.",
    "U.S.",
    "U.K.",
    "Inc.",
    "Ltd.",
    "Co.",
    "Jr.",
    "No.",
    "approx.",
    "lb.",
    "lbs.",
    "oz.",
    "ft.",
    "Fig.",
    "pp.",
    "a.m.",
    "p.m.",
)
SUPERLATIVE_RE = re.compile(
    r"\b(?:first|only|largest|biggest|fastest|most|least|best|worst)\b"
    r"|(?:최초|유일|최대|최고)",
    re.IGNORECASE,
)
CAPITAL_WORD_RE = re.compile(r"\b[A-Z][A-Za-z]*(?:['-][A-Za-z]+)?\b")
LIST_RE = re.compile(r"^\s*(?:[-+*]|\d+[.)])\s+")
HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+")
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
TABLE_ROW_RE = re.compile(r"^\s*\|")
TABLE_RULE_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$")
LINE_END_CHARS = set(".!?。！？)]\"”’」』")
TERMINALS = ".!?。！？"
CJK_TERMINALS = "。！？"
# Closers that may follow a sentence's final punctuation: quotes, brackets, Markdown emphasis.
CLOSERS = set(")]\"'”’」』*_")


def _trim_span(text: str, start: int, end: int) -> Tuple[int, int]:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def _line_spans(text: str) -> Iterable[Tuple[int, int, str]]:
    offset = 0
    for line in text.splitlines(keepends=True):
        content = line.rstrip("\r\n")
        yield offset, offset + len(content), content
        offset += len(line)
    if offset < len(text):
        yield offset, len(text), text[offset:]


def paragraph_spans(text: str) -> List[Tuple[int, int, bool]]:
    """Return paragraph spans and whether each is one entry as a whole (a table row)."""
    lines = list(_line_spans(text))
    result: List[Tuple[int, int, bool]] = []
    current: List[Tuple[int, int]] = []
    in_fence = False
    fence_char = ""
    fence_length = 0
    in_front_matter = bool(lines and lines[0][2].strip() == "---")

    def flush() -> None:
        if not current:
            return
        start, end = _trim_span(text, current[0][0], current[-1][1])
        if start < end:
            result.append((start, end, False))
        current.clear()

    for index, (start, end, line) in enumerate(lines):
        stripped = line.strip()
        if in_front_matter:
            if index > 0 and stripped in {"---", "..."}:
                in_front_matter = False
            continue
        fence = FENCE_RE.match(line)
        if in_fence:
            if fence and fence.group(1)[0] == fence_char and len(fence.group(1)) >= fence_length:
                in_fence = False
            continue
        if fence:
            flush()
            in_fence = True
            fence_char = fence.group(1)[0]
            fence_length = len(fence.group(1))
            continue
        if not stripped:
            flush()
            continue
        if HEADING_RE.match(line):
            # Headings are labels, not sentences: they are left out of the skeleton.
            flush()
            continue
        if TABLE_ROW_RE.match(line):
            flush()
            if not TABLE_RULE_RE.match(line):
                # A row is one entry: its claim and its source cells stay together.
                row_start, row_end = _trim_span(text, start, end)
                result.append((row_start, row_end, True))
            continue
        list_marker = LIST_RE.match(line)
        if list_marker:
            flush()
            item_start, item_end = _trim_span(text, start + list_marker.end(), end)
            if item_start < item_end:
                result.append((item_start, item_end, False))
            continue
        current.append((start, end))
    flush()
    return result


def _protected_positions(value: str) -> set:
    protected = set()

    def protect(start: int, end: int) -> None:
        protected.update(range(start, end))

    for match in MARKDOWN_LINK_RE.finditer(value):
        protect(match.start(), match.end())
    for match in URL_RE.finditer(value):
        end = match.end()
        while end > match.start() and value[end - 1] in ").,;!?":
            end -= 1
        protect(match.start(), end)
    for pattern in INLINE_QUOTE_PATTERNS:
        for match in pattern.finditer(value):
            protect(match.start(), match.end())
    url_ranges = [(match.start(), match.end()) for match in URL_RE.finditer(value)]

    def in_url(position: int) -> bool:
        return any(left <= position < right for left, right in url_ranges)

    for abbreviation in COMMON_ABBREVIATIONS:
        # Must start a word: "ft." is not the end of "left.".
        for match in re.finditer(r"(?<![^\W\d_])" + re.escape(abbreviation), value, re.IGNORECASE):
            if not in_url(match.start()):
                protect(match.start(), match.end())
    for match in re.finditer(r"\b(?:v?\d+)(?:\.\d+)+\b", value, re.IGNORECASE):
        protect(match.start(), match.end())
    for match in re.finditer(r"\b[A-Z]\.", value):
        if not in_url(match.start()):
            protect(match.start(), match.end())
    return protected


def sentence_spans(text: str, start: int, end: int) -> List[Tuple[int, int]]:
    value = text[start:end]
    protected = _protected_positions(value)
    links = set()  # never split inside a link or URL, quotes inside them included
    for match in MARKDOWN_LINK_RE.finditer(value):
        links.update(range(match.start(), match.end()))
    for match in URL_RE.finditer(value):
        end = match.end()
        while end > match.start() and value[end - 1] in ").,;!?":
            end -= 1  # a bare URL's trailing punctuation belongs to the sentence
        links.update(range(match.start(), end))
    quotes = [
        (match.start(), match.end())
        for pattern in INLINE_QUOTE_PATTERNS
        for match in pattern.finditer(value)
    ]

    def inside_quote(position: int) -> bool:
        return any(left < position < right for left, right in quotes)

    boundaries = []
    for index, character in enumerate(value):
        if character not in TERMINALS:
            continue
        if (
            character == "."
            and index > 0
            and index + 1 < len(value)
            and value[index - 1].isdigit()
            and value[index + 1].isdigit()
        ):
            continue
        # Step over closers after the mark: `."`, `.)`, `**…다.**`, `。」`.
        after = index + 1
        while after < len(value) and (value[after] in CLOSERS or value[after] in TERMINALS):
            after += 1
        if index in links or inside_quote(after):
            continue  # inside a link, or a nested quote closed (‘Done.’) inside an open one
        in_quote = any(left <= index < right for left, right in quotes)
        if index in protected and not in_quote:
            continue  # abbreviation or version number: never a boundary, emphasis or not
        if in_quote:
            # Inside an inline quote: end the sentence only after the quote closes and the next
            # word does not continue it in lower case ("…Circus." said Smith).
            if after == index + 1:
                continue
            rest = value[after:].lstrip()
            if rest and rest[0].islower():
                continue
        if after == len(value) or value[after].isspace():
            boundaries.append(after)
        elif character in CJK_TERMINALS:
            # CJK text puts no space after 。！？.
            boundaries.append(after)

    # A single newline ends a sentence when the line before it already looks finished
    # (terminal punctuation or a closing bracket/quote, e.g. a trailing citation).
    for index, character in enumerate(value):
        if character == "\n" and index not in protected:
            before = value[:index].rstrip()
            if before and before[-1] in LINE_END_CHARS:
                boundaries.append(index)
    boundaries = sorted(set(boundaries))

    spans = []
    cursor = 0
    for boundary in boundaries:
        local_start, local_end = _trim_span(value, cursor, boundary)
        if local_start < local_end:
            spans.append((start + local_start, start + local_end))
        cursor = boundary
    local_start, local_end = _trim_span(value, cursor, len(value))
    if local_start < local_end:
        spans.append((start + local_start, start + local_end))
    return _attach_citation_tails(text, spans)


def is_citation_only(segment: str) -> bool:
    """True when a segment holds nothing but links, URLs, quotes and punctuation."""
    rest = MARKDOWN_LINK_RE.sub(" ", segment)
    rest = URL_RE.sub(" ", rest)
    had_link = rest != segment
    for pattern in INLINE_QUOTE_PATTERNS:
        rest = pattern.sub(" ", rest)
    return had_link and not rest.strip(" \t\r\n()[]:;,.-–—")


def _attach_citation_tails(text: str, spans: List[Tuple[int, int]]) -> List[Tuple[int, int]]:
    merged: List[Tuple[int, int]] = []
    for span in spans:
        if merged and is_citation_only(text[span[0]:span[1]]):
            merged[-1] = (merged[-1][0], span[1])
        else:
            merged.append(span)
    return merged


def find_citations(sentence: str) -> List[Dict[str, str]]:
    citations = []
    markdown_ranges = []
    for match in MARKDOWN_LINK_RE.finditer(sentence):
        citations.append({"url": match.group(2), "anchor": match.group(1)})
        markdown_ranges.append((match.start(), match.end()))
    for match in URL_RE.finditer(sentence):
        if any(left <= match.start() < right for left, right in markdown_ranges):
            continue
        url = match.group(0).rstrip(").,;")
        citations.append({"url": url, "anchor": url})
    return citations


def find_inline_quotes(sentence: str) -> List[str]:
    found = []
    for pattern in INLINE_QUOTE_PATTERNS:
        for match in pattern.finditer(sentence):
            quote = match.group(1)
            if quote_weight(normalise(quote)) >= 12:  # CJK counts double, as in verify
                found.append((match.start(), quote))
    return [quote for _, quote in sorted(found)]


def hint_for(sentence: str, cited: Sequence[Dict[str, str]], quotes: Sequence[str]) -> str:
    if re.search(r"\d", sentence) or cited or quotes or SUPERLATIVE_RE.search(sentence):
        return "claim"
    words = list(CAPITAL_WORD_RE.finditer(sentence))
    if len(words) >= 2:
        return "claim"
    if words:
        first_word = re.search(r"\b[A-Za-z][A-Za-z'-]*\b", sentence)
        if first_word and words[0].start() != first_word.start():
            return "claim"
    return "context"


def split_document(text: str, path: str) -> Dict[str, object]:
    sentences = []
    sentence_number = 0
    para_number = 0
    for paragraph_start, paragraph_end, whole in paragraph_spans(text):
        para_number += 1
        spans = (
            [(paragraph_start, paragraph_end)]
            if whole
            else sentence_spans(text, paragraph_start, paragraph_end)
        )
        for start, end in spans:
            sentence_number += 1
            sentence = text[start:end]
            cited = find_citations(sentence)
            inline_quotes = find_inline_quotes(sentence)
            sentences.append(
                {
                    "id": "s{}".format(sentence_number),
                    "para": para_number,
                    "start": start,
                    "end": end,
                    "text": sentence,
                    "hint": hint_for(sentence, cited, inline_quotes),
                    "cited": cited,
                    "inline_quotes": inline_quotes,
                }
            )
    return {
        "schema": "receipts/1",
        "input": {
            "path": path,
            "title": os.path.basename(path),
            "chars": len(text),
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        },
        "checked_at": date.today().isoformat(),
        "sentences": sentences,
    }


CARRIED_FIELDS = ("verdict", "note", "correction", "checks")
RECEIPT_FIELDS = ("id", "url", "quote", "data", "stance")
CLAIM_FIELDS = ("text", "receipts", "verdict", "note")


def carry_over(document: Dict[str, object], previous: Dict[str, object]) -> int:
    """Copy the agent's work from an earlier run onto sentences whose text is unchanged.

    Receipts keep only what the agent wrote (url, quote or data, stance): verify.py fetches and
    checks every one again, so nothing carried is trusted without a fresh check. Returns the count.
    """
    pool: Dict[str, List[Dict[str, object]]] = {}
    for old in previous.get("sentences", []):
        if isinstance(old, dict) and isinstance(old.get("text"), str) and old.get("verdict"):
            pool.setdefault(old["text"], []).append(old)
    carried = 0
    for sentence in document["sentences"]:
        matches = pool.get(sentence["text"])
        if not matches:
            continue
        old = matches.pop(0)
        for field in CARRIED_FIELDS:
            if field in old:
                sentence[field] = old[field]
        sentence["receipts"] = [
            {key: receipt[key] for key in RECEIPT_FIELDS if key in receipt}
            for receipt in old.get("receipts", []) if isinstance(receipt, dict)
        ]
        if isinstance(old.get("claims"), list):
            sentence["claims"] = [
                {key: claim[key] for key in CLAIM_FIELDS if key in claim}
                for claim in old["claims"] if isinstance(claim, dict)
            ]
        sentence["carried_from"] = old.get("id")
        carried += 1
    return carried


def parse_args(argv: Sequence[str] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Split Markdown or text into a receipts/1 JSON skeleton."
    )
    parser.add_argument("input", help="Markdown or plain-text input file")
    parser.add_argument("-o", "--output", help="output JSON path (default: stdout)")
    parser.add_argument(
        "--previous",
        help="receipts.json from an earlier run: unchanged sentences keep their verdict, note, "
        "correction, checks and receipts (marked carried_from)",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] = None) -> int:
    args = parse_args(argv)
    try:
        with open(args.input, "r", encoding="utf-8", newline="") as handle:
            text = handle.read()
        document = split_document(text, args.input)
        if args.previous:
            with open(args.previous, "r", encoding="utf-8") as handle:
                previous = json.load(handle)
            if not isinstance(previous, dict) or not isinstance(previous.get("sentences"), list):
                raise ValueError("{} is not a receipts/1 document".format(args.previous))
            carried = carry_over(document, previous)
            print(
                "split.py: carried {} of {} sentences from {}; {} need checking".format(
                    carried, len(document["sentences"]), args.previous,
                    len(document["sentences"]) - carried,
                ),
                file=sys.stderr,
            )
        payload = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            with open(args.output, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(payload)
        else:
            sys.stdout.write(payload)
        return 0
    except (OSError, UnicodeError, ValueError) as error:
        print("split.py: {}".format(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
