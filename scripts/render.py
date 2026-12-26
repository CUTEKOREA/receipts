#!/usr/bin/env python3
"""Render a verified receipts/1 file as self-contained HTML."""

import argparse
import html
import json
import os
import re
import sys
import urllib.parse
from collections import OrderedDict
from typing import Any, Dict, List, Sequence

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ui_text import UI_TEXT


MARKERS = {
    "supported": "✅",
    "unsupported": "⚠️",
    "contradicted": "❌",
    "unchecked": "⚠️",
    "not_a_claim": "",
}
FLAG_WORDS = {
    "fake_receipt": "the quoted words are not on the cited page",
    "cited_quote_missing": "the text quotes a source that does not contain those words",
    "unverifiable_receipt": "source could not be fetched or read (see the receipt)",
    "conflicting_receipts": "a verified receipt contradicts this sentence",
    "unchecked": "not checked",
    "math_mismatch": "the stated figure does not follow from the numbers in the text",
}
LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_UI: Dict[str, str] = {}  # page wording for the page being rendered; empty means English
_CHROME = ""  # ' lang="en"' on English page wording when the text is in another language


def _(text: str) -> str:
    return _UI.get(text, text)


def parse_args(argv: Sequence[str] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Render a receipts/1 JSON file as self-contained HTML."
    )
    parser.add_argument("receipts", help="receipts/1 JSON file")
    parser.add_argument("-o", "--output", help="output path (md and json default to stdout)")
    parser.add_argument("--title", help="override report title")
    parser.add_argument(
        "--format", choices=("html", "md", "json"), default="html",
        help="html page (default), md summary for a PR comment or chat, json summary for CI",
    )
    args = parser.parse_args(argv)
    if args.format == "html" and not args.output:
        parser.error("html needs -o OUTPUT")
    return args


def _safe_url(url: Any) -> bool:
    if not isinstance(url, str):
        return False
    try:
        parsed = urllib.parse.urlsplit(url)
        return parsed.scheme.lower() in {"http", "https"} and bool(parsed.netloc)
    except ValueError:
        return False


def _source(url: str) -> str:
    if _safe_url(url):
        return urllib.parse.urlsplit(url).netloc
    return url


# `**` may sit inside a word (**83%**는); `__` may not (user__quota__enabled stays as written).
EMPHASIS_RE = re.compile(
    r"\*\*(?=\S)(.+?)(?<=\S)\*\*|(?<!\w)__(?=\S)(.+?)(?<=\S)__(?!\w)|`([^`\n]+)`"
)


def _plain(value: str) -> str:
    """Drop Markdown emphasis and code marks, keep their text."""
    return EMPHASIS_RE.sub(lambda match: next(group for group in match.groups() if group), value)


def _visible(value: Any) -> str:
    """Text as a reader sees it: Markdown links and emphasis collapsed to their visible text."""
    return LINK_RE.sub(lambda match: match.group(1), _plain(str(value or "")))


def _sentence_text(value: Any, claims: Sequence[Dict[str, Any]] = ()) -> str:
    """Escaped visible text; each part-claim phrase is wrapped in a span coloured by its verdict."""
    visible = _visible(value)
    spans = []
    for claim in claims:
        phrase = _visible(claim.get("text"))
        start = visible.find(phrase) if phrase else -1
        end = start + len(phrase)
        if start >= 0 and not any(start < other_end and other_start < end for other_start, other_end, _ in spans):
            spans.append((start, end, str(claim.get("effective") or "unchecked")))
    parts = []
    cursor = 0
    for start, end, effective in sorted(spans):
        parts.append(html.escape(visible[cursor:start]))
        parts.append('<span class="part v-{}">{}</span>'.format(
            html.escape(effective, quote=True), html.escape(visible[start:end])))
        cursor = end
    parts.append(html.escape(visible[cursor:]))
    return "".join(parts)


def _claims(sentence: Dict[str, Any]) -> List[Dict[str, Any]]:
    claims = sentence.get("claims")
    return [claim for claim in claims if isinstance(claim, dict)] if isinstance(claims, list) else []


