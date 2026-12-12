#!/usr/bin/env python3
"""Generate flarium-glass Plymouth assets and 1280x720 preview frames.

Plymouth's script plugin has no drawing primitives (only Image/Sprite/Text),
so the liquid-glass surfaces are baked PNGs that flarium-glass.script
positions, crops and fades. This script is the single source for those PNGs
and for preview frames composed from the *same* PNGs at the *same* layout
fractions the .script uses, so the preview cannot drift from the theme.
Text in previews uses DejaVu Sans; on device Plymouth uses the system Sans.

Usage: python3 render_preview.py   (assets -> flarium-glass/, frames -> preview/)
"""
import math
import os
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "flarium-glass")
PREVIEW = os.path.join(HERE, "preview")
W, H = 1280, 720

INK = (20, 13, 11)          # #140d0b wallpaper sky (existing theme)
INK_BOT = (34, 20, 14)
EMBER = (232, 98, 44)       # #e8622c
EMBER_HI = (255, 166, 88)
WARM = (185, 164, 154)      # #b9a49a
CREAM = (246, 238, 231)

# Layout, shared with flarium-glass.script (fractions of screen / px at 720p,
# script scales px values by screen_h/720).
PANEL_W, PANEL_H, PANEL_PAD = 560, 348, 28   # asset = panel + shadow padding
DISC = 76
BAR_W, BAR_H = 320, 6
ENTRY_W, ENTRY_H = 340, 50


def font(size, bold=False):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    return ImageFont.truetype(f"/usr/share/fonts/truetype/dejavu/{name}", size)


def rounded(size, radius, fill):
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle([0, 0, size[0] - 1, size[1] - 1],
                                          radius, fill=fill)
    return img


def glass_panel():
    """Translucent layered panel: soft shadow, vertical glass gradient,
    1px light border, brighter top-edge highlight (the liquid-glass cue)."""
    aw, ah = PANEL_W + 2 * PANEL_PAD, PANEL_H + 2 * PANEL_PAD
    img = Image.new("RGBA", (aw, ah), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (aw, ah), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        [PANEL_PAD, PANEL_PAD + 12, PANEL_PAD + PANEL_W - 1,
         PANEL_PAD + PANEL_H + 11], 28, fill=(0, 0, 0, 140))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(16)))
    grad = Image.new("RGBA", (PANEL_W, PANEL_H))
    px = grad.load()
    for y in range(PANEL_H):
        t = y / PANEL_H
        # warm glass: lighter at top (catches light), deeper at bottom
        px_row = (int(255 - 40 * t), int(240 - 60 * t), int(228 - 70 * t),
                  int(34 - 14 * t))
        for x in range(PANEL_W):
            px[x, y] = px_row
    mask = rounded((PANEL_W, PANEL_H), 28, (255, 255, 255, 255)).split()[3]
    img.paste(grad, (PANEL_PAD, PANEL_PAD), mask)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([PANEL_PAD, PANEL_PAD, PANEL_PAD + PANEL_W - 1,
                         PANEL_PAD + PANEL_H - 1], 28,
                        outline=(255, 244, 235, 72), width=1)
    # top highlight: a soft bright line just inside the top edge
    hl = Image.new("RGBA", (aw, ah), (0, 0, 0, 0))
    ImageDraw.Draw(hl).line([PANEL_PAD + 30, PANEL_PAD + 1,
                             PANEL_PAD + PANEL_W - 30, PANEL_PAD + 1],
                            fill=(255, 250, 244, 150), width=2)
    img.alpha_composite(hl.filter(ImageFilter.GaussianBlur(1.2)))
    return img


def ember_disc():
    """Ember disc with radial falloff + hot core, drawn at 2x then shrunk."""
    s = DISC * 2
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    px = img.load()
    for y in range(s):
        for x in range(s):
            dx, dy = (x - s / 2) / (s / 2), (y - s / 2) / (s / 2)
            r = math.hypot(dx, dy)
            if r > 1:
                continue
            t = max(0.0, 1 - r)
            px[x, y] = (int(EMBER[0] + (EMBER_HI[0] - EMBER[0]) * t ** 1.6),
                        int(EMBER[1] + (EMBER_HI[1] - EMBER[1]) * t ** 1.6),
                        int(EMBER[2] + (EMBER_HI[2] - EMBER[2]) * t ** 1.6), 255)
    return img.resize((DISC, DISC), Image.LANCZOS)


def halo():
    s = 320
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    px = img.load()
    for y in range(s):
        for x in range(s):
            r = math.hypot(x - s / 2, y - s / 2) / (s / 2)
            if r < 1:
                px[x, y] = (*EMBER, int(90 * (1 - r) ** 2))
    return img


