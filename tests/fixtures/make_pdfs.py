#!/usr/bin/env python3
"""Write deterministic PDF test fixtures beside this script (stdlib only)."""

from __future__ import annotations

import pathlib

HERE = pathlib.Path(__file__).resolve().parent

US_LETTER = (0, 0, 612, 792)
LINE_HEIGHT = 14
FONT_SIZE = 12
MARGIN_X = 72
START_Y = 720

TEXT_LINES = (
    "The Webb telescope review found that the coop-",
    "eration agreement was signed in early 2021.",
    "The mission carries a state-",
    "of-the-art infrared instrument suite.",
    "This sentence is split across two lines",
    "of the page to test whitespace joins.",
)


def _pdf_string_literal(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return f"({escaped})"


def _assemble_pdf(object_bodies: list[bytes]) -> bytes:
    header = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"
    parts: list[bytes] = [header]
    xref_offsets: list[int] = [0]

    for obj_num, body in enumerate(object_bodies, start=1):
        xref_offsets.append(sum(len(p) for p in parts))
        parts.append(f"{obj_num} 0 obj\n".encode("ascii"))
        parts.append(body)
        parts.append(b"\nendobj\n")

    xref_start = sum(len(p) for p in parts)
    xref_lines = [f"xref\n0 {len(xref_offsets)}\n".encode("ascii")]
    xref_lines.append(b"0000000000 65535 f \n")
    for offset in xref_offsets[1:]:
        xref_lines.append(f"{offset:010d} 00000 n \n".encode("ascii"))
    parts.extend(xref_lines)

    trailer = (
        f"trailer\n<< /Size {len(xref_offsets)} /Root 1 0 R >>\n"
        f"startxref\n{xref_start}\n%%EOF\n"
    )
    parts.append(trailer.encode("ascii"))
    return b"".join(parts)


def _stream_object(stream_data: bytes) -> bytes:
    return (
        b"<< /Length "
        + str(len(stream_data)).encode("ascii")
        + b" >>\nstream\n"
        + stream_data
        + b"\nendstream"
    )


def _media_box_array() -> bytes:
    return b"/MediaBox [" + b" ".join(str(n).encode() for n in US_LETTER) + b"]"


def _build_text_pdf() -> bytes:
    content_parts = [
        b"BT\n",
        f"/F1 {FONT_SIZE} Tf\n".encode("ascii"),
        f"{MARGIN_X} {START_Y} Td\n".encode("ascii"),
    ]
    for i, line in enumerate(TEXT_LINES):
        if i:
            content_parts.append(f"0 -{LINE_HEIGHT} Td\n".encode("ascii"))
        content_parts.append(_pdf_string_literal(line).encode("latin-1"))
        content_parts.append(b" Tj\n")
    content_parts.append(b"ET\n")
    content = b"".join(content_parts)

    catalog = b"<< /Type /Catalog /Pages 2 0 R >>"
    pages = b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"
    page = (
        b"<< /Type /Page /Parent 2 0 R "
        + _media_box_array()
        + b" /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
    )
    font = (
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
        b"/Encoding /WinAnsiEncoding >>"
    )
    return _assemble_pdf([catalog, pages, page, font, _stream_object(content)])


def _build_scanned_pdf() -> bytes:
    # Full-page grey fill; no text operators or fonts.
    content = b"0.85 g\n0 0 612 792 re\nf\n"

    catalog = b"<< /Type /Catalog /Pages 2 0 R >>"
    pages = b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"
    page = (
        b"<< /Type /Page /Parent 2 0 R "
        + _media_box_array()
        + b" /Contents 4 0 R >>"
    )
    return _assemble_pdf([catalog, pages, page, _stream_object(content)])


def main() -> None:
    (HERE / "text.pdf").write_bytes(_build_text_pdf())
    (HERE / "scanned.pdf").write_bytes(_build_scanned_pdf())


if __name__ == "__main__":
    main()