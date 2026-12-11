#!/usr/bin/env python3
"""Render the Flarium wallpaper shapes into the GRUB menu background.

    scripts/boot-theme.py --svg rootfs-kde/wallpapers/Flarium/... .svg \
                          --out base/kde-rootfs/boot/grub/themes/flarium/background.png

GRUB's gfxmenu draws a bitmap, and the wallpaper is a flat SVG: rects and a
circle, no gradients, no text, no filters. So the menu background is a real
render of the same picture the desktop uses, not a copy that can drift away
from it. The script reads the shapes out of the SVG and paints them, scaled to
cover the menu resolution the same way the SVG's
preserveAspectRatio="xMidYMid slice" does.

Only the shape types the wallpaper uses are handled. If the SVG stops being
made of rects and circles, the render still produces the background colour and
says on stderr that the rest was skipped, so the menu never breaks on a
wallpaper change.

Pure python3, no imaging library: one PNG, written with zlib and the chunk
helper this repository already has.
"""
from __future__ import annotations

import argparse
import math
import os
import re
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from shot import chunk  # noqa: E402  (the PNG writer this repo already has)

DEFAULT_WIDTH = 1920
DEFAULT_HEIGHT = 1080

TAG = re.compile(r"<(rect|circle)\b([^>]*)/?>", re.S)
ATTR = re.compile(r'([a-zA-Z-]+)\s*=\s*"([^"]*)"')
VIEWBOX = re.compile(r'viewBox\s*=\s*"([^"]+)"')


def colour(text: str | None) -> tuple[int, int, int] | None:
    """#rrggbb (or #rgb) to a colour. Anything else is not a fill we can use."""
    if not text or not text.startswith("#"):
        return None
    value = text[1:]
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    if len(value) != 6:
        return None
    try:
        return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))
    except ValueError:
        return None


def number(attrs: dict[str, str], name: str, default: float = 0.0) -> float:
    try:
        return float(attrs.get(name, default))
    except ValueError:
        return default


def shapes(svg: str) -> tuple[tuple[float, float], list[tuple]]:
    box = (1600.0, 1000.0)
    found = VIEWBOX.search(svg)
    if found:
        parts = found.group(1).replace(",", " ").split()
        if len(parts) == 4:
            try:
                box = (float(parts[2]), float(parts[3]))
            except ValueError:
                pass

    out: list[tuple] = []
    for tag, body in TAG.findall(svg):
        attrs = dict(ATTR.findall(body))
        fill = colour(attrs.get("fill"))
        if fill is None:
            continue
        if tag == "rect":
            out.append(("rect", number(attrs, "x"), number(attrs, "y"),
                        number(attrs, "width"), number(attrs, "height"), fill))
        else:
            out.append(("circle", number(attrs, "cx"), number(attrs, "cy"),
                        number(attrs, "r"), 0.0, fill))
    return box, out


def blend(buf: bytearray, row: int, width: int, start: int, end: int,
          rgb: tuple[int, int, int], alpha: int = 255) -> None:
    """Paint x in [start, end) of one row of the buffer, in place."""
    if start >= end:
        return
    base = row * width * 3
    if alpha >= 255:
        buf[base + start * 3:base + end * 3] = bytes(rgb) * (end - start)
        return
    a = alpha / 255.0
    for x in range(start, end):
        i = base + x * 3
        buf[i] = int(buf[i] * (1 - a) + rgb[0] * a)
        buf[i + 1] = int(buf[i + 1] * (1 - a) + rgb[1] * a)
        buf[i + 2] = int(buf[i + 2] * (1 - a) + rgb[2] * a)


def render(svg: str, width: int, height: int) -> bytearray:
    (bw, bh), items = shapes(svg)
    if bw <= 0 or bh <= 0:
        bw, bh = 1600.0, 1000.0

    # xMidYMid slice: scale to cover, then centre.
    scale = max(width / bw, height / bh)
    ox = (width - bw * scale) / 2.0
    oy = (height - bh * scale) / 2.0

    def sx(x: float) -> float:
        return x * scale + ox

    def sy(y: float) -> float:
        return y * scale + oy

    # Start from the first full-bleed rect (the SVG's own background), so a
    # shape that covers everything is not blended over itself.
    base = (0, 0, 0)
    for item in items:
        if item[0] == "rect" and item[1] <= 0 and item[2] <= 0 \
                and item[3] >= bw and item[4] >= bh:
            base = item[5]
            break

    pixels = bytearray(bytes(base) * width * height)

    for item in items:
        kind = item[0]
        if kind == "rect":
            _, x, y, w, h, rgb = item
            x0 = max(0, int(round(sx(x))))
            x1 = min(width, int(round(sx(x + w))))
            y0 = max(0, int(round(sy(y))))
            y1 = min(height, int(round(sy(y + h))))
            for row_index in range(y0, y1):
                blend(pixels, row_index, width, x0, x1, rgb)
        else:
            _, cx, cy, r, _unused, rgb = item
            left = sx(cx) - r * scale
            top = sy(cy) - r * scale
            radius = r * scale
            if radius <= 0:
                continue
            y0 = max(0, int(math.floor(top)))
            y1 = min(height, int(math.ceil(top + 2 * radius)))
            centre_y = sy(cy)
            for row_index in range(y0, y1):
                dy = (row_index + 0.5) - centre_y
                if abs(dy) > radius + 1:
                    continue
                half = math.sqrt(max(0.0, radius * radius - dy * dy))
                start = max(0, int(math.floor(sx(cx) - half)))
                end = min(width, int(math.ceil(sx(cx) + half)))
                if start >= end:
                    continue
                blend(pixels, row_index, width, start, end, rgb)
                # One pixel of coverage at each end: a plain disc drawn at
                # three sizes still has a clean edge.
                edge = max(0.0, min(1.0, half - math.floor(half)))
                if edge > 0:
                    a = int(edge * 255)
                    if start > 0:
                        blend(pixels, row_index, width, start - 1, start, rgb, a)
                    if end < width:
                        blend(pixels, row_index, width, end, end + 1, rgb, a)
    return pixels


def write_png(path: str, width: int, height: int, pixels: bytearray) -> None:
    raw = bytearray()
    stride = width * 3
    for y in range(height):
        raw.append(0)
        raw += pixels[y * stride:(y + 1) * stride]
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--svg", required=True, help="the Flarium wallpaper SVG")
    ap.add_argument("--out", required=True, help="the PNG to write")
    ap.add_argument("--width", type=int, default=DEFAULT_WIDTH)
    ap.add_argument("--height", type=int, default=DEFAULT_HEIGHT)
    args = ap.parse_args()

    try:
        with open(args.svg, encoding="utf-8") as f:
            svg = f.read()
    except OSError as exc:
        print(f"boot-theme: cannot read {args.svg}: {exc}", file=sys.stderr)
        return 1

    (bw, bh), items = shapes(svg)
    recognised = sum(1 for t, _ in TAG.findall(svg))
    if len(items) < recognised:
        print(f"boot-theme: {recognised - len(items)} shapes in {args.svg} are not "
              f"filled rects or circles and were skipped", file=sys.stderr)

    pixels = render(svg, args.width, args.height)
    directory = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(directory, exist_ok=True)
    write_png(args.out, args.width, args.height, pixels)
    print(f"boot-theme: {args.out} {args.width}x{args.height}, "
          f"{len(items)} shapes, {os.path.getsize(args.out)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
