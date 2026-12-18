#!/usr/bin/env python3
"""Install with flarium-install, then prove the console login before Plasma.

    python3 scripts/boot-login.py [image] [--timeout SECONDS] [--bios]

The check uses a real installed disk written by flarium-install from the built
image's own root filesystem, boots it in QEMU with no ISO, and reads the
guest's serial log and framebuffer:

  1. Password case: flarium-install writes a setup user (alyshia) with a known
     password and the Full (Plasma) desktop. The installed disk boots to the
     console login prompt. Three wrong passwords must print LOGIN REFUSED,
     return to the prompt, and must not start Plasma. The right password must
     print LOGIN ACCEPTED, start the session as alyshia (the guest's own
     `id -un` line is in the log) and bring Plasma up.
  2. Locked case: a second flarium-install with the user password empty. The
     installed disk must print `no password set, starting the desktop` once,
     must not ask for a password, and must still bring Plasma up as alyshia.

Artifacts (written from the guest's own serial port and framebuffer):
  artifacts/flarium-boot-login-password.log   serial log for the password case
  artifacts/flarium-boot-login-locked.log     serial log for the locked case
  artifacts/flarium-boot-login-install.log    flarium-install output for both
  artifacts/flarium-boot-login-prompt.png     screenshot of the login prompt
  artifacts/flarium-boot-login-desktop.png    screenshot of Plasma after login
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from smoke import find_ovmf, find_qemu, monitor, ppm_to_png, screendump  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_IMAGE = "dist/flarium-disk.img"
LOG_PASSWORD = "artifacts/flarium-boot-login-password.log"
LOG_LOCKED = "artifacts/flarium-boot-login-locked.log"
INSTALL_LOG = "artifacts/flarium-boot-login-install.log"
SHOT_PROMPT = "artifacts/flarium-boot-login-prompt.png"
SHOT_DESKTOP = "artifacts/flarium-boot-login-desktop.png"
TIMEOUT = 240.0

PROFILE = "full"
HOSTNAME = "emberbox"
USERNAME = "alyshia"
PASSWORD = "flarium41"
WRONG_PASSWORD = "wrongpass"

ANSI_RE = re.compile(r"\x1b\[[0-9;?=]*[A-Za-z]")
KEY_NAMES = {c: c for c in "abcdefghijklmnopqrstuvwxyz0123456789"}
KEY_NAMES.update({" ": "spc", "-": "minus", ".": "dot", "/": "slash",
                  "_": "shift-minus", ">": "shift-dot", "=": "equal"})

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

PLASMA_MARKERS = (
    "FLARIUM  --  profile",
    "profile: full -> plasma session",
    "session: x11",
    "kwin + plasmashell started",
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


def read_text(path: str) -> str:
    try:
        with open(path, "r", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""


def flat_log(text: str) -> str:
    return ANSI_RE.sub("", text).replace("\r", "")


def artifact_path(rel: str) -> str:
    path = os.path.join(REPO, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return path


def fail(name: str, message: str, log_path: str | None = None) -> int:
    report("FAIL", name, message, f"see {log_path}" if log_path else None)
    if log_path:
        tail = flat_log(read_text(os.path.join(REPO, log_path))).splitlines()[-25:]
        if tail:
            print(f"\nLast 25 lines of {log_path}:")
            for line in tail:
                print(f"  {line}")
    print(f"\n{passed} checks passed, {failed} failed")
    print(f"FAIL: {message}")
    return 1


def extract_rootfs(image: str, dest: Path) -> None:
    """Unpack the built image's ext4 root partition into a source tree."""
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

    part = dest.parent / "root-partition.img"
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
    dump = subprocess.run([debugfs, "-R", f"rdump / {dest}", str(part)],
                          capture_output=True, text=True, errors="replace")
    if not (dest / "etc" / "passwd").is_file():
        raise RuntimeError(
            "rdump produced no usable root tree: "
            + (dump.stderr or dump.stdout).strip()[-300:])
    for helper in (dest / "usr" / "bin" / "flarium-su",):
        if helper.exists():
            os.chmod(helper, 0o4755)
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
    """One QEMU boot of an installed disk, serial to a file and HMP socket."""

    def __init__(self, qemu: str, image: str, work: Path, name: str,
                 bios: bool, ovmf: tuple[str, str] | None, log_path: str) -> None:
        self.qemu = qemu
        self.image = image
        self.work = work
        self.name = name
        self.bios = bios
        self.ovmf = ovmf
        self.log_path = log_path
        self.sock = str(work / f"monitor-login-{name}.sock")
        self.proc: subprocess.Popen | None = None

    def start(self) -> None:
        try:
            os.unlink(self.sock)
        except OSError:
            pass
        with open(self.log_path, "w"):
            pass
        kvm: list[str] = []
        if os.access("/dev/kvm", os.R_OK | os.W_OK):
            kvm = ["-enable-kvm", "-cpu", "host"]
        media = ["-drive", f"if=ide,file={os.path.abspath(self.image)},"
                          "format=raw,cache=writeback"]
        net = ["-netdev", "user,id=net0",
               "-device", "virtio-net-pci,netdev=net0"]
        vga = ["-vga", "std"]
        if self.bios or not self.ovmf:
            audio = ["-audiodev", "none,id=snd0",
                     "-device", "intel-hda", "-device", "hda-duplex,audiodev=snd0"]
            command = [
                self.qemu, "-name", f"flarium-boot-login-{self.name}",
                "-machine", "pc", *kvm, "-m", "3072", "-smp", "4", "-no-reboot",
                *media, *net, *audio, *vga, "-display", "none",
                "-monitor", f"unix:{self.sock},server,nowait",
                "-serial", f"file:{self.log_path}",
            ]
        else:
            code, variables = self.ovmf
            vars_copy = self.work / f"OVMF_VARS-login-{self.name}.fd"
            shutil.copyfile(variables, vars_copy)
            audio = ["-audiodev", "none,id=snd0",
                     "-device", "ich9-intel-hda", "-device", "hda-duplex,audiodev=snd0"]
            command = [
                self.qemu, "-name", f"flarium-boot-login-{self.name}",
                "-machine", "q35", *kvm, "-m", "3072", "-smp", "4", "-no-reboot",
                "-drive", f"if=pflash,format=raw,readonly=on,file={code}",
                "-drive", f"if=pflash,format=raw,file={vars_copy}",
                *media, *net, *audio, *vga, "-display", "none",
                "-monitor", f"unix:{self.sock},server,nowait",
                "-serial", f"file:{self.log_path}",
            ]
        qemu_log = str(self.work / f"qemu-login-{self.name}.log")
        with open(qemu_log, "wb") as errors:
            self.proc = subprocess.Popen(command, stdout=errors, stderr=errors)
        for _ in range(200):
            if os.path.exists(self.sock):
                break
            if self.proc.poll() is not None:
                raise RuntimeError(
                    f"QEMU exited before creating its monitor socket: "
                    f"{read_text(qemu_log).strip()[-300:]}")
            time.sleep(0.05)
        if not os.path.exists(self.sock):
            raise RuntimeError("QEMU did not create its monitor socket")
        time.sleep(0.2)

    def text(self) -> str:
        return read_text(self.log_path)

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def send_key(self, key: str, wait: float = 0.06) -> None:
        monitor(self.sock, f"sendkey {key}", wait)

    def type_line(self, text: str, delay: float = 0.08) -> None:
        for char in text:
            key = KEY_NAMES.get(char.lower())
            if key is None:
                raise ValueError(f"no key mapping for {char!r}")
            if char.isalpha() and char.isupper():
                key = "shift-" + key
            self.send_key(key, delay)
        self.send_key("ret", 0.5)

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            try:
                monitor(self.sock, "quit", wait=0.2)
            except OSError:
                pass
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.proc.kill()


