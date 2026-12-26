#!/usr/bin/env python3
"""Verify receipt quotes against freshly fetched or offline snapshots."""

import argparse
import json
import os
import sys
import urllib.parse
from typing import Any, Dict, List, Sequence, Tuple

sys.path.insert(0, os.path.dirname(__file__))

from arith import numbers_in, run_checks
from data_receipt import check as check_data
from render import partly_backed
from receipts_lib import (
    archive_url,
    ENV_RE,
    block_reason,
    match_cited_quote,
    match_quote_pdf_spacing,
    FetchResult,
    fetch_url,
    match_quote,
    read_snapshot,
    snapshot_paths,
    utc_now,
    write_snapshot,
)


VERDICTS = {"supported", "unsupported", "contradicted", "not_a_claim"}
STANCES = {"supports", "contradicts"}
CLAIM_VERDICTS = {"supported", "unsupported", "contradicted"}


class InputError(Exception):
    pass


def parse_args(argv: Sequence[str] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch sources and verify quotes in a receipts/1 file."
    )
    parser.add_argument("receipts", help="receipts/1 JSON file")
    parser.add_argument("--sources", required=True, help="snapshot directory")
    parser.add_argument(
        "--offline", action="store_true", help="use snapshots without network access"
    )
    parser.add_argument(
        "--archive",
        action="store_true",
        help="also save each verified source to the Wayback Machine (sends the URLs to archive.org; "
        "the copies are public) and record archive_url",
    )
    parser.add_argument("-o", "--output", help="output path (default: rewrite RECEIPTS)")
    return parser.parse_args(argv)


def _validate(document: Any) -> List[Dict[str, Any]]:
    if not isinstance(document, dict):
        raise InputError("top level must be an object")
    if document.get("schema") != "receipts/1":
        raise InputError("wrong schema: expected receipts/1")
    sentences = document.get("sentences")
    if not isinstance(sentences, list):
        raise InputError("sentences must be a list")
    for index, sentence in enumerate(sentences, 1):
        if not isinstance(sentence, dict):
            raise InputError("sentence {} must be an object".format(index))
        sentence_id = sentence.get("id") or "sentence {}".format(index)
        verdict = sentence.get("verdict")
        if verdict is not None and verdict not in VERDICTS:
            raise InputError("{}: unknown verdict {!r}".format(sentence_id, verdict))
        if verdict == "contradicted" and not sentence.get("correction"):
            raise InputError("{}: contradicted requires correction".format(sentence_id))
        receipts = sentence.get("receipts", [])
        if not isinstance(receipts, list):
            raise InputError("{}: receipts must be a list".format(sentence_id))
        for receipt_index, receipt in enumerate(receipts, 1):
            if not isinstance(receipt, dict):
                raise InputError(
                    "{} receipt {} must be an object".format(sentence_id, receipt_index)
                )
            stance = receipt.get("stance")
            if stance not in STANCES:
                raise InputError(
                    "{} receipt {}: unknown stance {!r}".format(
                        sentence_id, receipt_index, stance
                    )
                )
            if not isinstance(receipt.get("url"), str) or not receipt["url"]:
                raise InputError("{} receipt {}: missing url".format(sentence_id, receipt_index))
            has_quote = isinstance(receipt.get("quote"), str) and bool(receipt["quote"])
            has_data = "data" in receipt
            if has_quote == has_data:
                raise InputError(
                    "{} receipt {}: needs exactly one of quote or data".format(
                        sentence_id, receipt_index
                    )
                )
        _validate_claims(sentence, sentence_id)
        cited = sentence.get("cited", [])
        inline_quotes = sentence.get("inline_quotes", [])
        if not isinstance(cited, list) or not isinstance(inline_quotes, list):
            raise InputError(
                "{}: cited and inline_quotes must be lists".format(sentence_id)
            )
        for citation in cited:
            if not isinstance(citation, dict) or not isinstance(
                citation.get("url"), str
            ):
                raise InputError("{}: invalid cited entry".format(sentence_id))
        if not all(isinstance(quote, str) for quote in inline_quotes):
            raise InputError("{}: invalid inline quote".format(sentence_id))
        checks = sentence.get("checks", [])
        if not isinstance(checks, list) or not all(isinstance(entry, dict) for entry in checks):
            raise InputError("{}: checks must be a list of objects".format(sentence_id))
    return sentences


