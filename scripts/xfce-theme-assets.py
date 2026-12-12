#!/usr/bin/env python3
"""Generate the Flarium Xfce (Light profile) theme pixmaps.

OpenFiddles palette (Alyshia, 2026-12-12): baby sky blue #a9ddf5 is the
balancing/selection colour, fiery orange #f2762e is accent only, on
deep-sky ink #0f2b3d with cream #fff7ed text. Solid and flat, no glass.

Outputs (committed, so image builds need no PIL):
  rootfs-kde/xfce/themes/Flarium/xfwm4/*.png   window frame + buttons
  rootfs-kde/xfce/icons/Flarium/{places,apps}/<size>/start-here.png
  rootfs-kde/xfce/icons/Flarium/apps/<size>/flarium-ember.png
"""
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
XFWM = ROOT / "rootfs-kde/xfce/themes/Flarium/xfwm4"
ICONS = ROOT / "rootfs-kde/xfce/icons/Flarium"
LOGO = ROOT / "assets/logo/ember-logo-256.png"

INK = (15, 43, 61, 255)        # #0f2b3d
SURFACE = (20, 54, 78, 255)    # #14364e
SURFACE2 = (29, 74, 102, 255)  # #1d4a66
SKY = (169, 221, 245, 255)     # #a9ddf5
FIERY = (242, 118, 46, 255)    # #f2762e
PEACH = (255, 178, 122, 255)   # #ffb27a
CREAM = (255, 247, 237, 255)   # #fff7ed
MUTED = (185, 210, 224, 255)   # #b9d2e0
INACTIVE = (13, 34, 48, 255)


def save(img, name):
    XFWM.mkdir(parents=True, exist_ok=True)
    img.save(XFWM / name)


def frame():
    # Title bar pieces: 28px tall, ink with a baby-sky rule underneath
    # when active, muted when not. Fiery stays out of the frame; it is
    # the close-button hover accent only.
    for state, base, rule in (("active", SURFACE, SKY),
                              ("inactive", INACTIVE, SURFACE2)):
        for i in range(1, 6):
            img = Image.new("RGBA", (16, 28), base)
            d = ImageDraw.Draw(img)
            d.line([(0, 27), (15, 27)], fill=rule, width=2)
            save(img, f"title-{i}-{state}.png")
        for name, w in (("top-left", 6), ("top-right", 6)):
            img = Image.new("RGBA", (w, 28), base)
            d = ImageDraw.Draw(img)
            d.line([(0, 27), (w - 1, 27)], fill=rule, width=2)
            save(img, f"{name}-{state}.png")
        for name, w, h in (("left", 4, 16), ("right", 4, 16),
                           ("bottom", 16, 4),
                           ("bottom-left", 6, 6), ("bottom-right", 6, 6)):
            save(Image.new("RGBA", (w, h), base), f"{name}-{state}.png")


def button(kind, state):
    # 28x28 to match the title bar. Glyphs in cream/sky; close turns
    # fiery on hover/press (accent, never text-bearing).
    img = Image.new("RGBA", (28, 28), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if state in ("prelight", "pressed"):
        bg = FIERY if kind == "close" else SURFACE2
        d.rounded_rectangle([3, 5, 24, 24], radius=5, fill=bg)
    glyph = CREAM if state != "inactive" else MUTED
    if kind == "close":
        d.line([(10, 10), (18, 19)], fill=glyph, width=2)
        d.line([(18, 10), (10, 19)], fill=glyph, width=2)
    elif kind == "hide":
        d.line([(9, 19), (19, 19)], fill=glyph, width=2)
    elif kind == "maximize":
        d.rectangle([9, 10, 19, 20], outline=glyph, width=2)
    elif kind == "menu":
        d.ellipse([10, 10, 18, 19], fill=FIERY if state != "inactive" else MUTED)
    elif kind == "shade":
        d.polygon([(9, 17), (19, 17), (14, 11)], fill=glyph)
    elif kind == "stick":
        d.ellipse([10, 10, 18, 19], outline=glyph, width=2)
    return img


def buttons():
    for kind in ("close", "hide", "maximize", "menu", "shade", "stick"):
        for state in ("active", "inactive", "prelight", "pressed"):
            save(button(kind, state), f"{kind}-{state}.png")
        # Toggled variants xfwm4 may ask for (maximized/stuck/shaded).
        for state in ("active", "inactive", "prelight", "pressed"):
            save(button(kind, state), f"{kind}-toggled-{state}.png")


def icons():
    logo = Image.open(LOGO).convert("RGBA")
    for size in (16, 22, 24, 32, 48, 64, 128, 256):
        img = logo.resize((size, size), Image.LANCZOS)
        for sub, name in (("places", "start-here.png"),
                          ("apps", "flarium-ember.png"),
                          ("apps", "distributor-logo.png")):
            out = ICONS / sub / str(size)
            out.mkdir(parents=True, exist_ok=True)
            img.save(out / name)


if __name__ == "__main__":
    frame()
    buttons()
    icons()
    print("xfce theme assets written to", XFWM, "and", ICONS)