def partly_backed(sentence: Dict[str, Any]) -> bool:
    """A sentence that is not backed as a whole, with at least one part-claim that is."""
    return sentence.get("effective") != "supported" and any(
        claim.get("effective") == "supported" for claim in _claims(sentence)
    )


def _parts_line(sentence: Dict[str, Any]) -> str:
    claims = _claims(sentence)
    backed = sum(1 for claim in claims if claim.get("effective") == "supported")
    return _("partly backed: {} of {} parts have a verified receipt").format(backed, len(claims))


def _external_link(url: str, label: str) -> str:
    if _safe_url(url):
        return (
            '<a href="{}" rel="noopener noreferrer" target="_blank">{}</a>'.format(
                html.escape(url, quote=True), html.escape(label)
            )
        )
    return html.escape(label)


def _fragment_part(text: str) -> str:
    # Text-fragment syntax reserves "-", "," and "&"; quote() leaves "-" alone, so encode it by hand.
    return urllib.parse.quote(text, safe="").replace("-", "%2D")


def text_fragment_url(url: str, quote: str) -> str:
    """Link that opens the page scrolled to the quote (#:~:text=), or "" where browsers cannot do it."""
    words = quote.split()
    if not words or "${" in url or urllib.parse.urlsplit(url).path.lower().endswith(".pdf"):
        return ""
    if len(words) > 10:  # long quotes as start,end keep the link short and survive inner reflow
        directive = "{},{}".format(_fragment_part(" ".join(words[:5])), _fragment_part(" ".join(words[-5:])))
    else:
        directive = _fragment_part(" ".join(words))
    url = url.split(":~:", 1)[0]  # drop a text directive the source URL already carries
    joiner = ":~:text=" if "#" in url else "#:~:text="
    return url + joiner + directive


def _counts(sentences: List[Dict[str, Any]]) -> Dict[str, int]:
    result = {
        key: sum(1 for sentence in sentences if sentence.get("effective") == key)
        for key in MARKERS
    }
    result["sentences"] = len(sentences)
    result["claims"] = len(sentences) - result["not_a_claim"]
    return result


def _flag_text(sentence: Dict[str, Any]) -> str:
    messages = [
        _(FLAG_WORDS[flag])
        for flag in sentence.get("flags", [])
        if flag in FLAG_WORDS
    ]
    if not messages and sentence.get("effective") in {"unsupported", "unchecked"} and not partly_backed(sentence):
        messages.append(_("no verified receipt"))
    return "; ".join(messages)


def _data_text(receipt: Dict[str, Any]) -> str:
    spec = receipt.get("data") if isinstance(receipt.get("data"), dict) else {}
    steps = spec.get("path") if isinstance(spec.get("path"), list) else []
    path = " → ".join(
        json.dumps(step, ensure_ascii=False, default=str) if not isinstance(step, str) else step
        for step in steps
    )
    actual = receipt.get("actual")
    return _("Data: {} = {}{}").format(
        path or "?",
        actual if actual is not None else "?",
        "" if actual is not None and receipt.get("status") == "verified"
        else _(" (receipt says {})").format(spec.get("value")),
    )


def _claims_html(sentence: Dict[str, Any]) -> str:
    rows = []
    for claim in _claims(sentence):
        effective = str(claim.get("effective") or "unchecked")
        linked = [str(value) for value in claim.get("receipts", []) if isinstance(value, str)]
        rows.append(
            '<li class="claim v-{}">{} <span class="verdict-label">{}</span> — <q>{}</q>{}{}</li>'.format(
                html.escape(effective, quote=True),
                MARKERS.get(effective, "⚠️"),
                html.escape(_verdict_words(claim)),
                html.escape(_visible(claim.get("text"))),
                _(" · receipts {}").format(html.escape(", ".join(linked))) if linked else _(" · no receipt"),
                " · {}".format(html.escape(_plain(str(claim["note"])))) if claim.get("note") else "",
            )
        )
    if not rows:
        return ""
    return '<p class="cited-label">{}</p><ul class="claims">{}</ul>'.format(
        _("Parts of this sentence:"), "".join(rows))