def boot_failure(text: str) -> str | None:
    for marker in NO_BOOT_PATTERNS:
        if marker in text:
            line = next((ln.strip() for ln in text.splitlines() if marker in ln),
                        marker)
            return line
    return None


def wait_for(guest: Guest, needle: str, mark: int, timeout: float) -> int:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        text = flat_log(guest.text())
        at = text.find(needle, mark)
        if at >= 0:
            return at + len(needle)
        if not guest.alive():
            return -1
        time.sleep(0.2)
    return -1


def wait_contains(guest: Guest, needle: str, timeout: float) -> bool:
    return wait_for(guest, needle, 0, timeout) >= 0


def wait_all(guest: Guest, needles: tuple[str, ...],
             timeout: float) -> list[str] | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        text = flat_log(guest.text())
        missing = [n for n in needles if n not in text]
        if not missing:
            return None
        if not guest.alive():
            return ["QEMU exited"] + missing
        time.sleep(0.25)
    text = flat_log(guest.text())
    return [n for n in needles if n not in text]


def wait_login_prompt(guest: Guest, username: str,
                      timeout: float) -> tuple[str, str] | None:
    started = time.monotonic()
    deadline = started + timeout
    pressed_enter = False
    saw_boot = False
    prompt = f"Password for {username}:"
    while time.monotonic() < deadline:
        text = flat_log(guest.text())
        if ("GNU GRUB" in text or "Start FlariumOS" in text) and not pressed_enter:
            guest.send_key("ret", 0.2)
            pressed_enter = True
        if "FLARIUM-INIT:" in text or "Linux version" in text or "GNU GRUB" in text:
            saw_boot = True
        if prompt in text:
            return None
        if "FLARIUM SETUP" in text:
            return ("NO LOGIN",
                    "the installed disk ran flarium-setup instead of flarium-login")
        failure = boot_failure(text)
        if failure:
            return ("NO LOGIN",
                    f"the installed disk did not boot to the login prompt: {failure}")
        if not guest.alive():
            return ("NO LOGIN",
                    f"QEMU exited with status {guest.proc.returncode} before the login prompt")
        if not saw_boot and time.monotonic() - started > min(90.0, timeout):
            return ("NO LOGIN",
                    "the installed disk produced no GRUB, kernel or initramfs "
                    f"output in {min(90.0, timeout):.0f} s")
        time.sleep(0.2)
    return ("NO LOGIN",
            f"the installed disk did not print 'Password for {username}:' "
            f"within {timeout:.0f} s")


