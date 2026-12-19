#!/usr/bin/env python3
"""Boot a FlariumOS disk image and prove that its desktop comes up.

    flarium smoke [image] [--profile NAME] [--iso] [--bios] [--timeout SECONDS]

--iso boots the release CD image instead of the disk image: the .iso file is
attached as a CD-ROM, as it is, with no conversion. The artifact the release
ships is the thing that gets booted here. Its own files are
artifacts/flarium-smoke-iso.log and .png, so the disk image's runs stay where
they are. Without a path the newest dist/release/*.iso is used.

--profile picks which desktop the boot must prove: full (the default), light,
minimal, mobile or landscape. Every named profile is picked at the boot menu:
this script waits for Flybuc's "Desktop profile for this boot" submenu on the
serial console, checks that the named entry is in the menu, moves to it with
the keyboard and presses Enter. No kernel command line is passed from QEMU; the
boot uses the real GRUB entry. The wizard answers still choose the matching
profile so setup installs its packages (Xfce, the TUI, Plasma Mobile). Each
profile has its own pass markers, read from the guest's serial log, and its own
files: artifacts/flarium-smoke.log and .png stay the Full profile's names, and
the others get artifacts/flarium-smoke-<profile>.*

The boot is the one a real PC does from the stick: the firmware, the image's own
GRUB, kernel and initramfs, and the quiet Plymouth splash. By default it is
UEFI, with the OVMF firmware; --bios uses SeaBIOS on a plain PC machine, the
CSM/legacy path, with no OVMF at all. QEMU runs with no window (-display none),
and the guest's console goes to artifacts/flarium-smoke.log, or to
artifacts/flarium-smoke-bios.log for --bios, which is what the checks read.

The pass is the guest's own report, not a guess: the initramfs must say Plymouth
is drawing, the first-boot setup wizard must appear on the console and take the
answers this script types, the session must say it started Xorg on the guest's
DRM device, kwin_x11 and plasmashell must say they launched, and the Full
profile must show flarium-desktop applying the Flarium wallpaper, colour scheme
and Plasma theme from the Flairium-KDE theme package under /usr/local. The QEMU
machine has an emulated HDA sound device with QEMU's null audio backend, and
the guest must list that card, show PipeWire and WirePlumber running as the
setup user, and exit 0 from both speaker-test and paplay. The real audio output
is saved beside the profile's screenshot as artifacts/flarium-smoke-audio.log
(or artifacts/flarium-smoke-<profile>-audio.log). Then one screenshot of the
guest framebuffer is saved as artifacts/flarium-smoke.png (or
artifacts/flarium-smoke-bios.png), and it must show a drawn desktop rather than
the black screen a crashed session leaves.

The last step proves the desktop takes typing: a konsole window is opened on the
guest's X display, the QEMU monitor types a known string on the emulated PS/2
keyboard, and the guest prints the file that window wrote. Fake text placed in a
widget would not do: these are key events, and the guest reads them back.

The guest writes to the image as it boots, so the drive is opened with
snapshot=on: every write goes to a temporary overlay, and the image file is the
same afterwards.
"""
from __future__ import annotations

import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from shot import chunk  # noqa: E402  (the PNG writer this repo already has)

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_IMAGE = "dist/flarium-disk.img"
LOG_PATH = "artifacts/flarium-smoke.log"
PNG_PATH = "artifacts/flarium-smoke.png"
BIOS_LOG_PATH = "artifacts/flarium-smoke-bios.log"
BIOS_PNG_PATH = "artifacts/flarium-smoke-bios.png"
TIMEOUT = 300.0     # a boot to the desktop takes about a minute here
SETTLE = 12.0       # after plasmashell starts, before the screenshot

# The Full window stage: each app is opened through its real desktop entry on
# the running Plasma session, held open by flarium-window-proof while the host
# takes a real QEMU screendump, and judged on the framebuffer pixels.
WINDOW_PROFILES = ("full",)
WINDOW_APPS = ("flarium-notes", "flarium-store", "flarium-settings",
               "flarium-shot", "flarium-archive")
BARE_SCREEN: bytes | None = None

# The five desktops a boot can prove, each one a named entry in Flybuc's
# "Desktop profile for this boot" submenu. installer is the small release ISO.
PROFILES = ("full", "light", "minimal", "mobile", "landscape", "installer")

# The answer to the wizard's "Desktop profile [1]:" question, and the session
# body that choice gives (flarium-session --profile-session).
PROFILE_ANSWER = {"full": "1", "light": "2", "minimal": "3", "mobile": "4",
                  "landscape": "1", "installer": "1"}
PROFILE_BODY = {"full": "plasma", "light": "xfce", "minimal": "tui",
                "mobile": "mobile", "landscape": "plasma",
                "installer": "cage installer"}

# The real GRUB entries, by name, in the order the submenu lists them. The
# script opens "Desktop profile for this boot", checks that the entry's name is
# on the serial menu, moves down to it and presses Enter.
GRUB_MENU_TEXT = "Desktop profile for this boot"
GRUB_ENTRIES = {
    "full": "Full - KDE Plasma",
    "light": "Light - Xfce",
    "minimal": "Minimal - text desktop",
    "mobile": "Mobile - Plasma Mobile",
    "landscape": "Landscape desktop",
}
GRUB_INDEX = {name: i for i, name in enumerate(GRUB_ENTRIES)}

# The keyboard step: a real Plasma window that takes typing, the string sent on
# the emulated keyboard, and the file the window writes it into.
KEY_TEST = "flarium keyboard ok"
KEY_FILE = "/tmp/flarium-keys.txt"
# The window marks the read-back on the serial port: the text between these two
# markers is what came out of the guest, not what this script sent into it.
KEY_BEGIN = "KBBEGIN"
KEY_END = "KBDONE"

# The audio check is printed by flarium-audio in the guest. Its block goes to
# the serial log, and flarium smoke saves the same lines beside the profile's
# screenshot. The QEMU HDA card and the two playback clients must all report.
AUDIO_BEGIN = "AUDIOBEGIN"
AUDIO_END = "AUDIOEND"
AUDIO_PROFILES = ("full", "light", "minimal", "mobile", "landscape")
AUDIO_DAEMONS = ("pipewire", "wireplumber", "pipewire-pulse")

# FlairiumOS's own default apps. The guest's flarium-apps-check prints one line
# per app after running `--version` (the binary really starts); the run requires
# all five lines and the 5/5 summary line from the guest serial log. It also
# runs `aircake installed` and reads the AirCake db to prove all five are
# installed packages from the local index, checks the MIME defaults, checks
# that kate, ark and spectacle are not shipped, and builds real .zip, .tar.gz
# and .7z files with known contents to prove Flair Archive lists, extracts and
# creates all three.
FLARIUM_APPS = ("flarium-notes", "flarium-store", "flarium-settings",
                "flarium-shot", "flarium-archive")
APPS_DONE = "apps: 5/5 present and start"
APPS_PACKAGES_DONE = "apps: aircake 5/5 installed packages"
APPS_DEFAULTS = (("text/plain", "flarium-notes.desktop"),
                 ("image/png", "org.kde.gwenview.desktop"),
                 ("application/zip", "flarium-archive.desktop"))
APPS_DEFAULTS_DONE = "apps: defaults 3/3 set"
APPS_SHOT_PNG_OK = "apps: Flair Shot does not claim image/png ok"
APPS_OLD = ("kate", "ark", "spectacle")
APPS_OLD_DONE = "apps: old apps 3/3 absent"
APPS_ARCHIVE_FORMATS = ("zip", "tar.gz", "7z")
APPS_ARCHIVE_DONE = "apps: archive formats 3/3 ok"
APPS_OPEN = ("flarium-notes", "flarium-archive")
APPS_OPEN_DONE = "apps: file open handlers 2/2 ok"
APPS_STORE = (
    "apps: store password check ok",
    "apps: store fetch index ok",
    "apps: store install hello ok",
    "apps: store remove hello ok",
)

# What the guest says when it gets further. Each one is a line the image
# already prints to the serial port: nothing is added inside the guest for this
# check. The first two are the same for every profile; the rest are the profile's
# own lines, taken from flarium-session and the session body it starts.
COMMON_MARKERS = (
    ("splash", "splash: plymouthd running", "Plymouth is drawing the splash"),
    ("setup", "FLARIUM SETUP", "the first-boot setup screen is on the console"),
)
MARKERS = COMMON_MARKERS + (
    ("session", "session: x11 on Xorg", "the session started Xorg on the guest DRM device"),
    ("profile", "profile: full -> plasma session", "the guest runs the Full profile"),
    ("plasma", "kwin + plasmashell started", "kwin_x11 and plasmashell launched"),
    ("look", "look:   wallpaper /usr/local/share/wallpapers/Flarium/",
     "flarium-desktop applied the Flarium wallpaper from the theme package"),
    ("scheme", "look:   colour scheme Flarium",
     "flarium-desktop applied the Flarium colour scheme"),
    ("theme", "look:   Plasma theme Flarium",
     "flarium-desktop applied the Flarium Plasma theme"),
)
PROFILE_MARKERS = {
    "full": MARKERS,
    "light": COMMON_MARKERS + (
        ("session", "session: x11 on Xorg", "the session started Xorg on the guest DRM device"),
        ("profile", "profile: light -> xfce session", "the guest runs the Light profile"),
        ("xfce", "session: light profile, Xfce body",
         "the guest started the Xfce session body"),
        ("xfcelog", "Xfce session: DISPLAY=", "the guest's session log names Xfce"),
        ("xfwm4", "session: xfwm4 is running", "xfwm4 is running in the guest"),
        ("panel", "session: xfce4-panel is running", "xfce4-panel is running in the guest"),
    ),
    "minimal": COMMON_MARKERS + (
        ("profile", "profile: minimal -> tui session", "the guest runs the Minimal profile"),
        ("tui", "session: minimal TUI desktop (flarium-tui), no X",
         "the text desktop started on the console"),
    ),
    "mobile": COMMON_MARKERS + (
        ("profile", "profile: mobile -> mobile session", "the guest runs the Mobile profile"),
        ("mobile", "session: mobile profile, Plasma Mobile (Wayland)",
         "the Plasma Mobile session started"),
        ("shell", "Plasma Mobile session: startplasmamobile (Wayland)",
         "startplasmamobile started the phone shell"),
        ("plasma", "session: plasmashell running with the mobile shell (org.kde.plasma.mobileshell)",
         "plasmashell is running with the Plasma Mobile shell package"),
    ),
    # The small release ISO boots the cage installer, not a desktop: no
    # Plasma is baked in (setup downloads it), so the honest pass rule is
    # splash -> cage session -> wizard window -> a drawn screen.
    "installer": (
        ("splash", "splash: plymouthd running", "Plymouth is drawing the splash"),
        ("installer", "installer: cage session starting",
         "the cage installer session started on tty1"),
        ("wizard", "installer: wizard window starting",
         "the installer wizard window launched under cage"),
    ),
    "landscape": COMMON_MARKERS + (
        ("mode", "screen: 1280x720 (landscape)",
         "the guest reports the landscape mode it set"),
        ("session", "session: x11 on Xorg", "the session started Xorg on the guest DRM device"),
        ("desktop", "kwin + plasmashell started", "kwin_x11 and plasmashell launched"),
    ),
}

# The first-boot setup is a console wizard, so it is answered the way a PC
# answers it: the emulated keyboard, on tty1, by typing. Each pair is the tail of
# a prompt the guest prints and the text to type after it. The defaults are
# taken everywhere except the two passwords and the desktop profile, so this
# also shows the defaults are usable: host flarium, user flarium, layout us, UTC,
# English.
def setup_prompts(profile: str) -> tuple[tuple[str, str], ...]:
    return (
        ("Language [1]:", ""),
        ("Keyboard layout (us, de, fr, ...) [us]:", ""),
        ("Time zone [1]:", ""),
        ("Host name [flarium]:", ""),
        ("User name [flarium]:", ""),
        ("Password for flarium (empty leaves it locked):", "flarium"),
        ("Repeat the password:", "flarium"),
        ("Root password (empty keeps root locked):", "flarium"),
        ("Repeat the password:", "flarium"),
        ("Desktop profile [1]:", PROFILE_ANSWER[profile]),
        ("Install Android ART", ""),
        ("Install Windows API", ""),
        ("Install macOS apps", ""),
        ("Write this and start the desktop? [Y/n]:", ""),
    )

# QEMU key names for the characters the answers use.
KEY_NAMES = {c: c for c in "abcdefghijklmnopqrstuvwxyz0123456789"}
KEY_NAMES.update({" ": "spc", "-": "minus", ".": "dot", "/": "slash",
                  ">": "shift-dot", "|": "shift-backslash",
                  "_": "shift-minus", "=": "equal"})

