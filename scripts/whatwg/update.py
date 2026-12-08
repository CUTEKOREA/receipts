#!/usr/bin/env python3
"""Refresh the vendored WHATWG Encoding data. Run by hand; the skill never downloads it.

encodings.json (labels) and indexes.json (code point tables) are copied byte for byte.
"""

import json
import os
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = "https://encoding.spec.whatwg.org/"


def main() -> None:
    for name in ("encodings.json", "indexes.json"):
        with urllib.request.urlopen(BASE + name) as response:
            raw = response.read()
        json.loads(raw)  # refuse to save a broken download
        with open(os.path.join(HERE, name), "wb") as handle:
            handle.write(raw)


if __name__ == "__main__":
    main()
