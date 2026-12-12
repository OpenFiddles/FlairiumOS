#!/usr/bin/env python3
"""Generate OpenFiddles Flybuc (GRUB) theme assets: flat icons + selection slices.

    scripts/grub-theme-assets.py <theme-dir>

Design direction (Alyshia, 2026-12-12): OpenFiddles colours -- baby sky
blue balanced with fiery orange, softened so the orange is an accent, not
a shout. Clean flat shapes. No liquid glass, no translucency, no gradients.
Contrast (WCAG): baby sky on deep-sky ink 10.0:1, cream on ink 13.8:1,
fiery orange on ink 5.2:1 -- text never sits on the orange.
Every pixel here is fully opaque flat colour, drawn in code so the repo
ships no binary blobs and the assets cannot drift from the palette.

Writes into <theme-dir>:
  icons/flarium.png, full.png, light.png, minimal.png, mobile.png,
  safe.png, fallback.png, emberken.png   (32x32, GRUB --class names)
  select_c.png / select_w.png / select_e.png  (flat ember selection bar
  slices for selected_item_pixmap_style = "select_*.png")
  progress_c.png / progress_w.png / progress_e.png (timeout bar fill)

Pure python3, PNG via the chunk helper this repo already has.
"""
from __future__ import annotations

import os
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from shot import chunk  # noqa: E402

INK = (15, 43, 61)        # #0f2b3d deep-sky ink
SKY = (169, 221, 245)     # #a9ddf5 baby sky blue (OpenFiddles)
EMBER = (242, 118, 46)    # #f2762e fiery orange, softened, accent only
HORIZON = (255, 178, 122) # #ffb27a soft peach horizon
CREAM = (255, 247, 237)   # #fff7ed
WARM = (185, 210, 224)    # #b9d2e0 muted sky grey
PANEL = (23, 58, 86)      # #173a56 solid raised panel, still flat


def write_png(path: str, w: int, h: int, px: list) -> None:
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            raw += bytes(px[y * w + x])
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as f:
        f.write(png)


class Canvas:
    def __init__(self, w: int, h: int, bg=(0, 0, 0, 0)):
        self.w, self.h = w, h
        self.px = [bg] * (w * h)

    def set(self, x: int, y: int, rgb) -> None:
        if 0 <= x < self.w and 0 <= y < self.h:
            self.px[y * self.w + x] = rgb + (255,)

    def rect(self, x0, y0, x1, y1, rgb) -> None:
        for y in range(y0, y1):
            for x in range(x0, x1):
                self.set(x, y, rgb)

    def disc(self, cx, cy, r, rgb) -> None:
        for y in range(cy - r, cy + r + 1):
            for x in range(cx - r, cx + r + 1):
                if (x - cx) ** 2 + (y - cy) ** 2 <= r * r:
                    self.set(x, y, rgb)

    def ring(self, cx, cy, r, rgb, thick=3) -> None:
        for y in range(cy - r, cy + r + 1):
            for x in range(cx - r, cx + r + 1):
                d = (x - cx) ** 2 + (y - cy) ** 2
                if (r - thick) ** 2 < d <= r * r:
                    self.set(x, y, rgb)


def icon(kind: str) -> Canvas:
    c = Canvas(32, 32)
    c.rect(1, 1, 31, 31, PANEL)          # solid tile
    c.rect(1, 1, 31, 3, SKY)             # flat baby-sky top rule
    if kind in ("flarium", "emberken"):
        c.disc(16, 18, 8, EMBER)         # the ember disc
        c.disc(16, 18, 3, HORIZON)
    elif kind == "full":                 # desktop window
        c.rect(6, 9, 26, 25, CREAM)
        c.rect(6, 21, 26, 25, EMBER)
    elif kind == "light":                # feather-ish chevrons
        for i, y in enumerate((10, 15, 20)):
            c.rect(8 + i * 2, y, 24 - i * 2, y + 3, HORIZON if i else EMBER)
    elif kind == "minimal":              # terminal prompt
        c.rect(6, 9, 26, 25, INK)
        c.rect(9, 13, 13, 16, EMBER)
        c.rect(15, 20, 23, 22, CREAM)
    elif kind == "mobile":               # phone
        c.rect(11, 7, 21, 27, CREAM)
        c.rect(13, 10, 19, 22, SKY)
        c.disc(16, 24, 1, INK)
    elif kind == "safe":                 # shield-ish block + cross
        c.rect(9, 8, 23, 26, EMBER)
        c.rect(14, 12, 18, 22, CREAM)
        c.rect(11, 15, 21, 19, CREAM)
    elif kind == "flybuc":               # ember wing / F
        c.rect(8, 7, 12, 26, CREAM)
        c.rect(8, 7, 25, 11, EMBER)
        c.rect(8, 15, 21, 19, HORIZON)
    elif kind == "fallback":             # return arrow block
        c.rect(7, 14, 22, 18, HORIZON)
        c.rect(7, 10, 11, 22, HORIZON)
        c.rect(18, 18, 22, 25, EMBER)
    return c


def slices(theme: str, prefix: str, rgb, height: int) -> None:
    # GRUB pixmap style: _c stretches, _w/_e are the fixed ends.
    for suffix, w in (("c", 8), ("w", 4), ("e", 4)):
        c = Canvas(w, height)
        c.rect(0, 0, w, height, rgb)
        write_png(os.path.join(theme, f"{prefix}_{suffix}.png"), w, height, c.px)


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: grub-theme-assets.py <theme-dir>", file=sys.stderr)
        return 2
    theme = sys.argv[1]
    for kind in ("flarium", "full", "light", "minimal", "mobile",
                 "safe", "fallback", "emberken", "flybuc"):
        c = icon(kind)
        write_png(os.path.join(theme, "icons", f"{kind}.png"), 32, 32, c.px)
    slices(theme, "select", SKY, 36)       # baby-sky selection bar, ink text on it
    slices(theme, "progress", HORIZON, 6)  # solid horizon timeout fill
    print(f"grub-theme-assets: OpenFiddles sky/ember icons + slices in {theme}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
