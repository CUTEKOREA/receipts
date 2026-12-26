#!/usr/bin/env python3
"""Shared text, matching, fetching, and snapshot helpers for receipts."""

import hashlib
import http.client
import io
import ipaddress
import logging
import json
import os
import re
import socket
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any, Dict, Iterator, List, Optional, Tuple

import whatwg_encoding


USER_AGENT = "Mozilla/5.0 (compatible; receipts-skill/0.1; +https://github.com/)"
TIMEOUT_SECONDS = 20
MAX_BYTES = 5 * 1024 * 1024
MAX_PDF_BYTES = 25 * 1024 * 1024  # government reports are often larger than web pages
MIN_PDF_CHARS_PER_PAGE = 20  # below this the PDF has no usable text layer (a scan)
ACCEPTED_TYPES = {
    "text/html",
    "text/plain",
    "application/xhtml+xml",
    "application/json",
    "application/pdf",
    "text/csv",
}
ENV_RE = re.compile(r"\$\{([A-Z][A-Z0-9_]*)\}")
HTML_TYPES = {"text/html", "application/xhtml+xml"}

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
        "\u00ad": None,  # soft hyphen: invisible, PDF extractors emit it at line ends
    }
)


# A hyphen that ends a line ("co-\noperate"). PDF text breaks words this way, so the page
# also matches with the line break removed. The hyphen itself is dropped only between
# letters: "12-\n30" is a range and must never read as 1230.
_LINE_END_HYPHEN = re.compile(r"(?<=\w)-[ \t]*\r?\n\s*(?=\w)")


def _fold(value: str) -> str:
    return unicodedata.normalize("NFKC", value).translate(_QUOTE_TRANSLATION)


