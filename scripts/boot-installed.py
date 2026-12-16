#!/usr/bin/env python3
"""Install onto a disk image with flarium-install, then boot it twice in QEMU.

    python3 scripts/boot-installed.py [image] [--source DIR] [--choices FILE]
                                      [--timeout SECONDS] [--bios]

The check proves the disk the installer writes is a real, persistent system:

  1. flarium-install writes a new disk image from the built image's own root
     filesystem (or --source DIR), with a known choices.json: desktop minimal
     (not the default full), hostname emberbox and user alyshia.
  2. QEMU boots that installed disk with the same machine settings the other
     smoke checks use -- q35 + OVMF, or --bios for SeaBIOS -- with no ISO
     attached and with the disk writable so changes persist.
  3. The guest's serial log must show its own session header with the expected
     hostname and desktop profile. Then the check logs in on the guest's tty2
     through the emulated keyboard, writes a marker file as the guest, syncs,
     and shuts the guest down through its own init (Ctrl-Alt-Del).
  4. The same disk boots a second time. The guest log again shows the hostname
     and desktop profile, and the marker is read back in the guest.

Failures are reported as one of three clear cases:
  NO BOOT        the installed disk never reached the session / guest login
  WRONG PROFILE  the guest came up with a different hostname or desktop
  LOST STATE     the marker written in the first boot was gone in the second

One guest serial log is saved per boot:
  artifacts/flarium-boot-installed-first.log
  artifacts/flarium-boot-installed-second.log
plus a combined log in artifacts/flarium-boot-installed.log.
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
from smoke import find_ovmf, find_qemu  # noqa: E402  same QEMU/OVMF discovery

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_IMAGE = "dist/flarium-disk.img"
LOG_FIRST = "artifacts/flarium-boot-installed-first.log"
LOG_SECOND = "artifacts/flarium-boot-installed-second.log"
LOG_BOTH = "artifacts/flarium-boot-installed.log"
INSTALL_LOG = "artifacts/flarium-boot-installed-install.log"
TIMEOUT = 150.0

DEFAULT_PROFILE = "minimal"
DEFAULT_HOSTNAME = "emberbox"
DEFAULT_USERNAME = "alyshia"
DEFAULT_PASSWORD = "flarium39"
DEFAULT_ROOT_PASSWORD = "flarium39"
MARKER = "flarium39-marker"
MARKER_DIR = "/home/alyshia"
SESSIONS = {"full": "plasma", "light": "xfce",
            "minimal": "tui", "mobile": "mobile"}

HEADER_RE = re.compile(r"FLARIUM\s+--\s+profile\s+(\S+)\s+\(([^)]+)\)")
HOST_RE = re.compile(r"^\s*host:\s+(\S+)\s*$", re.M)
ANSI_RE = re.compile(r"\x1b\[[0-9;?=]*[A-Za-z]")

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

    def mon_line(self, command: str, wait: float = 0.05) -> None:
        if self.mon is None:
            return
        try:
            self.mon.sendall(command.encode() + b"\n")
        except OSError:
            return
        if wait:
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


def boot_failure(guest: Guest) -> str | None:
    text = guest.text()
    for marker in NO_BOOT_PATTERNS:
        if marker in text:
            line = next((ANSI_RE.sub("", ln).strip() for ln in text.splitlines()
                         if marker in ln), marker)
            return line
    return None


def boot_to_session(guest: Guest, profile: str, hostname: str,
                    username: str, password: str,
                    timeout: float) -> tuple[str, str] | None:
    """Wait for the guest's session header; return (category, message)."""
    expected_body = SESSIONS[profile]
    started = time.monotonic()
    deadline = started + timeout
    pressed_enter = False
    saw_boot = False
    typed_login = False
    login_sent = 0.0
    login_prompt = f"Password for {username}:"
    while time.monotonic() < deadline:
        text = guest.text()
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

        header = HEADER_RE.search(text)
        if header:
            got_profile, got_body = header.group(1), header.group(2).strip()
            if got_profile != profile or got_body != expected_body:
                return ("WRONG PROFILE",
                        f"the guest came up with profile '{got_profile} "
                        f"({got_body})', expected '{profile} ({expected_body})'")
            host = HOST_RE.search(text)
            if host:
                if host.group(1) != hostname:
                    return ("WRONG PROFILE",
                            f"the guest set hostname '{host.group(1)}', "
                            f"expected '{hostname}'")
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
    return ("NO BOOT",
            f"the guest did not print its session header within {timeout:.0f} s")


