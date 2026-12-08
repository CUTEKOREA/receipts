#!/usr/bin/env python3
"""Character encoding of fetched bytes, following the WHATWG Encoding and HTML standards.

Order: byte order mark, then the HTTP Content-Type charset, then (HTML only) the
<meta> prescan of the first 1024 bytes, then UTF-8. Labels come from the vendored
whatwg/encodings.json. Legacy encodings decode with the standard's own decoder
algorithms over the vendored whatwg/indexes.json, not Python's codecs: Python's tables
differ from the standard (ten single-byte tables, and e.g. Big5 0xA1E3).
"""

import bisect
import codecs
import json
import os
from typing import Callable, Dict, List, Optional, Tuple

_DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "whatwg")
_WHITESPACE = b"\t\n\x0c\r "
_STR_WHITESPACE = "\t\n\x0c\r "

with open(os.path.join(_DATA, "encodings.json"), "r", encoding="utf-8") as _handle:
    _GROUPS = json.load(_handle)
with open(os.path.join(_DATA, "indexes.json"), "r", encoding="utf-8") as _handle:
    _INDEXES = json.load(_handle)

LABELS: Dict[str, str] = {
    label: encoding["name"]
    for group in _GROUPS
    for encoding in group["encodings"]
    for label in encoding["labels"]
}

# UTF-8 and UTF-16 use Python's codecs: both replace each ill-formed sequence with U+FFFD and
# never drop or reinterpret valid code units. shortcut: the number of U+FFFD for one bad
# sequence may differ from the standard, which cannot change whether a real quote matches.
_PYTHON_CODECS = {"UTF-8": "utf-8", "UTF-16BE": "utf-16-be", "UTF-16LE": "utf-16-le"}

# Not decoded: "replacement" turns the whole document into one U+FFFD, and ISO-2022-JP
# is a stateful escape encoding where bytes change meaning. Either could make a quote
# appear or vanish, so the fetch fails instead.
UNSUPPORTED = {
    "replacement": "declared encoding maps to the WHATWG replacement encoding",
    "ISO-2022-JP": "ISO-2022-JP (stateful escape encoding) is not decoded",
}


def _charmap(name: str) -> str:
    if name == "x-user-defined":
        high = [chr(0xF780 + byte) for byte in range(128)]
    else:
        index = _INDEXES["iso-8859-8" if name == "ISO-8859-8-I" else name.lower()]
        high = ["￾" if point is None else chr(point) for point in index]
    return "".join(chr(byte) for byte in range(128)) + "".join(high)


_CHARMAPS = {
    encoding["name"]: _charmap(encoding["name"])
    for group in _GROUPS
    for encoding in group["encodings"]
    if group["heading"] == "Legacy single-byte encodings" or encoding["name"] == "x-user-defined"
}


_HTTP_WHITESPACE = "\t\n\r "
_TOKEN = set("!#$%&'*+-.^_`|~0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")


def _quoted_string_ok(value: str) -> bool:
    return all(c == "\t" or "\x20" <= c <= "\x7e" or "\x80" <= c <= "\xff" for c in value)


def parse_mime_type(header: Optional[str]) -> Optional[Tuple[str, Dict[str, str]]]:
    """WHATWG MIME Sniffing "parse a MIME type": (lowercase essence, parameters) or None.

    Unlike email.message, a parameter named "charset*" stays "charset*", and the first
    "charset" wins over later duplicates.
    """
    if header is None:
        return None
    text = header.strip(_HTTP_WHITESPACE)
    slash = text.find("/")
    if slash <= 0 or not set(text[:slash]) <= _TOKEN:
        return None
    end = text.find(";", slash)
    end = len(text) if end < 0 else end
    subtype = text[slash + 1 : end].rstrip(_HTTP_WHITESPACE)
    if not subtype or not set(subtype) <= _TOKEN:
        return None
    essence = (text[:slash] + "/" + subtype).lower()
    parameters: Dict[str, str] = {}
    pos = end
    while pos < len(text):
        pos += 1  # past ";"
        while pos < len(text) and text[pos] in _HTTP_WHITESPACE:
            pos += 1
        start = pos
        while pos < len(text) and text[pos] not in ";=":
            pos += 1
        name = _ascii_lower(text[start:pos])  # ASCII only: U+212A must not become "k"
        if pos < len(text):
            if text[pos] == ";":
                continue
            pos += 1  # past "="
        if pos >= len(text):
            break
        if text[pos] == '"':
            value, pos = _http_quoted_string(text, pos)
            while pos < len(text) and text[pos] != ";":
                pos += 1
        else:
            start = pos
            while pos < len(text) and text[pos] != ";":
                pos += 1
            value = text[start:pos].rstrip(_HTTP_WHITESPACE)
            if not value:
                continue
        if name and set(name) <= _TOKEN and _quoted_string_ok(value) and name not in parameters:
            parameters[name] = value
    return essence, parameters