def wait_locked_start(guest: Guest, username: str,
                      timeout: float) -> tuple[str, str] | None:
    started = time.monotonic()
    deadline = started + timeout
    pressed_enter = False
    saw_boot = False
    marker = "no password set, starting the desktop"
    prompt = f"Password for {username}:"
    while time.monotonic() < deadline:
        text = flat_log(guest.text())
        if ("GNU GRUB" in text or "Start FlariumOS" in text) and not pressed_enter:
            guest.send_key("ret", 0.2)
            pressed_enter = True
        if "FLARIUM-INIT:" in text or "Linux version" in text or "GNU GRUB" in text:
            saw_boot = True
        if prompt in text:
            return ("NO PASSWORD",
                    f"the locked account asked for a password: '{prompt}'")
        if marker in text:
            return None
        failure = boot_failure(text)
        if failure:
            return ("NO PASSWORD",
                    f"the installed disk did not boot to the desktop: {failure}")
        if not guest.alive():
            return ("NO PASSWORD",
                    f"QEMU exited with status {guest.proc.returncode} before the desktop")
        if not saw_boot and time.monotonic() - started > min(90.0, timeout):
            return ("NO PASSWORD",
                    "the installed disk produced no GRUB, kernel or initramfs "
                    f"output in {min(90.0, timeout):.0f} s")
        time.sleep(0.2)
    return ("NO PASSWORD",
            f"the guest did not print '{marker}' within {timeout:.0f} s")