def login_root(guest: Guest, root_password: str) -> bool:
    """Log in as root on tty2 through the emulated PS/2 keyboard."""
    guest.mon_line("sendkey ctrl-alt-f2 50", 1.2)
    for attempt in range(2):
        if attempt:
            guest.mon_line("sendkey ret 10", 0.5)
        guest.type_line("root")
        time.sleep(0.5)
        guest.type_line(root_password)
        time.sleep(1.0)
        mark = len(guest.text())
        guest.type_line("id -un > /dev/ttyS0")
        if wait_for_output(guest, r"^root$", mark, 5.0) is not None:
            return True
        guest.mon_line("sendkey ctrl-c 10", 0.4)
    return False


def capture_guest_output(guest: Guest, command: str, counter: int,
                         timeout: float = 8.0) -> str | None:
    """Type one shell command on tty2 and return the guest's serial output.

    The root shell's stdout has already been pointed at /dev/ttyS0. Each
    command is wrapped in two short guest echoes, B<n> and E<n>, so the text
    between them belongs to this command alone, even while flarium-session is
    still printing its own boot lines to the serial port.
    """
    begin, end = f"B{counter}", f"E{counter}"
    mark = len(guest.text())
    guest.type_line(f"echo {begin}")
    guest.type_line(command)
    guest.type_line(f"echo {end}")
    if wait_for_output(guest, rf"^{end}$", mark, timeout) is None:
        return None
    segment = guest.text()[mark:]
    match = re.search(rf"^{begin}$(.*?)^{end}$", segment, re.M | re.S)
    return match.group(1) if match else None


def first_match(guest_output: str | None, pattern: str) -> str | None:
    if guest_output is None:
        return None
    found = re.search(pattern, guest_output, re.M)
    return found.group(1) if found else None


def shutdown_cleanly(guest: Guest, timeout: float = 25.0) -> tuple[bool, str]:
    """Ask the guest init to shut down (inittab's ctrlaltdel action) and wait."""
    guest.type_line("sync")
    time.sleep(0.4)
    guest.mon_line("sendkey ctrl-alt-delete 50", 0.5)
    if not guest.wait_exit(timeout):
        return False, "the guest did not shut down after Ctrl-Alt-Del"
    time.sleep(0.2)
    text = guest.text()
    if ("The system is going down" not in text
            and "reboot: Restarting system" not in text
            and "Power down" not in text):
        return False, "QEMU exited, but the guest log shows no clean shutdown"
    return True, "guest init shut the system down cleanly"


def boot_once(qemu: str, image: str, work: Path, name: str, bios: bool,
              ovmf: tuple[str, str] | None, log_path: str,
              profile: str, hostname: str, username: str, password: str,
              root_password: str, timeout: float,
              first_boot: bool) -> tuple[str | None, str, Guest | None]:
    """Boot once, prove host+profile, write/read marker, shut down cleanly."""
    guest = Guest(qemu, image, work, name, bios, ovmf, log_path)
    try:
        guest.start()
        problem = boot_to_session(guest, profile, hostname, username, password,
                                  timeout)
        if problem:
            category, message = problem
            return category, message, guest

        if not login_root(guest, root_password):
            return ("NO BOOT",
                    "the guest reached its session header, but root could not "
                    "log in on tty2 to write the marker", guest)
        # Point the root shell's stdout at the serial port so every guest
        # command and its answer is recorded in the guest serial log.
        guest.type_line("exec > /dev/ttyS0")
        time.sleep(0.3)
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
        profile, hostname, username = (DEFAULT_PROFILE, DEFAULT_HOSTNAME,
                                       DEFAULT_USERNAME)
        password = DEFAULT_PASSWORD
        root_password = DEFAULT_ROOT_PASSWORD
        choices = installed_choices(profile, hostname, username,
                                    DEFAULT_PASSWORD, DEFAULT_ROOT_PASSWORD)

    log_first = artifact_path(LOG_FIRST)
    log_second = artifact_path(LOG_SECOND)
    log_both = artifact_path(LOG_BOTH)
    install_log_path = artifact_path(INSTALL_LOG)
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
        if not args.choices:
            install_choices = choices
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
            profile, hostname, username, password, root_password,
            args.timeout, first_boot=True)
        if category:
            if guest is not None:
                guest.stop()
            label = {"NO BOOT": "boot", "WRONG PROFILE": "profile",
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
            profile, hostname, username, password, root_password,
            args.timeout, first_boot=False)
        if category:
            if guest is not None:
                guest.stop()
            label = {"NO BOOT": "boot", "WRONG PROFILE": "profile",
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
        print(f"OK: installed disk booted twice with {firmware}; guest logs: "
              f"{LOG_FIRST}, {LOG_SECOND}, {LOG_BOTH}")
        return 0
    finally:
        if guest is not None:
            guest.stop()
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
