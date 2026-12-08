import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import whatwg_encoding as we

with open(os.path.join(ROOT, "scripts", "whatwg", "encodings.json"), encoding="utf-8") as handle:
    GROUPS = json.load(handle)
ENCODINGS = [encoding for group in GROUPS for encoding in group["encodings"]]
with open(os.path.join(ROOT, "scripts", "whatwg", "indexes.json"), encoding="utf-8") as handle:
    INDEXES = json.load(handle)


class LabelTableTests(unittest.TestCase):
    def test_every_standard_label_maps_to_its_encoding(self):
        count = 0
        for encoding in ENCODINGS:
            for label in encoding["labels"]:
                count += 1
                with self.subTest(label=label):
                    self.assertEqual(we.get_encoding(label), encoding["name"])
                    self.assertEqual(we.get_encoding(" \t\n" + label.upper() + "\x0c\r"), encoding["name"])
        self.assertEqual(count, len(we.LABELS))  # no label is listed twice
        self.assertEqual(count, 228)

    def test_non_labels_fail(self):
        for label in [None, "", "utf-7", "unicode_escape", "x-utf-8", "\u00a0utf-8", "utf-8;", "utf_8"]:
            with self.subTest(label=label):
                self.assertIsNone(we.get_encoding(label))
        # Only ASCII letters fold: U+212A KELVIN SIGN must not lowercase to "k" in "koi8-r".
        self.assertIsNone(we.get_encoding("Koi8-r"))

    def test_every_encoding_decodes_or_fails_explicitly(self):
        for encoding in ENCODINGS:
            name = encoding["name"]
            label = encoding["labels"][0]
            with self.subTest(name=name):
                sample = "plain ascii".encode("utf-16-le" if name == "UTF-16LE" else "utf-16-be" if name == "UTF-16BE" else "ascii")
                text, decoded_as, detail = we.decode(sample, label, False)
                self.assertEqual(decoded_as, name)
                if name in we.UNSUPPORTED:
                    self.assertIsNone(text)
                    self.assertTrue(detail)
                else:
                    self.assertEqual(text, "plain ascii")

    def test_single_byte_encodings_follow_the_whatwg_index(self):
        for group in GROUPS:
            if group["heading"] != "Legacy single-byte encodings":
                continue
            for encoding in group["encodings"]:
                name = encoding["name"]
                index = INDEXES["iso-8859-8" if name == "ISO-8859-8-I" else name.lower()]
                expected = "".join("�" if point is None else chr(point) for point in index)
                with self.subTest(name=name):
                    text, _, _ = we.decode(bytes(range(0x80, 0x100)), encoding["labels"][0], False)
                    self.assertEqual(text, expected)

    def test_latin1_label_is_windows_1252(self):
        text, name, _ = we.decode(b"\x80 \x81", "iso-8859-1", False)
        self.assertEqual(name, "windows-1252")
        self.assertEqual(text, "€ \u0081")

    def test_x_user_defined(self):
        text, _, _ = we.decode(b"a\x80\xff", "x-user-defined", False)
        self.assertEqual(text, "a")


def _pointer_tests(name):
    """(bytes, expected text) for every pointer in an index, built with the standard's encoder formulas."""
    for pointer, point in enumerate(INDEXES[name]):
        if point is None:
            continue
        if name == "big5":
            if pointer < (0xA1 - 0x81) * 157:
                continue  # HKSCS rows below 0xA1 are valid too, but keep to the classic range
            lead, trail = divmod(pointer, 157)
            yield bytes([lead + 0x81, trail + (0x40 if trail < 0x3F else 0x62)]), chr(point), "big5"
        elif name == "euc-kr":
            lead, trail = divmod(pointer, 190)
            yield bytes([lead + 0x81, trail + 0x41]), chr(point), "euc-kr"
        elif name == "gb18030":
            lead, trail = divmod(pointer, 190)
            yield bytes([lead + 0x81, trail + (0x40 if trail < 0x3F else 0x41)]), chr(point), "gb18030"
        elif name == "jis0208":
            if 8836 <= pointer <= 10715:
                continue
            lead, trail = divmod(pointer, 188)
            yield bytes([lead + (0x81 if lead < 0x1F else 0xC1), trail + (0x40 if trail < 0x3F else 0x41)]), chr(point), "shift_jis"
            if pointer < 94 * 94:
                lead, trail = divmod(pointer, 94)
                yield bytes([lead + 0xA1, trail + 0xA1]), chr(point), "euc-jp"
        elif name == "jis0212":
            lead, trail = divmod(pointer, 94)
            yield bytes([0x8F, lead + 0xA1, trail + 0xA1]), chr(point), "euc-jp"