passed = 0
failed = 0


def report(kind: str, name: str, text: str, extra: str | None = None) -> None:
    global passed, failed
    print(f"{kind:<4}  {name:<8} {text}")
    if extra:
        print(f"      {extra}")
    if kind == "PASS":
        passed += 1
    elif kind == "FAIL":
        failed += 1


def usage() -> None:
    print("usage: flarium smoke [image] [--profile NAME] [--bios] [--timeout SECONDS]\n"
          "       --profile picks the desktop the boot must prove:\n"
          "       full (the default), light, minimal, mobile or landscape;\n"
          "       --iso boots the release CD image (default dist/release/*.iso)\n"
          "       by attaching it as a CD-ROM, exactly as it was built;\n"
          "       --bios boots with SeaBIOS instead of OVMF, for a legacy PC;\n"
          f"       image defaults to {DEFAULT_IMAGE}, timeout to {TIMEOUT:.0f} s",
          file=sys.stderr)


def smoke_paths(profile: str, bios: bool, iso: bool = False) -> tuple[str, str, str]:
    """The boot log, screenshot and audio proof for one profile, on one medium.

    The Full profile keeps the names the docs and the report already use, so
    artifacts/flarium-smoke.log and .png are still this check's Full run. An
    ISO run carries -iso, so it never overwrites the disk image's files.
    """
    base = "flarium-smoke"
    if profile != "full":
        base = f"{base}-{profile}"
    if iso:
        base = f"{base}-iso"
    if bios:
        base = f"{base}-bios"
    return f"artifacts/{base}.log", f"artifacts/{base}.png", f"artifacts/{base}-audio.log"


def prove_audio(log_path: str, audio_path: str) -> tuple[bool, str]:
    """Save the guest audio block from the serial log and check its report.

    The guest itself listed the HDA card, its own process table showed the three
    PipeWire daemons owned by flarium, and its playback clients exited 0. This
    reads those lines from the serial log; nothing is put into the log here.
    """
    text = read_log(log_path)
    start = text.find(AUDIO_BEGIN)
    end = text.find(AUDIO_END, start + len(AUDIO_BEGIN)) if start >= 0 else -1
    if start < 0 or end < 0:
        return False, (f"the serial log has no {AUDIO_BEGIN}..{AUDIO_END} audio "
                       "block from the guest")
    block = text[start:end + len(AUDIO_END)]
    os.makedirs(os.path.dirname(os.path.abspath(audio_path)), exist_ok=True)
    with open(audio_path, "w", encoding="utf-8") as handle:
        handle.write(block)
        if not block.endswith("\n"):
            handle.write("\n")

    problems = []
    if not re.search(r"^  audio:  card: (?!NONE).+$", block, re.MULTILINE):
        problems.append("the guest listed no sound card")
    for daemon in AUDIO_DAEMONS:
        pattern = (rf"^  audio:  server: {re.escape(daemon)} pid [0-9]+ "
                   r"user flarium uid [0-9]+$")
        if not re.search(pattern, block, re.MULTILINE):
            problems.append(f"{daemon} is not shown running as flarium")
    if not re.search(r"^  audio:  pulse: Server Name: .*PipeWire", block, re.MULTILINE):
        problems.append("the PulseAudio compatibility server did not report PipeWire")
    if "  audio:  speaker-test exit 0" not in block:
        problems.append("speaker-test did not exit 0")
    if "  audio:  paplay exit 0" not in block:
        problems.append("paplay did not exit 0")
    if problems:
        return False, "; ".join(problems) + f" (saved {audio_path})"
    return True, (f"the guest listed the sound card, PipeWire ran as flarium, "
                  f"and speaker-test and paplay exited 0; saved {audio_path}")


def prove_apps(log_path: str, profile: str = "full") -> tuple[bool, str]:
    """Check the five FlairiumOS apps, their AirCake packages, defaults and
    absence of the old apps, all from the guest's own serial lines. On the
    Plasma profiles the Flair Store window proof must have really run; a
    skipped window proof is a plain failure, not accepted."""
    text = read_log(log_path)
    problems = []
    if APPS_DONE not in text:
        problems.append(f"the serial log has no '{APPS_DONE}' line from the "
                        "guest's flarium-apps-check")
    # A serial line can carry terminal control codes and a shell prompt before
    # the guest's line (for example `sh-0.6# ... installer: apps: ...`), so the
    # checks anchor the exact guest text to the end of the line instead of its
    # start.
    found = []
    missing = []
    for app in FLARIUM_APPS:
        match = re.search(rf"(?:installer: )?apps: {re.escape(app)} (\S+) ok$", text, re.MULTILINE)
        if match:
            found.append(f"{app} {match.group(1)}")
        else:
            missing.append(app)
    if missing:
        problems.append("the guest did not report these apps starting: " + ", ".join(missing))

    if APPS_PACKAGES_DONE not in text:
        problems.append(f"the serial log has no '{APPS_PACKAGES_DONE}' line from "
                        "aircake installed")
    pkg_missing = []
    for app in FLARIUM_APPS:
        pattern = (rf"(?:installer: )?apps: package {re.escape(app)} (\S+) "
                   "installed from local index ok$")
        if not re.search(pattern, text, re.MULTILINE):
            pkg_missing.append(app)
    if pkg_missing:
        problems.append("the guest did not report these installed AirCake "
                        "packages from the local index: " + ", ".join(pkg_missing))

    if APPS_DEFAULTS_DONE not in text:
        problems.append(f"the serial log has no '{APPS_DEFAULTS_DONE}' line")
    default_missing = []
    for mime, desktop in APPS_DEFAULTS:
        pattern = (rf"(?:installer: )?apps: default {re.escape(mime)} "
                   rf"{re.escape(desktop)} ok$")
        if not re.search(pattern, text, re.MULTILINE):
            default_missing.append(f"{mime} -> {desktop}")
    if default_missing:
        problems.append("the guest did not report these MIME defaults: "
                        + ", ".join(default_missing))

    if APPS_SHOT_PNG_OK not in text:
        problems.append("the guest did not report that Flair Shot no longer "
                        "claims image/png")

    if APPS_OLD_DONE not in text:
        problems.append(f"the serial log has no '{APPS_OLD_DONE}' line")
    old_present = []
    for old in APPS_OLD:
        if not re.search(rf"(?:installer: )?apps: absent {re.escape(old)} ok$",
                         text, re.MULTILINE):
            old_present.append(old)
    if old_present:
        problems.append("the guest did not report these old apps absent: "
                        + ", ".join(old_present))

    if APPS_ARCHIVE_DONE not in text:
        problems.append(f"the serial log has no '{APPS_ARCHIVE_DONE}' line for "
                        "Flair Archive's real archive checks")
    archive_missing = []
    for fmt in APPS_ARCHIVE_FORMATS:
        pattern = (rf"(?:installer: )?apps: archive {re.escape(fmt)} "
                   "list, extract, create ok$")
        if not re.search(pattern, text, re.MULTILINE):
            archive_missing.append(fmt)
    if archive_missing:
        problems.append("Flair Archive did not prove list, extract and create "
                        "for: " + ", ".join(archive_missing))

    if APPS_OPEN_DONE not in text:
        problems.append(f"the serial log has no '{APPS_OPEN_DONE}' line for "
                        "the desktop file-opening checks")
    open_missing = []
    for app in APPS_OPEN:
        pattern = rf"(?:installer: )?apps: open {re.escape(app)} file ok$"
        if not re.search(pattern, text, re.MULTILINE):
            open_missing.append(app)
    if open_missing:
        problems.append("the guest did not prove these apps open the file "
                        "passed by their desktop entry: " + ", ".join(open_missing))

    store_missing = []
    for line in APPS_STORE:
        if not re.search(rf"(?:installer: )?{re.escape(line)}(?: .*)?$", text, re.MULTILINE):
            store_missing.append(line.rsplit(" ", 1)[0])
    if store_missing:
        problems.append("the guest did not prove these Flair Store actions as "
                        "a non-root desktop user: " + ", ".join(store_missing))
    require_window = profile in ("full", "landscape")
    if require_window:
        if "apps: store window skipped" in text:
            problems.append("the Flair Store window proof was skipped in the "
                            f"{profile} profile; the Full profile cannot pass "
                            "without the real window proof")
        if "apps: store window error ok" not in text:
            problems.append("the serial log has no 'apps: store window error ok' "
                            "line from the real Store window proof")
        if "apps: store proof 5/5 ok" not in text:
            problems.append("the serial log has no successful Flair Store 5/5 "
                            "proof summary (including the window error step) "
                            "from flarium-store-check (stores lines: "
                            + str(text.count("apps: store ") ) + ")")
    elif not re.search(r"(?:installer: )?apps: store proof [0-9]+/[0-9]+ ok", text,
                       re.MULTILINE):
        problems.append("the serial log has no successful Flair Store proof "
                        "summary from flarium-store-check (stores lines: "
                        + str(text.count("apps: store ") ) + ")")

    if problems:
        return False, "; ".join(problems)
    return True, ("the guest reported all five Flair apps present and starting: "
                  + ", ".join(found)
                  + "; all five installed by AirCake from the local index; "
                  "text/plain, image/png and application/zip default to the "
                  "Flair apps; kate, ark and spectacle absent; Flair Archive "
                  "listed, extracted and created real zip, tar.gz and 7z files; "
                  "Flair Store refreshed the index, installed and removed the "
                  "real hello package through doas as a non-root user"
                  + (" and showed the missing-package error in its real window"
                     if profile in ("full", "landscape") else ""))


def parse_ppm(data: bytes) -> tuple[int, int, bytes]:
    """Read a binary P6 PPM into width, height and raw RGB bytes."""
    if not data.startswith(b"P6"):
        raise ValueError("the screendump is not a binary PPM")
    fields = data
    header = b""
    for _ in range(3):
        nl = fields.index(b"\n")
        header += fields[: nl + 1]
        fields = fields[nl + 1:]
    parts = header.split()
    width, height, maxval = int(parts[1]), int(parts[2]), int(parts[3])
    if maxval != 255:
        raise ValueError(f"unexpected maxval {maxval}")
    stride = width * 3
    if len(fields) < stride * height:
        raise ValueError(f"short pixel data: {len(fields)} < {stride * height}")
    return width, height, fields[: stride * height]


def write_ppm_png(data: bytes, out: str) -> tuple[int, int]:
    """Write the PPM as a PNG and return its size."""
    width, height, pixels = parse_ppm(data)
    stride = width * 3
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw += pixels[y * stride:(y + 1) * stride]
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 6))
    png += chunk(b"IEND", b"")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "wb") as handle:
        handle.write(png)
    return width, height


def clamp_window(x: int, y: int, w: int, h: int,
                 width: int, height: int) -> tuple[int, int, int, int] | None:
    x0 = max(0, min(x, width))
    y0 = max(0, min(y, height))
    x1 = max(x0, min(x + w, width))
    y1 = max(y0, min(y + h, height))
    if x1 - x0 < 150 or y1 - y0 < 120:
        return None
    return x0, y0, x1 - x0, y1 - y0


def judge_window_pixels(app: str, bare: bytes, shot: bytes,
                        gx: int, gy: int, gw: int, gh: int,
                        png_path: str,
                        log_handle) -> tuple[bool, str, tuple[int, int, bytes] | None]:
    """Judge one app-window screendump against the bare desktop framebuffer.

    The numbers are measured from the two real QEMU screendumps: sampled
    pixels that changed from the bare desktop, and distinct colours in the
    X-server-reported window rectangle. Nothing is painted here.
    """
    write_ppm_png(shot, png_path)
    width, height, pixels = parse_ppm(shot)
    bw, bh, bare_pixels = parse_ppm(bare)
    if (bw, bh) != (width, height):
        line = (f"apps: window {app} FAILED (bare desktop {bw}x{bh} and "
                f"window shot {width}x{height} differ)")
        log_handle.write(line + "\n")
        return False, line, (width, height, pixels)
    rect = clamp_window(gx, gy, gw, gh, width, height)
    if rect is None:
        line = (f"apps: window {app} FAILED (window rectangle "
                f"{gw} x {gh} at {gx},{gy} is outside the {width}x{height} screen "
                f"or too small)")
        log_handle.write(line + "\n")
        return False, line, (width, height, pixels)
    rx, ry, rw, rh = rect
    step = 2
    stride = width * 3
    changed = 0
    total = 0
    for y in range(0, height, step):
        off = y * stride
        for x in range(0, width, step):
            i = off + x * 3
            total += 1
            if (abs(pixels[i] - bare_pixels[i]) > 16
                    or abs(pixels[i + 1] - bare_pixels[i + 1]) > 16
                    or abs(pixels[i + 2] - bare_pixels[i + 2]) > 16):
                changed += 1
    colours = set()
    for y in range(ry, ry + rh, step):
        off = y * stride
        for x in range(rx, rx + rw, step):
            i = off + x * 3
            colours.add((pixels[i] >> 3, pixels[i + 1] >> 3, pixels[i + 2] >> 3))
    ncolours = len(colours)
    changed_enough = changed >= 1000
    drawn_enough = ncolours >= 16
    if changed_enough and drawn_enough:
        line = (f"apps: window {app} drawn {rw} x {rh} at {rx},{ry}, "
                f"{ncolours} distinct colours ok (framebuffer {width}x{height}; "
                f"{changed} of {total} sampled pixels differ from the bare "
                f"desktop; sampled every {step} px in both axes; saved {png_path})")
        log_handle.write(line + "\n")
        return True, line, (width, height, pixels)
    line = (f"apps: window {app} FAILED (window {rw} x {rh} at {rx},{ry}: "
            f"{ncolours} distinct colours, {changed} of {total} sampled pixels "
            f"differ from the bare desktop; saved {png_path})")
    log_handle.write(line + "\n")
    return False, line, (width, height, pixels)


