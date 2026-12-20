#!/usr/bin/env python3
"""Install onto a disk image with flarium-install, then boot it twice in QEMU.

    python3 scripts/boot-installed.py [image] [--source DIR] [--choices FILE]
                                      [--profile NAME]
                                      [--timeout SECONDS] [--bios]

The check proves the disk the installer writes is a real, persistent system:

  1. flarium-install writes a new disk image from the built image's own root
     filesystem (or --source DIR), with a known choices.json: desktop minimal
     (not the default full), hostname emberbox and user alyshia.
  2. QEMU boots that installed disk with the same machine settings the other
     smoke checks use -- q35 + OVMF, or --bios for SeaBIOS -- with no ISO
     attached and with the disk writable so changes persist.
  3. The guest's serial log must show its own session header with the expected
     hostname and desktop profile, no profile fallback line, and the marker
     that the real session body started. Then a real QEMU screendump of the
     installed disk's session is judged on its pixels: a Minimal run must draw
     the TUI dashboard, and a Light run must draw the Xfce desktop with its
     panel. Then the check sends shell commands on the guest's real serial
     console (the root rescue shell from inittab on ttyS0), proves
     /usr/local/bin/flarium-tui is on a Minimal disk with a      real ls -l in the guest, writes a marker file as the guest, syncs, and
     powers the guest off with its own poweroff (flarium-power).
  4. The same disk boots a second time. The guest log again shows the hostname
     and desktop profile, the real session and its screendump are proven again,
     and the marker is read back in the guest.

Failures are reported as clear cases:
  NO BOOT        the installed disk never reached the session / guest login
  WRONG PROFILE  the guest came up with a different hostname or desktop, or
                 the recorded profile fell back to another session
  NO SESSION     the recorded session body did not start or did not draw its
                 desktop (TUI dashboard or Xfce panel) on the real screen
  LOST STATE     the marker written in the first boot was gone in the second

One guest serial log and one PNG screendump are saved per boot:
  artifacts/flarium-boot-installed-first.log / .png
  artifacts/flarium-boot-installed-second.log / .png
plus a combined log in artifacts/flarium-boot-installed.log. A non-default
profile gets its own names, e.g. artifacts/flarium-boot-installed-light-*.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from smoke import (find_ovmf, find_qemu, parse_ppm, write_ppm_png,
                   ppm_to_png)  # noqa: E402  same QEMU/OVMF/screenshot helpers

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_IMAGE = "dist/flarium-disk.img"
LOG_BASE = "artifacts/flarium-boot-installed"
TIMEOUT = 300.0

DEFAULT_PROFILE = "minimal"
DEFAULT_HOSTNAME = "emberbox"
DEFAULT_USERNAME = "alyshia"
DEFAULT_PASSWORD = "flarium39"
DEFAULT_ROOT_PASSWORD = "flarium39"
MARKER = "flarium39-marker"
MARKER_DIR = "/home/alyshia"
SESSIONS = {"full": "plasma", "light": "xfce",
            "minimal": "tui", "mobile": "mobile"}
# The guest lines that prove the real session body started (not just the
# header, and not Plasma after a profile fallback).
PROFILE_READY = {
    "minimal": ("session: minimal TUI desktop (flarium-tui), no X",),
    "light": ("session: light profile, Xfce body",
              "session: xfwm4 is running", "session: xfce4-panel is running"),
    "full": ("kwin + plasmashell started",),
    "mobile": ("session: plasmashell running with the mobile shell",),
}

HEADER_RE = re.compile(r"FLARIUM\s+--\s+profile\s+(\S+)\s+\(([^)]+)\)")
HOST_RE = re.compile(r"^\s*host:\s+(\S+)\s*$", re.M)
ANSI_RE = re.compile(r"\x1b\[[0-9;?=]*[A-Za-z]")
SERIAL_ESC_RE = re.compile(r"\x1b(?:\[[0-9;?=]*[A-Za-z]|[78=>])")
# A fallback line means the recorded profile is not the session that ran.
FALLBACK_RE = re.compile(
    r"\(wanted\s+\S+\),\s*running\s+plasma"
    r"|flarium-tui is not installed; falling back to Plasma"
    r"|Xfce is not installed; falling back to Plasma"
    r"|Plasma Mobile unavailable \(package or DRM device missing\); "
    r"falling back to Plasma")

# Guest output that means the disk did not boot: firmware with nothing to load,
# GRUB errors, a kernel panic or the initramfs refusing to hand over.
NO_BOOT_PATTERNS = (
    "No bootable option or device was found",
    "no bootable option",
    "BdsDxe: failed to load Boot",
    "error: no such partition",
    "error: file not found",
    "error: unknown filesystem",
    "error: attempt to read or write outside of disk",
    "grub rescue>",
    "grub>",
    "Kernel panic",
    "FLARIUM-INIT: FATAL:",
)

# Keys the guest commands need, as QEMU HMP sendkey names.
KEY_NAMES = {c: c for c in "abcdefghijklmnopqrstuvwxyz0123456789"}
KEY_NAMES.update({" ": "spc", "-": "minus", "_": "shift-minus",
                  ".": "dot", "/": "slash", ">": "shift-dot",
                  "=": "equal", ":": "shift-semicolon"})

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


def fail(name: str, message: str, log_path: str | None = None) -> int:
    """Print one clear FAIL line and a short log tail, then return 1."""
    report("FAIL", name, message, f"see {log_path}" if log_path else None)
    if log_path:
        tail = read_text(log_path).splitlines()[-25:]
        if tail:
            print(f"\nLast 25 lines of {log_path}:")
            for line in tail:
                print(f"  {line}")
    print(f"\n{passed} checks passed, {failed} failed")
    print(f"FAIL: {message}")
    return 1


def read_text(path: str) -> str:
    try:
        with open(path, "r", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""


def artifact_path(rel: str) -> str:
    path = os.path.join(REPO, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return path


def extract_rootfs(image: str, dest: Path) -> None:
    """Unpack the built image's ext4 root partition into a source tree.

    The live root in a built image carries the kernel, initramfs, session files
    and Flybuc/GRUB bootloader assets that flarium-install copies to the target.
    Reading them from the image itself means the installed disk is made from the
    exact image under test, not from a separate host folder.
    """
    with open(image, "rb") as handle:
        handle.seek(512)
        header = handle.read(92)
        if header[:8] != b"EFI PART":
            raise RuntimeError(f"{image}: no GPT header")
        entries_lba, count, entry_size = struct.unpack_from("<QII", header, 72)
        handle.seek(entries_lba * 512)
        table = handle.read(count * entry_size)
        root = None
        for i in range(count):
            entry = table[i * entry_size:(i + 1) * entry_size]
            if len(entry) < 72 or entry[:16] == b"\x00" * 16:
                continue
            first, last = struct.unpack_from("<QQ", entry, 32)
            offset = first * 512 + 1024
            handle.seek(offset)
            superblock = handle.read(64)
            if len(superblock) >= 58 and superblock[56:58] == b"\x53\xef":
                root = (first * 512, (last - first + 1) * 512)
                break
    if root is None:
        raise RuntimeError(f"{image}: no ext4 root partition found in the GPT")

    work = dest.parent
    part = work / "root-partition.img"
    dd = subprocess.run(
        ["dd", f"if={image}", f"of={part}", "bs=1M",
         "iflag=skip_bytes,count_bytes",
         f"skip={root[0]}", f"count={root[1]}", "status=none"],
        capture_output=True, text=True)
    if dd.returncode != 0:
        raise RuntimeError(f"cannot read the root partition: {dd.stderr.strip()}")
    debugfs = shutil.which("debugfs")
    if debugfs is None:
        raise RuntimeError("debugfs not found (e2fsprogs is needed to read "
                           "the built image's root partition)")
    dest.mkdir(parents=True, exist_ok=True)
    # rdump cannot restore ownership as an unprivileged user; the installer
    # packs the staged root as uid 0 itself. It also drops the setuid bit, so
    # restore busybox's bit (the only setuid file in the built root).
    dump = subprocess.run([debugfs, "-R", f"rdump / {dest}", str(part)],
                          capture_output=True, text=True, errors="replace")
    if not (dest / "etc" / "passwd").is_file():
        raise RuntimeError(
            "rdump produced no usable root tree: "
            + (dump.stderr or dump.stdout).strip()[-300:])
    busybox = dest / "bin" / "busybox"
    if busybox.exists():
        os.chmod(busybox, 0o4755)
    try:
        part.unlink()
    except OSError:
        pass


def installed_choices(profile: str, hostname: str, username: str,
                      password: str, root_password: str) -> dict:
    return {
        "username": username,
        "display_name": username.capitalize(),
        "password": password,
        "root_password": root_password,
        "desktop": profile,
        "runtimes": {"android": False, "windows": False, "macos": False},
        "language": "en_US.UTF-8",
        "keyboard": "us",
        "hostname": hostname,
        "timezone": "America/Chicago",
        "software": [],
        "bootloader": "grub-efi",
    }


def disk_size_for(source: Path) -> str:
    """A disk big enough for 1.15x the source root, a 512 MiB ESP and slack."""
    total = 0
    for root, _dirs, files in os.walk(source):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    need = total * 1.15 + 512 * 1024 * 1024 + 256 * 1024 * 1024
    gib = max(2, math.ceil(need / 1024 ** 3))
    return f"{gib}G"


def tool_env() -> dict:
    env = dict(os.environ)
    tools = os.path.join(REPO, "toolchain", "disk")
    if os.path.isdir(tools):
        env["PATH"] = (os.path.join(tools, "usr", "bin") + ":"
                       + os.path.join(tools, "usr", "sbin") + ":"
                       + env.get("PATH", ""))
        libs = [os.path.join(tools, "usr", "lib", "x86_64-linux-gnu"),
                os.path.join(tools, "usr", "lib")]
        if env.get("LD_LIBRARY_PATH"):
            libs.append(env["LD_LIBRARY_PATH"])
        env["LD_LIBRARY_PATH"] = ":".join(libs)
    env["FLARIUM_TOOLS_DIR"] = os.path.join(REPO, "scripts")
    env["FLARIUM_DRIVERS_DIR"] = os.path.join(REPO, "drivers")
    return env


class Guest:
    """One QEMU boot of an installed disk, logging the guest serial port."""

    def __init__(self, qemu: str, image: str, work: Path, name: str,
                 bios: bool, ovmf: tuple[str, str] | None,
                 log_path: str) -> None:
        self.qemu = qemu
        self.image = image
        self.work = work
        self.name = name
        self.bios = bios
        self.ovmf = ovmf
        self.log_path = log_path
        self.proc: subprocess.Popen | None = None
        self.ser: socket.socket | None = None
        self.mon: socket.socket | None = None
        self.qemu_log_path = str(work / f"qemu-{name}.log")
        self._lock = threading.Lock()
        self._buf = bytearray()
        self._log_file = None
        self._stop = threading.Event()

    def start(self) -> None:
        ser_path = str(self.work / f"serial-{self.name}.sock")
        mon_path = str(self.work / f"monitor-{self.name}.sock")
        for path in (ser_path, mon_path):
            try:
                os.unlink(path)
            except OSError:
                pass
        qemu_log = open(self.qemu_log_path, "wb")
        self._log_file = open(self.log_path, "wb")
        kvm: list[str] = []
        if os.access("/dev/kvm", os.R_OK | os.W_OK):
            kvm = ["-enable-kvm", "-cpu", "host"]
        media = ["-drive", f"if=ide,file={os.path.abspath(self.image)},"
                          "format=raw,cache=writeback"]
        net = ["-netdev", "user,id=net0",
               "-device", "virtio-net-pci,netdev=net0"]
        vga = ["-vga", "std"]
        if self.bios:
            audio = ["-audiodev", "none,id=snd0",
                     "-device", "intel-hda", "-device", "hda-duplex,audiodev=snd0"]
            command = [
                self.qemu, "-name", f"flarium-boot-installed-{self.name}",
                "-machine", "pc", *kvm, "-m", "3072", "-smp", "4", "-no-reboot",
                *media, *net, *audio, *vga, "-display", "none",
                "-monitor", f"unix:{mon_path},server,nowait",
                "-serial", f"unix:{ser_path},server,nowait",
            ]
        else:
            code, variables = self.ovmf or ("", "")
            vars_copy = self.work / f"OVMF_VARS-{self.name}.fd"
            shutil.copyfile(variables, vars_copy)
            audio = ["-audiodev", "none,id=snd0",
                     "-device", "ich9-intel-hda", "-device", "hda-duplex,audiodev=snd0"]
            command = [
                self.qemu, "-name", f"flarium-boot-installed-{self.name}",
                "-machine", "q35", *kvm, "-m", "3072", "-smp", "4", "-no-reboot",
                "-drive", f"if=pflash,format=raw,readonly=on,file={code}",
                "-drive", f"if=pflash,format=raw,file={vars_copy}",
                *media, *net, *audio, *vga, "-display", "none",
                "-monitor", f"unix:{mon_path},server,nowait",
                "-serial", f"unix:{ser_path},server,nowait",
            ]
        self.proc = subprocess.Popen(command, stdout=qemu_log, stderr=qemu_log)
        qemu_log.close()

        for _ in range(200):
            if os.path.exists(ser_path) and os.path.exists(mon_path):
                break
            if self.proc.poll() is not None:
                raise RuntimeError(
                    f"QEMU exited before creating its sockets: "
                    f"{read_text(self.qemu_log_path).strip()[-300:]}")
            time.sleep(0.05)
        self.ser = self._connect(ser_path)
        self.mon = self._connect(mon_path)
        time.sleep(0.15)
        self.mon.settimeout(0.2)
        try:
            self.mon.recv(65536)
        except OSError:
            pass
        self.mon.settimeout(1.0)
        threading.Thread(target=self._read_serial, daemon=True).start()
        threading.Thread(target=self._drain_monitor, daemon=True).start()

    @staticmethod
    def _connect(path: str) -> socket.socket:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(1.0)
        for _ in range(100):
            try:
                sock.connect(path)
                return sock
            except OSError:
                time.sleep(0.05)
        raise RuntimeError(f"cannot connect to QEMU socket {path}")

    def _read_serial(self) -> None:
        assert self.ser is not None
        while not self._stop.is_set():
            try:
                data = self.ser.recv(65536)
            except socket.timeout:
                continue
            except OSError:
                break
            if not data:
                break
            with self._lock:
                self._buf.extend(data)
                if self._log_file is not None:
                    self._log_file.write(data)
                    self._log_file.flush()

    def _drain_monitor(self) -> None:
        assert self.mon is not None
        while not self._stop.is_set():
            try:
                data = self.mon.recv(65536)
                if not data:
                    break
            except socket.timeout:
                continue
            except OSError:
                break

    def text(self) -> str:
        with self._lock:
            return bytes(self._buf).decode("utf-8", "replace").replace("\r", "")

    def screendump(self, ppm: str) -> bytes | None:
        """Ask QEMU for the guest framebuffer and return the written PPM."""
        try:
            os.unlink(ppm)
        except OSError:
            pass
        self.mon_line(f"screendump {ppm}", 0.2)
        deadline = time.monotonic() + 10
        last = -1
        while time.monotonic() < deadline:
            if os.path.exists(ppm):
                size = os.path.getsize(ppm)
                if size > 0 and size == last:
                    try:
                        with open(ppm, "rb") as handle:
                            return handle.read()
                    except OSError:
                        return None
                last = size
            time.sleep(0.2)
        return None

    def mon_line(self, command: str, wait: float = 0.05) -> None:
        if self.mon is None:
            return
        try:
            self.mon.sendall(command.encode() + b"\n")
        except OSError:
            return
        if wait:
            time.sleep(wait)

    def serial_line(self, text: str, wait: float = 0.25) -> None:
        """Send one line to the guest serial console (ttyS0 root shell)."""
        if self.ser is None:
            return
        try:
            self.ser.sendall(text.encode() + b"\n")
        except OSError:
            return
        time.sleep(wait)

    def send_key(self, key: str, wait: float = 0.06) -> None:
        self.mon_line(f"sendkey {key} 10", wait)

    def type_line(self, text: str, delay: float = 0.06) -> None:
        for char in text:
            key = KEY_NAMES.get(char)
            if key is None and char.isalpha():
                key = "shift-" + char.lower()
            if key is None:
                raise ValueError(f"no key mapping for {char!r}")
            self.send_key(key, delay)
        self.send_key("ret", 0.35)

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def wait_exit(self, seconds: float) -> bool:
        if self.proc is None:
            return True
        try:
            self.proc.wait(timeout=seconds)
            return True
        except subprocess.TimeoutExpired:
            return False

    def stop(self) -> None:
        self._stop.set()
        for sock in (self.ser, self.mon):
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                try:
                    self.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
        with self._lock:
            if self._log_file is not None:
                self._log_file.flush()
                self._log_file.close()
                self._log_file = None


def wait_for_output(guest: Guest, pattern: str, mark: int,
                    timeout: float = 8.0) -> str | None:
    deadline = time.monotonic() + timeout
    regex = re.compile(pattern, re.M)
    while time.monotonic() < deadline:
        segment = guest.text()[mark:]
        found = regex.search(segment)
        if found:
            return found.group(1) if found.groups() else found.group(0)
        if not guest.alive():
            break
        time.sleep(0.15)
    return None


def fallback_line(text: str) -> str | None:
    """Return the guest's profile fallback line, if the log has one."""
    match = FALLBACK_RE.search(text)
    if not match:
        return None
    start = text.rfind("\n", 0, match.start()) + 1
    end = text.find("\n", match.end())
    line = text[start:end if end >= 0 else len(text)]
    return ANSI_RE.sub("", line).strip()