def _http_quoted_string(text: str, pos: int) -> Tuple[str, int]:
    """Fetch "collect an HTTP quoted string" with extract-value true; pos is at the opening quote."""
    value = []
    pos += 1
    while True:
        start = pos
        while pos < len(text) and text[pos] not in '"\\':
            pos += 1
        value.append(text[start:pos])
        if pos >= len(text):
            break
        quote_or_backslash = text[pos]
        pos += 1
        if quote_or_backslash == "\\":
            if pos >= len(text):
                value.append("\\")
                break
            value.append(text[pos])
            pos += 1
        else:
            break
    return "".join(value), pos


def _ascii_lower(value: str) -> str:
    return "".join(chr(ord(c) + 0x20) if "A" <= c <= "Z" else c for c in value)


def get_encoding(label: Optional[str]) -> Optional[str]:
    """WHATWG "get an encoding": trim ASCII whitespace, lowercase ASCII, look up."""
    if label is None:
        return None
    trimmed = label.strip(_STR_WHITESPACE)
    return LABELS.get(_ascii_lower(trimmed))


def bom_sniff(body: bytes) -> Tuple[Optional[str], int]:
    if body.startswith(b"\xef\xbb\xbf"):
        return "UTF-8", 3
    if body.startswith(b"\xfe\xff"):
        return "UTF-16BE", 2
    if body.startswith(b"\xff\xfe"):
        return "UTF-16LE", 2
    return None, 0


class _OutOfBytes(Exception):
    """The prescan ran past its 1024 bytes; the spec then falls back to get an XML encoding."""


class _Bytes:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def __getitem__(self, pos: int) -> int:
        if pos >= len(self.data):
            raise _OutOfBytes
        return self.data[pos]

    def startswith(self, prefix: bytes, pos: int) -> bool:
        return self.data.startswith(prefix, pos)

    def find(self, needle: bytes, pos: int) -> int:
        found = self.data.find(needle, pos)
        if found < 0:
            raise _OutOfBytes
        return found


def _lower(byte: int) -> int:
    return byte + 0x20 if 0x41 <= byte <= 0x5A else byte


def _is_alpha(byte: int) -> bool:
    return 0x41 <= byte <= 0x5A or 0x61 <= byte <= 0x7A


def _get_attribute(data: _Bytes, pos: int) -> Tuple[Optional[Tuple[str, str]], int]:
    """HTML "get an attribute and its value" (prescan)."""
    while data[pos] in _WHITESPACE + b"/":
        pos += 1
    if data[pos] == 0x3E:
        return None, pos
    name = bytearray()
    value = bytearray()
    while True:
        byte = data[pos]
        if byte == 0x3D and name:
            pos += 1
            break
        if byte in _WHITESPACE:
            while data[pos] in _WHITESPACE:
                pos += 1
            if data[pos] != 0x3D:
                return (name.decode("latin-1"), ""), pos
            pos += 1
            break
        if byte in b"/>":
            return (name.decode("latin-1"), ""), pos
        name.append(_lower(byte))
        pos += 1
    while data[pos] in _WHITESPACE:
        pos += 1
    byte = data[pos]
    if byte in b"\"'":
        while True:
            pos += 1
            if data[pos] == byte:
                return (name.decode("latin-1"), value.decode("latin-1")), pos + 1
            value.append(_lower(data[pos]))
    if byte == 0x3E:
        return (name.decode("latin-1"), ""), pos
    value.append(_lower(byte))
    pos += 1
    while True:
        if data[pos] in _WHITESPACE or data[pos] == 0x3E:
            return (name.decode("latin-1"), value.decode("latin-1")), pos
        value.append(_lower(data[pos]))
        pos += 1


