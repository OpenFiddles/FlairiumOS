#!/usr/bin/env python3
"""Boot a FlariumOS disk image and prove that Plasma comes up.

    flarium smoke [image] [--bios] [--timeout SECONDS]

The boot is the one a real PC does from the stick: the firmware, the image's own
GRUB, kernel and initramfs, and the quiet Plymouth splash. By default it is
UEFI, with the OVMF firmware; --bios uses SeaBIOS on a plain PC machine, the
CSM/legacy path, with no OVMF at all. QEMU runs with no window (-display none),
and the guest's console goes to artifacts/flarium-smoke.log, or to
artifacts/flarium-smoke-bios.log for --bios, which is what the checks read.

The pass is the guest's own report, not a guess: the initramfs must say Plymouth
is drawing, the first-boot setup wizard must appear on the console and take the
answers this script types, the session must say it started Xorg on the guest's
DRM device, and kwin_x11 and plasmashell must say they launched. Then one
screenshot of the guest framebuffer is saved as artifacts/flarium-smoke.png (or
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

# The keyboard step: a real Plasma window that takes typing, the string sent on
# the emulated keyboard, and the file the window writes it into.
KEY_TEST = "flarium keyboard ok"
KEY_FILE = "/tmp/flarium-keys.txt"
# The window marks the read-back on the serial port: the text between these two
# markers is what came out of the guest, not what this script sent into it.
KEY_BEGIN = "KBBEGIN"
KEY_END = "KBDONE"

# What the guest says when it gets further, in order. Each one is a line the
# image already prints to the serial port: nothing is added inside the guest for
# this check.
MARKERS = (
    ("splash", "splash: plymouthd running", "Plymouth is drawing the splash"),
    ("setup", "FLARIUM SETUP", "the first-boot setup screen is on the console"),
    ("session", "session: x11 on Xorg", "the session started Xorg on the guest DRM device"),
    ("plasma", "kwin + plasmashell started", "kwin_x11 and plasmashell launched"),
)

# The first-boot setup is a console wizard, so it is answered the way a PC
# answers it: the emulated keyboard, on tty1, by typing. Each pair is the tail of
# a prompt the guest prints and the text to type after it. The defaults are
# taken everywhere except the two passwords, so this also shows the defaults are
# usable: host flarium, user flarium, layout us, UTC, English.
SETUP_PROMPTS = (
    ("Language [1]:", ""),
    ("Keyboard layout (us, de, fr, ...) [us]:", ""),
    ("Time zone [1]:", ""),
    ("Host name [flarium]:", ""),
    ("User name [flarium]:", ""),
    ("Password for flarium (empty leaves it locked):", "flarium"),
    ("Repeat the password:", "flarium"),
    ("Root password (empty keeps root locked):", "flarium"),
    ("Repeat the password:", "flarium"),
    ("Write this and start Plasma? [Y/n]:", ""),
)

# QEMU key names for the characters the answers use.
KEY_NAMES = {c: c for c in "abcdefghijklmnopqrstuvwxyz0123456789"}
KEY_NAMES.update({" ": "spc", "-": "minus", ".": "dot", "/": "slash",
                  ">": "shift-dot", "|": "shift-backslash"})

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
    print("usage: flarium smoke [image] [--bios] [--timeout SECONDS]\n"
          "       --bios boots with SeaBIOS instead of OVMF, for a legacy PC;\n"
          f"       image defaults to {DEFAULT_IMAGE}, timeout to {TIMEOUT:.0f} s",
          file=sys.stderr)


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


def answer_setup(sock: str, log_path: str, deadline: float) -> tuple[bool, str]:
    """Answer the first-boot wizard on tty1 and wait for it to finish.

    A key press can land while the console is still settling -- Plymouth has
    just released the screen -- so the answer is typed again when the guest has
    not moved on. The check is the log growing, not a timer.
    """
    offset = 0
    for question, answer in SETUP_PROMPTS:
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
            return True, (f"answered {len(SETUP_PROMPTS)} prompts on the console, "
                          f"record written, session started")
        time.sleep(0.3)
    return False, "the setup wizard did not finish after the last answer"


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
        monitor(sock, f"sendkey {key}", wait=0.12)
    monitor(sock, "sendkey ret", wait=0.6)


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
    # The emulated pointer has no absolute position, so it is pushed into the
    # top left corner first; one more move lands on the launcher icon in the
    # bottom left of the panel.
    monitor(sock, "mouse_move -3000 -3000", wait=0.5)
    monitor(sock, "mouse_move 30 765", wait=0.8)
    monitor(sock, "mouse_button 1", wait=0.2)
    monitor(sock, "mouse_button 0", wait=0.5)
    time.sleep(3)                        # the launcher maps and takes the keys

    # The word is typed without Enter: Enter would run the first result, which
    # is a System Settings page.
    for char in "konsole":               # the launcher searches as you type
        monitor(sock, f"sendkey {KEY_NAMES[char]}", wait=0.15)
    time.sleep(1.5)
    # The first result is a System Settings page; "Run konsole" is the third
    # row, so it is clicked, not the first item.
    monitor(sock, "mouse_move 600 -676", wait=0.8)
    time.sleep(0.5)
    monitor(sock, "mouse_button 1", wait=0.2)
    monitor(sock, "mouse_button 0", wait=0.5)
    time.sleep(15)                       # konsole starts and takes the focus

    type_text(sock, f"echo {KEY_BEGIN} > /dev/ttyS0")
    time.sleep(2)
    # The known string is typed on the keyboard, as part of a command line the
    # shell in the window runs: it writes the string to a file in the guest.
    type_text(sock, f"echo {KEY_TEST} > {KEY_FILE}")
    time.sleep(2)
    type_text(sock, f"cat {KEY_FILE} > /dev/ttyS0")
    time.sleep(2)
    type_text(sock, f"echo {KEY_END} > /dev/ttyS0")

    # The typing above takes about half a minute, whatever the boot's own
    # deadline was, so the read-back gets its own window.
    if wait_for(log_path, KEY_END, max(deadline, time.monotonic() + 120)) < 0:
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


def main() -> int:
    image = DEFAULT_IMAGE
    timeout = TIMEOUT
    bios = False
    args = sys.argv[1:]
    while args:
        arg = args.pop(0)
        if arg == "--bios":
            bios = True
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

    log_path = BIOS_LOG_PATH if bios else LOG_PATH
    png_path = BIOS_PNG_PATH if bios else PNG_PATH
    firmware = "BIOS (SeaBIOS, no OVMF)" if bios else "UEFI (OVMF)"
    print(f"flarium smoke: boot {image} with {firmware} and look for Plasma\n")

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
    drive = (f"if=ide,file={os.path.abspath(image)},format=raw,"
             "cache=writeback,snapshot=on")
    if bios:
        # A plain i440fx PC with SeaBIOS and an IDE disk: the legacy path an
        # old machine or a CSM boot uses. No -bios and no pflash firmware.
        command = [
            qemu, "-name", "flarium-smoke-bios", "-machine", "pc", *kvm,
            "-m", "3072", "-smp", "4", "-no-reboot",
            "-drive", drive,
            "-vga", "std", "-display", "none",
            "-monitor", f"unix:{sock},server,nowait",
            "-serial", f"file:{log_path}",
        ]
    else:
        command = [
            qemu, "-name", "flarium-smoke", "-machine", "q35", *kvm,
            "-m", "3072", "-smp", "4", "-no-reboot",
            "-drive", f"if=pflash,format=raw,readonly=on,file={code}",
            "-drive", f"if=pflash,format=raw,file={vars_copy}",
            "-drive", (f"if=virtio,file={os.path.abspath(image)},format=raw,"
                      "cache=writeback,snapshot=on"),
            "-vga", "std", "-display", "none",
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
               f"{image}, serial -> {log_path}")

        # The guest prints these as it goes, so each marker is waited for in
        # turn. A FATAL line from the initramfs or the session ends the wait.
        for name, marker, meaning in MARKERS:
            stage = name
            deadline = started + timeout
            found = False
            while time.monotonic() < deadline:
                text = read_log(log_path)
                if marker in text:
                    found = True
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
                           f"no {meaning} in {elapsed:.0f} s: the serial log has "
                           f"no '{marker}'",
                           f"timeout {timeout:.0f} s; raise it with --timeout")
                break
            if name == "setup":
                answered, detail = answer_setup(sock, log_path, started + timeout)
                if not answered:
                    report("FAIL", name, detail, f"see {log_path}")
                    break
                report("PASS", name, f"{detail} ({time.monotonic() - started:.0f} s)")

            else:
                report("PASS", name,
                       f"{meaning} ({time.monotonic() - started:.0f} s)")

        else:
            # Every marker was seen: let Plasma paint, then read the screen.
            # The BIOS path paints its first full frame later, so there it keeps
            # taking a frame until the screen is drawn, up to 120 s. The UEFI
            # run keeps its one fixed wait.
            stage = "screen"
            data = None
            stats = None
            # The desktop paints in stages: kwin and plasmashell, then the panel,
            # then the wallpaper. Keep looking at the screen until it is drawn,
            # up to 90 s, so a slow first paint is not called a black screen.
            end = time.monotonic() + 90
            first = True
            while time.monotonic() < end:
                time.sleep(SETTLE if first else 6)
                first = False
                data = screendump(sock, ppm)
                if data is None:
                    break
                stats = ppm_to_png(data, png_path)
                if stats[2] >= 32 and stats[3] >= 0.05:
                    break
            if data is None or stats is None:
                report("FAIL", "screen",
                       "QEMU wrote no screendump: the guest has no framebuffer",
                       f"see {log_path}")
            else:
                width, height, colours, lit = stats
                if colours >= 32 and lit >= 0.05:
                    report("PASS", "screen",
                           f"{png_path} {width}x{height}, {colours} colours, "
                           f"{lit * 100:.0f}% of it lit")
                    ok = True
                else:
                    report("FAIL", "screen",
                           f"{png_path} {width}x{height} has {colours} colours and "
                           f"{lit * 100:.0f}% lit: that is a blank screen, not a desktop",
                           f"see {png_path} and {log_path}")

            # Last check: can a person type into the desktop? Keys go in through
            # the emulated keyboard and come back out of the guest, not from a
            # file this script wrote.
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
        print(f"OK: Plasma came up in the guest ({firmware}) and took the typed "
              f"keys; boot log {log_path}, screenshot {png_path}")
        return 0

    print(f"\n{passed} checks passed, {failed} failed")
    print(f"FAIL: Plasma did not come up; the last 40 lines of {log_path}:\n")
    for line in read_log(log_path).splitlines()[-40:]:
        print(f"  {line}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
