#!/usr/bin/env python3
"""Boot an installed FlairiumOS Mobile disk and prove Waydroid runs Android.

    python3 scripts/boot-waydroid.py [IMAGE]
        [--disk INSTALLED_DISK] [--choices FILE] [--cache DIR]
        [--timeout SECONDS] [--bios]

This is a real QEMU boot of an installed disk, not a mock: the firmware, the
installed GRUB, EmberKen, Plasma Mobile, the Waydroid LXC container and Android
userspace all run. The check reads the guest's own serial output and the guest
compositor's own window list.

What it proves, step by step:
  1. The installed disk boots the Mobile profile, logs in, and Plasma Mobile
     (cage + nested kwin_wayland) is running with a Wayland socket.
  2. `flarium-waydroid check` reports EmberKen kernel options, binderfs, the
     Wayland session and the Android image. If Waydroid or the image is not on
     the disk yet, the check installs and initializes them first (with
     --cache DIR it serves the cached official zips to the guest over a local
     HTTP mirror so SourceForge is not needed).
  3. The binder devices are mounted (binderfs), the container daemon runs, and
     `flarium-waydroid start` starts the user session and returns. The guest's
     `waydroid status` must say Session RUNNING, Container RUNNING, user
     flarium, display wayland-1.
  4. Android finishes booting: the session log says `Android with user 0 is
     ready` and `waydroid shell getprop sys.boot_completed` prints 1.
  5. `flarium-waydroid app launch com.android.settings` launches Android
     Settings; Android's window manager reports it focused, and KWin's own
     window list reports an active window with class
     `waydroid.com.android.settings` (the Android app window mapped on the
     FlairiumOS desktop).

The QEMU framebuffer is not used as the window proof: KWin 6.3.6 nested under
cage stops presenting new frames after an Android window opens (KDE bug 504750),
so the framebuffer can stay on the previous Plasma frame even though KWin has
the mapped, active window. The check proves the window through KWin's scripting
API and Android's `dumpsys window`.

If a step is blocked, the output names the first missing piece and prints the
guest's real output for it. Artifacts:
  artifacts/flarium-waydroid.log         raw guest serial log
  artifacts/flarium-waydroid-kwin.txt    KWin window list from the guest
  artifacts/flarium-waydroid-android.txt Android boot/focus output from the guest
  artifacts/flarium-waydroid-install.log install/init output when they ran
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import http.server
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from smoke import find_ovmf, find_qemu  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_IMAGE = "dist/flarium-disk.img"
LOG_PATH = "artifacts/flarium-waydroid.log"
KWIN_PATH = "artifacts/flarium-waydroid-kwin.txt"
ANDROID_PATH = "artifacts/flarium-waydroid-android.txt"
INSTALL_LOG = "artifacts/flarium-waydroid-install.log"
TIMEOUT = 240.0

PROFILE = "mobile"
HOSTNAME = "flarium"
USERNAME = "flarium"
PASSWORD = "flarium44"
ROOT_PASSWORD = "flarium44"
DISK_SIZE = "12G"
ANDROID_PACKAGE = "com.android.settings"
ANDROID_COMPONENT = "com.android.settings/.Settings"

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

KWIN_JS = """try {
  var list = workspace.windowList();
  print("FLARIUM_KWIN_WINDOWS " + list.length);
  for (var i = 0; i < list.length; i++) {
    var w = list[i];
    var g = w.frameGeometry;
    print("KWINWIN caption=" + w.caption + " class=" + w.resourceClass +
      " geometry=" + g.x + "," + g.y + " " + g.width + "x" + g.height +
      " minimized=" + w.minimized + " hidden=" + w.hidden +
      " type=" + w.windowType);
  }
  var a = workspace.activeWindow;
  print("KWINACTIVE " + (a ? a.caption + " class=" + a.resourceClass : "none"));
} catch (e) {
  print("KWINERR " + e);
}
"""

passed = 0
failed = 0


def report(kind: str, name: str, text: str, extra: str | None = None) -> None:
    global passed, failed
    print(f"{kind:<4}  {name:<8} {text}", flush=True)
    if extra:
        print(f"      {extra}", flush=True)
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


def flat(text: str) -> str:
    return ANSI_RE.sub("", text).replace("\r", "")


def artifact_path(rel: str) -> str:
    path = os.path.join(REPO, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return path


def fail(name: str, message: str, detail: str = "",
         log_path: str | None = None) -> int:
    report("FAIL", name, message)
    if detail.strip():
        print("\nReal guest output for the first missing piece:")
        for line in detail.strip().splitlines()[-25:]:
            print(f"  {line}")
    if log_path:
        print(f"\nFull guest serial log: {log_path}")
    print(f"\n{passed} checks passed, {failed} failed")
    print(f"FAIL: {message}")
    return 1


def sh_quote(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


class Guest:
    """One QEMU boot of an installed disk, with serial and monitor access."""

    def __init__(self, qemu: str, disk: str, work: Path, bios: bool,
                 ovmf: tuple[str, str] | None, log_path: str) -> None:
        self.qemu = qemu
        self.disk = disk
        self.work = work
        self.bios = bios
        self.ovmf = ovmf
        self.log_path = log_path
        self.proc: subprocess.Popen | None = None
        self.ser: socket.socket | None = None
        self.mon: socket.socket | None = None
        self._lock = threading.Lock()
        self._buf = bytearray()
        self._stop = threading.Event()
        self._log_file = None
        self._counter = 0
        self.qemu_log_path = str(work / "qemu.log")

    def start(self) -> None:
        ser_path = str(self.work / "serial.sock")
        mon_path = str(self.work / "monitor.sock")
        for path in (ser_path, mon_path):
            try:
                os.unlink(path)
            except OSError:
                pass
        self._log_file = open(self.log_path, "wb")
        qemu_log = open(self.qemu_log_path, "wb")
        kvm: list[str] = []
        if os.access("/dev/kvm", os.R_OK | os.W_OK):
            kvm = ["-enable-kvm", "-cpu", "host"]
        media = ["-drive", f"if=ide,file={os.path.abspath(self.disk)},"
                           "format=raw,cache=writeback,snapshot=on"]
        net = ["-netdev", "user,id=net0",
               "-device", "virtio-net-pci,netdev=net0"]
        vga = ["-vga", "none", "-device", "VGA,edid=on,xres=720,yres=1280"]
        if self.bios:
            audio = ["-audiodev", "none,id=snd0",
                     "-device", "intel-hda", "-device", "hda-duplex,audiodev=snd0"]
            command = [
                self.qemu, "-name", "flarium-boot-waydroid", "-machine", "pc",
                *kvm, "-m", "4096", "-smp", "4", "-no-reboot",
                *media, *net, *audio, *vga, "-display", "none",
                "-monitor", f"unix:{mon_path},server,nowait",
                "-serial", f"unix:{ser_path},server,nowait",
            ]
        else:
            code, variables = self.ovmf or ("", "")
            vars_copy = self.work / "OVMF_VARS.fd"
            shutil.copyfile(variables, vars_copy)
            audio = ["-audiodev", "none,id=snd0",
                     "-device", "ich9-intel-hda", "-device", "hda-duplex,audiodev=snd0"]
            command = [
                self.qemu, "-name", "flarium-boot-waydroid", "-machine", "q35",
                *kvm, "-m", "4096", "-smp", "4", "-no-reboot",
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
                    "QEMU exited before its sockets appeared: "
                    + read_text(self.qemu_log_path).strip()[-300:])
            time.sleep(0.05)
        self.ser = self._connect(ser_path)
        self.mon = self._connect(mon_path)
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
            return flat(bytes(self._buf).decode("utf-8", "replace"))

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def send_serial(self, data: str) -> None:
        assert self.ser is not None
        self.ser.sendall(data.encode())

    def mon_line(self, command: str, wait: float = 0.08) -> None:
        if self.mon is None:
            return
        try:
            self.mon.sendall(command.encode() + b"\n")
        except OSError:
            return
        if wait:
            time.sleep(wait)

    def type_line(self, text: str, delay: float = 0.08) -> None:
        for char in text:
            key = KEY_NAMES.get(char.lower())
            if key is None:
                raise ValueError(f"no QEMU key for {char!r}")
            self.mon_line(f"sendkey {key} 10", delay)
        self.mon_line("sendkey ret 10", 0.35)

    def wait_for(self, pattern: str, deadline: float,
                 start: int = 0) -> re.Match | None:
        regex = re.compile(pattern, re.M)
        while time.monotonic() < deadline:
            found = regex.search(self.text()[start:])
            if found:
                return found
            if not self.alive():
                break
            time.sleep(0.15)
        return None

    def run_root(self, command: str, timeout: float = 30.0) -> tuple[int | None, str]:
        """Run one command in the root serial shell; return (exit code, output).

        The command output goes to a guest file, then is printed with a
        WAYOUT: prefix. Plasma's session log is tee'd onto the same serial
        port, so this keeps unrelated session lines out of the result; echo
        is off on the guest tty and the command is wrapped in unique markers.
        """
        self._counter += 1
        begin = f"WAYBEGIN{self._counter}"
        end = f"WAYEND{self._counter}"
        start = len(self.text())
        self.send_serial(
            f"echo; echo {begin}; ( {command} ) > /tmp/waydroid-cmd.out 2>&1; "
            f"rc=$?; sed 's/^/WAYOUT:/' /tmp/waydroid-cmd.out 2>/dev/null; "
            f"echo __RC=$rc; echo {end}\n")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            segment = self.text()[start:]
            if begin in segment and end in segment:
                body = segment[segment.find(begin) + len(begin):segment.find(end)]
                code_match = re.search(r"__RC=(\d+)\s*$", body)
                code = int(code_match.group(1)) if code_match else None
                if code_match:
                    body = body[:code_match.start()]
                lines = [line[len("WAYOUT:"):] for line in body.splitlines()
                         if line.startswith("WAYOUT:")]
                return code, "\n".join(line.rstrip() for line in lines)
            if not self.alive():
                break
            time.sleep(0.08)
        tail = "\n".join(self.text()[start:].splitlines()[-20:])
        return None, tail

    def run_user(self, command: str, timeout: float = 30.0) -> tuple[int | None, str]:
        inner = (". /tmp/waydroid-session.env; "
                 "export XDG_RUNTIME_DIR WAYLAND_DISPLAY XDG_SESSION_TYPE "
                 "DBUS_SESSION_BUS_ADDRESS; " + command)
        return self.run_root(f"su -s /bin/sh {USERNAME} -c {sh_quote(inner)}",
                             timeout=timeout)

    def stop(self) -> None:
        self._stop.set()
        if self.mon is not None:
            try:
                self.mon_line("quit", 0.3)
            except OSError:
                pass
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
        for sock in (self.ser, self.mon):
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
        with self._lock:
            if self._log_file is not None:
                self._log_file.flush()
                self._log_file.close()
                self._log_file = None


class Mirror:
    """Serve official cached Waydroid zips to the guest like a local OTA channel."""

    def __init__(self, cache: Path) -> None:
        self.cache = cache
        self.root: Path | None = None
        self.server: http.server.ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None
        self.port = 0

    @staticmethod
    def _find_zip(cache: Path, kind: str) -> Path:
        for pattern in (f"*lineage*{kind}*.zip", f"*{kind}*.zip"):
            matches = sorted(p for p in cache.glob(pattern) if p.is_file())
            if matches:
                return matches[0]
        raise RuntimeError(f"--cache {cache} has no {kind}.zip")

    def start(self) -> tuple[str, str]:
        if not self.cache.is_dir():
            raise RuntimeError(f"--cache {self.cache} is not a directory")
        system_zip = self._find_zip(self.cache, "system")
        vendor_zip = self._find_zip(self.cache, "vendor")
        self.root = Path(tempfile.mkdtemp(prefix="flarium-waydroid-mirror-"))
        files = self.root / "files"
        files.mkdir()
        for src in (system_zip, vendor_zip):
            dst = files / src.name
            try:
                os.link(src, dst)
            except OSError:
                shutil.copyfile(src, dst)
        class QuietHandler(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *_args) -> None:
                pass

        def make_handler(*args, **kwargs):
            return QuietHandler(*args, directory=str(self.root), **kwargs)

        self.server = http.server.ThreadingHTTPServer(("0.0.0.0", 0), make_handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

        for kind, zip_path, rel, romtype in (
            ("system", system_zip, "system/lineage/waydroid_x86_64/VANILLA.json", "VANILLA"),
            ("vendor", vendor_zip, "vendor/waydroid_x86_64/MAINLINE.json", "MAINLINE"),
        ):
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256()
            with open(zip_path, "rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
            payload = {"response": [{
                "datetime": int(zip_path.stat().st_mtime),
                "filename": zip_path.name,
                "id": digest.hexdigest(),
                "romtype": romtype,
                "size": zip_path.stat().st_size,
                "url": f"http://10.0.2.2:{self.port}/files/{zip_path.name}",
                "version": "20.0",
            }]}
            path.write_text(json.dumps(payload, indent=2) + "\n")
        base = f"http://10.0.2.2:{self.port}"
        return f"{base}/system", f"{base}/vendor"

    def stop(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        if self.root is not None:
            shutil.rmtree(self.root, ignore_errors=True)
            self.root = None


def load_installer_helpers():
    path = os.path.join(REPO, "scripts", "boot-installed.py")
    spec = importlib.util.spec_from_file_location("flarium_boot_installed", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_installed_disk(image: str, disk: Path, work: Path,
                       choices: dict) -> tuple[bool, str]:
    """Install a Mobile disk with flarium-install from the built image."""
    helpers = load_installer_helpers()
    source = work / "source-root"
    try:
        helpers.extract_rootfs(image, source)
    except Exception as exc:
        return False, f"cannot extract the image root: {exc}"
    choices = dict(choices)
    choices.setdefault("disk_size", DISK_SIZE)
    choices_file = work / "choices.json"
    choices_file.write_text(json.dumps(choices, indent=2) + "\n")
    cmd = [
        sys.executable, os.path.join(REPO, "rootfs-kde", "flarium-install"),
        "install", "--choices", str(choices_file), "--target-file", str(disk),
        "--size", DISK_SIZE, "--source", str(source),
    ]
    result = subprocess.run(cmd, env=helpers.tool_env(),
                            capture_output=True, text=True, errors="replace")
    out = result.stdout + result.stderr
    with open(artifact_path(INSTALL_LOG), "w", encoding="utf-8") as handle:
        handle.write("=== flarium-install ===\n" + out)
    if result.returncode != 0:
        tail = "\n".join(out.strip().splitlines()[-15:])
        return False, "flarium-install failed:\n" + tail
    return True, f"flarium-install wrote {DISK_SIZE} disk {disk.name} with profile {PROFILE}"


def boot_to_mobile(guest: Guest, timeout: float) -> tuple[bool, str, str]:
    """Wait for the installed disk to reach the Mobile login, then log in."""
    deadline = time.monotonic() + timeout
    started = time.monotonic()
    if guest.wait_for(r"flarium login:", deadline) is None:
        if not guest.alive():
            return False, "boot", "QEMU exited before the guest reached the login prompt"
        return False, "boot", "the guest printed no console login prompt"
    for marker in NO_BOOT_PATTERNS:
        if marker in guest.text():
            return False, "boot", next(line.strip() for line in guest.text().splitlines()
                                       if marker in line)
    # The serial getty is the root console; log in root before the desktop
    # session starts so the screen locker can be turned off for this test boot.
    guest.send_serial("root\n")
    if guest.wait_for(r"(?m)^Password:\s*$", time.monotonic() + 20) is None:
        return False, "root", "the serial getty did not ask for the root password"
    guest.send_serial(ROOT_PASSWORD + "\n")
    if guest.wait_for(r"(?m)^flarium:~#\s*$", time.monotonic() + 20) is None:
        tail = "\n".join(guest.text().splitlines()[-15:])
        return False, "root", "root login on the serial console failed:\n" + tail
    guest.send_serial("stty -echo\n")
    time.sleep(0.3)
    code, out = guest.run_root(
        "mkdir -p /home/flarium/.config; "
        "printf '[Daemon]\\nAutolock=false\\nTimeout=0\\n"
        "LockOnStart=false\\nLockOnResume=false\\n' "
        "> /home/flarium/.config/kscreenlockerrc; "
        "chown flarium:flarium /home/flarium/.config/kscreenlockerrc", 10)
    if code != 0:
        return False, "root", "cannot disable the auto screen locker:\n" + out

    # Now answer flarium-login on tty1 with the emulated keyboard.
    if guest.wait_for(r"Password for flarium:", time.monotonic() + 20) is None:
        return False, "login", "flarium-login did not ask for the user password"
    accepted = False
    for _ in range(4):
        before = len(guest.text())
        guest.type_line(PASSWORD)
        if guest.wait_for(r"LOGIN ACCEPTED: flarium", time.monotonic() + 8, before):
            accepted = True
            break
        refused = guest.text().find("LOGIN REFUSED")
        if refused >= 0:
            line = guest.text()[refused:].splitlines()[0]
            return False, "login", line
    if not accepted:
        return False, "login", "flarium-login did not accept the setup password"
    if guest.wait_for(r"session: plasmashell running with the mobile shell", deadline) is None:
        return False, "shell", "Plasma Mobile did not reach the shell:\n" + \
            "\n".join(guest.text().splitlines()[-25:])
    # Wait for the shell process, then save its session environment for the
    # Waydroid user commands (WAYLAND_DISPLAY=wayland-1, session D-Bus).
    code, out = guest.run_root(
        "i=0; while [ $i -lt 60 ]; do "
        "set -- $(pidof plasmashell); p=$1; "
        "if [ -n \"$p\" ]; then "
        "tr '\\0' '\\n' < /proc/$p/environ | "
        "grep -E '^(XDG_RUNTIME_DIR|WAYLAND_DISPLAY|XDG_SESSION_TYPE|DBUS_SESSION_BUS_ADDRESS)=' "
        "> /tmp/waydroid-session.env; fi; "
        "grep -q DBUS_SESSION_BUS_ADDRESS /tmp/waydroid-session.env 2>/dev/null && break; "
        "i=$((i+1)); sleep 1; done; "
        "chmod 644 /tmp/waydroid-session.env 2>/dev/null; "
        "cat /tmp/waydroid-session.env 2>/dev/null", 80)
    if code != 0 or "WAYLAND_DISPLAY=wayland-1" not in out or "DBUS_SESSION_BUS_ADDRESS=" not in out:
        return False, "shell", "could not read the Plasma Mobile Wayland environment:\n" + out
    return True, "ok", (f"Mobile profile booted, logged in as {USERNAME}, Plasma Mobile "
                        f"running ({time.monotonic() - started:.0f} s); "
                        f"{out.replace(chr(10), ' ')}")


def ensure_waydroid_ready(guest: Guest, mirror: Mirror | None) -> tuple[bool, str, str]:
    """Install and initialize Waydroid if this disk does not have it yet."""
    code, out = guest.run_user("flarium-waydroid check", 20)
    logs = []
    if "waydroid:    not installed" in out:
        report("INFO", "install", "Waydroid is not installed on this disk; installing it in the guest")
        code, inst = guest.run_root(
            "flarium-waydroid install > /tmp/waydroid-install.log 2>&1; rc=$?; "
            "tail -n 20 /tmp/waydroid-install.log; exit $rc", 240)
        logs.append("=== flarium-waydroid install ===\n" + inst)
        with open(artifact_path(INSTALL_LOG), "w", encoding="utf-8") as handle:
            handle.write("\n".join(logs) + "\n")
        if code != 0:
            return False, "install", "flarium-waydroid install failed:\n" + inst
        report("PASS", "install", "waydroid and waydroid-nftables installed with apk")
        code, out = guest.run_user("flarium-waydroid check", 20)
    if "android img: initialized" not in out:
        report("INFO", "init", "Android image is missing on this disk; running flarium-waydroid init")
        env = ""
        if mirror is not None:
            system_url, vendor_url = mirror.start()
            env = (f"FLARIUM_WAYDROID_SYSTEM_URL={sh_quote(system_url)} "
                   f"FLARIUM_WAYDROID_VENDOR_URL={sh_quote(vendor_url)} ")
            report("PASS", "mirror", f"serving cached official zips to the guest at port {mirror.port}")
        code, init = guest.run_root(
            env + "flarium-waydroid init > /tmp/waydroid-init.log 2>&1; rc=$?; "
            "tail -n 30 /tmp/waydroid-init.log; exit $rc", 600)
        logs.append("=== flarium-waydroid init ===\n" + init)
        with open(artifact_path(INSTALL_LOG), "w", encoding="utf-8") as handle:
            handle.write("\n".join(logs) + "\n")
        if code != 0:
            return False, "init", "flarium-waydroid init failed:\n" + init
        report("PASS", "init", "Android system.img and vendor.img initialized in the guest")
        code, out = guest.run_user("flarium-waydroid check", 20)
    if code != 0:
        return False, "check", "flarium-waydroid check failed:\n" + out
    required = (
        "CONFIG_ANDROID_BINDER_IPC=y",
        "CONFIG_ANDROID_BINDERFS=y",
        "CONFIG_MEMFD_CREATE=y",
        "CONFIG_PSI=y",
        "CONFIG_USER_NS=y",
        "CONFIG_NET_NS=y",
        "session:     Wayland (wayland-1)",
        "waydroid:    1.5.2",
        "android img: initialized",
        "Ready: flarium-waydroid start",
    )
    missing = [item for item in required if item not in out]
    if missing:
        return False, "check", "flarium-waydroid check is not ready:\n" + out
    return True, "check", out


def start_container_root(guest: Guest) -> tuple[bool, str, str]:
    """Mount binderfs and start the root container daemon (the root half of start)."""
    code, out = guest.run_root(
        "if [ ! -e /dev/binder ]; then mkdir -p /dev/binderfs; "
        "grep -q ' /dev/binderfs ' /proc/mounts || mount -t binder binder /dev/binderfs; "
        "for d in binder hwbinder vndbinder; do "
        "[ -e /dev/binderfs/$d ] && [ ! -e /dev/$d ] && ln -s binderfs/$d /dev/$d; done; fi; "
        "ls -l /dev/binder /dev/hwbinder /dev/vndbinder 2>&1", 15)
    if code != 0 or "/dev/binder" not in out:
        return False, "binder", "binderfs mount failed:\n" + out
    code, out = guest.run_root(
        "if gdbus call --system --dest org.freedesktop.DBus "
        "--object-path /org/freedesktop/DBus --method "
        "org.freedesktop.DBus.NameHasOwner id.waydro.Container 2>/dev/null | grep -q true; then "
        "echo container-already-running; else "
        "nohup waydroid container start >/var/log/waydroid-container.log 2>&1 & "
        "i=0; while [ $i -lt 20 ]; do "
        "gdbus call --system --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus "
        "--method org.freedesktop.DBus.NameHasOwner id.waydro.Container 2>/dev/null | grep -q true "
        "&& break; i=$((i+1)); sleep 0.5; done; "
        "gdbus call --system --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus "
        "--method org.freedesktop.DBus.NameHasOwner id.waydro.Container 2>/dev/null; fi", 25)
    if "true" not in out:
        log = guest.run_root("tail -n 10 /var/log/waydroid-container.log 2>&1", 8)[1]
        return False, "container", "waydroid container start did not register:\n" + out + "\n" + log
    return True, "container", out


def launch_and_prove_window(guest: Guest) -> tuple[bool, str, str]:
    """Start the user session, boot Android, launch Settings, prove its KWin window."""
    code, out = guest.run_user("flarium-waydroid start", 45)
    if code != 0:
        log = guest.run_root("tail -n 15 /run/user/1000/waydroid-session.log 2>&1", 8)[1]
        return False, "start", "flarium-waydroid start failed:\n" + out + "\n" + log
    code, status = guest.run_user("flarium-waydroid status", 15)
    status_required = (
        "Session:",
        "RUNNING",
        "Container:",
        "Vendor type:",
        "MAINLINE",
        "Session user:",
        "flarium(1000)",
        "Wayland display:",
        "wayland-1",
    )
    if code != 0 or any(item not in status for item in status_required) \
            or not re.search(r"Session:\s+RUNNING", status) \
            or not re.search(r"Container:\s+RUNNING", status):
        return False, "status", "waydroid status is not healthy:\n" + status
    report("PASS", "session", "waydroid session and container are RUNNING "
           f"(user {USERNAME}, display wayland-1)")

    # Wait for Android's own "ready" line in the session log; waydroid shell
    # blocks until Android's servicemanager is up, so do not call it first.
    code, log_tail = guest.run_root(
        "i=0; while [ $i -lt 180 ]; do "
        "grep -q 'Android with user 0 is ready' /run/user/1000/waydroid-session.log 2>/dev/null && break; "
        "i=$((i+1)); sleep 1; done; "
        "tail -n 5 /run/user/1000/waydroid-session.log 2>&1", 190)
    if "Android with user 0 is ready" not in log_tail:
        procs = guest.run_root(
            "ps -eo pid,user,comm,args | grep -E 'waydroid|surfaceflinger|composer' | grep -v grep", 8)[1]
        return False, "android", "Android did not become ready in 180 s:\n" + \
            log_tail + "\n" + procs
    code, boot_prop = guest.run_root("timeout 10 waydroid shell getprop sys.boot_completed 2>&1", 15)
    boot_value = boot_prop.strip().splitlines()[-1].strip() if boot_prop.strip() else ""
    if boot_value != "1":
        return False, "android", "sys.boot_completed is not 1:\n" + boot_prop
    report("PASS", "android", "Android booted: session log says 'Android with user 0 is ready' "
           "and sys.boot_completed=1")

    code, ui_out = guest.run_user("flarium-waydroid ui", 25)
    if code != 0:
        return False, "ui", "flarium-waydroid ui failed:\n" + ui_out
    code, app_out = guest.run_user(f"flarium-waydroid app launch {ANDROID_PACKAGE}", 35)
    if code != 0:
        return False, "app", f"flarium-waydroid app launch {ANDROID_PACKAGE} failed:\n" + app_out
    code, active = guest.run_user("waydroid prop get waydroid.active_apps", 15)
    if active.strip().splitlines()[-1].strip() != ANDROID_PACKAGE:
        return False, "app", "waydroid.active_apps is not the launched app:\n" + active
    focus = ""
    focus_deadline = time.monotonic() + 20
    while time.monotonic() < focus_deadline:
        code, focus = guest.run_root(
            "timeout 10 waydroid shell dumpsys window 2>&1 | "
            "grep -E 'mCurrentFocus|mFocusedApp' | head -3", 18)
        current_ok = f"mCurrentFocus=" in focus and \
            "com.android.settings/com.android.settings.Settings" in focus
        app_ok = f"mFocusedApp=" in focus and ANDROID_COMPONENT in focus
        if current_ok and app_ok:
            break
        time.sleep(1)
    if not (f"mCurrentFocus=" in focus and "com.android.settings/com.android.settings.Settings" in focus
            and f"mFocusedApp=" in focus and ANDROID_COMPONENT in focus):
        return False, "focus", "Android Settings is not the focused Android window:\n" + focus
    report("PASS", "app", "Android Settings launched and focused: "
           f"{'; '.join(line.strip() for line in focus.splitlines() if line.strip())}")

    # Upload the KWin script through the guest shell (no network needed).
    b64 = base64.b64encode(KWIN_JS.encode()).decode()
    code, out = guest.run_root(
        f"echo {sh_quote(b64)} | base64 -d > /tmp/wins.js; chmod 644 /tmp/wins.js; "
        "wc -c < /tmp/wins.js", 10)
    if code != 0:
        return False, "kwin", "could not write the KWin script in the guest:\n" + out
    code, out = guest.run_user(
        "gdbus call --session --dest org.kde.KWin --object-path /Scripting "
        "--method org.kde.kwin.Scripting.loadScript /tmp/wins.js; "
        "gdbus call --session --dest org.kde.KWin --object-path /Scripting "
        "--method org.kde.kwin.Scripting.start; sleep 1", 20)
    if code != 0:
        return False, "kwin", "KWin scripting call failed:\n" + out
    js_lines = []
    for _ in range(10):
        code, out = guest.run_root(
            "grep '^js:' /var/log/flarium-session.log 2>/dev/null | tail -n 25", 8)
        js_lines = [line.split("js:", 1)[1].strip() for line in out.splitlines()
                    if "js:" in line]
        if any(line.startswith("FLARIUM_KWIN_WINDOWS") for line in js_lines):
            break
        time.sleep(0.3)
    with open(artifact_path(KWIN_PATH), "w", encoding="utf-8") as handle:
        handle.write("\n".join(js_lines) + "\n")
    window_line = next(
        (line for line in js_lines
         if line.startswith("KWINWIN")
         and re.search(r"class=waydroid\.com\.android\.settings(\s|$)", line)
         and "minimized=false" in line and "hidden=false" in line),
        None)
    active_line = next((line for line in js_lines
                        if line.startswith("KWINACTIVE") and "Settings" in line
                        and "class=waydroid.com.android.settings" in line), None)
    if window_line is None or active_line is None:
        return False, "window", "KWin does not report an active Waydroid Settings window:\n" + \
            "\n".join(js_lines[-15:])
    report("PASS", "window", "KWin reports the Android app window on the desktop: "
           f"{window_line}; {active_line}")

    android_report = "\n".join([
        "sys.boot_completed=" + boot_value,
        "waydroid.active_apps=" + active.strip(),
        focus,
        "",
        "KWin window list:",
        *js_lines,
    ]) + "\n"
    with open(artifact_path(ANDROID_PATH), "w", encoding="utf-8") as handle:
        handle.write(android_report)
    return True, "ok", window_line


def main() -> int:
    ap = argparse.ArgumentParser(prog="boot-waydroid.py")
    ap.add_argument("image", nargs="?", default=DEFAULT_IMAGE,
                    help=f"built image to install when --disk is not given (default {DEFAULT_IMAGE})")
    ap.add_argument("--disk", default=None,
                    help="installed Mobile disk; reused if it exists, otherwise created here")
    ap.add_argument("--choices", default=None,
                    help="choices.json for a newly installed disk")
    ap.add_argument("--cache", default=None,
                    help="directory with official system.zip and vendor.zip (or lineage-*.zip) "
                         "for an offline init mirror")
    ap.add_argument("--timeout", type=float, default=TIMEOUT,
                    help=f"boot-to-desktop timeout in seconds (default {TIMEOUT:.0f})")
    ap.add_argument("--bios", action="store_true",
                    help="boot the installed disk with SeaBIOS instead of OVMF")
    args = ap.parse_args()

    qemu = find_qemu()
    if qemu is None:
        print("boot-waydroid: qemu-system-x86_64 not found on PATH or in "
              "./toolchain/bin; run scripts/setup-host.sh", file=sys.stderr)
        return 2
    ovmf = None
    if not args.bios:
        ovmf = find_ovmf()
        if ovmf is None:
            print("boot-waydroid: no OVMF_CODE_4M.fd and OVMF_VARS_4M.fd found; "
                  "run scripts/setup-disk-tools.sh", file=sys.stderr)
            return 2

    choices = {
        "username": USERNAME, "display_name": USERNAME.capitalize(),
        "password": PASSWORD, "root_password": ROOT_PASSWORD,
        "desktop": PROFILE,
        "runtimes": {"android": False, "windows": False, "macos": False},
        "language": "en_US.UTF-8", "keyboard": "us", "hostname": HOSTNAME,
        "timezone": "UTC", "software": [], "bootloader": "grub-efi",
    }
    if args.choices:
        try:
            choices = json.loads(Path(args.choices).read_text())
        except Exception as exc:
            print(f"boot-waydroid: cannot read choices {args.choices}: {exc}",
                  file=sys.stderr)
            return 2
    if choices.get("desktop", PROFILE) != PROFILE:
        print("boot-waydroid: the disk must use the Mobile profile", file=sys.stderr)
        return 2

    log_path = artifact_path(LOG_PATH)
    with open(log_path, "w"):
        pass
    for stale in (KWIN_PATH, ANDROID_PATH):
        try:
            os.unlink(artifact_path(stale))
        except OSError:
            pass

    work_dir = Path(tempfile.mkdtemp(prefix="flarium-boot-waydroid-"))
    guest: Guest | None = None
    mirror: Mirror | None = None
    try:
        disk: Path | None = Path(args.disk) if args.disk else None
        if disk is not None and disk.is_file():
            report("PASS", "disk", f"using existing installed Mobile disk {disk}")
        else:
            if not os.path.isfile(args.image):
                return fail("image", f"{args.image} does not exist; build it with ./build "
                            "or give --disk with an installed Mobile disk")
            disk = disk or (work_dir / "installed-disk.img")
            report("INFO", "install", f"installing a fresh Mobile disk from {args.image} "
                   f"with flarium-install ({DISK_SIZE})")
            ok, message = make_installed_disk(args.image, disk, work_dir, choices)
            if not ok:
                return fail("install", message)
            report("PASS", "install", message)

        guest = Guest(qemu, str(disk), work_dir, args.bios, ovmf, log_path)
        try:
            guest.start()
        except Exception as exc:
            return fail("qemu", f"QEMU did not start: {exc}", "", log_path)
        report("PASS", "boot", f"QEMU booting {disk.name} with "
               f"{'BIOS (SeaBIOS)' if args.bios else 'UEFI (OVMF)'}, Mobile profile, "
               f"serial -> {LOG_PATH}")

        ok, stage, detail = boot_to_mobile(guest, args.timeout)
        if not ok:
            return fail(stage, f"the installed Mobile desktop did not come up "
                        f"({stage}): {detail.splitlines()[-1] if detail else ''}",
                        detail, log_path)
        report("PASS", "mobile", detail)

        if args.cache:
            mirror = Mirror(Path(args.cache))
        ok, stage, detail = ensure_waydroid_ready(guest, mirror)
        if not ok:
            return fail(stage, f"Waydroid is not ready on FlairiumOS ({stage}): "
                        f"{detail.splitlines()[-1] if detail else ''}", detail, log_path)
        report("PASS", "check", "flarium-waydroid check is ready: EmberKen binder options "
               "are y, Wayland session, waydroid 1.5.2, Android image initialized; "
               "binder (" + ("present" if "binder dev:  present" in detail
                             else "binderfs available") + ")")

        ok, stage, detail = start_container_root(guest)
        if not ok:
            return fail(stage, f"the binder/container first step failed ({stage}): "
                        f"{detail.splitlines()[-1] if detail else ''}", detail, log_path)

        ok, stage, detail = launch_and_prove_window(guest)
        if not ok:
            return fail(stage, f"Android did not appear on FlairiumOS ({stage}): "
                        f"{detail.splitlines()[-1] if detail else ''}", detail, log_path)

        print(f"\n{passed} checks passed, 0 failed")
        print("OK: real EmberKen Mobile boot; Waydroid started; Android booted; "
              "Android Settings window is mapped and active in KWin "
              f"({KWIN_PATH}); serial log {LOG_PATH}")
        return 0
    finally:
        if mirror is not None:
            mirror.stop()
        if guest is not None:
            guest.stop()
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
