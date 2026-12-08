#!/usr/bin/env python3
"""Character encoding of fetched bytes, following the WHATWG Encoding and HTML standards.

Order: byte order mark, then the HTTP Content-Type charset, then (HTML only) the
<meta> prescan of the first 1024 bytes, then UTF-8. Labels come from the vendored
whatwg/encodings.json; single-byte encodings decode through the vendored WHATWG
indexes, not Python's codecs (ten of Python's cp/koi8 tables differ from the standard).
"""

import codecs
import json
import os
from typing import Dict, Optional, Tuple

_DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "whatwg")
_WHITESPACE = b"\t\n\x0c\r "
_STR_WHITESPACE = "\t\n\x0c\r "

with open(os.path.join(_DATA, "encodings.json"), "r", encoding="utf-8") as _handle:
    _GROUPS = json.load(_handle)
with open(os.path.join(_DATA, "single-byte-indexes.json"), "r", encoding="utf-8") as _handle:
    _SINGLE_BYTE = json.load(_handle)

LABELS: Dict[str, str] = {
    label: encoding["name"]
    for group in _GROUPS
    for encoding in group["encodings"]
    for label in encoding["labels"]
}

# Multi-byte decoders use the closest Python codec.
# shortcut: Python's tables can differ from the WHATWG indexes on rare code points; vendor
# those indexes too if a real page ever depends on one.
_PYTHON_CODECS = {
    "UTF-8": "utf-8",
    "UTF-16BE": "utf-16-be",
    "UTF-16LE": "utf-16-le",
    "GBK": "gb18030",  # the standard's GBK decoder is its gb18030 decoder
    "gb18030": "gb18030",
    "Big5": "big5hkscs",
    "EUC-JP": "euc_jp",
    "Shift_JIS": "cp932",
    "EUC-KR": "cp949",
}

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
        index = _SINGLE_BYTE["iso-8859-8" if name == "ISO-8859-8-I" else name.lower()]
        high = ["￾" if point is None else chr(point) for point in index]
    return "".join(chr(byte) for byte in range(128)) + "".join(high)


_CHARMAPS = {
    encoding["name"]: _charmap(encoding["name"])
    for group in _GROUPS
    for encoding in group["encodings"]
    if group["heading"] == "Legacy single-byte encodings" or encoding["name"] == "x-user-defined"
}


def get_encoding(label: Optional[str]) -> Optional[str]:
    """WHATWG "get an encoding": trim ASCII whitespace, lowercase ASCII, look up."""
    if label is None:
        return None
    trimmed = label.strip(_STR_WHITESPACE)
    lowered = "".join(c.lower() if "A" <= c <= "Z" else c for c in trimmed)
    return LABELS.get(lowered)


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
    else:
        text = payload.decode(_PYTHON_CODECS[name], errors="replace")
    return text, name, source