def judge_store_error_pixels(idle: tuple[int, int, bytes], error_shot: bytes,
                             gx: int, gy: int, gw: int, gh: int,
                             png_path: str,
                             log_handle) -> tuple[bool, str]:
    """Judge the Flair Store error screenshot against the idle Store window.

    The error banner is red #5a1f1f with light text #ffd6cf in the QML; the
    check measures the real framebuffer pixels in the window rectangle: how
    many changed from the idle window, how many red banner pixels are present,
    and how many error-text-colour pixels sit inside that banner's bounding box.
    """
    write_ppm_png(error_shot, png_path)
    width, height, pixels = parse_ppm(error_shot)
    iw, ih, idle_pixels = idle
    if (iw, ih) != (width, height):
        line = (f"apps: window flarium-store error FAILED (idle {iw}x{ih} and "
                f"error shot {width}x{height} differ)")
        log_handle.write(line + "\n")
        return False, line
    rect = clamp_window(gx, gy, gw, gh, width, height)
    if rect is None:
        line = (f"apps: window flarium-store error FAILED (window rectangle "
                f"{gw} x {gh} at {gx},{gy} is outside the screen)")
        log_handle.write(line + "\n")
        return False, line
    rx, ry, rw, rh = rect
    step = 2
    stride = width * 3
    changed = 0
    total = 0
    red = 0
    minx, maxx = width, -1
    miny, maxy = height, -1
    for y in range(ry, ry + rh, step):
        off = y * stride
        for x in range(rx, rx + rw, step):
            i = off + x * 3
            total += 1
            r, g, b = pixels[i], pixels[i + 1], pixels[i + 2]
            if (abs(r - idle_pixels[i]) > 16 or abs(g - idle_pixels[i + 1]) > 16
                    or abs(b - idle_pixels[i + 2]) > 16):
                changed += 1
            if abs(r - 90) <= 28 and abs(g - 31) <= 22 and abs(b - 31) <= 22:
                red += 1
                minx = min(minx, x)
                maxx = max(maxx, x)
                miny = min(miny, y)
                maxy = max(maxy, y)
    text = 0
    if maxx >= minx and maxy >= miny:
        for y in range(miny, maxy + 1, step):
            off = y * stride
            for x in range(minx, maxx + 1, step):
                i = off + x * 3
                r, g, b = pixels[i], pixels[i + 1], pixels[i + 2]
                if (abs(r - 255) <= 18 and abs(g - 214) <= 18
                        and abs(b - 207) <= 18):
                    text += 1
    bbox_w = (maxx - minx + step) if maxx >= minx else 0
    bbox_h = (maxy - miny + step) if maxy >= miny else 0
    ok = (changed >= 500 and red >= 200 and bbox_w >= 200 and bbox_h >= 16
          and text >= 30)
    if ok:
        line = (f"apps: window flarium-store error on glass ok (window {rw} x {rh} "
                f"at {rx},{ry}: {changed} of {total} sampled window pixels changed "
                f"from the idle window; {red} red error-banner pixels in bbox "
                f"{bbox_w} x {bbox_h} at {minx},{miny}; {text} error-text-colour "
                f"pixels inside the banner; sampled every {step} px; saved {png_path})")
        log_handle.write(line + "\n")
        return True, line
    line = (f"apps: window flarium-store error FAILED (window {rw} x {rh} at "
            f"{rx},{ry}: {changed} of {total} sampled window pixels changed from "
            f"the idle window; {red} red error-banner pixels in bbox "
            f"{bbox_w} x {bbox_h}; {text} error-text-colour pixels inside it; "
            f"saved {png_path})")
    log_handle.write(line + "\n")
    return False, line


def wait_log_match(log_path: str, pattern: str, deadline: float,
                   start: int = 0):
    rx = re.compile(pattern, re.MULTILINE)
    while time.monotonic() < deadline:
        match = rx.search(read_log(log_path), start)
        if match:
            return match
        time.sleep(0.25)
    return None


def wait_log_failed(log_path: str, app: str, deadline: float,
                    start: int = 0) -> str | None:
    match = wait_log_match(log_path,
                           rf"apps: window {re.escape(app)} FAILED[^\r\n]*",
                           deadline, start)
    return match.group(0).strip() if match else None


def window_stem(profile: str, bios: bool, iso: bool) -> str:
    if iso:
        medium = "iso"
    elif bios:
        medium = "bios"
    else:
        medium = "disk"
    return f"artifacts/flarium-smoke-{profile}-{medium}"


def prove_window_stage(sock: str, ppm: str, log_path: str, stem: str,
                       timeout: float) -> bool:
    """Open all five Flair apps on the real Plasma session and judge the glass.

    The guest helper flarium-window-proof launches each app through its real
    desktop entry, reports the X server's window rectangle on the serial port,
    and holds the window open. This host script takes a real QEMU screendump
    for each app, saves it under artifacts/, and compares the real pixels with
    the bare desktop captured before the apps opened. For Flair Store it also
    captures the missing-package error state and measures the red banner and
    error-text pixels against the idle Store window.
    """
    logfile = f"{stem}-windows.log"
    os.makedirs(os.path.dirname(os.path.abspath(logfile)), exist_ok=True)
    log_handle = open(logfile, "w", encoding="utf-8")
    log_handle.write("# FlairiumOS Full window proof: real QEMU screendumps and pixel judgements\n")

    def note(text: str) -> None:
        log_handle.write(text + "\n")
        log_handle.flush()

    try:
        if BARE_SCREEN is None:
            text = "apps: window proof FAILED (no bare desktop framebuffer was captured before the apps opened)"
            note(text)
            report("FAIL", "window", text, f"see {logfile}")
            return False
        command = "/usr/local/bin/flarium-window-proof --store-password flarium"
        offset = len(read_log(log_path))
        type_text(sock, command)
        note(f"# guest helper command typed in the desktop konsole: {command}")
        all_ok = True
        for app in WINDOW_APPS:
            shown = wait_log_match(
                log_path,
                rf"apps: window {re.escape(app)} shown (\d+)x(\d+) at (-?\d+),(-?\d+)"
                r"[^\r\n]*?entry=(\S+)",
                time.monotonic() + 100, offset)
            if shown is None:
                failed = wait_log_failed(log_path, app, time.monotonic() + 2, offset)
                text = failed or (f"apps: window {app} FAILED (no shown marker from "
                                  "flarium-window-proof within 100 s)")
                note(text)
                report("FAIL", "window", text, f"see {log_path} and {logfile}")
                return False
            gw, gh, gx, gy = (int(shown.group(1)), int(shown.group(2)),
                              int(shown.group(3)), int(shown.group(4)))
            entry = shown.group(5)
            note(f"# {app}: real desktop entry {entry}; X window {gw}x{gh} at {gx},{gy}")
            # Give the newly mapped window time to paint its first frame, then
            # wait for two equal screendumps so the saved PNG is the settled app.
            time.sleep(2.0)
            previous = None
            shot = None
            for _ in range(12):
                shot = screendump(sock, ppm)
                if shot is not None and shot == previous:
                    break
                previous = shot
                time.sleep(0.4)
            if shot is None:
                text = f"apps: window {app} FAILED (QEMU wrote no screendump)"
                note(text)
                report("FAIL", "window", text, f"see {log_path}")
                return False
            png_path = f"{stem}-{app}.png"
            ok_app, line, parsed = judge_window_pixels(
                app, BARE_SCREEN, shot, gx, gy, gw, gh, png_path, log_handle)
            report("PASS" if ok_app else "FAIL", "window", line,
                   None if ok_app else f"see {png_path}")
            if not ok_app:
                all_ok = False

            if app == "flarium-store":
                err = wait_log_match(
                    log_path,
                    r"apps: window flarium-store error-up (\d+)x(\d+) at (-?\d+),(-?\d+)"
                    r"[^\r\n]*?package=(\S+)",
                    time.monotonic() + 80, offset)
                if err is None:
                    failed = wait_log_failed(log_path, app, time.monotonic() + 2, offset)
                    text = failed or ("apps: window flarium-store error FAILED "
                                      "(no error-up marker from the real Store window)")
                    note(text)
                    report("FAIL", "window", text, f"see {log_path} and {logfile}")
                    return False
                ew, eh, ex, ey = (int(err.group(1)), int(err.group(2)),
                                  int(err.group(3)), int(err.group(4)))
                package = err.group(5)
                error_shot = screendump(sock, ppm)
                if error_shot is None:
                    text = "apps: window flarium-store error FAILED (QEMU wrote no screendump)"
                    note(text)
                    report("FAIL", "window", text, f"see {log_path}")
                    return False
                error_png = f"{stem}-flarium-store-error.png"
                if parsed is None:
                    ok_err, err_line = False, "apps: window flarium-store error FAILED (no idle Store framebuffer)"
                else:
                    ok_err, err_line = judge_store_error_pixels(
                        parsed, error_shot, ex, ey, ew, eh, error_png, log_handle)
                report("PASS" if ok_err else "FAIL", "window", err_line,
                       None if ok_err else f"see {error_png}")
                if not ok_err:
                    all_ok = False
                still = wait_log_match(
                    log_path,
                    r"apps: window flarium-store error-still-open ok[^\r\n]*",
                    time.monotonic() + 45, offset)
                if still is None:
                    failed = wait_log_match(
                        log_path,
                        r"apps: window flarium-store error-still-open FAILED[^\r\n]*",
                        time.monotonic() + 2, offset)
                    text = (failed.group(0).strip() if failed else
                            f"apps: window flarium-store error-still-open FAILED "
                            f"(window did not stay open after the error screenshot; "
                            f"package={package})")
                    note(text)
                    report("FAIL", "window", text, f"see {log_path} and {logfile}")
                    return False
                note(still.group(0).strip())
                report("PASS", "window", still.group(0).strip())
            else:
                still = wait_log_match(
                    log_path,
                    rf"apps: window {re.escape(app)} still-open ok[^\r\n]*",
                    time.monotonic() + 45, offset)
                if still is None:
                    failed = wait_log_match(
                        log_path,
                        rf"apps: window {re.escape(app)} (?:still-open FAILED|FAILED)[^\r\n]*",
                        time.monotonic() + 2, offset)
                    text = (failed.group(0).strip() if failed else
                            f"apps: window {app} FAILED (window did not report still-open)")
                    note(text)
                    report("FAIL", "window", text, f"see {log_path} and {logfile}")
                    return False
                note(still.group(0).strip())

            closed = wait_log_match(
                log_path,
                rf"apps: window {re.escape(app)} closed ok[^\r\n]*",
                time.monotonic() + 35, offset)
            if closed is None:
                failed = wait_log_match(
                    log_path,
                    rf"apps: window {re.escape(app)} close FAILED[^\r\n]*",
                    time.monotonic() + 2, offset)
                text = (failed.group(0).strip() if failed else
                        f"apps: window {app} close FAILED (window did not close)")
                note(text)
                report("FAIL", "window", text, f"see {log_path} and {logfile}")
                return False
            note(closed.group(0).strip())

        done = wait_log_match(log_path,
                              r"apps: window proof done ok[^\r\n]*",
                              time.monotonic() + 45, offset)
        if done is None:
            failed = wait_log_match(log_path,
                                    r"apps: window proof done FAILED[^\r\n]*",
                                    time.monotonic() + 2, offset)
            text = (failed.group(0).strip() if failed else
                    "apps: window proof FAILED (helper printed no successful done line)")
            note(text)
            report("FAIL", "window", text, f"see {log_path} and {logfile}")
            return False
        note(done.group(0).strip())
        report("PASS", "window", f"five Flair app windows drawn and judged on the "
               f"real QEMU screendumps; Store error banner measured; screenshots "
               f"and numbers in {logfile}")
        return all_ok
    finally:
        log_handle.close()