def progress_fill():
    img = Image.new("RGBA", (BAR_W, BAR_H), (0, 0, 0, 0))
    px = img.load()
    for x in range(BAR_W):
        t = x / BAR_W
        c = tuple(int(EMBER[i] + (EMBER_HI[i] - EMBER[i]) * t) for i in range(3))
        for y in range(BAR_H):
            px[x, y] = (*c, 255)
    mask = rounded((BAR_W, BAR_H), BAR_H // 2, (255, 255, 255, 255)).split()[3]
    img.putalpha(mask)
    return img


def make_assets():
    os.makedirs(ASSETS, exist_ok=True)
    assets = {
        "glass-panel.png": glass_panel(),
        "ember-disc.png": ember_disc(),
        "halo.png": halo(),
        "progress-track.png": rounded((BAR_W, BAR_H), BAR_H // 2,
                                      (255, 244, 235, 34)),
        "progress-fill.png": progress_fill(),
        "glass-entry.png": None,
        "bullet.png": None,
    }
    entry = rounded((ENTRY_W, ENTRY_H), 14, (10, 6, 5, 110))
    d = ImageDraw.Draw(entry)
    d.rounded_rectangle([0, 0, ENTRY_W - 1, ENTRY_H - 1], 14,
                        outline=(255, 244, 235, 80), width=1)
    d.line([16, 1, ENTRY_W - 16, 1], fill=(255, 250, 244, 110), width=1)
    assets["glass-entry.png"] = entry
    bullet = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    ImageDraw.Draw(bullet).ellipse([3, 3, 12, 12], fill=(*EMBER_HI, 255))
    assets["bullet.png"] = bullet
    for name, img in assets.items():
        img.save(os.path.join(ASSETS, name))
    return assets


def background():
    """Stand-in for background.png (wallpaper render): ink gradient + ember
    glow low-center + vignette. On device the real wallpaper sits here."""
    img = Image.new("RGB", (W, H))
    px = img.load()
    for y in range(H):
        t = y / H
        row = tuple(int(INK[i] + (INK_BOT[i] - INK[i]) * t) for i in range(3))
        for x in range(W):
            px[x, y] = row
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([W // 2 - 460, H - 420, W // 2 + 460, H + 180],
                                 fill=(*EMBER, 30))
    img.paste(Image.alpha_composite(img.convert("RGBA"),
                                    glow.filter(ImageFilter.GaussianBlur(120))),
              (0, 0))
    vig = Image.new("L", (W, H), 0)
    ImageDraw.Draw(vig).ellipse([-W * 0.25, -H * 0.35, W * 1.25, H * 1.35],
                                fill=255)
    black = Image.new("RGB", (W, H), (0, 0, 0))
    return Image.composite(img, black,
                           vig.filter(ImageFilter.GaussianBlur(140))).convert("RGBA")


def centered(draw, cx, y, text, fnt, fill):
    w = draw.textlength(text, font=fnt)
    draw.text((cx - w / 2, y), text, font=fnt, fill=fill)
    return draw.textbbox((0, y), text, font=fnt)[3]


def frame(assets, strapline, progress=None, password=None, message=None):
    img = background()
    cx = W // 2
    panel_x, panel_y = cx - PANEL_W // 2, H // 2 - PANEL_H // 2
    img.alpha_composite(assets["halo.png"], (cx - 160, panel_y + 6))
    img.alpha_composite(assets["glass-panel.png"],
                        (panel_x - PANEL_PAD, panel_y - PANEL_PAD))
    img.alpha_composite(assets["ember-disc.png"], (cx - DISC // 2, panel_y + 44))
    d = ImageDraw.Draw(img)
    y = panel_y + 44 + DISC + 22
    y = centered(d, cx, y, "Flarium", font(46, bold=True), (*CREAM, 255))
    if password is None:
        centered(d, cx, y + 14, strapline, font(19), (*WARM, 255))
    base = panel_y + PANEL_H - 52
    if password is not None:
        prompt, bullets = password
        ey = base - ENTRY_H + 6
        centered(d, cx, ey - 34, prompt, font(16), (*WARM, 255))
        img.alpha_composite(assets["glass-entry.png"], (cx - ENTRY_W // 2, ey))
        bw = bullets * 22
        for i in range(bullets):
            img.alpha_composite(assets["bullet.png"],
                                (cx - bw // 2 + i * 22 + 3, ey + ENTRY_H // 2 - 8))
    elif progress is not None:
        img.alpha_composite(assets["progress-track.png"], (cx - BAR_W // 2, base))
        fw = max(0, int(BAR_W * progress))
        if fw > 0:
            img.alpha_composite(
                assets["progress-fill.png"].crop((0, 0, fw, BAR_H)),
                (cx - BAR_W // 2, base))
            if 0 < progress < 1:  # leading-edge glow dot
                dot = Image.new("RGBA", (28, 28), (0, 0, 0, 0))
                ImageDraw.Draw(dot).ellipse([8, 8, 19, 19],
                                            fill=(*EMBER_HI, 200))
                img.alpha_composite(dot.filter(ImageFilter.GaussianBlur(4)),
                                    (cx - BAR_W // 2 + fw - 14, base - 11))
    if message:
        centered(d, cx, panel_y + PANEL_H + 26, message, font(15), (*WARM, 220))
    return img.convert("RGB")


def main():
    assets = make_assets()
    os.makedirs(PREVIEW, exist_ok=True)
    frames = {
        "boot-000.png": frame(assets, "Starting FlariumOS", 0.0),
        "boot-035.png": frame(assets, "Starting FlariumOS", 0.35,
                              message="Starting display manager"),
        "boot-070.png": frame(assets, "Starting FlariumOS", 0.70),
        "boot-100.png": frame(assets, "Starting FlariumOS", 1.0),
        "password.png": frame(assets, "Starting FlariumOS",
                              password=("Enter passphrase to unlock the disk", 7)),
        "shutdown.png": frame(assets, "Shutting down", 0.55),
    }
    for name, img in frames.items():
        img.save(os.path.join(PREVIEW, name))
        print("wrote", name, img.size)
    print("assets:", ", ".join(sorted(os.listdir(ASSETS))))


if __name__ == "__main__":
    main()
