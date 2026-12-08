#!/usr/bin/env python3
"""Shared text, matching, fetching, and snapshot helpers for receipts."""

import codecs
import hashlib
import json
import os
import re
import socket
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any, Dict, Optional, Tuple


USER_AGENT = "Mozilla/5.0 (compatible; receipts-skill/0.1; +https://github.com/)"
TIMEOUT_SECONDS = 20
MAX_BYTES = 5 * 1024 * 1024
ACCEPTED_TYPES = {
    "text/html",
    "text/plain",
    "application/xhtml+xml",
    "application/json",
}

_QUOTE_TRANSLATION = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201a": "'",
        "\u201b": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u201f": '"',
        "\u2010": "-",
        "\u2011": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2015": "-",
        "\u2212": "-",
        "\u00a0": " ",
        "\u2009": " ",
        "\u202f": " ",
    }
)


def normalise(value: str) -> str:
    """Normalise text for exact, case-sensitive receipt matching."""
    value = unicodedata.normalize("NFKC", value)
    value = value.translate(_QUOTE_TRANSLATION)
    return re.sub(r"\s+", " ", value).strip()


def match_quote(quote: str, page_text: str) -> str:
    """Return the verifier status for a quote against page text."""
    normalised_quote = normalise(quote)
    if len(normalised_quote) < 20:
        return "too_short"
    if normalised_quote in normalise(page_text):
        return "verified"
    return "not_found"


class _TextExtractor(HTMLParser):
    DROP_TAGS = {"script", "style", "noscript", "svg", "template", "head"}
    BLOCK_TAGS = {
        "p",
        "div",
        "li",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "br",
        "tr",
        "td",
        "th",
        "section",
        "article",
        "blockquote",
        "pre",
        "dt",
        "dd",
        "figcaption",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.drop_depth = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        tag = tag.lower()
        if self.drop_depth:
            if tag in self.DROP_TAGS:
                self.drop_depth += 1
            return
        if tag in self.DROP_TAGS:
            self.drop_depth = 1
        elif tag == "br":
            self.parts.append("\n")

    def handle_startendtag(self, tag: str, attrs: Any) -> None:
        if not self.drop_depth and tag.lower() == "br":
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self.drop_depth:
            if tag in self.DROP_TAGS:
                self.drop_depth -= 1
            return
        if tag in self.BLOCK_TAGS and tag != "br":
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.drop_depth:
            self.parts.append(data)


def html_to_text(source: str) -> str:
    """Extract deterministic line-oriented text from HTML."""
    parser = _TextExtractor()
    parser.feed(source)
    parser.close()
    raw = "".join(parser.parts)
    lines = []
    for line in raw.splitlines():
        collapsed = re.sub(r"[^\S\r\n]+", " ", line).strip()
        if collapsed:
            lines.append(collapsed)
    return "\n".join(lines)


def snapshot_name(url: str) -> str:
    return hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]


def snapshot_paths(url: str, sources: str) -> Tuple[str, str]:
    stem = snapshot_name(url)
    return (
        os.path.join(sources, stem + ".txt"),
        os.path.join(sources, stem + ".json"),
    )


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass
class FetchResult:
    url: str
    final_url: str
    status: str
    content_type: Optional[str]
    fetched_at: str
    text: str
    detail: Optional[str]

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    def metadata(self) -> Dict[str, Any]:
        return {
            "url": self.url,
            "final_url": self.final_url,
            "status": self.status,
            "content_type": self.content_type,
            "fetched_at": self.fetched_at,
            "sha256": hashlib.sha256(self.text.encode("utf-8")).hexdigest(),
            "detail": self.detail,
        }


def _failure(
    url: str,
    detail: str,
    *,
    final_url: Optional[str] = None,
    content_type: Optional[str] = None,
) -> FetchResult:
    return FetchResult(
        url=url,
        final_url=final_url or url,
        status="fetch_failed",
        content_type=content_type,
        fetched_at=utc_now(),
        text="",
        detail=detail,
    )