def settled_screendump(sock: str, ppm: str) -> bytes | None:
    """Take a QEMU screendump once the picture is stable (two equal frames)."""
    time.sleep(1.4)
    previous = None
    shot = None
    for _ in range(16):
        shot = screendump(sock, ppm)
        if shot is not None and shot == previous:
            return shot
        previous = shot
        time.sleep(0.4)
    return shot


def judge_settings_appearance(label: str, shot: bytes, gx: int, gy: int,
                              gw: int, gh: int, want: str, png_path: str,
                              log_handle,
                              previous: tuple[int, int, bytes] | None = None) -> tuple[bool, str, tuple[int, int, bytes] | None]:
    """Judge the Flair Settings window on a real QEMU screendump.

    The appearance page highlights the chosen button in ember orange (#f2762e):
    EMBER sits in the left half of the window, BREEZE DARK in the right half.
    The judge counts orange pixels in each half and distinct colours in the
    window rectangle, and (when given) changed window pixels from the previous
    shot. Nothing is painted here.
    """
    write_ppm_png(shot, png_path)
    width, height, pixels = parse_ppm(shot)
    rect = clamp_window(gx, gy, gw, gh, width, height)
    if rect is None:
        line = (f"apps: settings {label} appearance={want} FAILED (window rectangle "
                f"{gw} x {gh} at {gx},{gy} is outside the {width}x{height} screen or too small)")
        log_handle.write(line + "\n")
        return False, line, (width, height, pixels)
    rx, ry, rw, rh = rect
    half = rx + rw // 2
    step = 2
    stride = width * 3
    left = right = 0
    colours = set()
    changed = 0
    total = 0
    prev_pixels = None
    if previous is not None and (previous[0], previous[1]) == (width, height):
        prev_pixels = previous[2]
    for y in range(ry, ry + rh, step):
        off = y * stride
        for x in range(rx, rx + rw, step):
            i = off + x * 3
            r, g, b = pixels[i], pixels[i + 1], pixels[i + 2]
            colours.add((r >> 3, g >> 3, b >> 3))
            total += 1
            if abs(r - 242) <= 30 and abs(g - 118) <= 30 and abs(b - 46) <= 30:
                if x < half:
                    left += 1
                else:
                    right += 1
            if prev_pixels is not None:
                if (abs(r - prev_pixels[i]) > 16 or abs(g - prev_pixels[i + 1]) > 16
                        or abs(b - prev_pixels[i + 2]) > 16):
                    changed += 1
    ncolours = len(colours)
    if want == "breeze":
        ok = right >= 250 and ncolours >= 16 and (prev_pixels is None or changed >= 400)
    else:
        ok = left >= 250 and right <= 80 and ncolours >= 16 and (prev_pixels is None or changed >= 400)
    changed_text = (f"; {changed} of {total} sampled window pixels changed from the previous shot"
                    if prev_pixels is not None else "")
    if ok:
        line = (f"apps: settings {label} appearance={want} on glass ok (window {rw} x {rh} at "
                f"{rx},{ry}: right-half orange highlight pixels {right}, left-half {left}, "
                f"{ncolours} distinct colours{changed_text}; sampled every {step} px; saved {png_path})")
        log_handle.write(line + "\n")
        return True, line, (width, height, pixels)
    line = (f"apps: settings {label} appearance={want} FAILED (window {rw} x {rh} at {rx},{ry}: "
            f"right-half orange highlight pixels {right}, left-half {left}, "
            f"{ncolours} distinct colours{changed_text}; saved {png_path})")
    log_handle.write(line + "\n")
    return False, line, (width, height, pixels)


def judge_settings_error(error_shot: bytes, idle: tuple[int, int, bytes],
                         gx: int, gy: int, gw: int, gh: int,
                         png_path: str, log_handle) -> tuple[bool, str]:
    """Judge the Flair Settings error banner on the real screendump.

    The error banner is red #5a1f1f with light text #ffd6cf in the QML; the
    check measures changed window pixels against the idle window, red banner
    pixels, their bounding box and error-text-colour pixels inside it.
    """
    write_ppm_png(error_shot, png_path)
    width, height, pixels = parse_ppm(error_shot)
    iw, ih, idle_pixels = idle
    if (iw, ih) != (width, height):
        line = (f"apps: settings error on glass FAILED (idle {iw}x{ih} and error shot "
                f"{width}x{height} differ)")
        log_handle.write(line + "\n")
        return False, line
    rect = clamp_window(gx, gy, gw, gh, width, height)
    if rect is None:
        line = (f"apps: settings error on glass FAILED (window rectangle {gw} x {gh} "
                f"at {gx},{gy} is outside the screen)")
        log_handle.write(line + "\n")
        return False, line
    rx, ry, rw, rh = rect
    step = 2
    stride = width * 3
    changed = 0
    total = 0
    red = 0
    minx, maxx = width, -1
    miny, maxy = height, -1
    for y in range(ry, ry + rh, step):
        off = y * stride
        for x in range(rx, rx + rw, step):
            i = off + x * 3
            total += 1
            r, g, b = pixels[i], pixels[i + 1], pixels[i + 2]
            if (abs(r - idle_pixels[i]) > 16 or abs(g - idle_pixels[i + 1]) > 16
                    or abs(b - idle_pixels[i + 2]) > 16):
                changed += 1
            if abs(r - 90) <= 28 and abs(g - 31) <= 22 and abs(b - 31) <= 22:
                red += 1
                minx = min(minx, x)
                maxx = max(maxx, x)
                miny = min(miny, y)
                maxy = max(maxy, y)
    text = 0
    if maxx >= minx and maxy >= miny:
        for y in range(miny, maxy + 1, step):
            off = y * stride
            for x in range(minx, maxx + 1, step):
                i = off + x * 3
                r, g, b = pixels[i], pixels[i + 1], pixels[i + 2]
                if (abs(r - 255) <= 18 and abs(g - 214) <= 18
                        and abs(b - 207) <= 18):
                    text += 1
    bbox_w = (maxx - minx + step) if maxx >= minx else 0
    bbox_h = (maxy - miny + step) if maxy >= miny else 0
    ok = (changed >= 500 and red >= 200 and bbox_w >= 200 and bbox_h >= 16
          and text >= 30)
    if ok:
        line = (f"apps: settings error on glass ok (window {rw} x {rh} at {rx},{ry}: "
                f"{changed} of {total} sampled window pixels changed from the idle window; "
                f"{red} red error-banner pixels in bbox {bbox_w} x {bbox_h} at {minx},{miny}; "
                f"{text} error-text-colour pixels inside the banner; sampled every {step} px; "
                f"saved {png_path})")
        log_handle.write(line + "\n")
        return True, line
    line = (f"apps: settings error on glass FAILED (window {rw} x {rh} at {rx},{ry}: "
            f"{changed} of {total} sampled window pixels changed from the idle window; "
            f"{red} red error-banner pixels in bbox {bbox_w} x {bbox_h}; {text} "
            f"error-text-colour pixels inside it; saved {png_path})")
    log_handle.write(line + "\n")
    return False, line


def wait_settings_done(log_path: str, offset: int, note, label: str,
                       secs: float = 70.0) -> tuple[bool, str]:
    """Wait for the helper's still-open, closed and done lines for one step."""
    for name, pattern in (
            ("still-open", r"apps: settings still-open ok[^\r\n]*"),
            ("closed", r"apps: settings closed ok[^\r\n]*"),
            ("done", r"apps: settings done ok[^\r\n]*")):
        match = wait_log_match(log_path, pattern, time.monotonic() + secs, offset)
        if match is None:
            bad = wait_log_match(log_path, r"apps: settings [^\r\n]*FAILED[^\r\n]*",
                                 time.monotonic() + 2, offset)
            text = (bad.group(0).strip() if bad else
                    f"apps: settings {label} FAILED (no {name} line from flarium-window-proof)")
            note(text)
            return False, text
        note(match.group(0).strip())
    return True, ""


def reboot_guest(sock: str, log_path: str, timeout: float, note,
                 report) -> bool:
    """Reboot the guest from the desktop user's shell and log back in.

    The disk is a writable per-run copy, so the reboot keeps the user's home
    and /etc/flarium/setup.conf. QEMU is started without -no-reboot, so the
    real guest reboot starts a second boot in the same QEMU process.
    """
    offset = len(read_log(log_path))
    note("# reboot: typed 'sync' then 'doas reboot' in the desktop konsole as the desktop user")
    type_text(sock, "sync")
    time.sleep(1.5)
    type_text(sock, "doas reboot")
    time.sleep(1.5)
    type_text(sock, "flarium")
    prompt = wait_log_match(log_path, r"Password for flarium:", time.monotonic() + 180, offset)
    if prompt is None:
        line = "apps: settings reboot FAILED (the guest did not come back to the login prompt in 180 s)"
        note(line)
        report("FAIL", "settings", line, f"see {log_path}")
        return False
    send_keys(sock, "flarium")
    accepted = wait_log_match(log_path, r"LOGIN ACCEPTED: flarium", time.monotonic() + 60, offset)
    if accepted is None:
        line = "apps: settings reboot FAILED (login was not accepted after the restart)"
        note(line)
        report("FAIL", "settings", line, f"see {log_path}")
        return False
    limit = max(timeout, 240.0)
    start = time.monotonic()
    for marker in ("kwin + plasmashell started",
                   "look:   colour scheme "):
        found = wait_log_match(log_path, re.escape(marker) + r"[^\r\n]*",
                               time.monotonic() + max(30.0, limit - (time.monotonic() - start)),
                               offset)
        if found is None:
            line = (f"apps: settings reboot FAILED (after the restart the log has no "
                    f"'{marker}' line)")
            note(line)
            report("FAIL", "settings", line, f"see {log_path}")
            return False
    time.sleep(8)
    note("# guest restarted and came back to the Plasma session with the same disk")
    return True