def boot_failure(guest: Guest) -> str | None:
    text = guest.text()
    for marker in NO_BOOT_PATTERNS:
        if marker in text:
            line = next((ANSI_RE.sub("", ln).strip() for ln in text.splitlines()
                         if marker in ln), marker)
            return line
    return None


def judge_tui_screen(data: bytes, png_path: str) -> tuple[bool, str]:
    """Judge a Minimal TUI framebuffer: dashboard text must really be drawn."""
    write_ppm_png(data, png_path)
    width, height, pixels = parse_ppm(data)
    stride = width * 3
    mask = bytearray(width * height)
    lit = 0
    for y in range(height):
        off = y * stride
        row = y * width
        for x in range(width):
            i = off + x * 3
            if max(pixels[i], pixels[i + 1], pixels[i + 2]) >= 120:
                mask[row + x] = 1
                lit += 1
    seen = bytearray(width * height)
    glyphs = 0
    ink_minx, ink_maxx = width, -1
    ink_miny, ink_maxy = height, -1
    for y in range(height):
        row = y * width
        for x in range(width):
            idx = row + x
            if not mask[idx] or seen[idx]:
                continue
            seen[idx] = 1
            stack = [idx]
            gx0 = gx1 = x
            gy0 = gy1 = y
            while stack:
                cur = stack.pop()
                cy, cx = divmod(cur, width)
                if cx < gx0: gx0 = cx
                if cx > gx1: gx1 = cx
                if cy < gy0: gy0 = cy
                if cy > gy1: gy1 = cy
                for dy in (-1, 0, 1):
                    ny = cy + dy
                    if ny < 0 or ny >= height:
                        continue
                    nrow = ny * width
                    for dx in (-1, 0, 1):
                        nx = cx + dx
                        if nx < 0 or nx >= width:
                            continue
                        nidx = nrow + nx
                        if mask[nidx] and not seen[nidx]:
                            seen[nidx] = 1
                            stack.append(nidx)
            gh = gy1 - gy0 + 1
            gw = gx1 - gx0 + 1
            if 3 <= gh <= 24 and 1 <= gw <= 24:
                glyphs += 1
                ink_minx = min(ink_minx, gx0)
                ink_maxx = max(ink_maxx, gx1)
                ink_miny = min(ink_miny, gy0)
                ink_maxy = max(ink_maxy, gy1)
    ok = lit >= 2500 and glyphs >= 120
    bbox = (f"in bbox {ink_minx},{ink_miny}..{ink_maxx},{ink_maxy}"
            if ink_maxx >= ink_minx else "in no text bbox")
    if ok:
        return True, (f"session: minimal tui drawn, {glyphs} character glyphs "
                      f"and {lit} lit pixels {bbox} on the {width}x{height} "
                      f"console (saved {png_path})")
    return False, (f"session: minimal tui FAILED: the console shows {glyphs} "
                   f"character glyphs and {lit} lit pixels {bbox} on the "
                   f"{width}x{height} screen; no dashboard is drawn "
                   f"(saved {png_path})")