def _collapse(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def normalise(value: str) -> str:
    """Normalise text for exact, case-sensitive receipt matching."""
    return _collapse(_fold(value))


def _drop_between_letters(match: "re.Match[str]") -> str:
    text = match.string
    return "" if text[match.start() - 1].isalpha() and text[match.end()].isalpha() else "-"


def page_variants(page_text: str) -> Iterator[str]:
    """Normalised page text, plus line-end hyphen joins: dropped ("cooperate") and kept ("co-operate")."""
    folded = _fold(page_text)
    yield _collapse(folded)
    if _LINE_END_HYPHEN.search(folded):
        yield _collapse(_LINE_END_HYPHEN.sub("-", folded))
        yield _collapse(_LINE_END_HYPHEN.sub(_drop_between_letters, folded))
        # shortcut: a quote spanning one real and one broken line-end hyphen still fails;
        # try per-hyphen combinations if real PDFs need it.


MIN_QUOTE_WEIGHT = 20
# Hangul, kana and CJK ideographs (supplementary planes included) carry about two Latin letters
# each. Punctuation, CJK punctuation included, counts 1.
WIDE_RE = re.compile(
    "[\u1100-\u11ff\u3040-\u30ff\u3130-\u318f\u3400-\u4dbf\u4e00-\u9fff"
    "\uac00-\ud7af\uf900-\ufaff\U00020000-\U0003ffff]"
)


def quote_weight(normalised_quote: str) -> int:
    """Length for the minimum-quote rule: CJK characters count 2, everything else 1."""
    return len(normalised_quote) + len(WIDE_RE.findall(normalised_quote))


def match_quote(quote: str, page_text: str) -> str:
    """Return the verifier status for a quote against page text."""
    normalised_quote = normalise(quote)
    if quote_weight(normalised_quote) < MIN_QUOTE_WEIGHT:
        return "too_short"
    if any(normalised_quote in variant for variant in page_variants(page_text)):
        return "verified"
    return "not_found"


def match_quote_pdf_spacing(quote: str, page_text: str) -> bool:
    """PDF text layers drop or insert spaces ("sal es", "ofthe"); compare with all whitespace removed.

    Only for PDF sources and only after an exact match failed. Removing spaces cannot turn a different
    word sequence into a match, only a differently spaced copy of the same letters.
    """
    normalised_quote = normalise(quote)
    if quote_weight(normalised_quote) < MIN_QUOTE_WEIGHT:
        return False
    squeezed = _squeeze(normalised_quote)
    return any(squeezed in _squeeze(variant) for variant in page_variants(page_text))


def match_cited_quote(quote: str, page_text: str, pdf: bool = False) -> str:
    """Status of a quotation the text itself makes: too_short means the words are there but prove little.

    Unlike a receipt, a short quotation is still looked up, because its absence is evidence at any length.
    """
    wanted = normalise(quote)
    variants = list(page_variants(page_text))
    found = any(wanted in variant for variant in variants) or (
        pdf and any(_squeeze(wanted) in _squeeze(variant) for variant in variants)
    )
    if not found:
        return "not_found"
    return "verified" if quote_weight(wanted) >= MIN_QUOTE_WEIGHT else "too_short"


def _squeeze(text: str) -> str:
    # Drop spaces, except between two digits: "12 34" must not become the number 1234.
    return re.sub(r"(?<!\d)\s+|\s+(?!\d)", "", text)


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
    # Paywall/login hints seen in the raw response (markup, login redirect); see wall_signals().
    signals: List[str] = field(default_factory=list)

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
            "wall_signals": self.signals,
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


def pdf_to_text(body: bytes) -> Tuple[Optional[str], Optional[str]]:
    """Return (text, None) or (None, why not). pypdf is optional; without it PDFs fail."""
    try:
        from pypdf import PdfReader
        logging.getLogger("pypdf").setLevel(logging.ERROR)  # it warns on every damaged xref
    except ImportError:
        return None, "PDF text extraction needs pypdf: pip install pypdf"
    try:
        reader = PdfReader(io.BytesIO(body))
        if reader.is_encrypted and not reader.decrypt(""):
            return None, "encrypted PDF: needs a password to open"
        pages = [page.extract_text() or "" for page in reader.pages]
    except Exception as error:  # pypdf raises many types on malformed or encrypted files
        return None, "unreadable PDF ({})".format(error.__class__.__name__)
    text = "\n".join(pages).replace("\r\n", "\n").replace("\r", "\n")
    # Font-specific glyphs land in the private use area (U+F329 between words); read them as spaces.
    text = re.sub("[\ue000-\uf8ff]", " ", text)
    visible = len(re.sub(r"\s+", "", text))
    if visible < MIN_PDF_CHARS_PER_PAGE * max(len(pages), 1):
        return None, "PDF has no text layer (scanned image?): {} characters on {} pages".format(
            visible, len(pages)
        )
    return text, None


def fetch_url(url: str, timeout: int = TIMEOUT_SECONDS) -> FetchResult:
    """Fetch one URL. `${NAME}` in it is filled from the environment (API keys) and never written out."""
    names = ENV_RE.findall(url)
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        return _failure(url, "environment variable {} is not set".format(", ".join(missing)))
    if not names:
        return _fetch_url(url, timeout)
    secrets = {name: os.environ[name] for name in names}
    result = _fetch_url(
        ENV_RE.sub(lambda match: urllib.parse.quote(secrets[match.group(1)], safe=""), url), timeout
    )
    forms = []
    for name, secret in secrets.items():
        for form in {secret, urllib.parse.quote(secret, safe=""), urllib.parse.quote_plus(secret),
                     json.dumps(secret)[1:-1], secret.replace("/", "\\/"),
                     json.dumps(secret)[1:-1].replace("/", "\\/"),
                     json.dumps(secret, ensure_ascii=False)[1:-1],
                     # Gson and other HTML-safe JSON writers send = < > & ' as \u003d and so on
                     "".join("\\u{:04x}".format(ord(c)) if c in "=<>&'" else c
                             for c in json.dumps(secret)[1:-1])}:
            # case-insensitive so %2f and %2F both match; over-redacting a look-alike is harmless
            forms.append((re.compile(re.escape(form), re.IGNORECASE), "${" + name + "}", len(form)))
    forms.sort(key=lambda entry: -entry[2])  # longest first so a partial form never splits one

    def redact(value: Optional[str]) -> Optional[str]:
        # shortcut: a server that echoes the key in some other encoding (base64, hashed) is not caught;
        # use keys that only read public data.
        if value is None:
            return None
        for pattern, placeholder, _ in forms:
            value = pattern.sub(lambda _match: placeholder, value)
        return value

    result.url = url
    result.final_url = redact(result.final_url) or url
    result.detail = redact(result.detail)
    result.content_type = redact(result.content_type)
    result.text = redact(result.text) or ""
    result.signals = [redact(signal) or "" for signal in result.signals]
    return result


WAYBACK_SAVE = "https://web.archive.org/save/"
WAYBACK_COPY_RE = re.compile(r"^https://web\.archive\.org/web/\d{14}/")


def archive_url(url: str, timeout: int = 90) -> Tuple[Optional[str], Optional[str]]:
    """Ask the Wayback Machine to save `url` now. Returns (archived copy URL, None) or (None, why not).

    The URL leaves this machine for archive.org and the copy is public, so verify.py only calls this
    with --archive. URLs holding ${NAME} keys are never sent.
    """
    if ENV_RE.search(url):
        return None, "not archived: the URL takes an API key"
    request = urllib.request.Request(WAYBACK_SAVE + url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            final = response.geturl()
            location = response.headers.get("Content-Location") or ""
    except (urllib.error.URLError, OSError, ValueError) as error:
        return None, "archive.org did not save it ({})".format(getattr(error, "code", None) or error.__class__.__name__)
    for candidate in (final, urllib.parse.urljoin("https://web.archive.org", location)):
        if WAYBACK_COPY_RE.match(candidate):
            return candidate, None
    return None, "archive.org gave no copy address"


# SSRF guard. Receipt URLs come from text the agent read, so a hostile draft could point verify.py at
# cloud metadata (169.254.169.254) or an intranet admin page. Every hop (the first request and each
# redirect) checks the target host:
# - direct: the connection resolves the host once, refuses non-public addresses, and connects to the
#   vetted IP, so a second DNS answer cannot swap in an internal one between check and connect;
# - through an HTTP(S) proxy (http_proxy/https_proxy env): the target host is resolved and checked
#   before the request goes to the proxy, and the proxy itself (the user's own setting) is trusted.
# shortcut: behind a proxy the proxy resolves the host again, so DNS rebinding between our check and
# the proxy's lookup is not stopped (the IP cannot be pinned: the proxy needs the name for TLS and Host).
# A host this machine cannot resolve is passed to the proxy unchecked (split-horizon DNS behind
# corporate proxies). Fix both by fetching without a proxy.
ALLOW_PRIVATE_ENV = "RECEIPTS_ALLOW_PRIVATE_HOSTS"


def blocked_address(address: str) -> Optional[str]:
    """Why an IP address must not be fetched (loopback, private, link-local, reserved), or None."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return "not an IP address"
    embedded = _embedded_ipv4(ip)
    if embedded:
        # A transition address reaches the IPv4 inside it, so that IPv4 decides.
        kind, inner = embedded
        reason = blocked_address(str(inner))
        return "{} ({} of {})".format(reason, kind, inner) if reason else None
    for name, test in (("loopback", ip.is_loopback), ("link-local", ip.is_link_local),
                       ("unspecified", ip.is_unspecified), ("multicast", ip.is_multicast),
                       ("reserved", ip.is_reserved), ("private network", ip.is_private)):
        if test:
            return name
    return None if ip.is_global else "not a public address"


NAT64_NETWORKS = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("64:ff9b:1::/48"))


def _embedded_ipv4(ip: Any) -> Optional[Tuple[str, Any]]:
    """(kind, IPv4) for IPv4-mapped, NAT64, 6to4 and Teredo (client) addresses, else None."""
    if ip.version != 6:
        return None
    if ip.ipv4_mapped:
        return "IPv4-mapped", ip.ipv4_mapped
    if any(ip in network for network in NAT64_NETWORKS):
        return "NAT64", ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    if ip.sixtofour:
        return "6to4", ip.sixtofour
    if ip.teredo:
        return "Teredo", ip.teredo[1]
    return None


def check_host(host: Optional[str]) -> Optional[str]:
    """"blocked: …" when a host is or resolves to a non-public address; None when allowed or unresolvable."""
    if _guard_off() or not host:
        return None
    if _literal_block(host):
        return "blocked: {} ({})".format(host, _literal_block(host))
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError):
        return None
    for info in infos:
        reason = blocked_address(info[4][0])
        if reason:
            return "blocked: {} resolves to {} ({})".format(host, info[4][0], reason)
    return None


def _open_hop(handler: Any, guarded_class: Any, plain_class: Any, req: Any, kwargs: Any) -> Any:
    proxied = req.has_proxy() or bool(getattr(req, "_tunnel_host", None))
    if not proxied:
        return urllib.request.AbstractHTTPHandler.do_open(handler, guarded_class, req, **kwargs)
    reason = check_host(urllib.parse.urlsplit(req.full_url).hostname)
    if reason:
        raise urllib.error.URLError(reason)
    return urllib.request.AbstractHTTPHandler.do_open(handler, plain_class, req, **kwargs)


def _guard_off() -> bool:
    return os.environ.get(ALLOW_PRIVATE_ENV) == "1"


def _guarded_connection(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None, *args, **kwargs):
    host, port = address[0], address[1]
    if _guard_off():
        return socket.create_connection(address, timeout, source_address, *args, **kwargs)
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for info in infos:
        reason = blocked_address(info[4][0])
        if reason:
            raise OSError("blocked: {} resolves to {} ({})".format(host, info[4][0], reason))
    error: Optional[OSError] = None
    for info in infos:
        try:
            return socket.create_connection((info[4][0], port), timeout, source_address, *args, **kwargs)
        except OSError as failure:
            error = failure
    raise error or OSError("no address for {}".format(host))


class _GuardedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._create_connection = _guarded_connection


class _GuardedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._create_connection = _guarded_connection  # TLS still checks the certificate against the host name


class _GuardedHTTPHandler(urllib.request.HTTPHandler):
    def do_open(self, http_class: Any, req: Any, **kwargs: Any) -> Any:
        return _open_hop(self, _GuardedHTTPConnection, http.client.HTTPConnection, req, kwargs)


class _GuardedHTTPSHandler(urllib.request.HTTPSHandler):
    def do_open(self, http_class: Any, req: Any, **kwargs: Any) -> Any:
        return _open_hop(self, _GuardedHTTPSConnection, http.client.HTTPSConnection, req, kwargs)


class _GuardedRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        # urllib would follow a redirect to ftp://, which the guarded HTTP connections never see.
        parts = urllib.parse.urlsplit(newurl)
        if parts.scheme.lower() not in {"http", "https"}:
            raise urllib.error.URLError("blocked: redirect to unsupported scheme {}".format(parts.scheme or "?"))
        reason = None if _guard_off() else _literal_block(parts.hostname)
        if reason:
            raise urllib.error.URLError("blocked: redirect to {} ({})".format(parts.hostname, reason))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _literal_block(host: Optional[str]) -> Optional[str]:
    """Reason for a host written as an IP literal; host names are checked when connecting."""
    try:
        ipaddress.ip_address((host or "").split("%", 1)[0])
    except ValueError:
        return None
    return blocked_address(host or "")


_OPENER = urllib.request.build_opener(_GuardedHTTPHandler, _GuardedHTTPSHandler, _GuardedRedirectHandler)


def _fetch_url(url: str, timeout: int = TIMEOUT_SECONDS) -> FetchResult:
    """Fetch one URL without raising for ordinary network/content failures."""
    if urllib.parse.urlsplit(url).scheme.lower() not in {"http", "https"}:
        return _failure(url, "unsupported URL scheme")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            final_url = response.geturl()
            # WHATWG MIME parsing (first Content-Type header). Missing or unparseable is read as
            # text/plain, as before; charset parameters only count under the exact name "charset".
            mime = whatwg_encoding.parse_mime_type(response.headers.get("Content-Type"))
            content_type, parameters = mime if mime else ("text/plain", {})
            body = response.read(MAX_PDF_BYTES + 1)
            signals: List[str] = []
            is_pdf = content_type == "application/pdf" or (
                content_type == "application/octet-stream" and body.startswith(b"%PDF-")
            )
            if content_type not in ACCEPTED_TYPES and not is_pdf:
                return _failure(
                    url,
                    "unsupported content type: {}".format(content_type),
                    final_url=final_url,
                    content_type=content_type,
                )
            limit = MAX_PDF_BYTES if is_pdf else MAX_BYTES
            if len(body) > limit:
                return _failure(
                    url,
                    "response exceeds {} MB".format(limit // (1024 * 1024)),
                    final_url=final_url,
                    content_type=content_type,
                )
            if is_pdf:
                content_type = "application/pdf"  # octet-stream PDFs too, so matching knows
                text, why = pdf_to_text(body)
            else:
                # WHATWG order: BOM, then the HTTP charset, then <meta> in the first 1024 bytes,
                # then UTF-8. Bad bytes become U+FFFD; the declared encoding is never swapped.
                decoded, _, why = whatwg_encoding.decode(
                    body, parameters.get("charset"), content_type in HTML_TYPES
                )
                if decoded is None:
                    text = None
                elif content_type in HTML_TYPES:
                    text = html_to_text(decoded)
                    signals = wall_signals(decoded)
                    # Say what arrived: a PDF link answered with a tiny HTML page is a bot check.
                    why = "no readable text in the {} response ({} bytes): JS-only page or bot check".format(
                        content_type, len(body)
                    )
                else:
                    text = decoded.replace("\r\n", "\n").replace("\r", "\n")
                    why = "empty response"
            if not text:
                return _failure(url, why, final_url=final_url, content_type=content_type)
            return FetchResult(
                url=url,
                final_url=final_url,
                status="ok",
                content_type=content_type,
                fetched_at=utc_now(),
                text=text,
                detail=None,
                signals=signals + login_redirect(url, final_url),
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
    except (ValueError, OSError, http.client.HTTPException) as error:  # e.g. IncompleteRead on a broken chunk
        return _failure(url, str(error) or error.__class__.__name__)


# Long wall pages: strong signals settle it alone; weak ones need a wall phrase in the text too.
FREE_FALSE_RE = re.compile(
    r"""["']?isAccessibleForFree["']?\s*[:=]\s*["']?false"""
    r"""|itemprop=["']isAccessibleForFree["'][^>]*content=["']false"""
    r"""|content=["']false["'][^>]*itemprop=["']isAccessibleForFree""",
    re.IGNORECASE,
)
PASSWORD_RE = re.compile(r"""<input\b[^>]*\btype\s*=\s*["']?password""", re.IGNORECASE)
WALL_MARKUP_RE = re.compile(
    r"""\b(?:class|id)\s*=\s*["'][^"']*(?:paywall|regwall|subscriber-only|premium-wall|metered-wall)""",
    re.IGNORECASE,
)
LOGIN_PATH_RE = re.compile(r"/(?:log-?in|sign-?in|signin|sso|auth|session/new|subscribe|paywall)(?:[/.?]|$)")
STRONG_SIGNALS = ("isAccessibleForFree=false", "password field", "redirected to")
WALL_PHRASES = (
    "subscribe to continue", "subscribe to read", "to continue reading", "continue reading with",
    "already a subscriber", "already have an account", "log in to read", "sign in to read",
    "create a free account", "for subscribers only", "subscribers only", "this article is for subscribers",
    "unlock this article", "become a member to read",
    "구독자 전용", "유료 회원", "로그인 후 이용", "로그인하고", "로그인 후 계속",
    "会員限定", "ログインして", "有料会員", "订阅后阅读", "登录后阅读", "会员专享",
)
WALL_DENSITY = 1.0  # wall phrases per 1000 visible characters, with at least two, to call a long page a wall


def wall_signals(markup: str) -> List[str]:
    """Paywall or login hints in raw HTML; the text extractor drops the markup they live in."""
    found = []
    if FREE_FALSE_RE.search(markup):
        found.append("isAccessibleForFree=false")
    if PASSWORD_RE.search(markup):
        found.append("password field")
    if WALL_MARKUP_RE.search(markup):
        found.append("paywall markup")
    return found


def login_redirect(url: str, final_url: str) -> List[str]:
    """["redirected to a login page (…)"] when the fetch ended on a login or subscribe path it did not ask for."""
    asked = urllib.parse.urlsplit(url).path.lower()
    landed = urllib.parse.urlsplit(final_url or "").path.lower()
    if landed != asked and LOGIN_PATH_RE.search(landed) and not LOGIN_PATH_RE.search(asked):
        return ["redirected to a login page ({})".format(landed)]
    return []


BLOCK_MARKERS = (
    "captcha",
    "verify you are human",
    "are you a robot",
    "security check",
    "checking your browser",
    "just a moment",
    "enable javascript",
    "access denied",
    "request blocked",
    "sign in to continue",
    "log in to continue",
)
SHORT_PAGE_CHARS = 400


def _all_empty(value: Any) -> bool:
    """True when a JSON value holds no non-empty list (e.g. {"count": 0, "data": []})."""
    lists = []

    def walk(item: Any) -> None:
        if isinstance(item, list):
            lists.append(item)
            for child in item:
                walk(child)
        elif isinstance(item, dict):
            for child in item.values():
                walk(child)

    walk(value)
    return bool(lists) and not any(lists) or value in ({}, [])


def suspicion(result: FetchResult) -> Optional[str]:
    """Why an "ok" page may not be the source itself (bot check, login wall, empty result)."""
    if not result.ok:
        return None
    if result.content_type and "json" in result.content_type:
        try:
            return "JSON response with no results" if _all_empty(json.loads(result.text)) else None
        except ValueError:
            pass
    blocked = block_reason(result)
    if blocked:
        return blocked + "?"
    visible = len(re.sub(r"\s+", "", result.text))
    if visible < SHORT_PAGE_CHARS:
        return "short page ({} characters): may not be the source itself".format(visible)
    return None


def block_reason(result: FetchResult) -> Optional[str]:
    """Why an "ok" page looks like a bot check or login wall, not the source; None if it does not.

    Stricter than suspicion(): a short page counts only when it also names a block marker, so a
    short real page (a one-paragraph notice) is still read as the source. A page of any length counts
    when its markup says so (isAccessibleForFree=false, a password field, a redirect to a login path),
    when paywall markup comes with a wall phrase, or when wall phrases are dense (two or more, at least
    one per 1000 visible characters). A long article that mentions subscribing once is not a wall.
    """
    if not result.ok or (result.content_type and "json" in result.content_type):
        return None
    visible = len(re.sub(r"\s+", "", result.text))
    lowered = result.text.casefold()
    if visible < SHORT_PAGE_CHARS:
        marker = next((word for word in BLOCK_MARKERS if word in lowered), None)
        if marker:
            return "short page ({} characters) mentioning \"{}\": bot check or login page".format(visible, marker)
    strong = [signal for signal in result.signals if signal.startswith(STRONG_SIGNALS)]
    if strong:
        return "page marks itself as a paywall or login page: {}".format("; ".join(strong))
    hits = [phrase for phrase in WALL_PHRASES if phrase in lowered]
    count = sum(lowered.count(phrase) for phrase in hits)
    if hits and "paywall markup" in result.signals:
        return "paywall markup and \"{}\" in the text".format(hits[0])
    if count >= 2 and count * 1000 / max(visible, 1) >= WALL_DENSITY:
        return "{} paywall phrases in {} characters (\"{}\")".format(count, visible, "\", \"".join(hits))
    return None


def write_snapshot(result: FetchResult, sources: str) -> Tuple[str, str]:
    """Save a fetch. A failed fetch never replaces an earlier good snapshot of the same URL."""
    os.makedirs(sources, exist_ok=True)
    text_path, metadata_path = snapshot_paths(result.url, sources)
    if not result.ok and read_snapshot(result.url, sources).ok:
        return text_path, metadata_path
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
            signals=[str(item) for item in metadata.get("wall_signals") or []],
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return _failure(url, "offline: invalid snapshot")