def prove_settings_stage(sock: str, ppm: str, log_path: str, stem: str,
                         timeout: float) -> bool:
    """Prove Flair Settings is honest and its changes survive a guest restart.

    Runs as the normal desktop user in the real Full Plasma session:
    - change appearance to breeze through the real Settings window, judge the
      refreshed highlight on the QEMU screendump, and watch the helper read
      settings.conf and kdeglobals back;
    - turn night colour on and check kwinrc plus KWin's own NightLight D-Bus
      properties (enabled, running, constant mode);
    - prove the CLI fails with a non-zero exit when the apply tool is missing;
    - prove the window shows the real error banner on the glass and stays
      usable (follow-up action succeeds in the same window);
    - reboot the guest and prove appearance is still breeze on the glass and
      night colour is still on/running in KWin;
    - change back to ember and night off, reboot again, and prove both stuck.
    """
    logfile = f"{stem}-settings.log"
    os.makedirs(os.path.dirname(os.path.abspath(logfile)), exist_ok=True)
    log_handle = open(logfile, "w", encoding="utf-8")
    log_handle.write("# FlairiumOS Full Flair Settings proof: real QEMU screendumps, real files and KWin D-Bus, guest restarts\n")

    def note(text: str) -> None:
        log_handle.write(text + "\n")
        log_handle.flush()

    ok_all = True

    def fail_step(label: str, text: str) -> bool:
        nonlocal ok_all
        note(text)
        report("FAIL", "settings", text, f"see {log_path} and {logfile}")
        ok_all = False
        return False

    try:
        # ---- boot 1: appearance ember -> breeze through the real window ----
        offset = len(read_log(log_path))
        cmd = "/usr/local/bin/flarium-window-proof --settings-change appearance breeze --hold 12"
        note(f"# boot 1 konsole command: {cmd}")
        type_text(sock, cmd)
        shown = wait_log_match(log_path, r"apps: settings shown (\d+)x(\d+) at (-?\d+),(-?\d+)",
                               time.monotonic() + 50, offset)
        if shown is None:
            fail_step("appearance", "apps: settings appearance breeze FAILED (no shown line from the real Settings window)")
            return False
        gw, gh, gx, gy = (int(shown.group(1)), int(shown.group(2)),
                          int(shown.group(3)), int(shown.group(4)))
        note(f"# Settings window: X window {gw}x{gh} at {gx},{gy}")
        time.sleep(1.5)
        ember_shot = settled_screendump(sock, ppm)
        if ember_shot is None:
            fail_step("appearance", "apps: settings appearance ember FAILED (QEMU wrote no screendump)")
            return False
        ok_ember, line, parsed_ember = judge_settings_appearance(
            "before", ember_shot, gx, gy, gw, gh, "ember",
            f"{stem}-settings-ember.png", log_handle)
        note(line)
        report("PASS" if ok_ember else "FAIL", "settings", line, None if ok_ember else f"see {logfile}")
        ok_all = ok_all and ok_ember

        applied = wait_log_match(
            log_path,
            r"apps: settings change appearance breeze applied settings\.conf=breeze "
            r"kdeglobals=BreezeDark[^\r\n]*ok",
            time.monotonic() + 75, offset)
        if applied is None:
            bad = wait_log_match(log_path, r"apps: settings [^\r\n]*FAILED[^\r\n]*",
                                 time.monotonic() + 2, offset)
            fail_step("appearance", bad.group(0).strip() if bad else
                      "apps: settings appearance breeze FAILED (the window did not apply breeze and the files do not say breeze/BreezeDark)")
            return False
        note(applied.group(0).strip())
        time.sleep(1.0)
        breeze_shot = settled_screendump(sock, ppm)
        if breeze_shot is None:
            fail_step("appearance", "apps: settings appearance breeze FAILED (QEMU wrote no screendump)")
            return False
        ok_breeze, line, parsed_breeze = judge_settings_appearance(
            "after", breeze_shot, gx, gy, gw, gh, "breeze",
            f"{stem}-settings-breeze.png", log_handle, previous=parsed_ember)
        note(line)
        report("PASS" if ok_breeze else "FAIL", "settings", line, None if ok_breeze else f"see {logfile}")
        ok_all = ok_all and ok_breeze
        ok_done, text = wait_settings_done(log_path, offset, note, "appearance breeze")
        if not ok_done:
            report("FAIL", "settings", text, f"see {log_path} and {logfile}")
            return False

        # ---- boot 1: night colour on ----
        offset = len(read_log(log_path))
        cmd = "/usr/local/bin/flarium-window-proof --settings-change night on --hold 10"
        note(f"# boot 1 konsole command: {cmd}")
        type_text(sock, cmd)
        shown = wait_log_match(log_path, r"apps: settings shown (\d+)x(\d+) at (-?\d+),(-?\d+)",
                               time.monotonic() + 50, offset)
        if shown is None:
            fail_step("night", "apps: settings night on FAILED (no shown line from the real Settings window)")
            return False
        ngw, ngh, ngx, ngy = (int(shown.group(1)), int(shown.group(2)),
                              int(shown.group(3)), int(shown.group(4)))
        applied = wait_log_match(
            log_path,
            r"apps: settings change night on applied kwinrc=Active=true enabled=true "
            r"running=true mode=3[^\r\n]*ok",
            time.monotonic() + 75, offset)
        if applied is None:
            bad = wait_log_match(log_path, r"apps: settings [^\r\n]*FAILED[^\r\n]*",
                                 time.monotonic() + 2, offset)
            fail_step("night", bad.group(0).strip() if bad else
                      "apps: settings night on FAILED (kwinrc or KWin NightLight did not report on/running)")
            return False
        note(applied.group(0).strip())
        night_on_shot = settled_screendump(sock, ppm)
        if night_on_shot is None:
            fail_step("night", "apps: settings night on FAILED (QEMU wrote no screendump)")
            return False
        # The window is on the Night Light page here (the NIGHT ON button is
        # highlighted), so the appearance buttons are not on screen. Save the
        # real screendump for the record; the state is judged from kwinrc and
        # KWin's own NightLight D-Bus values printed above.
        write_ppm_png(night_on_shot, f"{stem}-settings-night-on.png")
        note(f"apps: settings night-on screen ok (window {ngw} x {ngh} at {ngx},{ngy} on the Night Light page; saved {stem}-settings-night-on.png)")
        report("PASS", "settings",
               "night colour on: helper read kwinrc NightColor Active=true and KWin D-Bus reports enabled=true running=true mode=3")
        ok_done, text = wait_settings_done(log_path, offset, note, "night on")
        if not ok_done:
            report("FAIL", "settings", text, f"see {log_path} and {logfile}")
            return False

        # ---- boot 1: CLI failure with the real apply tool missing ----
        offset = len(read_log(log_path))
        cmd = "/usr/local/bin/flarium-window-proof --settings-cli-fail"
        note(f"# boot 1 konsole command (runs the real Settings CLI with the apply tool missing): {cmd}")
        type_text(sock, cmd)
        cli_match = wait_log_match(
            log_path, r"apps: settings cli exit=(\d+) output=\"([^\"]*)\"",
            time.monotonic() + 30, offset)
        if cli_match is None:
            fail_step("cli", "apps: settings CLI FAILED (no exit code printed on the serial port)")
            return False
        rc = int(cli_match.group(1))
        output = cli_match.group(2)
        has_plain_error = ("appearance breeze FAILED" in output
                           and "no-such-plasma-apply-colorscheme" in output
                           and "not changed" in output)
        if rc != 0 and has_plain_error:
            line = (f"apps: settings CLI missing apply tool failed plainly: exit {rc}, error text \"{output}\" "
                    "names no-such-plasma-apply-colorscheme and says the scheme was not changed")
            note(line)
            report("PASS", "settings", line)
        else:
            fail_step("cli", f"apps: settings CLI FAILED (exit {rc}, plain error text present={has_plain_error}; output={output!r})")
            return False
        time.sleep(0.8)

        # ---- boot 1: window error on the glass, window stays usable ----
        offset = len(read_log(log_path))
        cmd = "/usr/local/bin/flarium-window-proof --settings-fail appearance breeze --hold 10"
        note(f"# boot 1 konsole command (window failure): {cmd}")
        type_text(sock, cmd)
        shown = wait_log_match(log_path, r"apps: settings shown (\d+)x(\d+) at (-?\d+),(-?\d+)",
                               time.monotonic() + 50, offset)
        if shown is None:
            fail_step("error", "apps: settings window error FAILED (no shown line)")
            return False
        egw, egh, egx, egy = (int(shown.group(1)), int(shown.group(2)),
                              int(shown.group(3)), int(shown.group(4)))
        time.sleep(1.5)
        idle_fail_shot = settled_screendump(sock, ppm)
        failed_as_expected = wait_log_match(
            log_path,
            r"apps: settings change appearance breeze failed-as-expected "
            r"error=\"[^\"]+\" settings\.conf=breeze unchanged=true ok",
            time.monotonic() + 60, offset)
        if failed_as_expected is None or idle_fail_shot is None:
            bad = wait_log_match(log_path, r"apps: settings [^\r\n]*FAILED[^\r\n]*",
                                 time.monotonic() + 2, offset)
            fail_step("error", bad.group(0).strip() if bad else
                      "apps: settings window error FAILED (no honest failed-as-expected line)")
            return False
        note(failed_as_expected.group(0).strip())
        error_shot = settled_screendump(sock, ppm)
        if error_shot is None:
            fail_step("error", "apps: settings window error FAILED (QEMU wrote no screendump)")
            return False
        ok_err, err_line = judge_settings_error(
            error_shot, parse_ppm(idle_fail_shot), egx, egy, egw, egh,
            f"{stem}-settings-error.png", log_handle)
        note(err_line)
        report("PASS" if ok_err else "FAIL", "settings", err_line, None if ok_err else f"see {logfile}")
        ok_all = ok_all and ok_err
        recovered = wait_log_match(
            log_path, r"apps: settings recovered ok[^\r\n]*",
            time.monotonic() + 40, offset)
        if recovered is None:
            fail_step("error", "apps: settings recovered FAILED (the window did not stay usable after the error)")
            return False
        note(recovered.group(0).strip())
        report("PASS", "settings",
               "failed appearance action left the Settings window open and usable: the same window then ran a follow-up action ok")
        ok_done, text = wait_settings_done(log_path, offset, note, "window error")
        if not ok_done:
            report("FAIL", "settings", text, f"see {log_path} and {logfile}")
            return False

        # ---- reboot 1, prove breeze and night on survived ----
        note("# ---- guest restart 1: prove breeze and night colour on survive ----")
        if not reboot_guest(sock, log_path, timeout, note, report):
            return False
        open_konsole(sock)

        offset = len(read_log(log_path))
        cmd = "/usr/local/bin/flarium-window-proof --settings-check --hold 12"
        note(f"# boot 2 konsole command: {cmd}")
        type_text(sock, cmd)
        shown = wait_log_match(log_path, r"apps: settings shown (\d+)x(\d+) at (-?\d+),(-?\d+)",
                               time.monotonic() + 50, offset)
        if shown is None:
            fail_step("reboot", "apps: settings check FAILED after restart 1 (no shown line)")
            return False
        rgw, rgh, rgx, rgy = (int(shown.group(1)), int(shown.group(2)),
                              int(shown.group(3)), int(shown.group(4)))
        check = wait_log_match(
            log_path,
            r"apps: settings check appearance=breeze kdeglobals=BreezeDark night=on "
            r"kwinrc=true kwin_enabled=true kwin_running=true kwin_mode=3[^\r\n]*"
            r"window_appearance=breeze window_night=on ok",
            time.monotonic() + 40, offset)
        if check is None:
            bad = wait_log_match(log_path, r"apps: settings check[^\r\n]*|[^\r\n]*settings[^\r\n]*FAILED[^\r\n]*",
                                 time.monotonic() + 2, offset)
            fail_step("reboot", bad.group(0).strip() if bad else
                      "apps: settings check FAILED after restart 1 (files or KWin NightLight wrong)")
            return False
        note(check.group(0).strip())
        time.sleep(1.5)
        after1_shot = settled_screendump(sock, ppm)
        if after1_shot is None:
            fail_step("reboot", "apps: settings after restart 1 FAILED (QEMU wrote no screendump)")
            return False
        ok_after1, line, _ = judge_settings_appearance(
            "after-restart-1", after1_shot, rgx, rgy, rgw, rgh, "breeze",
            f"{stem}-settings-after-restart-1.png", log_handle)
        note(line)
        report("PASS" if ok_after1 else "FAIL", "settings", line, None if ok_after1 else f"see {logfile}")
        ok_all = ok_all and ok_after1
        report("PASS", "settings",
               "after restart 1: settings.conf says breeze, kdeglobals ColorScheme=BreezeDark, "
               "kwinrc Active=true and KWin NightLight reports enabled=true running=true mode=3")
        ok_done, text = wait_settings_done(log_path, offset, note, "check after restart 1")
        if not ok_done:
            report("FAIL", "settings", text, f"see {log_path} and {logfile}")
            return False

        # ---- boot 2: set appearance back to ember ----
        offset = len(read_log(log_path))
        cmd = "/usr/local/bin/flarium-window-proof --settings-change appearance ember --hold 12"
        note(f"# boot 2 konsole command: {cmd}")
        type_text(sock, cmd)
        shown = wait_log_match(log_path, r"apps: settings shown (\d+)x(\d+) at (-?\d+),(-?\d+)",
                               time.monotonic() + 50, offset)
        if shown is None:
            fail_step("ember", "apps: settings appearance ember FAILED (no shown line)")
            return False
        bgw, bgh, bgx, bgy = (int(shown.group(1)), int(shown.group(2)),
                              int(shown.group(3)), int(shown.group(4)))
        time.sleep(1.5)
        before_ember_shot = settled_screendump(sock, ppm)
        if before_ember_shot is None:
            fail_step("ember", "apps: settings appearance ember FAILED (QEMU wrote no screendump)")
            return False
        ok_before, line, parsed_before = judge_settings_appearance(
            "before-ember", before_ember_shot, bgx, bgy, bgw, bgh, "breeze",
            f"{stem}-settings-before-ember.png", log_handle)
        note(line)
        ok_all = ok_all and ok_before
        applied = wait_log_match(
            log_path,
            r"apps: settings change appearance ember applied settings\.conf=ember "
            r"kdeglobals=Flarium[^\r\n]*ok",
            time.monotonic() + 75, offset)
        if applied is None:
            bad = wait_log_match(log_path, r"apps: settings [^\r\n]*FAILED[^\r\n]*",
                                 time.monotonic() + 2, offset)
            fail_step("ember", bad.group(0).strip() if bad else
                      "apps: settings appearance ember FAILED (files do not say ember/Flarium)")
            return False
        note(applied.group(0).strip())
        time.sleep(1.0)
        ember2_shot = settled_screendump(sock, ppm)
        if ember2_shot is None:
            fail_step("ember", "apps: settings appearance ember FAILED (QEMU wrote no screendump)")
            return False
        ok_ember2, line, _ = judge_settings_appearance(
            "back-to-ember", ember2_shot, bgx, bgy, bgw, bgh, "ember",
            f"{stem}-settings-ember-2.png", log_handle, previous=parsed_before)
        note(line)
        report("PASS" if ok_ember2 else "FAIL", "settings", line, None if ok_ember2 else f"see {logfile}")
        ok_all = ok_all and ok_ember2
        ok_done, text = wait_settings_done(log_path, offset, note, "appearance ember")
        if not ok_done:
            report("FAIL", "settings", text, f"see {log_path} and {logfile}")
            return False

        # ---- boot 2: night colour off ----
        offset = len(read_log(log_path))
        cmd = "/usr/local/bin/flarium-window-proof --settings-change night off --hold 10"
        note(f"# boot 2 konsole command: {cmd}")
        type_text(sock, cmd)
        shown = wait_log_match(log_path, r"apps: settings shown (\d+)x(\d+) at (-?\d+),(-?\d+)",
                               time.monotonic() + 50, offset)
        if shown is None:
            fail_step("night-off", "apps: settings night off FAILED (no shown line)")
            return False
        applied = wait_log_match(
            log_path,
            r"apps: settings change night off applied kwinrc=Active=false enabled=false "
            r"running=false[^\r\n]*ok",
            time.monotonic() + 75, offset)
        if applied is None:
            bad = wait_log_match(log_path, r"apps: settings [^\r\n]*FAILED[^\r\n]*",
                                 time.monotonic() + 2, offset)
            fail_step("night-off", bad.group(0).strip() if bad else
                      "apps: settings night off FAILED (kwinrc or KWin NightLight did not report off)")
            return False
        note(applied.group(0).strip())
        report("PASS", "settings",
               "night colour off: helper read kwinrc NightColor Active=false and KWin D-Bus reports enabled=false running=false")
        ok_done, text = wait_settings_done(log_path, offset, note, "night off")
        if not ok_done:
            report("FAIL", "settings", text, f"see {log_path} and {logfile}")
            return False

        # ---- reboot 2, prove ember and night off survived ----
        note("# ---- guest restart 2: prove ember and night colour off survive ----")
        if not reboot_guest(sock, log_path, timeout, note, report):
            return False
        open_konsole(sock)

        offset = len(read_log(log_path))
        cmd = "/usr/local/bin/flarium-window-proof --settings-check --hold 12"
        note(f"# boot 3 konsole command: {cmd}")
        type_text(sock, cmd)
        shown = wait_log_match(log_path, r"apps: settings shown (\d+)x(\d+) at (-?\d+),(-?\d+)",
                               time.monotonic() + 50, offset)
        if shown is None:
            fail_step("reboot2", "apps: settings check FAILED after restart 2 (no shown line)")
            return False
        fgw, fgh, fgx, fgy = (int(shown.group(1)), int(shown.group(2)),
                              int(shown.group(3)), int(shown.group(4)))
        check = wait_log_match(
            log_path,
            r"apps: settings check appearance=ember kdeglobals=Flarium night=off "
            r"kwinrc=false kwin_enabled=false kwin_running=false[^\r\n]*"
            r"window_appearance=ember window_night=off ok",
            time.monotonic() + 40, offset)
        if check is None:
            bad = wait_log_match(log_path, r"apps: settings check[^\r\n]*|[^\r\n]*settings[^\r\n]*FAILED[^\r\n]*",
                                 time.monotonic() + 2, offset)
            fail_step("reboot2", bad.group(0).strip() if bad else
                      "apps: settings check FAILED after restart 2 (files or KWin NightLight wrong)")
            return False
        note(check.group(0).strip())
        time.sleep(1.5)
        after2_shot = settled_screendump(sock, ppm)
        if after2_shot is None:
            fail_step("reboot2", "apps: settings after restart 2 FAILED (QEMU wrote no screendump)")
            return False
        ok_after2, line, _ = judge_settings_appearance(
            "after-restart-2", after2_shot, fgx, fgy, fgw, fgh, "ember",
            f"{stem}-settings-after-restart-2.png", log_handle)
        note(line)
        report("PASS" if ok_after2 else "FAIL", "settings", line, None if ok_after2 else f"see {logfile}")
        ok_all = ok_all and ok_after2
        report("PASS", "settings",
               "after restart 2: settings.conf says ember, kdeglobals ColorScheme=Flarium, "
               "kwinrc Active=false and KWin NightLight reports enabled=false running=false")
        ok_done, text = wait_settings_done(log_path, offset, note, "check after restart 2")
        if not ok_done:
            report("FAIL", "settings", text, f"see {log_path} and {logfile}")
            return False

        if ok_all:
            report("PASS", "settings",
                   f"Flair Settings proof done: appearance breeze/ember changed through the real window and survived two guest restarts on the glass; night colour on/off reached KWin NightLight and survived two restarts; missing apply tool failed plainly in CLI and on the glass; screenshots and numbers in {logfile}")
        else:
            report("FAIL", "settings", f"one or more Settings pixel judgements failed; see {logfile}")
        return ok_all
    finally:
        log_handle.close()


