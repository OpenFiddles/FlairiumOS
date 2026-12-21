#!/usr/bin/env python3
"""Guard the OpenFiddles palette in the Rust apps' QML.

Baby sky blue + softened fiery orange (Alyshia, 2026-12-12: the old orange
was harsh). This checks, read-only:

* every hex colour in apps/*/qml/*.qml is a known palette or semantic colour
  (new colours must be added here deliberately, with a role);
* the retired harsh colours never come back;
* the documented text/background pairs keep WCAG contrast >= 4.5:1, and the
  fiery accent on ink stays >= 3:1 (accent/large only, never body text).

It does not judge layout or distinct app faces — only colour drift.
"""
import glob
import os
import re
import sys

# role -> hex. Roles from docs/flarium-look.md.
PALETTE = {
    "ink": "#0f2b3d",          # background
    "surface": "#14364e",
    "surface-raised": "#1d4a66",
    "border": "#2a5a7a",
    "baby-sky": "#a9ddf5",     # selection, focus, borders, indicators
    "baby-sky-deep": "#8fd4f5",
    "fiery": "#f2762e",        # accent only
    "fiery-deep": "#f26b3a",
    "peach": "#ffb27a",        # headings / horizon
    "cream": "#fff7ed",        # text
    "muted-sky": "#b9d2e0",    # secondary text
    "ink-deep": "#081b27",
}
# Semantic colours stay, deliberately (success/error), plus their surfaces.
SEMANTIC = {
    "success": "#7fd6a0",
    "success-pale": "#d8ffe6",
    "success-mint": "#b9f0ce",
    "success-surface": "#173f2f",
    "error": "#ff8a7a",
    "error-pale": "#ffd6cf",
    "error-surface": "#5a1f1f",
    "error-deep": "#b00f2b",
}
RETIRED = {"#e8622c", "#ffa15c", "#241a16"}  # harsh orange / brown, gone 2026-12-12
KNOWN = {v: k for k, v in {**PALETTE, **SEMANTIC}.items()}

# (foreground role, background role, minimum ratio, why)
PAIRS = [
    ("cream", "ink", 4.5, "body text"),
    ("cream", "surface", 4.5, "body text on cards"),
    ("muted-sky", "ink", 4.5, "secondary text"),
    ("baby-sky", "ink", 4.5, "selection/focus text"),
    ("peach", "ink", 4.5, "headings"),
    ("ink", "baby-sky", 4.5, "text on selection"),
    ("ink", "fiery", 3.0, "accent only, never body text"),
    ("fiery", "ink", 3.0, "accent marks on ink"),
]
HEX = re.compile(r"#[0-9a-fA-F]{6}\b")


def _lum(hex_colour):
    rgb = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
           for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a, b):
    la, lb = _lum(a), _lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def check(root="."):
    problems, seen = [], {}
    for path in sorted(glob.glob(os.path.join(root, "apps/*/qml/*.qml"))):
        with open(path, encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                for raw in HEX.findall(line):
                    colour = raw.lower()
                    seen[colour] = seen.get(colour, 0) + 1
                    if colour in RETIRED:
                        problems.append(
                            f"{path}:{n}: retired harsh colour {colour} — "
                            "use baby sky #a9ddf5 / softened fiery #f2762e")
                    elif colour not in KNOWN:
                        problems.append(
                            f"{path}:{n}: unknown colour {colour} — add it to "
                            "scripts/flarium-palette-check.py with a role, "
                            "or use the palette in docs/flarium-look.md")
    if not seen:
        problems.append("no QML colours found under apps/*/qml/ — wrong root?")
    pairs = []
    for fg, bg, minimum, why in PAIRS:
        ratio = contrast(PALETTE[fg], PALETTE[bg])
        pairs.append((fg, bg, ratio, minimum, why))
        if ratio < minimum:
            problems.append(
                f"contrast {fg} on {bg} is {ratio:.2f}:1, needs >={minimum}:1 ({why})")
    return problems, seen, pairs


def main(argv):
    root = argv[1] if len(argv) > 1 else "."
    problems, seen, pairs = check(root)
    for fg, bg, ratio, minimum, why in pairs:
        print(f"  {fg} on {bg}: {ratio:.2f}:1 (needs >={minimum}:1, {why})")
    print(f"palette: {len(seen)} colours in app QML, "
          f"{len(problems)} problem(s)")
    for p in problems:
        print(f"  FAIL {p}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
