#!/usr/bin/env python3
"""Draw the Flarium wallpaper from the project colours.

    scripts/make-wallpaper.py [--out DIR]

Five colours, and nothing else:

    ink    #140d0b   the deep warm dark at the top
    ember  #e8622c   the ember orange
    flare  #ffa15c   the lit edge of the ember
    warm   #24140f   the dark at the bottom, warmed by the glow

The picture is a smooth vertical gradient, one soft ember glow rising from the
bottom centre, and two thin ember rings. No photo, no logo, no stock Plasma
art. The sizes are the ones a Plasma wallpaper package wants: a large landscape
image, a 1280x800 one and a portrait one for the 720x1280 session.

Pure Python: the PNG is written here, so the build needs no image library.
"""
from __future__ import annotations

import json
import math
import os
import struct
import sys
import zlib

INK = (0x14, 0x0d, 0x0b)
WARM = (0x24, 0x14, 0x0f)
EMBER = (0xe8, 0x62, 0x2c)
FLARE = (0xff, 0xa1, 0x5c)

SIZES = ((2560, 1600), (1280, 800), (720, 1280))

METADATA = {
    "KPlugin": {
        "Id": "Flarium",
        "Name": "Flarium",
        "Description": "FlariumOS ember wallpaper",
        "License": "MIT",
        "Version": "1.0",
        "Authors": [{"Name": "FlariumOS"}],
    }
}


def mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return (round(a[0] + (b[0] - a[0]) * t),
            round(a[1] + (b[1] - a[1]) * t),
            round(a[2] + (b[2] - a[2]) * t))


def render(width: int, height: int) -> bytes:
    """Return the rows of a binary PPM body, filter byte + RGB per row."""
    # The glow and the rings are circles in a square of the short side, so the
    # picture looks the same in landscape and in portrait.
    unit = min(width, height) / 1600.0
    cx = width / 2.0
    cy = height * 1.02
    glow_r = 1500.0 * unit
    rings = ((990.0 * unit, 3.0 * unit, 0.42), (1140.0 * unit, 1.6 * unit, 0.20))

    rows = bytearray()
    for y in range(height):
        rows.append(0)
        # Vertical gradient: ink at the top, warm dark at the bottom.
        base = mix(INK, WARM, (y / (height - 1)) ** 0.85)
        dy = y - cy
        dy2 = dy * dy
        for x in range(width):
            dx = x - cx
            d = math.sqrt(dx * dx + dy2)
            # Soft ember glow, squared falloff, fading with distance.
            t = d / glow_r
            if t < 1.0:
                g = (1.0 - t) ** 2.4
                r = base[0] + (EMBER[0] - base[0]) * (0.72 * g)
                gg = base[1] + (EMBER[1] - base[1]) * (0.72 * g)
                b = base[2] + (EMBER[2] - base[2]) * (0.72 * g)
            else:
                r, gg, b = base
            # Two thin rings, antialiased over one pixel.
            for radius, width_px, alpha in rings:
                edge = abs(d - radius)
                if edge < width_px:
                    a = alpha * (1.0 - edge / width_px)
                    r += (FLARE[0] - r) * a
                    gg += (FLARE[1] - gg) * a
                    b += (FLARE[2] - b) * a
                    break
            rows.append(255 if r > 255 else int(r + 0.5))
            rows.append(255 if gg > 255 else int(gg + 0.5))
            rows.append(255 if b > 255 else int(b + 0.5))
    return bytes(rows)


def chunk(kind: bytes, data: bytes) -> bytes:
    return (struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff))


def write_png(path: str, width: int, height: int, rows: bytes) -> None:
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(rows, 9))
    png += chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


def main() -> int:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = os.path.join(root, "rootfs-kde", "wallpapers", "Flarium")
    args = sys.argv[1:]
    while args:
        arg = args.pop(0)
        if arg == "--out":
            out = args.pop(0)
        elif arg in ("-h", "--help"):
            print(__doc__.strip())
            return 0
        else:
            print(f"make-wallpaper: unknown argument '{arg}'", file=sys.stderr)
            return 2

    images = os.path.join(out, "contents", "images")
    os.makedirs(images, exist_ok=True)
    with open(os.path.join(out, "metadata.json"), "w") as f:
        json.dump(METADATA, f, indent=4)
        f.write("\n")
    for width, height in SIZES:
        path = os.path.join(images, f"{width}x{height}.png")
        write_png(path, width, height, render(width, height))
        print(f"  {path}  {width}x{height}  {os.path.getsize(path)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