def _receipt_html(receipt: Dict[str, Any]) -> str:
    url = str(receipt.get("url") or "")
    quote = html.escape(_data_text(receipt) if "data" in receipt else str(receipt.get("quote") or ""))
    status = receipt.get("status")
    fetched = str(receipt.get("fetched_at") or "")[:10]
    if status == "verified":
        stamp = _("found on page · fetched {}").format(fetched or _("unknown date"))
    elif status == "not_found":
        stamp = _("value differs or path not found") if "data" in receipt else _("NOT on page")
    else:
        detail = receipt.get("detail") or (
            _("quote is too short") if status == "too_short" else _("unknown error")
        )
        stamp = _("could not fetch: {}").format(detail)
        if str(detail).startswith("blocked: "):
            stamp = _("not the source page ({}); no evidence either way").format(str(detail)[9:])
    jump = ""
    if status == "verified" and "data" not in receipt:
        target = text_fragment_url(url, str(receipt.get("quote") or ""))
        if target:
            jump = " · " + _external_link(target, _("show on page"))
    copy = str(receipt.get("archive_url") or "")
    if copy.startswith("https://web.archive.org/web/"):
        jump += " · " + _external_link(copy, _("archived copy"))
    receipt_id = receipt.get("id")
    label = '<span class="rid">{}</span> '.format(html.escape(str(receipt_id))) if isinstance(receipt_id, str) else ""
    return (
        '<div class="receipt">'
        + label +
        "<blockquote>{}</blockquote>"
        '<div class="source">{} · <span class="stamp status-{}">{}</span>{}</div>'
        "</div>"
    ).format(
        quote,
        _external_link(url, _source(url)),
        html.escape(str(status or "unknown"), quote=True),
        html.escape(stamp),
        jump,
    )


def _cited_failure_html(check: Dict[str, Any]) -> str:
    url = str(check.get("url") or "")
    status = str(check.get("status") or "unknown")
    if status == "not_found":
        stamp = '<span class="stamp status-not_found">{}</span>'.format(_("NOT on the cited page"))
    elif status == "too_short":
        stamp = '<span class="stamp">{}</span>'.format(_("too short to check"))
    else:
        detail = str(check.get("detail") or status)
        stamp = '<span class="stamp">{}: {}</span>'.format(
            _("not the source page") if detail.startswith("blocked: ") else _("could not fetch"),
            html.escape(detail[9:] if detail.startswith("blocked: ") else detail))
    return (
        '<div class="cited-failure"><p class="cited-label">{}</p>'
        "<blockquote>{}</blockquote><p>{} · {}</p></div>"
    ).format(
        _("The text says this source says:"),
        html.escape(str(check.get("quote") or "")),
        _external_link(url, _source(url)),
        stamp,
    )


MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((?:[^)]+)\)")


LABELS = {
    "supported": "backed",
    "unsupported": "no receipt",
    "contradicted": "contradicted",
    "unchecked": "not checked",
    "not_a_claim": "not a claim",
}
VERDICT_WORDS = {
    "supported": "Backed by a verified receipt",
    "contradicted": "Contradicted by a verified receipt",
    "unsupported": "No verified receipt",
    "unchecked": "Not checked",
}


def _verdict_words(item: Dict[str, Any]) -> str:
    """Verdict of a sentence or part-claim in words."""
    if "conflicting_receipts" in item.get("flags", []):
        return _("Conflicting receipts")
    effective = str(item.get("effective") or "unchecked")
    return _(VERDICT_WORDS.get(effective, effective))


