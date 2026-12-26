#!/usr/bin/env python3
"""Render a titled monospace code snippet to a PNG (evidence screenshots).

Requires Pillow plus a monospace font; pass --font/--cjk-font to override the
macOS defaults. Wrapping and highlight parsing are pure functions so tests do
not need Pillow.
"""
import argparse
import sys
import unicodedata
from pathlib import Path

DEFAULT_FONT = "/System/Library/Fonts/Menlo.ttc"
DEFAULT_CJK_FONT = "/System/Library/Fonts/Hiragino Sans GB.ttc"  # macOS 27 has no PingFang.ttc


def parse_lines(spec, total):
    """'2,4-5' -> {2, 4, 5}, 1-based; out-of-range numbers raise ValueError."""
    chosen = set()
    for part in filter(None, (p.strip() for p in spec.split(","))):
        low, _, high = part.partition("-")
        first, last = int(low), int(high or low)
        if not 1 <= first <= last <= total:
            raise ValueError(f"highlight {part!r} outside 1..{total}")
        chosen.update(range(first, last + 1))
    return chosen


def wrap(text, width):
    """Hard-wrap each source line at `width` columns; return (number, text) rows.

    Continuation rows carry number None so they are not numbered or highlighted
    separately. Double-width CJK characters count as two columns.
    """
    rows = []
    for number, line in enumerate(text.splitlines() or [""], 1):
        current, used, first = "", 0, True
        for char in line.expandtabs(4):
            cells = 2 if _wide(char) else 1
            if used + cells > width and current:
                rows.append((number if first else None, current))
                current, used, first = "", 0, False
            current += char
            used += cells
        rows.append((number if first else None, current))
    return rows


def _wide(char):
    return unicodedata.east_asian_width(char) in ("W", "F")


def render(text, title, output, width, highlight, font_path, cjk_path, size):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        sys.exit("render-snippet: Pillow is required (e.g. `uv run --with pillow scripts/render-snippet.py ...`)")
    mono = ImageFont.truetype(font_path, size)
    cjk = ImageFont.truetype(cjk_path, size) if cjk_path and Path(cjk_path).exists() else mono
    rows = wrap(text, width)
    cell = int(mono.getlength("M")) or size // 2
    line_height = int(size * 1.5)
    pad, gutter = 16, cell * 5
    title_height = line_height + pad if title else 0
    image = Image.new("RGB", (pad * 2 + gutter + cell * width, pad * 2 + title_height + line_height * len(rows)), "#1e1e2e")
    draw = ImageDraw.Draw(image)
    if title:
        draw.text((pad, pad), title, fill="#cdd6f4", font=cjk)
    top = pad + title_height
    for index, (number, content) in enumerate(rows):
        y = top + index * line_height
        if number in highlight:
            draw.rectangle([pad, y, image.width - pad, y + line_height], fill="#45475a")
        if number is not None:
            draw.text((pad, y), str(number).rjust(3), fill="#6c7086", font=mono)
        x = pad + gutter
        for char in content:
            draw.text((x, y), char, fill="#cdd6f4", font=cjk if _wide(char) else mono)
            x += cell * (2 if _wide(char) else 1)
    image.save(output)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="snippet file, or - for stdin")
    parser.add_argument("output", type=Path)
    parser.add_argument("--title", default="")
    parser.add_argument("--width", type=int, default=100, help="columns before wrapping")
    parser.add_argument("--highlight", default="", help="1-based lines, e.g. 2,4-6")
    parser.add_argument("--font", default=DEFAULT_FONT)
    parser.add_argument("--cjk-font", default=DEFAULT_CJK_FONT)
    parser.add_argument("--size", type=int, default=20)
    args = parser.parse_args(argv)
    text = sys.stdin.read() if args.input == "-" else Path(args.input).read_text(encoding="utf-8")
    try:
        highlight = parse_lines(args.highlight, len(text.splitlines()) or 1)
    except ValueError as error:
        parser.error(str(error))
    render(text, args.title, args.output, args.width, highlight, args.font, args.cjk_font, args.size)


if __name__ == "__main__":
    main()