def judge_xfce_screen(data: bytes, png_path: str) -> tuple[bool, str]:
    """Judge a Light Xfce framebuffer: drawn desktop plus bottom panel bar."""
    write_ppm_png(data, png_path)
    width, height, pixels = parse_ppm(data)
    stride = width * 3
    step = 4
    colours = set()
    lit = 0
    total = 0
    for y in range(0, height, step):
        off = y * stride
        for x in range(0, width, step):
            i = off + x * 3
            r, g, b = pixels[i], pixels[i + 1], pixels[i + 2]
            total += 1
            if max(r, g, b) > 32:
                lit += 1
            colours.add((r >> 3, g >> 3, b >> 3))
    lit_share = lit / total if total else 0.0
    desktop_ok = len(colours) >= 32 and lit_share >= 0.05
    # The Flarium Xfce panel is a solid bar across the bottom 48 px with the
    # ember icon (#f2762e family) at its left. Measure that strip directly.
    strip = min(48, max(24, height // 16))
    y0 = height - strip
    counts: dict[tuple[int, int, int], int] = {}
    orange = 0
    ptotal = 0
    for y in range(y0, height, 2):
        off = y * stride
        for x in range(0, width, 2):
            i = off + x * 3
            r, g, b = pixels[i], pixels[i + 1], pixels[i + 2]
            key = (r >> 2, g >> 2, b >> 2)
            counts[key] = counts.get(key, 0) + 1
            ptotal += 1
            if r > 180 and 70 < g < 170 and b < 90:
                orange += 1
    dominant = (max(counts.values()) / ptotal) if ptotal else 0.0
    panel_ok = dominant >= 0.55 and len(counts) >= 40 and orange >= 20
    if desktop_ok and panel_ok:
        return True, (f"session: light xfce drawn, bottom {strip} px panel bar "
                      f"is {dominant * 100:.0f}% one colour with "
                      f"{len(counts)} colours and {orange} orange ember "
                      f"pixels; full screen {width}x{height}, "
                      f"{len(colours)} colours, {lit_share * 100:.0f}% lit "
                      f"(saved {png_path})")
    if not desktop_ok:
        return False, (f"session: light xfce FAILED: the {width}x{height} "
                       f"screen has {len(colours)} colours and "
                       f"{lit_share * 100:.0f}% lit, so no Xfce desktop is "
                       f"drawn (saved {png_path})")
    return False, (f"session: light xfce FAILED: no Xfce panel on screen: "
                   f"bottom {strip} px has {dominant * 100:.0f}% one colour, "
                   f"{len(counts)} colours and {orange} orange ember pixels "
                   f"(saved {png_path})")


def judge_plasma_screen(data: bytes, png_path: str) -> tuple[bool, str]:
    """Judge a Full/Mobile framebuffer: a drawn desktop, not a blank screen."""
    width, height, colours, lit = ppm_to_png(data, png_path)
    ok = colours >= 32 and lit >= 0.05
    if ok:
        return True, (f"session: plasma desktop drawn, {colours} colours "
                      f"and {lit * 100:.0f}% lit on the {width}x{height} "
                      f"screen (saved {png_path})")
    return False, (f"session: plasma FAILED: the {width}x{height} screen has "
                   f"{colours} colours and {lit * 100:.0f}% lit; no desktop "
                   f"is drawn (saved {png_path})")


def prove_session_screen(guest: Guest, profile: str, png_path: str,
                         timeout: float = 60.0) -> tuple[bool, str]:
    """Take real QEMU screendumps until the installed session is proven."""
    ppm = str(guest.work / f"screen-{guest.name}.ppm")
    deadline = time.monotonic() + timeout
    time.sleep(2.0)
    last_reason = "QEMU wrote no screendump: the guest has no framebuffer"
    while time.monotonic() < deadline:
        data = guest.screendump(ppm)
        if data is not None:
            if profile == "minimal":
                ok, line = judge_tui_screen(data, png_path)
            elif profile == "light":
                ok, line = judge_xfce_screen(data, png_path)
            else:
                ok, line = judge_plasma_screen(data, png_path)
            if ok:
                if profile == "minimal":
                    x_lines = [ln.strip() for ln in guest.text().splitlines()
                               if "session: x11 on" in ln or "Xvfb" in ln
                               or "x:      /usr/bin/X" in ln]
                    if x_lines:
                        return False, ("an X server started in the Minimal "
                                       f"profile: {x_lines[0]}")
                return True, line
            last_reason = line
        if not guest.alive():
            break
        time.sleep(2.0)
    return False, last_reason


def boot_to_session(guest: Guest, profile: str, hostname: str,
                    username: str, password: str,
                    timeout: float) -> tuple[str, str] | None:
    """Wait for the real session body; return (category, message)."""
    expected_body = SESSIONS[profile]
    ready_markers = PROFILE_READY.get(profile, ())
    started = time.monotonic()
    deadline = started + timeout
    pressed_enter = False
    saw_boot = False
    typed_login = False
    login_sent = 0.0
    header_ok = False
    login_prompt = f"Password for {username}:"
    while time.monotonic() < deadline:
        text = guest.text()
        # A fallback line proves the recorded profile is not the session that
        # ran, even if its header or marker looks right.
        fell_back = fallback_line(text)
        if fell_back:
            return ("WRONG PROFILE",
                    f"the installed profile '{profile}' fell back to another "
                    f"session: {fell_back}")
        if ("GNU GRUB" in text or "Start FlariumOS" in text) and not pressed_enter:
            guest.send_key("ret", 0.2)
            pressed_enter = True
        if "FLARIUM-INIT:" in text or "Linux version" in text or "GNU GRUB" in text:
            saw_boot = True
        # The installed disk reaches flarium-login before flarium-session. A
        # locked password starts the session without a prompt, so only type
        # when there is a password to send.
        if (login_prompt in text and password
                and f"LOGIN ACCEPTED: {username}" not in text):
            if not typed_login or time.monotonic() - login_sent > 8.0:
                guest.type_line(password)
                typed_login = True
                login_sent = time.monotonic()

        if not header_ok:
            header = HEADER_RE.search(text)
            if header:
                got_profile, got_body = header.group(1), header.group(2).strip()
                if got_profile != profile or got_body != expected_body:
                    # Give a fallback line written just after the header a
                    # moment to arrive, so the failure names the real reason.
                    settle = time.monotonic() + 2.0
                    while (time.monotonic() < settle
                           and fallback_line(guest.text()) is None):
                        time.sleep(0.1)
                    later = fallback_line(guest.text())
                    if later:
                        return ("WRONG PROFILE",
                                f"the installed profile '{profile}' fell back "
                                f"to another session: {later}")
                    return ("WRONG PROFILE",
                            f"the guest came up with profile '{got_profile} "
                            f"({got_body})', expected "
                            f"'{profile} ({expected_body})'")
                host = HOST_RE.search(text)
                if host:
                    if host.group(1) != hostname:
                        return ("WRONG PROFILE",
                                f"the guest set hostname '{host.group(1)}', "
                                f"expected '{hostname}'")
                    header_ok = True
        else:
            if all(marker in text for marker in ready_markers):
                # A fallback line may share the last chunk; check once more.
                later = fallback_line(guest.text())
                if later:
                    return ("WRONG PROFILE",
                            f"the installed profile '{profile}' fell back "
                            f"to another session: {later}")
                return None

        failure = boot_failure(guest)
        if failure:
            return ("NO BOOT", f"the installed disk did not boot: {failure}")
        if not guest.alive():
            return ("NO BOOT",
                    f"QEMU exited with status {guest.proc.returncode} before "
                    "the installed system reached its session")
        # A real boot shows GRUB or the kernel/initramfs quickly. Do not sit on
        # the full timeout when the disk has no bootloader at all.
        if not saw_boot and time.monotonic() - started > min(90.0, timeout):
            return ("NO BOOT",
                    "the installed disk produced no GRUB, kernel or initramfs "
                    f"output in {min(90.0, timeout):.0f} s")
        time.sleep(0.2)
    if header_ok:
        missing = [m for m in ready_markers if m not in guest.text()]
        return ("NO SESSION",
                f"the guest printed its session header, but the "
                f"'{profile}' session body did not start within "
                f"{timeout:.0f} s (missing: {missing[0] if missing else 'ready line'})")
    return ("NO BOOT",
            f"the guest did not print its session header within {timeout:.0f} s")


def capture_guest_output(guest: Guest, command: str, counter: int,
                         timeout: float = 8.0) -> str | None:
    """Run one shell command in the guest serial shell and return its output.

    inittab runs /bin/sh on ttyS0 as root. The host writes to QEMU's serial
    socket, which is the guest's real serial console input. Each command is
    wrapped in two short guest echoes, B<n> and E<n>, so the text between them
    belongs to this command alone, even while flarium-session is still printing
    its own boot lines to the serial port.
    """
    begin, end = f"B{counter}", f"E{counter}"
    mark = len(guest.text())
    # One shell line carries both markers and the command, so the serial
    # terminal's line editor cannot swallow a later line while a command runs.
    guest.serial_line(f"echo {begin}; {command}; echo {end}")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        raw = guest.text()[mark:]
        segment = SERIAL_ESC_RE.sub("", raw)
        match = re.search(rf"^{begin}$(.*?)^{end}$", segment, re.M | re.S)
        if match:
            return match.group(1)
        time.sleep(0.1)
    return None


def first_match(guest_output: str | None, pattern: str) -> str | None:
    if guest_output is None:
        return None
    found = re.search(pattern, guest_output, re.M)
    return found.group(1) if found else None


def shutdown_cleanly(guest: Guest, timeout: float = 25.0) -> tuple[bool, str]:
    """Sync the guest, power it off with its own poweroff, and wait."""
    # Make the guest run sync and confirm it finished before poweroff.
    mark = len(guest.text())
    guest.serial_line("sync; echo FLARIUM_SYNC_DONE")
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        clean = SERIAL_ESC_RE.sub("", guest.text()[mark:])
        if re.search(r"^FLARIUM_SYNC_DONE$", clean, re.M):
            break
        time.sleep(0.1)
    else:
        return False, "the guest did not run sync before shutdown"
    time.sleep(0.3)
    # Ctrl-Alt-Del on Light opens Xfce's logout dialog instead of reaching
    # init, so ask the guest's own poweroff (flarium-power) over the serial
    # shell. It runs sync and the kernel poweroff syscall; QEMU then exits.
    guest.serial_line("poweroff", 0.2)
    if not guest.wait_exit(timeout):
        return False, "the guest did not shut down after poweroff"
    time.sleep(0.2)
    text = guest.text()
    if ("The system is going down" not in text
            and "reboot: Restarting system" not in text
            and "Power down" not in text):
        return False, "QEMU exited, but the guest log shows no clean shutdown"
    return True, "guest init shut the system down cleanly"


def boot_once(qemu: str, image: str, work: Path, name: str, bios: bool,
              ovmf: tuple[str, str] | None, log_path: str, screen_png: str,
              profile: str, hostname: str, username: str, password: str,
              root_password: str, timeout: float,
              first_boot: bool) -> tuple[str | None, str, Guest | None]:
    """Boot once, prove session and screen, write/read marker, shut down."""
    guest = Guest(qemu, image, work, name, bios, ovmf, log_path)
    try:
        guest.start()
        problem = boot_to_session(guest, profile, hostname, username, password,
                                  timeout)
        if problem:
            category, message = problem
            return category, message, guest

        # Prove the session body on the real framebuffer before any tty2 work.
        screen_ok, screen_line = prove_session_screen(guest, profile, screen_png)
        if not screen_ok:
            return ("NO SESSION", screen_line, guest)
        report("PASS", "screen", screen_line)

        # Commands run in the guest's root serial shell on ttyS0 (inittab),
        # through QEMU's serial socket; every command and answer is in the
        # guest serial log.
        counter = 0

        def ask(command: str, timeout_sec: float = 8.0) -> str | None:
            nonlocal counter
            counter += 1
            return capture_guest_output(guest, command, counter, timeout_sec)

        host_out = first_match(ask("hostname"), r"^(\S+)$")
        if host_out != hostname:
            return ("WRONG PROFILE",
                    f"guest shell reports hostname '{host_out}', "
                    f"expected '{hostname}'", guest)
        profile_out = first_match(ask("cat /etc/flarium/setup.conf"),
                                  r"^DESKTOP_PROFILE=(\S+)$")
        if profile_out != profile:
            return ("WRONG PROFILE",
                    f"guest setup.conf says profile '{profile_out}', "
                    f"expected '{profile}'", guest)
        user_out = first_match(ask("id alyshia"), r"^(uid=\S+\(alyshia\).*)$")
        if user_out is None:
            return ("WRONG PROFILE",
                    "guest has no user alyshia with uid 1000", guest)
        if profile == "minimal" and first_boot:
            # Prove the TUI binary is really on the installed disk, with the
            # guest's own ls -l before the first shutdown.
            ls_out = ask("ls -l /usr/local/bin/flarium-tui")
            found_line = None
            if ls_out:
                for line in ls_out.splitlines():
                    clean = ANSI_RE.sub("", line).strip()
                    if (clean.startswith("-")
                            and clean.endswith("/usr/local/bin/flarium-tui")):
                        found_line = clean
                        break
            if found_line is None:
                return ("WRONG PROFILE",
                        "the guest ls -l did not find "
                        "/usr/local/bin/flarium-tui on the installed disk",
                        guest)
            report("PASS", "file",
                   f"guest ls -l found {found_line}")

        if first_boot:
            # Write the marker as a guest file, then read it back in the guest.
            wrote = ask(f"echo {MARKER} > {MARKER_DIR}/{MARKER}")
            readback = first_match(
                ask(f"cat {MARKER_DIR}/{MARKER}"), rf"^({MARKER})$")
            if wrote is None or readback != MARKER:
                return ("LOST STATE",
                        "the marker written in the first boot could not be "
                        "read back in the same boot", guest)
            clean, detail = shutdown_cleanly(guest)
            if not clean:
                return ("NO BOOT", detail, guest)
            return None, (f"the guest wrote marker '{MARKER}' to "
                          f"{MARKER_DIR}/{MARKER} and shut down cleanly"), guest

        # Second boot: the marker written before the shutdown must still exist.
        marker = first_match(ask(f"cat {MARKER_DIR}/{MARKER}", 6.0),
                             rf"^({MARKER})$")
        if marker != MARKER:
            return ("LOST STATE",
                    f"the marker '{MARKER_DIR}/{MARKER}' written in the first "
                    "boot is gone after the second boot", guest)
        clean, detail = shutdown_cleanly(guest)
        if not clean:
            return ("NO BOOT", detail, guest)
        return None, (f"second boot still has hostname '{hostname}', profile "
                      f"'{profile} ({SESSIONS[profile]})' and marker "
                      f"'{MARKER}'"), guest
    except Exception as exc:  # keep the guest log even when the host step fails
        return ("NO BOOT", f"could not run the installed guest: {exc}", guest)


def main() -> int:
    ap = argparse.ArgumentParser(prog="boot-installed.py")
    ap.add_argument("image", nargs="?", default=DEFAULT_IMAGE)
    ap.add_argument("--source", default=None,
                    help="rootfs tree to install (default: extract the image's root)")
    ap.add_argument("--choices", default=None,
                    help="choices.json to install (default: minimal + emberbox + alyshia)")
    ap.add_argument("--profile", choices=tuple(SESSIONS), default=None,
                    help="install this desktop profile with the default user "
                         "and hostname (default: minimal)")
    ap.add_argument("--timeout", type=float, default=TIMEOUT,
                    help=f"timeout per boot in seconds (default {TIMEOUT:.0f})")
    ap.add_argument("--bios", action="store_true",
                    help="boot the installed disk with SeaBIOS instead of OVMF")
    args = ap.parse_args()

    if not os.path.isfile(args.image):
        print(f"boot-installed: {args.image} does not exist: build it with "
              "./build, or give the path as the argument", file=sys.stderr)
        return 2
    qemu = find_qemu()
    if qemu is None:
        print("boot-installed: qemu-system-x86_64 not found on PATH or in "
              "./toolchain/bin; run scripts/setup-host.sh", file=sys.stderr)
        return 2
    ovmf = None
    if not args.bios:
        ovmf = find_ovmf()
        if ovmf is None:
            print("boot-installed: no OVMF_CODE_4M.fd and OVMF_VARS_4M.fd "
                  "found; run scripts/setup-disk-tools.sh", file=sys.stderr)
            return 2

    choices_path = args.choices
    if choices_path:
        try:
            choices = json.loads(Path(choices_path).read_text())
        except Exception as exc:
            print(f"boot-installed: cannot read choices {choices_path}: {exc}",
                  file=sys.stderr)
            return 2
        profile = choices.get("desktop", DEFAULT_PROFILE)
        hostname = choices.get("hostname", DEFAULT_HOSTNAME)
        username = choices.get("username", DEFAULT_USERNAME)
        password = choices.get("password", DEFAULT_PASSWORD)
        root_password = (choices.get("root_password")
                         or choices.get("password") or DEFAULT_ROOT_PASSWORD)
        if profile not in SESSIONS:
            print(f"boot-installed: unknown desktop profile {profile!r}",
                  file=sys.stderr)
            return 2
    else:
        profile = args.profile or DEFAULT_PROFILE
        hostname, username = DEFAULT_HOSTNAME, DEFAULT_USERNAME
        password = DEFAULT_PASSWORD
        root_password = DEFAULT_ROOT_PASSWORD
        choices = installed_choices(profile, hostname, username,
                                    DEFAULT_PASSWORD, DEFAULT_ROOT_PASSWORD)

    stem = LOG_BASE if profile == "minimal" else f"{LOG_BASE}-{profile}"
    log_first = artifact_path(f"{stem}-first.log")
    log_second = artifact_path(f"{stem}-second.log")
    log_both = artifact_path(f"{stem}.log")
    install_log_path = artifact_path(f"{stem}-install.log")
    screen_first = artifact_path(f"{stem}-first.png")
    screen_second = artifact_path(f"{stem}-second.png")
    for path in (log_first, log_second, log_both):
        with open(path, "w"):
            pass

    work_dir = tempfile.mkdtemp(prefix="flarium-boot-installed-")
    work = Path(work_dir)
    firmware = "BIOS (SeaBIOS)" if args.bios else "UEFI (OVMF)"
    print(f"flarium boot-installed: install {args.image} with profile "
          f"{profile}, hostname {hostname}, user {username}, then boot the "
          f"installed disk twice with {firmware} and no ISO\n")

    guest: Guest | None = None
    try:
        try:
            if args.source:
                source = Path(args.source)
                if not (source / "etc" / "passwd").is_file():
                    raise RuntimeError(f"{source} is not a rootfs tree")
                if not (source / "boot" / "vmlinuz-ember").is_file():
                    raise RuntimeError(f"{source}/boot/vmlinuz-ember is missing")
            else:
                source = work / "source-root"
                extract_rootfs(args.image, source)
        except Exception as exc:
            return fail("source", f"cannot get the install source: {exc}")

        install_choices = dict(choices)
        choices_file = work / "choices.json"
        choices_file.write_text(json.dumps(install_choices, indent=2) + "\n")
        disk = work / "installed-disk.img"
        size = args.choices and choices.get("disk_size") or disk_size_for(source)
        install_cmd = [
            sys.executable, os.path.join(REPO, "rootfs-kde", "flarium-install"),
            "install", "--choices", str(choices_file), "--target-file",
            str(disk), "--size", str(size), "--source", str(source),
        ]
        install = subprocess.run(install_cmd, env=tool_env(),
                                 capture_output=True, text=True, errors="replace")
        with open(install_log_path, "w", encoding="utf-8") as handle:
            handle.write(install.stdout)
            handle.write(install.stderr)
        if install.returncode != 0:
            tail = (install.stderr or install.stdout).strip().splitlines()[-10:]
            return fail("install",
                        "flarium-install did not write the installed disk: "
                        + (" | ".join(tail) if tail else "no output"),
                        install_log_path)
        report("PASS", "install",
               f"flarium-install wrote {size} disk {disk.name} with profile "
               f"{profile}, hostname {hostname}, user {username}")

        # First boot.
        category, message, guest = boot_once(
            qemu, str(disk), work, "first", args.bios, ovmf, log_first,
            screen_first, profile, hostname, username, password, root_password,
            args.timeout, first_boot=True)
        if category:
            if guest is not None:
                guest.stop()
            label = {"NO BOOT": "boot", "WRONG PROFILE": "profile",
                     "NO SESSION": "session",
                     "LOST STATE": "state"}.get(category, "boot")
            return fail(label, f"{category}: {message}", log_first)
        report("PASS", "boot",
               f"{firmware}: installed disk booted with no ISO; session "
               f"reported hostname '{hostname}' and profile "
               f"'{profile} ({SESSIONS[profile]})' ({log_first})")
        report("PASS", "state", message)
        guest.stop()
        guest = None

        # Second boot of the same image.
        category, message, guest = boot_once(
            qemu, str(disk), work, "second", args.bios, ovmf, log_second,
            screen_second, profile, hostname, username, password,
            root_password, args.timeout, first_boot=False)
        if category:
            if guest is not None:
                guest.stop()
            label = {"NO BOOT": "boot", "WRONG PROFILE": "profile",
                     "NO SESSION": "session",
                     "LOST STATE": "state"}.get(category, "boot")
            return fail(label, f"{category}: {message}", log_second)
        report("PASS", "second", message)

        # Combine the two raw guest logs for a single evidence file too.
        with open(log_both, "wb") as combined:
            combined.write(b"=== first boot: guest serial log ===\n")
            with open(log_first, "rb") as handle:
                combined.write(handle.read())
            combined.write(b"\n=== second boot: guest serial log ===\n")
            with open(log_second, "rb") as handle:
                combined.write(handle.read())
        print(f"\n{passed} checks passed, 0 failed")
        print(f"OK: installed disk booted twice with {firmware}; guest logs "
              f"and screenshots: "
              f"{os.path.relpath(log_first, REPO)}, "
              f"{os.path.relpath(log_second, REPO)}, "
              f"{os.path.relpath(log_both, REPO)}, "
              f"{os.path.relpath(screen_first, REPO)}, "
              f"{os.path.relpath(screen_second, REPO)}")
        return 0
    finally:
        if guest is not None:
            guest.stop()
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