def _snippet(text: str, limit: int = 72) -> str:
    text = " ".join(MD_LINK_RE.sub(r"\1", _plain(text)).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _card_html(sentence: Dict[str, Any]) -> str:
    sentence_id = html.escape(str(sentence.get("id") or ""), quote=True)
    effective = sentence.get("effective", "unchecked")
    marker = MARKERS.get(effective, "⚠️")
    chunks = [
        '<details id="r-{}" class="receipt-card v-{}">'.format(
            sentence_id, html.escape(effective, quote=True)
        ),
        '<summary>{} <span class="sid">{}</span> <span class="vlabel"{}>{}</span> {}</summary>'.format(
            marker, sentence_id, _CHROME, html.escape(_(_label(sentence))), html.escape(_snippet(str(sentence.get("text") or "")))
        ),
        '<p class="verdict-word">{}</p>'.format(html.escape(
            _("Partly backed: some parts have a verified receipt, the whole sentence does not")
            if partly_backed(sentence) else _verdict_words(sentence))),
    ]
    note = sentence.get("note")
    if note:
        chunks.append('<p class="note">{}</p>'.format(html.escape(_plain(str(note)))))
    correction = sentence.get("correction")
    if correction:
        chunks.append(
            '<p class="correction"><strong>{}</strong> {}</p>'.format(
                _("Correction:"), html.escape(_plain(str(correction)))
            )
        )
    flags = _flag_text(sentence)
    if flags:
        chunks.append('<p class="flags">{}</p>'.format(html.escape(flags)))
    checks = sentence.get("cited_checks", [])
    # A quote found on one cited page is not "missing" from the others it was also tried against.
    found = {check.get("quote") for check in checks if check.get("status") == "verified"}
    for check in checks:
        if check.get("status") in ("verified", "too_short"):
            continue
        if check.get("status") == "not_found" and check.get("quote") in found:
            continue
        chunks.append(_cited_failure_html(check))
    for result in sentence.get("check_results", []):
        status = str(result.get("status") or "")
        if status == "invalid":
            outcome = _("could not check: {}").format(result.get("detail") or _("invalid"))
        else:
            outcome = _("text says {} · {}").format(result.get("stated"), _(status))
        chunks.append(
            '<div class="receipt"><p class="cited-label">{}</p>'
            '<p><code>{} = {}</code></p><p class="stamp status-{}">{}</p></div>'.format(
                _("Arithmetic:"),
                html.escape(str(result.get("expr") or "")),
                html.escape(str(result.get("computed") if result.get("computed") is not None else "?")),
                "not_found" if status == "mismatch" else ("verified" if status == "consistent" else "unknown"),
                html.escape(outcome),
            )
        )
    chunks.append(_claims_html(sentence))
    receipts = sentence.get("receipts", [])
    if receipts:
        chunks.append('<p class="cited-label">{}</p>'.format(_("Receipts:")))
    for receipt in receipts:
        chunks.append(_receipt_html(receipt))
    chunks.append("</details>")
    return "".join(chunks)


LANGUAGE_RE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8})*$")
HANGUL_RE = re.compile("[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]")
KANA_RE = re.compile("[\u3040-\u30ff]")
HAN_RE = re.compile("[\u3400-\u4dbf\u4e00-\u9fff]")


def page_language(document: Dict[str, Any]) -> str:
    """BCP 47 tag for <html lang>: the document's `language` field, else a guess from the sentences.

    shortcut: the guess only tells Korean, Japanese and Chinese from everything else (read as English)
    by script share; give `language` for any other language.
    """
    given = document.get("language")
    if isinstance(given, str) and LANGUAGE_RE.match(given.strip()):
        return given.strip()
    text = " ".join(_visible(sentence.get("text")) for sentence in document.get("sentences") or []
                    if isinstance(sentence, dict))
    hangul, kana, han = (len(pattern.findall(text)) for pattern in (HANGUL_RE, KANA_RE, HAN_RE))
    # A CJK character carries about two Latin letters (as in quote_weight), so it counts twice.
    weight = (sum(1 for character in text if character.isalpha()) + hangul + kana + han) or 1
    if 2 * hangul / weight >= 0.3:
        return "ko"
    if 2 * kana / weight >= 0.1:
        return "ja"
    if 2 * han / weight >= 0.3:
        return "zh"
    return "en"