def find_release_iso() -> str | None:
    """The newest .iso in dist/release, or None when there is not one."""
    folder = os.path.join(REPO, "dist", "release")
    try:
        names = [os.path.join(folder, n) for n in os.listdir(folder)
                 if n.endswith(".iso")]
    except OSError:
        return None
    names = [n for n in names if os.path.isfile(n) and os.path.getsize(n) > 0]
    if not names:
        return None
    return max(names, key=os.path.getmtime)


def find_qemu() -> str | None:
    found = shutil.which("qemu-system-x86_64")
    if found:
        return found
    local = os.path.join(REPO, "toolchain", "bin", "qemu-system-x86_64")
    return local if os.access(local, os.X_OK) else None


def find_ovmf() -> tuple[str, str] | None:
    for base in (os.path.join(REPO, "toolchain", "disk", "usr", "share", "OVMF"),
                 "/usr/share/OVMF",
                 "/usr/share/edk2/ovmf",
                 "/usr/share/edk2-ovmf/x64"):
        code = os.path.join(base, "OVMF_CODE_4M.fd")
        variables = os.path.join(base, "OVMF_VARS_4M.fd")
        if os.path.exists(code) and os.path.exists(variables):
            return code, variables
    return None


def monitor(sock: str, command: str, wait: float = 0.5) -> None:
    """Send one monitor command. The socket is HMP text, one line per command."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(5)
    s.connect(sock)
    time.sleep(0.2)
    try:
        s.recv(65536)
    except (TimeoutError, socket.timeout):
        pass
    s.sendall(command.encode() + b"\n")
    time.sleep(wait)
    s.close()


def screendump(sock: str, ppm: str) -> bytes | None:
    """Ask QEMU for the guest framebuffer and return the file once it is written."""
    try:
        os.unlink(ppm)
    except OSError:
        pass
    monitor(sock, f"screendump {ppm}", wait=0.2)
    deadline = time.monotonic() + 10
    last = -1
    while time.monotonic() < deadline:
        if os.path.exists(ppm):
            size = os.path.getsize(ppm)
            if size > 0 and size == last:
                with open(ppm, "rb") as f:
                    return f.read()
            last = size
        time.sleep(0.2)
    return None


def ppm_to_png(data: bytes, out: str) -> tuple[int, int, int, float]:
    """Write the PPM as a PNG and say what is on it: pixels, colours, lit share."""
    if not data.startswith(b"P6"):
        raise ValueError("the screendump is not a binary PPM")
    fields = data
    header = b""
    for _ in range(3):
        nl = fields.index(b"\n")
        header += fields[: nl + 1]
        fields = fields[nl + 1:]
    parts = header.split()
    width, height, maxval = int(parts[1]), int(parts[2]), int(parts[3])
    if maxval != 255:
        raise ValueError(f"unexpected maxval {maxval}")
    stride = width * 3
    if len(fields) < stride * height:
        raise ValueError(f"short pixel data: {len(fields)} < {stride * height}")

    colours = set()
    lit = 0
    total = 0
    for y in range(0, height, 4):
        row = fields[y * stride:(y + 1) * stride]
        for x in range(0, width, 4):
            r, g, b = row[x * 3:x * 3 + 3]
            total += 1
            if max(r, g, b) > 32:
                lit += 1
            colours.add((r // 8, g // 8, b // 8))

    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw += fields[y * stride:(y + 1) * stride]
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 6))
    png += chunk(b"IEND", b"")
    with open(out, "wb") as f:
        f.write(png)
    return width, height, len(colours), (lit / total if total else 0.0)


def send_keys(sock: str, text: str) -> None:
    """Type text on the guest's emulated keyboard, then press Enter."""
    for char in text:
        key = KEY_NAMES.get(char.lower())
        if key is None:
            raise ValueError(f"no QEMU key for {char!r}")
        monitor(sock, f"sendkey {key}", wait=0.12)
    monitor(sock, "sendkey ret", wait=0.5)


def answer_setup(sock: str, log_path: str, deadline: float,
                 prompts: tuple[tuple[str, str], ...]) -> tuple[bool, str]:
    """Answer the first-boot wizard on tty1 and wait for it to finish.

    A key press can land while the console is still settling -- Plymouth has
    just released the screen -- so the answer is typed again when the guest has
    not moved on. The check is the log growing, not a timer.
    """
    offset = 0
    for question, answer in prompts:
        while time.monotonic() < deadline:
            text = read_log(log_path)
            found = text.find(question, offset)
            if found >= 0:
                offset = found + len(question)
                break
            if "FATAL" in text[offset:]:
                line = [ln for ln in text[offset:].splitlines() if "FATAL" in ln][-1]
                return False, f"the guest stopped during setup: {line.strip()}"
            time.sleep(0.3)
        else:
            return False, f"the setup wizard never asked {question!r}"

        for attempt in range(4):
            before = len(read_log(log_path))
            send_keys(sock, answer)
            waited = time.monotonic() + 5
            while time.monotonic() < waited:
                if len(read_log(log_path)) > before:
                    break
                time.sleep(0.3)
            else:
                if attempt == 3:
                    return False, (f"the wizard did not take the answer to "
                                   f"{question!r} after 4 tries")
                continue
            break

    while time.monotonic() < deadline:
        if "setup: complete" in read_log(log_path):
            break
        time.sleep(0.3)
    else:
        return False, "the setup wizard did not finish after the last answer"

    # The wizard hands over to flarium-login. The password typed in setup is
    # checked there before flarium-session starts the desktop.
    text = read_log(log_path)
    if "no password set, starting the desktop" in text:
        return True, (f"answered {len(prompts)} prompts on the console, "
                      f"record written; the user password is locked, so the "
                      f"session started without a login prompt")
    login_prompt = "Password for flarium:"
    offset = 0
    while time.monotonic() < deadline:
        text = read_log(log_path)
        found = text.find(login_prompt, offset)
        if found >= 0:
            offset = found + len(login_prompt)
            break
        time.sleep(0.3)
    else:
        return False, "flarium-login never asked for the setup user's password"

    for attempt in range(4):
        before = len(read_log(log_path))
        send_keys(sock, "flarium")
        waited = time.monotonic() + 5
        while time.monotonic() < waited:
            if len(read_log(log_path)) > before:
                break
            time.sleep(0.3)
        else:
            if attempt == 3:
                return False, "flarium-login did not take the password after 4 tries"
            continue
        break

    while time.monotonic() < deadline:
        text = read_log(log_path)
        if "LOGIN ACCEPTED: flarium" in text:
            return True, (f"answered {len(prompts)} prompts on the console, "
                          f"record written, login accepted, session started")
        if "LOGIN REFUSED" in text:
            line = [ln for ln in text.splitlines() if "LOGIN REFUSED" in ln][-1]
            return False, f"flarium-login refused the setup password: {line.strip()}"
        time.sleep(0.3)
    return False, "flarium-login did not accept the setup password"