def _encoding_from_content(content: str) -> Optional[str]:
    """HTML "algorithm for extracting a character encoding from a meta element"."""
    pos = 0
    lowered = "".join(c.lower() if "A" <= c <= "Z" else c for c in content)
    while True:
        found = lowered.find("charset", pos)
        if found < 0:
            return None
        pos = found + 7
        while pos < len(content) and content[pos] in _STR_WHITESPACE:
            pos += 1
        if pos >= len(content) or content[pos] != "=":
            continue
        pos += 1
        while pos < len(content) and content[pos] in _STR_WHITESPACE:
            pos += 1
        if pos >= len(content):
            return None
        if content[pos] in "\"'":
            close = content.find(content[pos], pos + 1)
            return get_encoding(content[pos + 1 : close]) if close >= 0 else None
        stop = pos
        while stop < len(content) and content[stop] not in _STR_WHITESPACE + ";":
            stop += 1
        return get_encoding(content[pos:stop])


def _xml_encoding(data: bytes) -> Optional[str]:
    """HTML "get an XML encoding"."""
    if not data.startswith(b"<?xml"):
        return None
    declaration_end = data.find(b">")
    if declaration_end < 0:
        return None
    pos = data.find(b"encoding", 0, declaration_end)
    if pos < 0:
        return None
    pos += 8
    while pos < len(data) and data[pos] <= 0x20:
        pos += 1
    if pos >= len(data) or data[pos] != 0x3D:
        return None
    pos += 1
    while pos < len(data) and data[pos] <= 0x20:
        pos += 1
    if pos >= len(data) or data[pos] not in b"\"'":
        return None
    close = data.find(data[pos : pos + 1], pos + 1)
    if close < 0:
        return None
    potential = data[pos + 1 : close]
    if any(byte <= 0x20 for byte in potential):
        return None
    found = get_encoding(potential.decode("latin-1"))
    return "UTF-8" if found in ("UTF-16BE", "UTF-16LE") else found


_FAILURE = "failure"


def prescan(body: bytes) -> Optional[str]:
    """HTML "prescan a byte stream to determine its encoding", end condition 1024 bytes."""
    raw = body[:1024]
    try:
        return _prescan(_Bytes(raw))
    except _OutOfBytes:
        return _xml_encoding(raw)


def _prescan(data: _Bytes) -> Optional[str]:
    if data.startswith(b"<\x00?\x00x\x00", 0):
        return "UTF-16LE"
    if data.startswith(b"\x00<\x00?\x00x", 0):
        return "UTF-16BE"
    pos = 0
    while True:
        if data.startswith(b"<!--", pos):
            pos = data.find(b"-->", pos + 2) + 2  # the dashes may be those of "<!--"
        elif (
            data.data[pos : pos + 5].lower() == b"<meta"
            and data[pos + 5] in _WHITESPACE + b"/"
        ):
            pos += 5
            seen = set()
            got_pragma = False
            need_pragma: Optional[bool] = None
            charset: Optional[str] = None  # null; _FAILURE once a charset value was unrecognised
            while True:
                attribute, pos = _get_attribute(data, pos)
                if attribute is None:
                    break
                name, value = attribute
                if name in seen:
                    continue
                seen.add(name)
                if name == "http-equiv":
                    if value == "content-type":
                        got_pragma = True
                elif name == "content":
                    found = _encoding_from_content(value)
                    if found and charset is None:
                        charset = found
                        need_pragma = True
                elif name == "charset":
                    charset = get_encoding(value) or _FAILURE
                    need_pragma = False
            if need_pragma is not None and (got_pragma or not need_pragma) and charset not in (None, _FAILURE):
                if charset in ("UTF-16BE", "UTF-16LE"):
                    return "UTF-8"
                if charset == "x-user-defined":
                    return "windows-1252"
                return charset
        elif data[pos] == 0x3C and (
            _is_alpha(data[pos + 1]) or data[pos + 1] == 0x2F and _is_alpha(data[pos + 2])
        ):
            while data[pos] not in _WHITESPACE + b">":
                pos += 1
            while True:
                attribute, pos = _get_attribute(data, pos)
                if attribute is None:
                    break
        elif data.startswith(b"<!", pos) or data.startswith(b"</", pos) or data.startswith(b"<?", pos):
            pos = data.find(b">", pos + 1)
        pos += 1
        data[pos]  # running out of bytes ends the prescan