def _attention(sentences: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Sentences a reader must look at: contradicted first, then no receipt, then unchecked."""
    return [
        sentence
        for effective in ("contradicted", "unsupported", "unchecked")
        for sentence in sentences
        if sentence.get("effective", "unchecked") == effective
    ]


def _reasons(sentence: Dict[str, Any]) -> List[str]:
    effective = sentence.get("effective", "unchecked")
    return [
        part
        for part in (
            _parts_line(sentence) if partly_backed(sentence) else "",
            _flag_text(sentence),
            _("Correction: {}").format(sentence["correction"])
            if effective == "contradicted" and sentence.get("correction")
            else "",
        )
        if part
    ]


def _label(sentence: Dict[str, Any]) -> str:
    effective = str(sentence.get("effective") or "unchecked")
    if partly_backed(sentence):
        return "partly backed"
    if effective == "unsupported" and "conflicting_receipts" in sentence.get("flags", []):
        return "conflicting receipts"
    return LABELS.get(effective, effective)


def _checked(document: Dict[str, Any]) -> List[Dict[str, Any]]:
    if not isinstance(document, dict) or document.get("schema") != "receipts/1":
        raise ValueError("wrong schema: expected receipts/1")
    sentences = document.get("sentences")
    if not isinstance(sentences, list):
        raise ValueError("sentences must be a list")
    return sentences


def summary_json(document: Dict[str, Any], title_override: str = None) -> Dict[str, Any]:
    """Machine summary for CI: counts, one row per sentence, and the sentences that need attention."""
    sentences = _checked(document)
    counts = _counts(sentences)
    counts["partly_backed"] = sum(1 for sentence in sentences if partly_backed(sentence))
    return {
        "schema": "receipts-summary/1",
        "title": title_override or document.get("input", {}).get("title") or "Receipts",
        "checked_at": document.get("checked_at"),
        "verified_with": document.get("verified_with"),
        "counts": counts,
        "receipts": {key: (document.get("summary") or {}).get(key)
                     for key in ("receipts", "verified", "not_found", "fetch_failed")},
        "sentences": [
            {"id": sentence.get("id"), "effective": sentence.get("effective", "unchecked"),
             "label": _label(sentence), "flags": sentence.get("flags", [])}
            for sentence in sentences
        ],
        "problems": [
            {"id": sentence.get("id"), "effective": sentence.get("effective", "unchecked"),
             "label": _label(sentence), "text": _visible(sentence.get("text")),
             "reasons": [_plain(part) for part in _reasons(sentence)]}
            for sentence in _attention(sentences)
        ],
    }


def _md_cell(text: str) -> str:
    return " ".join(text.split()).replace("\\", "\\\\").replace("|", "\\|")


def summary_markdown(document: Dict[str, Any], title_override: str = None) -> str:
    """Short Markdown for a PR comment or a chat message: totals, every sentence, then the problems."""
    data = summary_json(document, title_override)
    counts = data["counts"]
    lines = [
        "### {}".format(_md_cell(str(data["title"]))),
        "",
        "{claims} claims · ✅ {supported} backed · ⚠️ {no_receipt} no receipt · ❌ {contradicted} contradicted".format(
            no_receipt=counts["unsupported"] + counts["unchecked"], **counts)
        + (" · {} partly backed".format(counts["partly_backed"]) if counts["partly_backed"] else "")
        + " · checked {}".format(data["checked_at"] or "not checked")
        + (" (offline snapshots)" if data["verified_with"] == "offline-snapshots" else ""),
        "",
        "| | id | verdict | sentence |",
        "|---|---|---|---|",
    ]
    sentences = _checked(document)
    for sentence, row in zip(sentences, data["sentences"]):
        lines.append("| {} | {} | {} | {} |".format(
            MARKERS.get(row["effective"], "⚠️") or "·", _md_cell(str(row["id"])), row["label"],
            _md_cell(_snippet(str(sentence.get("text") or ""), 100))))
    if data["problems"]:
        lines += ["", "**Needs attention**", ""]
        for problem in data["problems"]:
            lines.append("- {} **{}** {} — {}{}".format(
                MARKERS.get(problem["effective"], "⚠️"), _md_cell(str(problem["id"])), problem["label"],
                _md_cell(_snippet(problem["text"], 160)),
                "".join(" — " + _md_cell(reason) for reason in problem["reasons"])))
    return "\n".join(lines)


TRADITIONAL_ZH = ("zh-hant", "zh-tw", "zh-hk", "zh-mo")


def ui_language(language: str) -> str:
    """Language of the page wording: ko, ja, zh (Simplified) when the text is in one, else en."""
    lowered = language.lower()
    primary = lowered.split("-", 1)[0]
    if primary not in UI_TEXT or lowered.startswith(TRADITIONAL_ZH):
        return "en"  # shortcut: no Traditional Chinese wording yet; add a zh-Hant table to ui_text.py
    return primary


def render_document(document: Dict[str, Any], title_override: str = None) -> str:
    global _UI, _CHROME
    sentences = _checked(document)
    language = page_language(document)
    ui = ui_language(language)
    _UI = UI_TEXT.get(ui, {})
    _CHROME = "" if ui == language.lower().split("-", 1)[0] else ' lang="en"'
    try:
        return _render_page(document, sentences, language, title_override)
    finally:
        _UI, _CHROME = {}, ""


def _render_page(document: Dict[str, Any], sentences: List[Dict[str, Any]], language: str,
                 title_override: str = None) -> str:
    title = title_override or document.get("input", {}).get("title") or "Receipts"
    checked_at = document.get("checked_at") or _("not checked")
    counts = _counts(sentences)
    counts["no_receipt"] = counts["unsupported"] + counts["unchecked"]
    verdict_line = _(
        "{claims} claims · {supported} backed · {no_receipt} no receipt · {contradicted} contradicted"
    ).format(**counts)

    attention = _attention(sentences)
    paragraphs: "OrderedDict[Any, List[Dict[str, Any]]]" = OrderedDict()
    for sentence in sentences:
        paragraphs.setdefault(sentence.get("para", 0), []).append(sentence)

    css = """
:root {
  color-scheme: light dark;
  --bg: #fbfbf8; --text: #20231f; --muted: #656b64; --card: #ffffff;
  --line: #d9ddd7; --green: #277347; --green-bg: rgba(39,115,71,.12);
  --amber: #956600; --amber-bg: rgba(183,126,0,.15);
  --red: #a63b34; --red-bg: rgba(166,59,52,.13);
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #171a17; --text: #e8ebe6; --muted: #abb2aa; --card: #202420;
    --line: #3b433b; --green: #77cc96; --green-bg: rgba(86,180,120,.16);
    --amber: #e2bc60; --amber-bg: rgba(226,188,96,.15);
    --red: #ee8b83; --red-bg: rgba(238,139,131,.15);
  }
}
* { box-sizing: border-box; }
html { font-size: 16px; scroll-behavior: smooth; }
body {
  margin: 0; background: var(--bg); color: var(--text);
  font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  line-height: 1.65;
}
main, header, footer { width: min(70ch, calc(100% - 2rem)); margin-inline: auto; }
header { padding: 3rem 0 1.5rem; }
h1 { margin: 0; font-weight: 600; font-size: clamp(1.75rem, 6vw, 2.75rem); line-height: 1.15; }
.checked, .summary, .source, footer { color: var(--muted); }
.checked { margin: .5rem 0 0; }
.summary { margin: 1.25rem 0 .5rem; }
.bar { display: flex; height: .5rem; overflow: hidden; border-radius: 999px; background: var(--line); }
.bar span { min-width: 0; }
.bar .supported { background: var(--green); }
.bar .unsupported { background: var(--amber); }
.bar .contradicted { background: var(--red); }
.legend { display: flex; flex-wrap: wrap; gap: .25rem 1rem; margin: .75rem 0 0; font-size: 1rem; }
.attention { margin: 1.5rem 0 0; padding: 1rem 1rem 1rem 2rem; border: 1px solid var(--line); border-radius: .75rem; }
.attention h2 { margin: 0 0 .5rem; font-size: 1rem; }
.attention li + li { margin-top: .5rem; }
a { color: inherit; }
.attention a { text-decoration-color: var(--muted); text-underline-offset: .15em; }
.document { padding: 1rem 0 3rem; }
.paragraph { margin: 1.5rem 0; }
.sentence { text-decoration: none; border-radius: .25rem; padding: .08em .12em; }
.sentence.v-supported { background: var(--green-bg); }
.sentence.v-unsupported, .sentence.v-unchecked { background: var(--amber-bg); text-decoration: underline wavy; text-decoration-color: var(--amber); text-underline-offset: .2em; }
.sentence.v-contradicted { background: var(--red-bg); text-decoration: underline wavy; text-decoration-color: var(--red); text-underline-offset: .2em; }
.part.v-supported { background: var(--green-bg); box-shadow: inset 0 -2px 0 var(--green); }
.part.v-contradicted { box-shadow: inset 0 -2px 0 var(--red); }
.claims q { font-weight: 600; }
.claims q::before, .claims q::after { content: none; }
.claims { margin: 0; padding-left: 1.25rem; }
.claims li + li { margin-top: .35rem; }
.claim.v-supported .verdict-label { color: var(--green); }
.claim.v-contradicted .verdict-label { color: var(--red); }
.claim.v-unsupported .verdict-label, .claim.v-unchecked .verdict-label { color: var(--amber); }
.rid { color: var(--muted); font-size: .9em; font-variant-numeric: tabular-nums; }
.sentence:hover, .sentence:focus-visible { outline: 2px solid var(--line); }
main, header, footer, blockquote, .attention, summary { overflow-wrap: anywhere; }
.vlabel { font-size: .85em; font-weight: 600; margin-right: .3em; }
.receipt-card.v-supported > summary .vlabel { color: var(--green); }
.receipt-card.v-contradicted > summary .vlabel { color: var(--red); }
.receipt-card.v-unsupported > summary .vlabel, .receipt-card.v-unchecked > summary .vlabel { color: var(--amber); }
.sid { color: var(--muted); font-weight: 500; font-variant-numeric: tabular-nums; margin-right: .2em; }
.verdict-word { margin: .5rem 0 0; font-weight: 600; }
.receipt-card.v-supported .verdict-word { color: var(--green); }
.receipt-card.v-contradicted .verdict-word { color: var(--red); }
.receipt-card.v-unsupported .verdict-word, .receipt-card.v-unchecked .verdict-word { color: var(--amber); }
summary { font-weight: 500; }
.marker { font-size: .78em; margin-left: .14em; }
.cards { display: grid; gap: .75rem; margin-top: .75rem; }
.receipt-card { border: 1px solid var(--line); border-radius: .75rem; background: var(--card); padding: .75rem .75rem; scroll-margin-top: 1rem; }
.receipt-card[open] { padding-bottom: 1rem; }
summary { cursor: pointer; }
.note, .correction, .flags { margin: .75rem 0; }
.flags { color: var(--muted); }
.receipt, .cited-failure { border-top: 1px solid var(--line); margin-top: 1rem; padding-top: 1rem; }
blockquote { margin: 0 0 .5rem; padding-left: .75rem; border-left: .25rem solid var(--line); }
.stamp { font-weight: 600; }
.cited-label { margin: 1rem 0 .5rem; color: var(--muted); font-size: 1rem; }
.status-verified { color: var(--green); }
.status-not_found { color: var(--red); }
footer { border-top: 1px solid var(--line); padding: 1.5rem 0 2.5rem; font-size: 1rem; }
footer p { margin: .25rem 0; }
@media (max-width: 480px) {
  header { padding-top: 2rem; }
  .attention { padding-left: 1.5rem; }
  .receipt-card { padding-inline: .75rem; }
}
"""

    output = [
        "<!doctype html>",
        '<html lang="{}"><head><meta charset="utf-8">'.format(html.escape(language, quote=True)),
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>{}</title><style>{}</style></head><body>".format(
            html.escape(str(title)), css
        ),
        "<header><h1>{}</h1>".format(html.escape(str(title))),
        '<p class="checked"{}>{}</p>'.format(_CHROME, html.escape(_("Checked {}").format(checked_at))),
        '<p class="summary"{}>{}</p>'.format(_CHROME, html.escape(verdict_line)),
        (
            '<p class="attention"{}>{}</p>'.format(_CHROME, html.escape(_(
                "Offline check: quotes were matched against saved snapshots, not re-fetched pages. "
                "Re-run verify.py without --offline before trusting ✅.")))
            if document.get("verified_with") == "offline-snapshots"
            else ""
        ),
        '<div class="bar" aria-label="{}">'.format(html.escape(verdict_line, quote=True)),
    ]
    denominator = counts["claims"] or 1
    for name, count_key in (
        ("supported", "supported"),
        ("unsupported", "no_receipt"),
        ("contradicted", "contradicted"),
    ):
        width = 100 * counts[count_key] / denominator
        output.append(
            '<span class="{}" style="width:{:.4f}%"></span>'.format(name, width)
        )
    output.extend(
        [
            "</div>",
            '<div class="legend"{}><span>{}</span><span>{}</span><span>{}</span></div>'.format(
                _CHROME, _("✅ backed by a verified receipt"), _("⚠️ no verified receipt"),
                _("❌ contradicted by a verified receipt")),
        ]
    )
    if attention:
        output.append('<section class="attention"><h2{}>{}</h2><ol>'.format(_CHROME, _("Needs attention")))
        for sentence in attention:
            sentence_id = html.escape(str(sentence.get("id") or ""), quote=True)
            effective = sentence.get("effective", "unchecked")
            reasons = _reasons(sentence)
            output.append(
                '<li><a href="#r-{}">{} <span class="vlabel"{}>{}</span> {}</a>{}</li>'.format(
                    sentence_id,
                    MARKERS.get(effective, "⚠️"),
                    _CHROME,
                    html.escape(_(_label(sentence))),
                    _sentence_text(sentence.get("text")),
                    "".join(" — " + html.escape(_plain(part)) for part in reasons),
                )
            )
        output.append("</ol></section>")
    output.append("</header><main><article class=\"document\">")
    for paragraph_sentences in paragraphs.values():
        output.append('<section class="paragraph"><p>')
        for index, sentence in enumerate(paragraph_sentences):
            sentence_id = html.escape(str(sentence.get("id") or ""), quote=True)
            effective = sentence.get("effective", "unchecked")
            marker = MARKERS.get(effective, "⚠️")
            if index:
                output.append(" ")
            label = html.escape(_(_label(sentence)), quote=True)
            output.append(
                '<a id="s-{}" href="#r-{}" class="sentence v-{}">{}'
                '<span class="marker" role="img" aria-label="{}" title="{}">{}</span></a>'.format(
                    sentence_id,
                    sentence_id,
                    html.escape(effective, quote=True),
                    _sentence_text(sentence.get("text"), _claims(sentence)),
                    label,
                    label,
                    marker,
                )
            )
        output.append('</p><div class="cards">')
        for sentence in paragraph_sentences:
            if sentence.get("effective", "unchecked") == "not_a_claim":
                sentence_id = html.escape(str(sentence.get("id") or ""), quote=True)
                output.append('<span id="r-{}"></span>'.format(sentence_id))
            else:
                output.append(_card_html(sentence))
        output.append("</div></section>")
    output.extend(
        [
            "</article></main>",
            "<footer{}><p>{}</p><p>{}</p></footer>".format(_CHROME, _("Made with receipts"), html.escape(_(
                "A receipt proves the quoted words were on the page when it was fetched; "
                "whether they back the sentence is the checker's judgement."))),
            """<script>
