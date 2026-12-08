#!/usr/bin/env python3
"""Refresh the vendored WHATWG Encoding data. Run by hand; the skill never downloads it.

encodings.json is copied byte for byte. single-byte-indexes.json keeps only the
128-entry indexes of the single-byte encodings from indexes.json (about 500 KB).
"""

import json
import os
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = "https://encoding.spec.whatwg.org/"


def main() -> None:
    with urllib.request.urlopen(BASE + "encodings.json") as response:
        raw = response.read()
    with open(os.path.join(HERE, "encodings.json"), "wb") as handle:
        handle.write(raw)
    names = [
        encoding["name"].lower()
        for group in json.loads(raw)
        if group["heading"] == "Legacy single-byte encodings"
        for encoding in group["encodings"]
        if encoding["name"] != "ISO-8859-8-I"  # the spec decodes it with the ISO-8859-8 index
    ]
    with urllib.request.urlopen(BASE + "indexes.json") as response:
        indexes = json.load(response)
    with open(os.path.join(HERE, "single-byte-indexes.json"), "w", encoding="utf-8") as handle:
        json.dump({name: indexes[name] for name in names}, handle, separators=(",", ":"))
        handle.write("\n")


if __name__ == "__main__":
    main()