class _MetaCharset(HTMLParser):
    """First charset declared by a <meta> tag, read from parsed attributes."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.charset: Optional[str] = None

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag != "meta" or self.charset:
            return
        values: Dict[str, str] = {}
        for name, value in attrs:
            values.setdefault(name.lower(), value or "")  # HTML keeps the first duplicate
        if values.get("charset"):
            self.charset = values["charset"].strip()
        elif values.get("http-equiv", "").lower() == "content-type":
            match = re.search(r"charset\s*=\s*[\"']?([^\s;\"']+)", values.get("content", ""), re.I)
            if match:
                self.charset = match.group(1)


def _meta_charset(body: bytes) -> Optional[str]:
    parser = _MetaCharset()
    parser.feed(body[:4096].decode("ascii", errors="replace"))
    return parser.charset


# Stateless text encodings only. Escape codecs (unicode_escape) and stateful ones
# (iso-2022-*, utf-7, hz) can make bytes vanish or change, so an absent quote could match.
_SAFE_CODEC_RE = re.compile(
    r"(ascii|latin_1|utf_8|utf_16(_[lb]e)?|utf_32(_[lb]e)?|cp\d+|iso8859_\d+|mac_\w+|koi8_\w+"
    r"|kz1048|ptcp154|tis_620|euc_\w+|shift_jis\w*|gb2312|gbk|gb18030|big5\w*|johab)"
)


def _safe_charset(label: Optional[str]) -> Optional[str]:
    try:
        return label if label and _SAFE_CODEC_RE.fullmatch(codecs.lookup(label).name.replace("-", "_")) else None
    except LookupError:
        return None


def fetch_url(url: str, timeout: int = TIMEOUT_SECONDS) -> FetchResult:
    """Fetch one URL without raising for ordinary network/content failures."""
    if urllib.parse.urlsplit(url).scheme.lower() not in {"http", "https"}:
        return _failure(url, "unsupported URL scheme")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            final_url = response.geturl()
            content_type = response.headers.get_content_type().lower()
            if content_type not in ACCEPTED_TYPES:
                return _failure(
                    url,
                    "unsupported content type: {}".format(content_type),
                    final_url=final_url,
                    content_type=content_type,
                )
            body = response.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                return _failure(
                    url,
                    "response exceeds 5 MB",
                    final_url=final_url,
                    content_type=content_type,
                )
            charset = _safe_charset(response.headers.get_content_charset())
            if not charset and content_type in {"text/html", "application/xhtml+xml"}:
                charset = _safe_charset(_meta_charset(body))
            charset = charset or "utf-8"
            # Stay with the declared charset: switching to UTF-8 on one bad byte would re-read the whole page.
            decoded = body.decode(charset, errors="replace")
            if content_type in {"text/html", "application/xhtml+xml"}:
                text = html_to_text(decoded)
                if not text:
                    return _failure(
                        url,
                        "no extractable text (possibly JS-only)",
                        final_url=final_url,
                        content_type=content_type,
                    )
            else:
                text = decoded.replace("\r\n", "\n").replace("\r", "\n")
            return FetchResult(
                url=url,
                final_url=final_url,
                status="ok",
                content_type=content_type,
                fetched_at=utc_now(),
                text=text,
                detail=None,
            )
    except urllib.error.HTTPError as error:
        try:
            return _failure(url, "HTTP {}".format(error.code), final_url=error.geturl())
        finally:
            error.close()
    except (urllib.error.URLError, TimeoutError, socket.timeout) as error:
        reason = getattr(error, "reason", error)
        if isinstance(reason, socket.timeout):
            detail = "timeout"
        else:
            detail = str(reason) or error.__class__.__name__
        return _failure(url, detail)
    except (ValueError, OSError) as error:
        return _failure(url, str(error) or error.__class__.__name__)


def write_snapshot(result: FetchResult, sources: str) -> Tuple[str, str]:
    os.makedirs(sources, exist_ok=True)
    text_path, metadata_path = snapshot_paths(result.url, sources)
    with open(text_path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(result.text)
    with open(metadata_path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(result.metadata(), handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    return text_path, metadata_path


def read_snapshot(url: str, sources: str) -> FetchResult:
    text_path, metadata_path = snapshot_paths(url, sources)
    if not os.path.isfile(text_path) or not os.path.isfile(metadata_path):
        return _failure(url, "offline: no snapshot")
    try:
        with open(metadata_path, "r", encoding="utf-8") as handle:
            metadata = json.load(handle)
        with open(text_path, "r", encoding="utf-8") as handle:
            text = handle.read()
        if metadata.get("url") != url:
            return _failure(url, "offline: invalid snapshot")
        return FetchResult(
            url=url,
            final_url=metadata.get("final_url") or url,
            status=metadata.get("status", "fetch_failed"),
            content_type=metadata.get("content_type"),
            fetched_at=metadata.get("fetched_at") or utc_now(),
            text=text,
            detail=metadata.get("detail"),
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return _failure(url, "offline: invalid snapshot")