document.addEventListener("click", function (event) {
  var link = event.target.closest("a.sentence");
  if (!link) return;
  var target = document.querySelector(link.getAttribute("href"));
  if (!target) return;
  if (target.tagName === "DETAILS") target.open = true;
  event.preventDefault();
  target.scrollIntoView({behavior: "smooth", block: "start"});
  history.replaceState(null, "", link.getAttribute("href"));
});
(function () {
  var target = location.hash && document.getElementById(location.hash.slice(1));
  if (target && target.tagName === "DETAILS") { target.open = true; target.scrollIntoView({block: "start"}); }
})();
</script></body></html>""",
        ]
    )
    return "".join(output)


def main(argv: Sequence[str] = None) -> int:
    args = parse_args(argv)
    try:
        with open(args.receipts, "r", encoding="utf-8") as handle:
            document = json.load(handle)
        if args.format == "json":
            rendered = json.dumps(summary_json(document, args.title), ensure_ascii=False, indent=2)
        elif args.format == "md":
            rendered = summary_markdown(document, args.title)
        else:
            rendered = render_document(document, args.title)
        if not args.output:
            sys.stdout.write(rendered + "\n")
            return 0
        directory = os.path.dirname(os.path.abspath(args.output))
        os.makedirs(directory, exist_ok=True)
        with open(args.output, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(rendered)
            handle.write("\n")
        return 0
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as error:
        print("render.py: {}".format(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