_FFFD = "\ufffd"


def _index(name: str, pointer: Optional[int]) -> Optional[int]:
    """Encoding "index code point": null for a missing pointer."""
    table = _INDEXES[name]
    return table[pointer] if pointer is not None and 0 <= pointer < len(table) else None


_RANGES = _INDEXES["gb18030-ranges"]
_RANGE_POINTERS = [pointer for pointer, _ in _RANGES]


def _gb18030_ranges(pointer: int) -> Optional[int]:
    if 39419 < pointer < 189000 or pointer > 1237575:
        return None
    if pointer == 7457:
        return 0xE7C7
    offset, code_point = _RANGES[bisect.bisect_right(_RANGE_POINTERS, pointer) - 1]
    return code_point + pointer - offset


def _two_byte(
    data: bytes,
    out: List[str],
    i: int,
    lookup: Callable[[int, int], Optional[str]],
) -> int:
    """Shared tail of the lead/trail decoders: emit, or error and restore an ASCII trail byte."""
    if i + 1 >= len(data):
        out.append(_FFFD)  # end of queue after a lead byte
        return len(data)
    found = lookup(data[i], data[i + 1])
    if found is not None:
        out.append(found)
        return i + 2
    out.append(_FFFD)
    return i + 1 if data[i + 1] < 0x80 else i + 2


def _chr(code_point: Optional[int]) -> Optional[str]:
    return None if code_point is None else chr(code_point)


def _decode_gb18030(data: bytes) -> str:
    out: List[str] = []
    i, end = 0, len(data)
    while i < end:
        byte = data[i]
        if byte < 0x80:
            out.append(chr(byte))
            i += 1
        elif byte == 0x80:
            out.append("\u20ac")
            i += 1
        elif byte == 0xFF:
            out.append(_FFFD)
            i += 1
        elif i + 1 < end and 0x30 <= data[i + 1] <= 0x39:
            if i + 2 >= end:
                out.append(_FFFD)
                break
            if not 0x81 <= data[i + 2] <= 0xFE:
                out.append(_FFFD)  # restore second and third
                i += 1
                continue
            if i + 3 >= end:
                out.append(_FFFD)
                break
            if not 0x30 <= data[i + 3] <= 0x39:
                out.append(_FFFD)  # restore second, third and fourth
                i += 1
                continue
            pointer = (
                (byte - 0x81) * 12600 + (data[i + 1] - 0x30) * 1260 + (data[i + 2] - 0x81) * 10 + data[i + 3] - 0x30
            )
            out.append(_chr(_gb18030_ranges(pointer)) or _FFFD)
            i += 4
        else:
            def lookup(lead: int, trail: int) -> Optional[str]:
                if 0x40 <= trail <= 0x7E or 0x80 <= trail <= 0xFE:
                    return _chr(_index("gb18030", (lead - 0x81) * 190 + trail - (0x40 if trail < 0x7F else 0x41)))
                return None

            i = _two_byte(data, out, i, lookup)
    return "".join(out)


_BIG5_PAIRS = {1133: "\u00ca\u0304", 1135: "\u00ca\u030c", 1164: "\u00ea\u0304", 1166: "\u00ea\u030c"}


def _big5_lookup(lead: int, trail: int) -> Optional[str]:
    if not (0x40 <= trail <= 0x7E or 0xA1 <= trail <= 0xFE):
        return None
    pointer = (lead - 0x81) * 157 + trail - (0x40 if trail < 0x7F else 0x62)
    return _BIG5_PAIRS.get(pointer) or _chr(_index("big5", pointer))


def _shift_jis_lookup(lead: int, trail: int) -> Optional[str]:
    if not (0x40 <= trail <= 0x7E or 0x80 <= trail <= 0xFC):
        return None
    pointer = (lead - (0x81 if lead < 0xA0 else 0xC1)) * 188 + trail - (0x40 if trail < 0x7F else 0x41)
    if 8836 <= pointer <= 10715:
        return chr(0xE000 - 8836 + pointer)  # Windows EUDC
    return _chr(_index("jis0208", pointer))