def _validate_claims(sentence: Dict[str, Any], sentence_id: str) -> None:
    """Optional part-claims: a phrase of the sentence, the receipt ids behind it, and its verdict."""
    ids = [receipt.get("id") for receipt in sentence.get("receipts", []) if "id" in receipt]
    if not all(isinstance(value, str) and value for value in ids) or len(ids) != len(set(ids)):
        raise InputError("{}: receipt ids must be unique non-empty strings".format(sentence_id))
    claims = sentence.get("claims")
    if claims is None:
        return
    if not isinstance(claims, list):
        raise InputError("{}: claims must be a list".format(sentence_id))
    for index, claim in enumerate(claims, 1):
        where = "{} claim {}".format(sentence_id, index)
        if not isinstance(claim, dict):
            raise InputError("{} must be an object".format(where))
        phrase = claim.get("text")
        if not isinstance(phrase, str) or not phrase.strip() or phrase not in str(sentence.get("text") or ""):
            raise InputError("{}: text must be a phrase copied from the sentence".format(where))
        if claim.get("verdict") not in CLAIM_VERDICTS:
            raise InputError("{}: unknown verdict {!r}".format(where, claim.get("verdict")))
        linked = claim.get("receipts", [])
        if not isinstance(linked, list) or any(value not in ids for value in linked):
            raise InputError("{}: receipts must list ids of this sentence's receipts".format(where))


def _all_urls(sentences: List[Dict[str, Any]]) -> List[str]:
    seen = set()
    urls = []
    for sentence in sentences:
        for receipt in sentence.get("receipts", []):
            url = receipt["url"]
            if url not in seen:
                seen.add(url)
                urls.append(url)
        for citation in sentence.get("cited", []):
            url = citation["url"]
            if url not in seen:
                seen.add(url)
                urls.append(url)
    return urls


def _from_text(url: str, sentences: List[Dict[str, Any]]) -> bool:
    """True when the checked text names this URL's host, however the rest of the link is written."""
    try:
        host = urllib.parse.urlsplit(url).hostname
    except ValueError:
        host = None
    return not host or any(
        host in urllib.parse.unquote(part).lower()
        for sentence in sentences
        for part in [str(sentence.get("text") or "")] + [citation["url"] for citation in sentence.get("cited", [])]
    )


def _snapshot_relative(url: str, sources: str, destination: str) -> str:
    text_path, _ = snapshot_paths(url, sources)
    destination_dir = os.path.dirname(os.path.abspath(destination))
    return os.path.relpath(os.path.abspath(text_path), destination_dir)


def _effective(sentence: Dict[str, Any]) -> Tuple[str, List[str]]:
    """Effective verdict and flags of a sentence, or of a claim given its linked receipts."""
    verdict = sentence.get("verdict")
    receipts = sentence.get("receipts", [])
    flags = []
    if verdict is None:
        effective = "unchecked"
        flags.append("unchecked")
    elif verdict == "unsupported":
        effective = "unsupported"
    elif verdict == "not_a_claim":
        effective = "not_a_claim"
    else:
        required_stance = "supports" if verdict == "supported" else "contradicts"
        qualifying = any(
            receipt.get("status") == "verified"
            and receipt.get("stance") == required_stance
            for receipt in receipts
        )
        if qualifying:
            effective = verdict
        else:
            effective = "unsupported"
    failed = [receipt.get("status") for receipt in receipts if receipt.get("status") != "verified"]
    if failed and effective == "supported":
        # Each receipt carries a part of the claim, so one that failed leaves a part unbacked.
        effective = "unsupported"
    conflicting = verdict == "supported" and any(
        receipt.get("status") == "verified" and receipt.get("stance") == "contradicts" for receipt in receipts
    )
    if failed or (verdict in ("supported", "contradicted") and effective == "unsupported" and not conflicting):
        flags.append("fake_receipt" if "not_found" in failed else "unverifiable_receipt")
    if conflicting:
        # A verified counter-quote has to be resolved by the agent, not outvoted.
        effective = "unsupported"
        flags.append("conflicting_receipts")
    return effective, flags