def capture_login_prompt(guest: Guest, ppm: str,
                         png_path: str) -> tuple[bool, str]:
    time.sleep(1.0)
    data = screendump(guest.sock, ppm)
    if data is None:
        return False, "QEMU wrote no screendump of the login prompt"
    width, height, colours, lit = ppm_to_png(data, png_path)
    if colours < 2 or lit < 0.001:
        return False, (f"{png_path} {width}x{height} has {colours} colours and "
                       f"{lit * 100:.1f}% lit: the login prompt is not visible")
    return True, (f"{png_path} {width}x{height}, {colours} colours, "
                  f"{lit * 100:.1f}% lit")


def capture_desktop(guest: Guest, ppm: str, png_path: str,
                    timeout: float = 90.0) -> tuple[str | None, str]:
    end = time.monotonic() + timeout
    data = None
    stats = None
    previous = None
    first = True
    while time.monotonic() < end:
        time.sleep(8 if first else 5)
        first = False
        data = screendump(guest.sock, ppm)
        if data is None:
            break
        stats = ppm_to_png(data, png_path)
        width, height, colours, lit = stats
        if colours >= 32 and lit >= 0.05:
            if data == previous:
                break
            previous = data
        else:
            previous = None
    if data is None or stats is None:
        return None, "QEMU wrote no screendump of the desktop"
    width, height, colours, lit = stats
    if colours < 32 or lit < 0.05:
        return None, (f"{png_path} {width}x{height} has {colours} colours and "
                      f"{lit * 100:.0f}% lit: that is not a drawn desktop")
    return png_path, (f"{png_path} {width}x{height}, {colours} colours, "
                      f"{lit * 100:.0f}% lit")


def install_disk(source: Path, choices: dict, disk: Path,
                 install_log: str, case: str) -> tuple[bool, str]:
    choices_file = disk.parent / "choices.json"
    choices_file.write_text(json.dumps(choices, indent=2) + "\n")
    size = disk_size_for(source)
    command = [
        sys.executable, os.path.join(REPO, "rootfs-kde", "flarium-install"),
        "install", "--choices", str(choices_file), "--target-file", str(disk),
        "--size", size, "--source", str(source),
    ]
    result = subprocess.run(command, env=tool_env(), capture_output=True,
                            text=True, errors="replace")
    with open(install_log, "a", encoding="utf-8") as handle:
        handle.write(f"=== install case {case}: user {choices['username']}, "
                     f"desktop {choices['desktop']}, "
                     f"{'password set' if choices['password'] else 'password locked'} ===\n")
        handle.write(result.stdout)
        handle.write(result.stderr)
    if result.returncode != 0:
        tail = (result.stderr or result.stdout).strip().splitlines()[-10:]
        return False, ("flarium-install did not write the installed disk: "
                       + (" | ".join(tail) if tail else "no output"))
    return True, (f"flarium-install wrote {size} disk {disk.name} with profile "
                  f"{choices['desktop']}, user {choices['username']}")