class MultiByteTests(unittest.TestCase):
    def test_every_index_entry_decodes_to_its_code_point(self):
        special = {1133, 1135, 1164, 1166}
        for name in ["big5", "euc-kr", "gb18030", "jis0208", "jis0212"]:
            wrong = []
            count = 0
            for raw, expected, label in _pointer_tests(name):
                if name == "big5" and (raw[0] - 0x81) * 157 + raw[1] - (0x40 if raw[1] < 0x7F else 0x62) in special:
                    continue
                count += 1
                text, _, _ = we.decode(b"a" + raw + b"z", label, False)
                if text != "a" + expected + "z":
                    wrong.append((raw, expected, text))
            with self.subTest(index=name):
                self.assertGreater(count, 5000)
                self.assertEqual(wrong[:5], [])

    def test_big5_pointer_pairs_and_the_reviewed_byte(self):
        self.assertEqual(we.decode(b"\x88\x62\x88\xa5", "big5", False)[0], "\u00ca\u0304\u00ea\u030c")
        self.assertEqual(we.decode(b"\xa1\xe3", "big5", False)[0], "\uff5e")  # Python's big5hkscs gives U+223C

    def test_gb18030_four_byte_and_euro(self):
        self.assertEqual(we.decode("😀".encode("gb18030") + b"\x80", "gb18030", False)[0], "😀\u20ac")
        self.assertEqual(we.decode(b"\x84\x31\xa4\x39\x84\x31\xa5\x30", "gb18030", False)[0], "\uffff\ufffd")  # pointers 39419 and 39420
        self.assertEqual(we.decode(b"\x81\x30\x81", "gb18030", False)[0], "\ufffd")  # truncated at the end

    def test_errors_restore_an_ascii_trail_byte(self):
        for label, lead in [("big5", b"\xa4"), ("euc-kr", b"\xb0"), ("shift_jis", b"\x88"), ("gbk", b"\xb0"), ("euc-jp", b"\xb0")]:
            with self.subTest(label=label):
                self.assertEqual(we.decode(lead + b"\x0a quote", label, False)[0], "\ufffd\n quote")
                self.assertEqual(we.decode(b"quote " + lead, label, False)[0], "quote \ufffd")

    def test_shift_jis_single_bytes_and_eudc(self):
        self.assertEqual(we.decode(b"\x80\xa1\xdf\xa0", "shift_jis", False)[0], "\x80\uff61\uff9f\ufffd")
        self.assertEqual(we.decode(b"\xf0\x40", "shift_jis", False)[0], "\ue000")

    def test_euc_jp_half_width_katakana_and_jis0212(self):
        self.assertEqual(we.decode(b"\x8e\xb1", "euc-jp", False)[0], "\uff71")
        self.assertEqual(we.decode(b"\x8f\xa2\xaf", "euc-jp", False)[0], chr(INDEXES["jis0212"][(0xA2 - 0xA1) * 94 + 0xAF - 0xA1]))


class MimeTests(unittest.TestCase):
    CASES = [
        ("text/html; charset=gbk", ("text/html", {"charset": "gbk"})),
        ("TEXT/HTML;CHARSET=KOI8-R", ("text/html", {"charset": "KOI8-R"})),
        ("text/html; charset*=utf-8''windows-1252", ("text/html", {"charset*": "utf-8''windows-1252"})),
        ("text/html;charset=gbk;charset=utf-8", ("text/html", {"charset": "gbk"})),
        ('text/html; charset="Shift_JIS"; x=1', ("text/html", {"charset": "Shift_JIS", "x": "1"})),
        ('text/html; charset="a\\"b"', ("text/html", {"charset": 'a"b'})),
        ("text/html;charset=;charset=gbk", ("text/html", {"charset": "gbk"})),
        ("text/html ; charset = gbk", ("text/html", {})),
        ("text/plain; \u212a=1", ("text/plain", {})),  # ASCII lowercasing only
        ("text/plain; \u212aey=1; KEY=2", ("text/plain", {"key": "2"})),
        ("nonsense", None),
        ("/html", None),
        (None, None),
    ]

    def test_cases(self):
        for header, expected in self.CASES:
            with self.subTest(header=header):
                self.assertEqual(we.parse_mime_type(header), expected)