def verify_document(
    document: Dict[str, Any],
    sources: str,
    destination: str,
    offline: bool = False,
    archive: bool = False,
) -> Tuple[Dict[str, Any], List[str], bool]:
    sentences = _validate(document)
    results: Dict[str, FetchResult] = {}
    for url in _all_urls(sentences):
        if offline:
            result = read_snapshot(url, sources)
        elif ENV_RE.search(url) and _from_text(url, sentences):
            # An author could plant ${SECRET} in a link; only URLs the agent wrote get keys filled in.
            result = FetchResult(url, url, "fetch_failed", None, utc_now(), "",
                                 "not fetched: ${NAME} is never filled for a host named in the text")
        else:
            result = fetch_url(url)
        if not offline:
            write_snapshot(result, sources)
        results[url] = result

    problem_lines = []
    exit_problem = False
    for sentence in sentences:
        sentence_id = sentence.get("id", "?")
        receipts = sentence.get("receipts", [])
        for index, receipt in enumerate(receipts, 1):
            result = results[receipt["url"]]
            data_detail = None
            if not result.ok:
                status = "fetch_failed"
            elif "data" in receipt:
                status, receipt["actual"], data_detail = check_data(result.text, receipt["data"])
            else:
                status = match_quote(receipt["quote"], result.text)
                if (status == "not_found" and result.content_type == "application/pdf"
                        and match_quote_pdf_spacing(receipt["quote"], result.text)):
                    status = "verified"
                    data_detail = "matched ignoring spaces (PDF text layer)"
            blocked = block_reason(result) if status == "not_found" else None
            if blocked:
                # A login wall or bot check served with HTTP 200 is not the source: no evidence either way.
                status, data_detail = "fetch_failed", "blocked: " + blocked
            receipt["status"] = status
            receipt["snapshot"] = _snapshot_relative(
                receipt["url"], sources, destination
            )
            receipt["fetched_at"] = result.fetched_at
            receipt["detail"] = data_detail if blocked or status != "fetch_failed" else result.detail
            if status != "verified":
                suffix = ""
                if receipt["detail"]:
                    suffix = " ({})".format(receipt["detail"])
                problem_lines.append(
                    "{} receipt {}: {} — {}{}".format(
                        sentence_id, index, status, receipt["url"], suffix
                    )
                )
                # Any receipt that did not verify needs another pass (Step 4), so the run fails.
                exit_problem = True

        cited_checks = []
        cited_missing = False
        cited_unverified = False
        citations = sentence.get("cited", [])
        inline_quotes = sentence.get("inline_quotes", [])
        for quote in inline_quotes:
            quote_checks = []
            for citation in citations:
                result = results[citation["url"]]
                # Text often puts a sentence's final punctuation inside the quote marks
                # ("…Flying Circus.") while the source has it outside; ignore it.
                status = (
                    match_cited_quote(quote.rstrip(" .,;:!?。"), result.text, result.content_type == "application/pdf")
                    if result.ok
                    else "fetch_failed"
                )
                blocked = block_reason(result) if status == "not_found" else None
                if blocked:
                    status = "fetch_failed"
                row = {
                    "url": citation["url"],
                    "quote": quote,
                    "status": status,
                }
                if status == "fetch_failed":
                    row["detail"] = "blocked: " + blocked if blocked else result.detail
                cited_checks.append(row)
                quote_checks.append(status)
            if quote_checks and all(status == "not_found" for status in quote_checks):
                cited_missing = True
            elif "fetch_failed" in quote_checks and "verified" not in quote_checks:
                # Matched on no page and at least one did not open: not proven either way. too_short proves too little.
                cited_unverified = True
        sentence["cited_checks"] = cited_checks
        effective, flags = _effective(sentence)
        if cited_missing:
            flags.append("cited_quote_missing")
            if effective == "supported":
                effective = "unsupported"
            problem_lines.append(
                "{} cited_quote_missing — quoted words absent from all cited pages".format(
                    sentence_id
                )
            )
            exit_problem = True
        if cited_unverified:
            if "unverifiable_receipt" not in flags:
                flags.append("unverifiable_receipt")
            if effective == "supported":
                effective = "unsupported"
            problem_lines.append(
                "{} cited quote unverified — on no cited page that opened, and a cited page could not be fetched".format(
                    sentence_id
                )
            )
            exit_problem = True
        if "conflicting_receipts" in flags:
            problem_lines.append(
                "{} conflicting_receipts — verdict is supported but a contradicts receipt verified".format(sentence_id)
            )
        sentence["effective"] = effective
        sentence["flags"] = flags
        # Part-claims: the same table per phrase, over its linked receipts only.
        by_id = {receipt["id"]: receipt for receipt in receipts if "id" in receipt}
        for claim in sentence.get("claims") or []:
            claim["effective"], claim["flags"] = _effective(
                {"verdict": claim["verdict"],
                 "receipts": [by_id[value] for value in claim.get("receipts", [])]}
            )
        if sentence["effective"] == "supported" and any(
            claim["effective"] != "supported" for claim in sentence.get("claims") or []
        ):
            # A sentence is backed only when every part it lists is.
            sentence["effective"] = "unsupported"

    # Arithmetic: operands may come from any sentence of the text or any verified quote.
    known_numbers = set()
    for sentence in sentences:
        known_numbers |= numbers_in(str(sentence.get("text") or ""))
        for receipt in sentence.get("receipts", []):
            if receipt.get("status") == "verified":
                known_numbers |= numbers_in(receipt.get("quote") or str(receipt.get("actual") or ""))
    check_counts = {"consistent": 0, "mismatch": 0, "invalid": 0}
    for sentence in sentences:
        results = run_checks(sentence, known_numbers)
        if results is None:
            sentence.pop("check_results", None)
            continue
        sentence["check_results"] = results
        sentence_id = sentence.get("id", "?")
        for index, result in enumerate(results, 1):
            check_counts[result["status"]] += 1
            if result["status"] == "invalid":
                problem_lines.append("{} check {}: invalid — {}".format(sentence_id, index, result["detail"]))
                exit_problem = True
            elif result["status"] == "mismatch":
                problem_lines.append(
                    "{} check {}: math_mismatch — {} = {}, text says {}".format(
                        sentence_id, index, result["expr"], result["computed"], result["stated"]
                    )
                )
                exit_problem = True
        if any(result["status"] == "mismatch" for result in results):
            # The sentence contradicts its own numbers, whatever the sources say.
            sentence["effective"] = "contradicted"
            sentence["flags"].append("math_mismatch")

    if archive and not offline:
        # Each verified source once, so the page as checked stays readable after it changes.
        copies: Dict[str, Tuple[Any, Any]] = {}
        for sentence in sentences:
            for receipt in sentence.get("receipts", []):
                if receipt.get("status") != "verified":
                    continue
                if receipt["url"] not in copies:
                    copies[receipt["url"]] = archive_url(receipt["url"])
                receipt["archive_url"], receipt["archive_detail"] = copies[receipt["url"]]
        failed = sum(1 for copy, _ in copies.values() if copy is None)
        if failed:
            problem_lines.append("archive: {} of {} sources not archived (see archive_detail)".format(
                failed, len(copies)))

    effective_counts = {
        name: sum(1 for sentence in sentences if sentence["effective"] == name)
        for name in (
            "supported",
            "unsupported",
            "contradicted",
            "not_a_claim",
            "unchecked",
        )
    }
    # Exit 0 means nothing is left open; a page with ⚠️ sentences can still be rendered on exit 1.
    for name in ("unchecked", "unsupported"):
        if effective_counts[name]:
            exit_problem = True
            problem_lines.append("{}: {}".format(name, ", ".join(
                str(sentence.get("id", "?")) for sentence in sentences if sentence["effective"] == name)))
    all_receipts = [
        receipt
        for sentence in sentences
        for receipt in sentence.get("receipts", [])
    ]
    document["verified_with"] = "offline-snapshots" if offline else "live-fetch"
    document["summary"] = {
        "sentences": len(sentences),
        "claims": len(sentences) - effective_counts["not_a_claim"],
        **effective_counts,
        "receipts": len(all_receipts),
        "verified": sum(
            1 for receipt in all_receipts if receipt["status"] == "verified"
        ),
        "not_found": sum(
            1 for receipt in all_receipts if receipt["status"] == "not_found"
        ),
        "fetch_failed": sum(
            1 for receipt in all_receipts if receipt["status"] == "fetch_failed"
        ),
        "partly_backed": sum(1 for sentence in sentences if partly_backed(sentence)),
        "checks": check_counts,
    }
    return document, problem_lines, exit_problem


def _write_json(path: str, document: Dict[str, Any]) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(document, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.replace(temporary, path)


def main(argv: Sequence[str] = None) -> int:
    args = parse_args(argv)
    destination = args.output or args.receipts
    try:
        with open(args.receipts, "r", encoding="utf-8") as handle:
            document = json.load(handle)
        document, problems, exit_problem = verify_document(
            document, args.sources, destination, args.offline, args.archive
        )
        _write_json(destination, document)
    except (OSError, UnicodeError, json.JSONDecodeError, InputError) as error:
        print("verify.py: {}".format(error), file=sys.stderr)
        return 2

    for problem in problems:
        print(problem)
    summary = document["summary"]
    print(
        "Summary: {sentences} sentences, {claims} claims, {supported} supported, "
        "{unsupported} unsupported, {contradicted} contradicted, "
        "{unchecked} unchecked; {verified}/{receipts} receipts verified".format(
            **summary
        )
    )
    return 1 if exit_problem else 0


if __name__ == "__main__":
    sys.exit(main())