def main() -> int:
    parser = argparse.ArgumentParser(prog="boot-login.py")
    parser.add_argument("image", nargs="?", default=DEFAULT_IMAGE)
    parser.add_argument("--timeout", type=float, default=TIMEOUT,
                        help=f"timeout per boot in seconds (default {TIMEOUT:.0f})")
    parser.add_argument("--bios", action="store_true",
                        help="boot the installed disk with SeaBIOS instead of OVMF")
    args = parser.parse_args()

    if not os.path.isfile(args.image):
        print(f"boot-login: {args.image} does not exist: build it with "
              "./build, or give the path as the argument", file=sys.stderr)
        return 2
    qemu = find_qemu()
    if qemu is None:
        print("boot-login: qemu-system-x86_64 not found on PATH or in "
              "./toolchain/bin; run scripts/setup-host.sh", file=sys.stderr)
        return 2
    ovmf = None if args.bios else find_ovmf()
    firmware = "BIOS (SeaBIOS)" if not ovmf else "UEFI (OVMF)"
    if not args.bios and ovmf is None:
        print("boot-login: no OVMF firmware found; booting the installed disk "
              "with SeaBIOS instead", file=sys.stderr)

    log_password = artifact_path(LOG_PASSWORD)
    log_locked = artifact_path(LOG_LOCKED)
    install_log = artifact_path(INSTALL_LOG)
    prompt_png = artifact_path(SHOT_PROMPT)
    desktop_png = artifact_path(SHOT_DESKTOP)
    for path in (log_password, log_locked, install_log):
        with open(path, "w"):
            pass

    work_dir = tempfile.mkdtemp(prefix="flarium-boot-login-")
    work = Path(work_dir)
    guest: Guest | None = None
    print(f"flarium boot-login: install {args.image} with the Full (Plasma) "
          f"desktop, user {USERNAME}, then boot the installed disk twice with "
          f"{firmware} and no ISO\n")
    try:
        try:
            source = work / "source-root"
            extract_rootfs(args.image, source)
        except Exception as exc:
            return fail("source", f"cannot get the install source: {exc}")

        disk = work / "installed-disk.img"

        # Case 1: user password set. Wrong passwords must be refused, then the
        # right password must start Plasma as the user.
        choices = installed_choices(PROFILE, HOSTNAME, USERNAME, PASSWORD, PASSWORD)
        ok, detail = install_disk(source, choices, disk, install_log, "password")
        if not ok:
            return fail("install", detail, INSTALL_LOG)
        report("PASS", "install", detail)

        guest = Guest(qemu, str(disk), work, "password", args.bios, ovmf,
                      log_password)
        guest.start()
        problem = wait_login_prompt(guest, USERNAME, args.timeout)
        if problem:
            category, message = problem
            return fail("boot", f"{category}: {message}", LOG_PASSWORD)
        text = flat_log(guest.text())
        login_line = next((ln.strip() for ln in text.splitlines()
                           if f"flarium-login: console login for {USERNAME}" in ln), "")
        if not login_line:
            return fail("login",
                        f"the login prompt has no 'flarium-login: console login "
                        f"for {USERNAME}' line in {LOG_PASSWORD}", LOG_PASSWORD)
        report("PASS", "login",
               f"the installed disk reached flarium-login: '{login_line}' and "
               f"printed 'Password for {USERNAME}:' ({LOG_PASSWORD})")

        prompt_ok, prompt_detail = capture_login_prompt(
            guest, str(work / "prompt.ppm"), prompt_png)
        if not prompt_ok:
            return fail("prompt", prompt_detail, LOG_PASSWORD)
        report("PASS", "prompt", f"login prompt screenshot {prompt_detail}")

        for attempt in (1, 2, 3):
            guest.type_line(WRONG_PASSWORD)
            if attempt < 3:
                needle = (f"LOGIN REFUSED: wrong password for {USERNAME} "
                          f"(attempt {attempt} of 3)")
            else:
                needle = (f"LOGIN REFUSED: 3 wrong passwords for {USERNAME}, "
                          "the desktop did not start")
            if not wait_contains(guest, needle, 20.0):
                return fail("refused",
                            f"the guest did not print {needle!r} after wrong "
                            f"password attempt {attempt}", LOG_PASSWORD)
            text = flat_log(guest.text())
            after = text.find(needle) + len(needle)
            if wait_for(guest, f"Password for {USERNAME}:", after, 15.0) < 0:
                return fail("refused",
                            f"the login prompt did not return after wrong "
                            f"password attempt {attempt}", LOG_PASSWORD)
        time.sleep(6.0)
        text = flat_log(guest.text())
        early = [marker for marker in PLASMA_MARKERS if marker in text]
        if early:
            return fail("refused",
                        "Plasma started before the password was accepted: "
                        + ", ".join(early), LOG_PASSWORD)
        refusal_line = next((ln.strip() for ln in text.splitlines()
                             if "3 wrong passwords" in ln), "")
        report("PASS", "refused",
               f"{refusal_line}; login line '{login_line}' in "
               f"{LOG_PASSWORD}, and Plasma did not start")

        before = len(flat_log(guest.text()))
        guest.type_line(PASSWORD)
        if wait_for(guest, f"LOGIN ACCEPTED: {USERNAME}", before, 20.0) < 0:
            return fail("accepted",
                        f"the guest did not print 'LOGIN ACCEPTED: {USERNAME}' "
                        "after the right password", LOG_PASSWORD)
        report("PASS", "accepted",
               f"LOGIN ACCEPTED: {USERNAME} after the right password")

        needed = (f"id -un: {USERNAME}",
                  "profile: full -> plasma session",
                  "kwin + plasmashell started")
        missing = wait_all(guest, needed, args.timeout)
        if missing:
            return fail("plasma",
                        "the session did not prove the user and Plasma: missing "
                        + ", ".join(repr(m) for m in missing), LOG_PASSWORD)
        text = flat_log(guest.text())
        user_line = next((ln.strip() for ln in text.splitlines()
                          if f"id -un: {USERNAME}" in ln), "")
        report("PASS", "user",
               f"the session started as {USERNAME}: '{user_line}'")
        report("PASS", "plasma",
               "Plasma came up: 'profile: full -> plasma session' and "
               "'kwin + plasmashell started'")

        shot, shot_detail = capture_desktop(
            guest, str(work / "desktop.ppm"), desktop_png)
        if shot is None:
            return fail("desktop", shot_detail, LOG_PASSWORD)
        report("PASS", "desktop", f"desktop screenshot {shot_detail}")
        guest.stop()
        guest = None

        # Case 2: user password locked (empty answer in setup). No prompt, one
        # clear line, and the desktop still comes up as the user.
        disk.unlink()
        locked = installed_choices(PROFILE, HOSTNAME, USERNAME, "", "")
        ok, detail = install_disk(source, locked, disk, install_log, "locked")
        if not ok:
            return fail("lockinst", detail, INSTALL_LOG)
        report("PASS", "lockinst", detail)

        guest = Guest(qemu, str(disk), work, "locked", args.bios, ovmf,
                      log_locked)
        guest.start()
        problem = wait_locked_start(guest, USERNAME, args.timeout)
        if problem:
            category, message = problem
            return fail("locked", f"{category}: {message}", LOG_LOCKED)
        needed = ("no password set, starting the desktop",
                  f"id -un: {USERNAME}",
                  "profile: full -> plasma session",
                  "kwin + plasmashell started")
        missing = wait_all(guest, needed, args.timeout)
        if missing:
            return fail("locked",
                        "the locked-password boot did not print the no-password "
                        "line and start Plasma: missing "
                        + ", ".join(repr(m) for m in missing), LOG_LOCKED)
        text = flat_log(guest.text())
        if f"Password for {USERNAME}:" in text:
            return fail("locked",
                        f"the locked account still asked 'Password for {USERNAME}:'",
                        LOG_LOCKED)
        user_line = next((ln.strip() for ln in text.splitlines()
                          if f"id -un: {USERNAME}" in ln), "")
        report("PASS", "locked",
               f"NO PASSWORD: the guest printed 'no password set, starting the "
               f"desktop' once, did not ask for a password, and started Plasma "
               f"as {USERNAME} ('{user_line}')")
        guest.stop()
        guest = None

        print(f"\n{passed} checks passed, 0 failed")
        print(f"OK: login enforced before Plasma, wrong passwords refused, and "
              f"a locked password still starts the desktop; logs "
              f"{LOG_PASSWORD}, {LOG_LOCKED}; screenshots {SHOT_PROMPT}, "
              f"{SHOT_DESKTOP}")
        return 0
    finally:
        if guest is not None:
            guest.stop()
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