class SniffOrderTests(unittest.TestCase):
    def test_bom_beats_header_and_meta(self):
        body = b"\xef\xbb\xbf<meta charset=koi8-r>caf\xc3\xa9"
        text, name, source = we.decode(body, "windows-1252", True)
        self.assertEqual((name, source), ("UTF-8", "bom"))
        self.assertTrue(text.endswith("café"))
        self.assertFalse(text.startswith("﻿"))
        self.assertEqual(we.sniff(b"\xff\xfea\x00", None, False)[:2], ("UTF-16LE", 2))
        self.assertEqual(we.sniff(b"\xfe\xff\x00a", None, False)[:2], ("UTF-16BE", 2))

    def test_header_beats_meta(self):
        self.assertEqual(we.sniff(b"<meta charset=koi8-r>", "euc-kr", True)[0], "EUC-KR")

    def test_unknown_header_label_falls_through_to_meta(self):
        self.assertEqual(we.sniff(b"<meta charset=koi8-r>", "bogus", True)[0], "KOI8-R")

    def test_meta_is_only_read_for_html(self):
        self.assertEqual(we.sniff(b"<meta charset=koi8-r>", None, False)[0], "UTF-8")

    def test_default_is_utf8(self):
        self.assertEqual(we.sniff(b"<p>hi</p>", None, True)[1:], (0, "default"))

    def test_header_utf16_is_kept(self):
        self.assertEqual(we.sniff(b"a\x00", "utf-16", False)[0], "UTF-16LE")


class PrescanTests(unittest.TestCase):
    CASES = [
        (b"<meta charset=euc-kr>", "EUC-KR"),
        (b"<META CHARSET='Shift_JIS'>", "Shift_JIS"),
        (b"<meta/charset=gbk>", "GBK"),
        (b"<meta charset=utf-16le>", "UTF-8"),
        (b"<meta charset=x-user-defined>", "windows-1252"),
        (b'<meta http-equiv="Content-Type" content="text/html; charset=koi8-r">', "KOI8-R"),
        (b'<meta content="text/html; charset=koi8-r" http-equiv="content-type">', "KOI8-R"),
        (b'<meta content="text/html; charset=koi8-r">', None),  # content needs the pragma
        (b'<meta http-equiv=content-type content="charset = \'big5\'">', "Big5"),
        (b'<meta http-equiv=content-type content="charsetx; charset=big5">', "Big5"),
        (b'<meta http-equiv=content-type content="charset=\'big5">', None),  # unmatched quote
        (b"<meta charset=euc-kr charset=koi8-r>", "EUC-KR"),  # first duplicate wins
        (b"<meta charset=bogus><meta charset=koi8-r>", "KOI8-R"),
        (b"<meta charset=bogus content='charset=koi8-r' http-equiv=content-type>", None),
        (b"<!-- <meta charset=euc-kr> --><meta charset=koi8-r>", "KOI8-R"),
        (b"<!--><meta charset=koi8-r>", "KOI8-R"),  # "<!-->" closes the comment
        (b'<p title="<meta charset=euc-kr>"><meta charset=koi8-r>', "KOI8-R"),
        (b"<p data-charset=euc-kr>", None),
        (b"<metal charset=euc-kr>", None),
        (b"<! <meta charset=euc-kr> ><meta charset=koi8-r>", "KOI8-R"),
        (b"<? <meta charset=euc-kr> ><meta charset=koi8-r>", "KOI8-R"),
        (b"</p <meta charset=euc-kr>><meta charset=koi8-r>", "KOI8-R"),
        (b"<script>x='<meta charset=koi8-r>'</script>", "KOI8-R"),  # the prescan does not know <script>
        (b"<meta charset=\"koi8-r", None),  # runs out of bytes
        (b'<?xml version="1.0" encoding="iso-8859-2"?><p>', "ISO-8859-2"),
        (b'<?xml version="1.0" encoding="utf-16"?><p>', "UTF-8"),
        (b"<\x00?\x00x\x00m\x00l\x00", "UTF-16LE"),
        (b"\x00<\x00?\x00x\x00m\x00l", "UTF-16BE"),
        (b"<meta charset=iso-2022-kr>", "replacement"),
    ]

    def test_cases(self):
        for body, expected in self.CASES:
            with self.subTest(body=body):
                self.assertEqual(we.prescan(body), expected)

    def test_only_first_1024_bytes(self):
        self.assertEqual(we.prescan(b" " * 1003 + b"<meta charset=koi8-r>"), "KOI8-R")
        self.assertIsNone(we.prescan(b" " * 1004 + b"<meta charset=koi8-r>"))
        self.assertIsNone(we.prescan(b" " * 1100 + b"<meta charset=koi8-r>"))


if __name__ == "__main__":
    unittest.main()