def _euc_kr_lookup(lead: int, trail: int) -> Optional[str]:
    return _chr(_index("euc-kr", (lead - 0x81) * 190 + trail - 0x41)) if 0x41 <= trail <= 0xFE else None


def _lead_trail(is_lead: Callable[[int], bool], lookup: Callable[[int, int], Optional[str]], single: Callable[[int], Optional[str]]):
    def decode_bytes(data: bytes) -> str:
        out: List[str] = []
        i = 0
        while i < len(data):
            byte = data[i]
            found = single(byte)
            if found is not None:
                out.append(found)
                i += 1
            elif is_lead(byte):
                i = _two_byte(data, out, i, lookup)
            else:
                out.append(_FFFD)
                i += 1
        return "".join(out)

    return decode_bytes


def _ascii(byte: int) -> Optional[str]:
    return chr(byte) if byte < 0x80 else None


def _shift_jis_single(byte: int) -> Optional[str]:
    if byte <= 0x80:
        return chr(byte)
    return chr(0xFF61 - 0xA1 + byte) if 0xA1 <= byte <= 0xDF else None


def _decode_euc_jp(data: bytes) -> str:
    out: List[str] = []
    i, end = 0, len(data)
    while i < end:
        byte = data[i]
        if byte < 0x80:
            out.append(chr(byte))
            i += 1
            continue
        if not (byte in (0x8E, 0x8F) or 0xA1 <= byte <= 0xFE):
            out.append(_FFFD)
            i += 1
            continue
        if i + 1 >= end:
            out.append(_FFFD)
            break
        trail = data[i + 1]
        if byte == 0x8E and 0xA1 <= trail <= 0xDF:
            out.append(chr(0xFF61 - 0xA1 + trail))
            i += 2
            continue
        table = "jis0208"
        if byte == 0x8F and 0xA1 <= trail <= 0xFE:
            table = "jis0212"  # three bytes: 0x8F, then a jis0212 lead and trail
            i += 1
            byte = trail
            if i + 1 >= end:
                out.append(_FFFD)
                break
            trail = data[i + 1]
        found = None
        if 0xA1 <= byte <= 0xFE and 0xA1 <= trail <= 0xFE:
            found = _chr(_index(table, (byte - 0xA1) * 94 + trail - 0xA1))
        out.append(found or _FFFD)
        i += 2 if found or trail >= 0x80 else 1
    return "".join(out)


_MULTI_BYTE: Dict[str, Callable[[bytes], str]] = {
    "GBK": _decode_gb18030,  # the standard's GBK decoder is the gb18030 decoder
    "gb18030": _decode_gb18030,
    "Big5": _lead_trail(lambda b: 0x81 <= b <= 0xFE, _big5_lookup, _ascii),
    "EUC-JP": _decode_euc_jp,
    "Shift_JIS": _lead_trail(lambda b: 0x81 <= b <= 0x9F or 0xE0 <= b <= 0xFC, _shift_jis_lookup, _shift_jis_single),
    "EUC-KR": _lead_trail(lambda b: 0x81 <= b <= 0xFE, _euc_kr_lookup, _ascii),
}


def sniff(body: bytes, header_label: Optional[str], is_html: bool) -> Tuple[str, int, str]:
    """Return (encoding name, bytes to skip, how it was found)."""
    found, skip = bom_sniff(body)
    if found:
        return found, skip, "bom"
    found = get_encoding(header_label)
    if found:
        return found, 0, "http-header"
    if is_html:
        found = prescan(body)
        if found:
            return found, 0, "meta"
    return "UTF-8", 0, "default"


def decode(body: bytes, header_label: Optional[str], is_html: bool) -> Tuple[Optional[str], str, str]:
    """Return (text or None, encoding name, detail). Undecodable bytes become U+FFFD."""
    name, skip, source = sniff(body, header_label, is_html)
    payload = body[skip:]
    if name in UNSUPPORTED:
        return None, name, UNSUPPORTED[name]
    if name in _CHARMAPS:
        text = codecs.charmap_decode(payload, "replace", _CHARMAPS[name])[0]
    elif name in _MULTI_BYTE:
        text = _MULTI_BYTE[name](payload)
    else:
        text = payload.decode(_PYTHON_CODECS[name], errors="replace")
    return text, name, source
