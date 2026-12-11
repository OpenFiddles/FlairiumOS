#!/usr/bin/env python3
"""Boot a FlariumOS disk image with UEFI and prove that Plasma comes up.

    flarium smoke [image] [--timeout SECONDS]

The boot is the one a UEFI PC does from the stick: the OVMF firmware, the
image's own GRUB, kernel and initramfs, and the quiet Plymouth splash. QEMU runs
with no window (-display none), and the guest's console goes to
artifacts/flarium-smoke.log, which is what the checks read.

The pass is the guest's own report, not a guess: the initramfs must say Plymouth
is drawing, the session must say it started Xorg on the guest's DRM device, and
kwin_x11 and plasmashell must say they launched. Then one screenshot of the
guest framebuffer is saved as artifacts/flarium-smoke.png, and it must show a
drawn desktop rather than the black screen a crashed session leaves.

The guest writes to the image as it boots, so the drive is opened with
snapshot=on: every write goes to a temporary overlay, and the image file is the
same afterwards.
"""
from __future__ import annotations

import os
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
TIMEOUT = 300.0     # a UEFI boot to the desktop takes about a minute here
SETTLE = 12.0       # after plasmashell starts, before the screenshot

# What the guest says when it gets further, in order. Each one is a line the
# image already prints to the serial port: nothing is added inside the guest for
# this check.
MARKERS = (
    ("splash", "splash: plymouthd running", "Plymouth is drawing the splash"),
    ("session", "session: x11 on Xorg", "the session started Xorg on the guest DRM device"),
    ("plasma", "kwin + plasmashell started", "kwin_x11 and plasmashell launched"),
)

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
    print("usage: flarium smoke [image] [--timeout SECONDS]\n"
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


def read_log(path: str) -> str:
    try:
        with open(path, "r", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def main() -> int:
    image = DEFAULT_IMAGE
    timeout = TIMEOUT
    args = sys.argv[1:]
    while args:
        arg = args.pop(0)
        if arg == "--timeout":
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

    print(f"flarium smoke: boot {image} with UEFI and look for Plasma\n")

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

    ovmf = find_ovmf()
    if ovmf is None:
        report("FAIL", "ovmf", "no OVMF_CODE_4M.fd and OVMF_VARS_4M.fd found",
               "fix: run scripts/setup-disk-tools.sh (it unpacks OVMF into "
               "./toolchain/disk), or install the OVMF firmware")
        print("\n0 checks passed, 1 failed\nERROR: no UEFI firmware; nothing was booted")
        return 1
    code, variables = ovmf

    for directory in {os.path.dirname(os.path.abspath(LOG_PATH)),
                      os.path.dirname(os.path.abspath(PNG_PATH))}:
        os.makedirs(directory, exist_ok=True)
    # Empty the log first: markers from an earlier run would otherwise count as
    # this boot's, and a boot that never started would look like a pass.
    with open(LOG_PATH, "w"):
        pass

    work = tempfile.mkdtemp(prefix="flarium-smoke-")
    sock = os.path.join(work, "monitor.sock")
    ppm = os.path.join(work, "screen.ppm")
    vars_copy = os.path.join(work, "OVMF_VARS.fd")
    qemu_log = os.path.join(work, "qemu.log")
    shutil.copyfile(variables, vars_copy)

    kvm: list[str] = []
    if os.access("/dev/kvm", os.R_OK | os.W_OK):
        kvm = ["-enable-kvm", "-cpu", "host"]

    command = [
        qemu, "-name", "flarium-smoke", "-machine", "q35", *kvm,
        "-m", "3072", "-smp", "4", "-no-reboot",
        "-drive", f"if=pflash,format=raw,readonly=on,file={code}",
        "-drive", f"if=pflash,format=raw,file={vars_copy}",
        # snapshot=on: the guest may write to the image, the file on disk does not
        # change, so the check never leaves the image in a new state.
        "-drive", f"if=virtio,file={os.path.abspath(image)},format=raw,"
                  "cache=writeback,snapshot=on",
        "-vga", "std", "-display", "none",
        "-monitor", f"unix:{sock},server,nowait",
        "-serial", f"file:{LOG_PATH}",
    ]

    with open(qemu_log, "wb") as errors:
        proc = subprocess.Popen(command, stdout=errors, stderr=errors)

    started = time.monotonic()
    ok = False
    stage = "boot"
    try:
        report("PASS", "boot",
               f"{os.path.basename(code)} UEFI firmware, {image}, "
               f"serial -> {LOG_PATH}")

        # The guest prints these as it goes, so each marker is waited for in
        # turn. A FATAL line from the initramfs or the session ends the wait.
        for name, marker, meaning in MARKERS:
            stage = name
            deadline = started + timeout
            found = False
            while time.monotonic() < deadline:
                text = read_log(LOG_PATH)
                if marker in text:
                    found = True
                    break
                fatal = [line for line in text.splitlines() if "FATAL" in line]
                if fatal:
                    report("FAIL", name, fatal[-1].strip(),
                           "the guest stopped before Plasma started; "
                           f"see {LOG_PATH}")
                    break
                if proc.poll() is not None:
                    report("FAIL", name, f"QEMU exited with status {proc.returncode}",
                           f"see {LOG_PATH} and the emulator output")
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
            report("PASS", name,
                   f"{meaning} ({time.monotonic() - started:.0f} s)")

        else:
            # Every marker was seen: let Plasma paint, then read the screen.
            stage = "screen"
            time.sleep(SETTLE)
            data = screendump(sock, ppm)
            if data is None:
                report("FAIL", "screen",
                       "QEMU wrote no screendump: the guest has no framebuffer",
                       f"see {LOG_PATH}")
            else:
                width, height, colours, lit = ppm_to_png(data, PNG_PATH)
                if colours >= 32 and lit >= 0.05:
                    report("PASS", "screen",
                           f"{PNG_PATH} {width}x{height}, {colours} colours, "
                           f"{lit * 100:.0f}% of it lit")
                    ok = True
                else:
                    report("FAIL", "screen",
                           f"{PNG_PATH} {width}x{height} has {colours} colours and "
                           f"{lit * 100:.0f}% lit: that is a blank screen, not a desktop",
                           f"see {PNG_PATH} and {LOG_PATH}")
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
        print(f"OK: Plasma came up in the guest; boot log {LOG_PATH}, "
              f"screenshot {PNG_PATH}")
        return 0

    print(f"\n{passed} checks passed, {failed} failed")
    print(f"FAIL: Plasma did not come up; the last 40 lines of {LOG_PATH}:\n")
    for line in read_log(LOG_PATH).splitlines()[-40:]:
        print(f"  {line}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