def read_log(path: str) -> str:
    try:
        with open(path, "r", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def wait_for(path: str, text: str, deadline: float, start: int = 0) -> int:
    while time.monotonic() < deadline:
        at = read_log(path).find(text, start)
        if at >= 0:
            return at + len(text)
        time.sleep(0.3)
    return -1


def type_text(sock: str, text: str) -> None:
    """Type one line on the guest's emulated keyboard, then press Enter."""
    for char in text:
        key = KEY_NAMES.get(char)
        if key is None and char.lower() in KEY_NAMES:
            key = "shift-" + KEY_NAMES[char.lower()]
        if key is None:
            raise ValueError(f"no QEMU key for {char!r}")
        monitor(sock, f"sendkey {key}", wait=0.22)
    monitor(sock, "sendkey ret", wait=1.0)


def open_konsole(sock: str) -> None:
    """Open a konsole window from Plasma's launcher with the emulated mouse and
    keyboard, the way a person at the desktop does, and wait for its shell."""
    # The emulated pointer has no absolute position, so it is pushed into the
    # top left corner first; one more move lands on the launcher icon in the
    # bottom left of the panel.
    # Give Plasma a moment to finish starting its launcher and index before the
    # first click; an early click can land before the launcher takes keys.
    time.sleep(8)
    monitor(sock, "mouse_move -3000 -3000", wait=0.5)
    monitor(sock, "mouse_move 30 765", wait=0.8)
    monitor(sock, "mouse_button 1", wait=0.2)
    monitor(sock, "mouse_button 0", wait=0.5)
    time.sleep(6)                        # the launcher maps and takes the keys

    # The word is typed without Enter: Enter would run the first result, which
    # is a System Settings page.  Down selects the second row, whose right-hand
    # entry is "Run konsole"; Enter then starts konsole without a pointer click
    # (the emulated mouse has no absolute coordinates and X accelerates it).
    for char in "konsole":               # the launcher searches as you type
        monitor(sock, f"sendkey {KEY_NAMES[char]}", wait=0.22)
    time.sleep(2.5)
    monitor(sock, "sendkey down", wait=0.5)
    monitor(sock, "sendkey ret", wait=0.6)
    time.sleep(16)                       # konsole starts and takes the focus


def prove_keyboard(log_path: str, sock: str,
                   deadline: float) -> tuple[bool, str]:
    """Open a window on the guest's X display, type into it, read it back.

    The mouse click and every key are the QEMU monitor's, so the guest gets them
    as emulated PS/2 input: the X server, libinput, kwin and the window itself
    all have to work. The click opens Plasma's launcher, the typed word starts a
    konsole window, and the shell in that window copies what is typed next into
    a file. The window then prints that file on the serial port, and the run
    reads it from the log there: the text comes out of the guest, it is not put
    into the log by this script.
    """
    open_konsole(sock)

    type_text(sock, f"echo {KEY_BEGIN} > /dev/ttyS0")
    time.sleep(2)
    # The known string is typed on the keyboard, as part of a command line the
    # shell in the window runs: it writes the string to a file in the guest.
    type_text(sock, f"echo {KEY_TEST} > {KEY_FILE}")
    time.sleep(2)
    type_text(sock, f"cat {KEY_FILE} > /dev/ttyS0")
    time.sleep(2)
    type_text(sock, f"echo {KEY_END} > /dev/ttyS0")
    time.sleep(1.5)

    # The typing above takes about half a minute, whatever the boot's own
    # deadline was, so the read-back gets its own window.
    if wait_for(log_path, KEY_END, min(deadline, time.monotonic() + 120)) < 0:
        return False, (f"the guest never printed {KEY_END} on the serial port, "
                       f"so the konsole window did not take the commands")
    text = read_log(log_path)
    start = text.find(KEY_BEGIN)
    end = text.find(KEY_END, start + 1)
    if start < 0 or end < 0:
        return False, f"the guest printed no {KEY_BEGIN}..{KEY_END} block"
    readback = text[start:end]
    if KEY_TEST not in readback:
        shown = readback.replace("\r", "").strip().splitlines()[:4]
        return False, (f"the window wrote no {KEY_TEST!r}; the guest said: "
                       + " | ".join(line.strip() for line in shown))
    return True, (f"the guest typed {KEY_TEST!r} in a konsole window and read "
                  f"it back on the serial port")


def capture_screen(sock: str, ppm: str, png_path: str, log_path: str,
                   *, min_colours: int = 32, min_lit: float = 0.05,
                   orientation: str | None = None,
                   stable: bool = True,
                   what: str = "desktop") -> tuple[bool, tuple[int, int, int, float] | None]:
    """Take a frame of the guest screen; save it as the profile's PNG.

    The desktop paints in stages: kwin and the panel, then the wallpaper. Keep
    looking until the screen is drawn (and, when asked, the framebuffer has the
    requested orientation), up to 90 s, so a slow first paint is not called a
    blank screen. For a graphical desktop, wait for two equal frames so the PNG
    is the settled desktop (the phone shell adds its icons, wallpaper and bars
    separately); a blinking console cursor does not wait for that. Every profile
    gets its own screenshot file.
    """
    data = None
    stats = None
    end = time.monotonic() + 90
    first = True
    previous = None
    while time.monotonic() < end:
        time.sleep(SETTLE if first else 6)
        first = False
        data = screendump(sock, ppm)
        if data is None:
            break
        stats = ppm_to_png(data, png_path)
        width, height, colours, lit = stats
        oriented = True
        if orientation == "portrait":
            oriented = height > width
        elif orientation == "landscape":
            oriented = width > height
        drawn = colours >= min_colours and lit >= min_lit and oriented
        if drawn and (not stable or data == previous):
            break
        previous = data if drawn else None
    if data is None or stats is None:
        report("FAIL", "screen",
               "QEMU wrote no screendump: the guest has no framebuffer",
               f"see {log_path}")
        return False, None
    width, height, colours, lit = stats
    if colours >= min_colours and lit >= min_lit:
        global BARE_SCREEN
        BARE_SCREEN = data
        report("PASS", "screen",
               f"{png_path} {width}x{height}, {colours} colours, "
               f"{lit * 100:.0f}% of it lit")
        return True, stats
    report("FAIL", "screen",
           f"{png_path} {width}x{height} has {colours} colours and "
           f"{lit * 100:.0f}% lit: that is a blank screen, not a {what}",
           f"see {png_path} and {log_path}")
    return False, stats


def prove_console(log_path: str, sock: str,
                  deadline: float) -> tuple[bool, str]:
    """Type a command on the console and read the guest's answer back.

    The text-mode desktop runs on tty1 and takes the emulated keyboard. Each
    line typed here is typed by this script and run by the guest; the answer is
    the guest's own output on the serial port.
    """
    begin = "TUIBEGIN"
    done = "TUIDONE"
    typed = "flarium tui ok"
    type_text(sock, f"echo {begin} > /dev/ttyS0")
    time.sleep(1.5)
    type_text(sock, f"echo {typed} > /dev/ttyS0")
    time.sleep(1.5)
    type_text(sock, f"echo {done} > /dev/ttyS0")
    if wait_for(log_path, done, max(deadline, time.monotonic() + 90)) < 0:
        return False, (f"the guest never printed {done} on the serial port, so "
                       f"the text desktop did not take a typed command")
    text = read_log(log_path)
    start = text.find(begin)
    end = text.find(done, start + 1)
    if start < 0 or end < 0:
        return False, f"the guest printed no {begin}..{done} block"
    readback = text[start:end]
    if typed not in readback:
        shown = readback.replace("\r", "").strip().splitlines()[:4]
        return False, (f"the console ran no {typed!r}; the guest said: "
                       + " | ".join(line.strip() for line in shown))
    return True, (f"the guest ran a command typed on the console and printed "
                  f"{typed!r} back on the serial port")


def main() -> int:
    image = DEFAULT_IMAGE
    timeout = TIMEOUT
    bios = False
    iso = False
    profile = "full"
    args = sys.argv[1:]
    while args:
        arg = args.pop(0)
        if arg == "--iso":
            iso = True
        elif arg.startswith("--iso="):
            iso = True
            image = arg.split("=", 1)[1]
        elif arg == "--bios":
            bios = True
        elif arg == "--profile":
            if not args:
                usage()
                return 2
            profile = args.pop(0)
        elif arg.startswith("--profile="):
            profile = arg.split("=", 1)[1]
        elif arg == "--timeout":
            if not args:
                usage()
                return 2
            try:
                timeout = float(args.pop(0))
            except ValueError:
                usage()
                return 2
        elif arg in ("-h", "--help"):
            usage()
            return 0
        elif arg.startswith("-"):
            print(f"smoke: unknown option '{arg}'", file=sys.stderr)
            usage()
            return 2
        else:
            image = arg

    if profile not in PROFILES:
        print(f"smoke: unknown profile '{profile}': use one of "
              f"{', '.join(PROFILES)}", file=sys.stderr)
        return 2

    if iso:
        # The release file, taken as it is. A missing one is a plain error with
        # no boot at all, not a FAIL line halfway through a run.
        if image == DEFAULT_IMAGE:
            found = find_release_iso()
            if found is None:
                print("smoke: no release ISO in dist/release: build one with "
                      "./build --iso, or give the path: flarium smoke --iso=PATH",
                      file=sys.stderr)
                return 2
            image = found
        if not os.path.isfile(image):
            print(f"smoke: {image} does not exist: give the ISO path as "
                  "flarium smoke --iso=PATH, or build one with ./build --iso",
                  file=sys.stderr)
            return 2

    log_path, png_path, audio_path = smoke_paths(profile, bios, iso)
    firmware = "BIOS (SeaBIOS, no OVMF)" if bios else "UEFI (OVMF)"
    medium = "CD-ROM" if iso else "disk"
    print(f"flarium smoke: boot {image} with {firmware} from a {medium} and look "
          f"for the {profile} desktop ({PROFILE_BODY[profile]} session)\n")

    if not os.path.isfile(image):
        report("FAIL", "image", f"{image} does not exist",
               "fix: build it with ./flarium image, or give the path: "
               "flarium smoke FILE")
        print(f"\n0 checks passed, 1 failed\n"
              f"ERROR: no image to boot; nothing came up")
        return 1

    qemu = find_qemu()
    if qemu is None:
        report("FAIL", "qemu", "qemu-system-x86_64 not found on PATH or in ./toolchain/bin",
               "fix: run scripts/setup-host.sh, or install qemu-system-x86_64")
        print("\n0 checks passed, 1 failed\nERROR: no emulator; nothing was booted")
        return 1

    code = variables = None
    if not bios:
        ovmf = find_ovmf()
        if ovmf is None:
            report("FAIL", "ovmf", "no OVMF_CODE_4M.fd and OVMF_VARS_4M.fd found",
                   "fix: run scripts/setup-disk-tools.sh (it unpacks OVMF into "
                   "./toolchain/disk), or install the OVMF firmware")
            print("\n0 checks passed, 1 failed\nERROR: no UEFI firmware; nothing was booted")
            return 1
        code, variables = ovmf

    for directory in {os.path.dirname(os.path.abspath(log_path)),
                      os.path.dirname(os.path.abspath(png_path))}:
        os.makedirs(directory, exist_ok=True)
    # Empty the log first: markers from an earlier run would otherwise count as
    # this boot's, and a boot that never started would look like a pass.
    with open(log_path, "w"):
        pass

    work = tempfile.mkdtemp(prefix="flarium-smoke-")
    # The Full profile proves settings survive a real guest restart. Its disk
    # boot therefore uses a writable per-run copy of the image (the original
    # file is never changed), and QEMU is allowed to reboot instead of
    # exiting. Every other boot keeps the plain snapshot overlay.
    persistent_disk = None
    if profile == "full" and not iso:
        persistent_disk = os.path.join(work, "flarium-persistent.img")
        shutil.copyfile(image, persistent_disk)
    sock = os.path.join(work, "monitor.sock")
    ppm = os.path.join(work, "screen.ppm")
    vars_copy = os.path.join(work, "OVMF_VARS.fd")
    qemu_log = os.path.join(work, "qemu.log")
    if variables is not None:
        shutil.copyfile(variables, vars_copy)

    kvm: list[str] = []
    if os.access("/dev/kvm", os.R_OK | os.W_OK):
        kvm = ["-enable-kvm", "-cpu", "host"]

    # snapshot=on: the guest may write to the image, the file on disk does not
    # change, so the check never leaves the image in a new state.
    if iso:
        # The release ISO is attached the way a VM CD drive takes it: the file
        # is not converted, renamed or rebuilt. The guest boots the CD first.
        media = ["-cdrom", os.path.abspath(image), "-boot", "order=d"]
    elif persistent_disk is not None:
        drive = (f"if=ide,file={persistent_disk},format=raw,"
                 "cache=writeback")
        media = ["-drive", drive]
    else:
        drive = (f"if=ide,file={os.path.abspath(image)},format=raw,"
                 "cache=writeback,snapshot=on")
        media = ["-drive", drive]
    no_reboot = [] if persistent_disk is not None else ["-no-reboot"]
    # A real PC has a network card, and the first-boot setup installs the
    # desktop profile with apk over it: without a NIC the wizard cannot finish
    # and restarts at its first question. User-mode networking, as kde-boot.sh
    # uses; the guest picks up a lease from QEMU's own DHCP.
    net = ["-netdev", "user,id=net0", "-device", "virtio-net-pci,netdev=net0"]
    # The Mobile profile is a phone: give QEMU's display a portrait EDID mode
    # so the guest framebuffer itself is portrait. The other desktops keep the
    # stock 1280x800 landscape scanout.
    if profile == "mobile":
        vga = ["-vga", "none", "-device", "VGA,edid=on,xres=720,yres=1280"]
    else:
        vga = ["-vga", "std"]
    # An emulated Intel HDA controller and duplex codec. QEMU's null audio
    # backend makes the host need no sound device or speaker while the guest
    # still sees a real HDA sound card and its HDA sink.
    if bios:
        audio = ["-audiodev", "none,id=snd0",
                 "-device", "intel-hda", "-device", "hda-duplex,audiodev=snd0"]
    else:
        audio = ["-audiodev", "none,id=snd0",
                 "-device", "ich9-intel-hda", "-device", "hda-duplex,audiodev=snd0"]
    if bios:
        # A plain i440fx PC with SeaBIOS and an IDE disk: the legacy path an
        # old machine or a CSM boot uses. No -bios and no pflash firmware.
        command = [
            qemu, "-name", "flarium-smoke-bios", "-machine", "pc,vmport=off", *kvm,
            "-m", "3072", "-smp", "4", *no_reboot,
            *media, *net, *audio,
            *vga, "-display", "none",
            "-monitor", f"unix:{sock},server,nowait",
            "-serial", f"file:{log_path}",
        ]
    else:
        command = [
            qemu, "-name", "flarium-smoke", "-machine", "q35,vmport=off", *kvm,
            "-m", "3072", "-smp", "4", *no_reboot,
            "-drive", f"if=pflash,format=raw,readonly=on,file={code}",
            "-drive", f"if=pflash,format=raw,file={vars_copy}",
            *media, *net, *audio,
            *vga, "-display", "none",
            "-monitor", f"unix:{sock},server,nowait",
            "-serial", f"file:{log_path}",
        ]

    with open(qemu_log, "wb") as errors:
        proc = subprocess.Popen(command, stdout=errors, stderr=errors)

    started = time.monotonic()
    ok = False
    stage = "boot"
    try:
        report("PASS", "boot",
               f"{firmware}: {os.path.basename(code) if code else 'QEMU SeaBIOS'}, "
               f"{image} as {medium}, profile {profile}, serial -> {log_path}")

        # Pick the named profile entry at the boot menu, before the kernel
        # starts: open "Desktop profile for this boot", check that the entry's
        # name is on the serial menu, move down to it and press Enter. No
        # kernel command line is passed from QEMU.
        if profile in GRUB_ENTRIES:
            entry_name = GRUB_ENTRIES[profile]
            end = started + 120
            while time.monotonic() < end:
                if GRUB_MENU_TEXT in read_log(log_path):
                    break
                if proc.poll() is not None:
                    break
                time.sleep(0.2)
            if GRUB_MENU_TEXT not in read_log(log_path):
                report("FAIL", "grub", f"no '{GRUB_MENU_TEXT}' in the boot log",
                       f"see {log_path}")
                return 1
            monitor(sock, "sendkey down", wait=0.4)
            monitor(sock, "sendkey ret", wait=0.4)
            end = time.monotonic() + 10
            while time.monotonic() < end and entry_name not in read_log(log_path):
                time.sleep(0.2)
            if entry_name not in read_log(log_path):
                report("FAIL", "grub",
                       f"the profile submenu did not show '{entry_name}'",
                       f"see {log_path}")
                return 1
            for _ in range(GRUB_INDEX[profile]):
                monitor(sock, "sendkey down", wait=0.25)
            monitor(sock, "sendkey ret", wait=0.25)
            report("PASS", "grub",
                   f"picked '{entry_name}' at the GRUB menu on the keyboard")

        # The guest prints these as it goes, so each marker is waited for in
        # turn. A FATAL line from the initramfs or the session ends the wait.
        for name, marker, meaning in PROFILE_MARKERS[profile]:
            stage = name
            deadline = started + timeout
            found = False
            while time.monotonic() < deadline:
                text = read_log(log_path)
                if marker in text:
                    found = True
                    break
                if text.count("installer: cage session starting") >= 6:
                    report("FAIL", name,
                           "installer session respawn-looping on tty1 "
                           "(cage exits immediately); see log tail",
                           f"see {log_path}")
                    break
                stopped = [
                    "plasmashell did not start with the mobile shell",
                    "profile: Plasma Mobile unavailable",
                ]
                hit = next((line for line in stopped if line in text), None)
                if hit:
                    report("FAIL", name, hit, f"see {log_path}")
                    break
                fatal = [line for line in text.splitlines() if "FATAL" in line]
                if fatal:
                    report("FAIL", name, fatal[-1].strip(),
                           "the guest stopped before Plasma started; "
                           f"see {log_path}")
                    break
                if proc.poll() is not None:
                    report("FAIL", name, f"QEMU exited with status {proc.returncode}",
                           f"see {log_path} and the emulator output")
                    break
                time.sleep(0.5)
            if not found:
                if not failed:
                    elapsed = time.monotonic() - started
                    report("FAIL", name,
                           f"the serial log has no '{marker}' after "
                           f"{elapsed:.0f} s",
                           f"timeout {timeout:.0f} s; raise it with --timeout")
                break
            if name == "setup":
                answered, detail = answer_setup(sock, log_path, started + timeout,
                                                setup_prompts(profile))
                if not answered:
                    report("FAIL", name, detail, f"see {log_path}")
                    break
                report("PASS", name, f"{detail} ({time.monotonic() - started:.0f} s)")

            else:
                report("PASS", name,
                       f"{meaning} ({time.monotonic() - started:.0f} s)")

        else:
            # Every marker was seen. Check the profile's own desktop proof,
            # then prove the five FlairiumOS default apps at the end, after
            # the Full store/window stages have written their serial lines.
            ok = True
            if profile in AUDIO_PROFILES:
                stage = "audio"
                audio_ok, detail = prove_audio(log_path, audio_path)
                if audio_ok:
                    report("PASS", "audio", detail)
                else:
                    report("FAIL", "audio", detail, f"see {log_path}")
                    ok = False
            stage = "screen"
            if profile == "minimal":
                screen_ok, stats = capture_screen(
                    sock, ppm, png_path, log_path,
                    min_colours=2, min_lit=0.001, stable=False,
                    what="text desktop")
            elif profile == "mobile":
                screen_ok, stats = capture_screen(
                    sock, ppm, png_path, log_path, orientation="portrait")
            elif profile == "landscape":
                screen_ok, stats = capture_screen(
                    sock, ppm, png_path, log_path, orientation="landscape")
            else:
                screen_ok, stats = capture_screen(sock, ppm, png_path, log_path)
            if not screen_ok:
                ok = False

            if profile == "minimal":
                stage = "nox"
                text = read_log(log_path)
                x_lines = [line.strip() for line in text.splitlines()
                           if "session: x11 on" in line
                           or "Xvfb" in line
                           or "x:      /usr/bin/X" in line]
                if x_lines:
                    report("FAIL", "nox",
                           "an X server started in the Minimal profile: "
                           + x_lines[0],
                           f"see {log_path}")
                    ok = False
                else:
                    report("PASS", "nox",
                           "no X server started: the log has no x11/Xvfb line "
                           "and the Minimal session ran flarium-tui on the console")

            if profile in ("mobile", "landscape"):
                stage = "orientation"
                want = "portrait" if profile == "mobile" else "landscape"
                if stats is None:
                    report("FAIL", "framebuf", f"no screenshot to read the {want} size from")
                    ok = False
                else:
                    width, height = stats[0], stats[1]
                    good = (height > width) if want == "portrait" else (width > height)
                    if good:
                        report("PASS", "framebuf",
                               f"framebuffer {width}x{height} is {want} ({png_path})")
                    else:
                        report("FAIL", "framebuf",
                               f"framebuffer {width}x{height} is not {want} ({png_path})",
                               f"see {log_path}")
                        ok = False

            if profile in ("full", "landscape"):
                # Keys go in through the emulated keyboard and come back out of
                # the guest, not from a file this script wrote.
                stage = "keyboard"
                typed, detail = prove_keyboard(log_path, sock, started + timeout)
                if typed:
                    report("PASS", "keyboard",
                           f"{detail} ({time.monotonic() - started:.0f} s)")
                else:
                    ok = False
                    report("FAIL", "keyboard", detail,
                           f"see {log_path}; when Xorg lists no keyboard, look at udevd "
                           "and /run/udev first, then the input driver and XKB data")
                if typed:
                    # Real Flair Store proof in the same konsole window as the
                    # desktop user: doas password check, index refresh, install
                    # and remove of the real hello package, and the in-window
                    # error path against a package that does not exist.
                    stage = "store"
                    type_text(sock, "FLARIUM_STORE_PROOF_SERIAL=1 FLARIUM_STORE_REQUIRE_WINDOW=1 flarium-store-check --password flarium")
                    end = max(started + timeout, time.monotonic() + 240)
                    store_ok = False
                    store_detail = ""
                    while time.monotonic() < end:
                        text = read_log(log_path)
                        if "apps: store proof done" in text:
                            store_ok = True
                            break
                        if "apps: store proof" in text and "FAILED" in text:
                            line = [ln for ln in text.splitlines()
                                    if "apps: store" in ln and "FAILED" in ln][-1]
                            store_detail = line.strip()
                            break
                        time.sleep(0.5)
                    if store_ok:
                        report("PASS", "store",
                               "Flair Store boot proof done: doas password check, "
                               "index fetch, install and remove of hello, and the "
                               "in-window error path with the window still open")
                    else:
                        ok = False
                        report("FAIL", "store",
                               store_detail or "Flair Store proof did not finish "
                               "(no 'apps: store proof done' in the serial log)",
                               f"see {log_path}")

                    if profile in WINDOW_PROFILES:
                        stage = "window"
                        stem = window_stem(profile, bios, iso)
                        if not prove_window_stage(sock, ppm, log_path, stem,
                                                  timeout):
                            ok = False
                        elif persistent_disk is not None:
                            stage = "settings"
                            if not prove_settings_stage(sock, ppm, log_path,
                                                        stem, timeout):
                                ok = False
                        else:
                            print("NOTE  settings the ISO live root is a RAM overlay, so settings "
                                  "cannot survive a guest restart there; run the Full disk boot "
                                  "(flarium smoke --profile full) for the restart proof")
                elif profile in WINDOW_PROFILES:
                    ok = False
                    report("FAIL", "window",
                           "the Full window proof did not run: no konsole window "
                           "was opened to launch the real desktop entries",
                           f"see {log_path}")

            # The five Flair apps and the Store proof are checked after the
            # Full stages so the serial log carries the real window proof.
            stage = "apps"
            apps_ok, detail = prove_apps(log_path, profile)
            if apps_ok:
                report("PASS", "apps", detail)
            else:
                report("FAIL", "apps", detail, f"see {log_path}")
                ok = False
    finally:
        if proc.poll() is None:
            try:
                monitor(sock, "quit", wait=0.5)
            except OSError:
                pass
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        shutil.rmtree(work, ignore_errors=True)

    if ok:
        print(f"\n{passed} checks passed, 0 failed")
        if not iso:
            # The normal smoke run also proves the disk flarium-install writes:
            # install from this image into a new disk, then boot that disk twice
            # with no ISO and check hostname, profile and persistent state.
            script = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "boot-installed.py")
            command = [sys.executable, script, os.path.abspath(image),
                       "--timeout", str(timeout)]
            if bios:
                command.append("--bios")
            print("\n== installed disk: flarium-install, then two real QEMU boots ==")
            result = subprocess.run(command)
            if result.returncode != 0:
                print("\nFAIL: the smoke desktop passed, but the installed-disk "
                      "check failed (see artifacts/flarium-boot-installed-*.log)")
                return 1
        print(f"OK: the {profile} desktop came up in the guest ({firmware}) and "
              f"answered its own check; boot log {log_path}, screenshot {png_path}")
        return 0

    print(f"\n{passed} checks passed, {failed} failed")
    print(f"FAIL: the {profile} desktop did not come up; the last 40 lines of "
          f"{log_path}:\n")
    for line in read_log(log_path).splitlines()[-40:]:
        print(f"  {line}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
