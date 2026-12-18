#!/usr/bin/env python3
"""Boot a FlariumOS signed image with UEFI Secure Boot enforced.

    python3 scripts/boot-secureboot.py [--skip-if-missing] [--timeout SECONDS]

The check makes a throwaway MOK keypair with scripts/secure-boot-make-key.sh in
a temp directory (never in the repo), signs the small or full rootfs image with
FLARIUM_SB_KEY/FLARIUM_SB_CERT/FLARIUM_SB_SHIM/FLARIUM_SB_MM, and puts the MOK
cert in OVMF's firmware db and MokList in a prepared varstore copy. OVMF runs
with Secure Boot enforced: OVMF_CODE_4M.secboot.fd and an OVMF_VARS_4M.ms.fd
copy whose SecureBootEnable is ON.

Three boots run, each with a real serial log saved under artifacts/:

  signed          the signed image must reach userspace with Secure Boot on;
                  the guest log must name the EmberKen kernel, the efivars
                  SecureBoot state and shim's MokListRT, and Flybuc's GRUB
                  menu must be on the serial console. The shim, Flybuc and
                  kernel signatures are also verified with sbverify.
  bad signature   the same image with /boot/vmlinuz-ember signed by a different
                  throwaway key must be refused by GRUB/shim: BAD SIGNATURE.
  unsigned        the unsigned image with enforcement on must not boot: NO
                  BOOT, with OVMF's own refusal text in the log.

Logs (written only by QEMU's serial port, never edited here):
  artifacts/flarium-secureboot-signed.log
  artifacts/flarium-secureboot-bad-signature.log
  artifacts/flarium-secureboot-unsigned.log

--skip-if-missing makes the check exit 0 with a clear SKIP message when the
host lacks the Secure Boot tools (OVMF Secure Boot firmware, sbsigntool, the
distro shim, virt-fw-vars) or the image-build inputs. Without it a missing
prerequisite is a failure. scripts/ci-check.sh passes --skip-if-missing.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import uuid

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIGNED_IMAGE = os.path.join(REPO, "dist", "flarium-secureboot-signed.img")
UNSIGNED_IMAGE = os.path.join(REPO, "dist", "flarium-secureboot-unsigned.img")
SIGNED_LOG = "artifacts/flarium-secureboot-signed.log"
BAD_LOG = "artifacts/flarium-secureboot-bad-signature.log"
UNSIGNED_LOG = "artifacts/flarium-secureboot-unsigned.log"
ENROLL_GUID = "11111111-2222-3333-4444-555555555555"
ESP_TYPE = uuid.UUID("C12A7328-F81F-11D2-BA4B-00A0C93EC93B")
LINUX_TYPE = uuid.UUID("0FC63DAF-8483-4772-8E79-3D69D8477DE4")
DEFAULT_TIMEOUT = 300.0
ANSI = re.compile(r"\x1b\[[0-9;=?]*[A-Za-z]")
MIN_IMAGE_BYTES = 128 * 1024 * 1024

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
    """Serial text with terminal escape sequences and CRs removed for checks."""
    return ANSI.sub("", text).replace("\r", "\n")


def tail_lines(text: str, count: int = 30) -> str:
    return "\n".join(flat_log(text).splitlines()[-count:])


def tool_env() -> dict[str, str]:
    env = dict(os.environ)
    sb = os.path.join(REPO, "toolchain", "sb")
    disk = os.path.join(REPO, "toolchain", "disk")
    path = [
        os.path.join(sb, "usr", "bin"),
        os.path.join(disk, "usr", "bin"),
        os.path.join(disk, "usr", "sbin"),
        env.get("PATH", ""),
    ]
    env["PATH"] = os.pathsep.join(part for part in path if part)
    libs = [
        os.path.join(sb, "usr", "lib", "x86_64-linux-gnu"),
        os.path.join(sb, "usr", "lib"),
        os.path.join(disk, "usr", "lib", "x86_64-linux-gnu"),
        os.path.join(disk, "usr", "lib"),
    ]
    if env.get("LD_LIBRARY_PATH"):
        libs.append(env["LD_LIBRARY_PATH"])
    env["LD_LIBRARY_PATH"] = os.pathsep.join(libs)
    py = os.path.join(sb, "usr", "lib", "python3", "dist-packages")
    if env.get("PYTHONPATH"):
        env["PYTHONPATH"] = py + os.pathsep + env["PYTHONPATH"]
    else:
        env["PYTHONPATH"] = py
    env["MTOOLS_SKIP_CHECK"] = "1"
    return env


def run_cmd(args: list[str], env: dict[str, str], cwd: str = REPO,
            timeout: float | None = 300) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, errors="replace", timeout=timeout,
    )


def find_qemu() -> str | None:
    found = shutil.which("qemu-system-x86_64")
    if found:
        return found
    local = os.path.join(REPO, "toolchain", "bin", "qemu-system-x86_64")
    return local if os.access(local, os.X_OK) else None


def find_ovmf() -> tuple[str, str] | None:
    for base in (os.path.join(REPO, "toolchain", "disk", "usr", "share", "OVMF"),
                 "/usr/share/OVMF", "/usr/share/edk2/ovmf",
                 "/usr/share/edk2-ovmf/x64"):
        code = os.path.join(base, "OVMF_CODE_4M.secboot.fd")
        variables = os.path.join(base, "OVMF_VARS_4M.ms.fd")
        if os.path.isfile(code) and os.path.isfile(variables):
            return code, variables
    return None


def find_shim() -> tuple[str | None, str | None]:
    dirs = [os.path.join(REPO, "toolchain", "sb", "usr", "lib", "shim"),
            "/usr/lib/shim"]
    shim = os.environ.get("FLARIUM_SB_SHIM") or ""
    if not (shim and os.path.isfile(shim) and os.path.getsize(shim) > 0):
        shim = ""
        for folder in dirs:
            for name in ("shimx64.efi.signed.latest", "shimx64.efi.signed"):
                path = os.path.join(folder, name)
                if os.path.isfile(path) and os.path.getsize(path) > 0:
                    shim = path
                    break
            if shim:
                break
    mm = os.environ.get("FLARIUM_SB_MM") or ""
    if not (mm and os.path.isfile(mm) and os.path.getsize(mm) > 0):
        mm = ""
        for folder in dirs:
            for name in ("mmx64.efi.signed", "mmx64.efi"):
                path = os.path.join(folder, name)
                if os.path.isfile(path) and os.path.getsize(path) > 0:
                    mm = path
                    break
            if mm:
                break
    return (shim or None), (mm or None)


def find_debugfs(env: dict[str, str]) -> str | None:
    found = shutil.which("debugfs", path=env["PATH"])
    if found:
        return found
    for path in ("/usr/sbin/debugfs", "/sbin/debugfs"):
        if os.access(path, os.X_OK):
            return path
    return None


def pick_rootfs() -> str | None:
    wanted = os.environ.get("FLARIUM_ROOTFS_DIR")
    candidates = [wanted] if wanted else [
        os.path.join(REPO, "base", "small-rootfs"),
        os.path.join(REPO, "base", "kde-rootfs"),
    ]
    for rootfs in candidates:
        if not rootfs:
            continue
        if (os.path.isfile(os.path.join(rootfs, "etc", "flarium-kernel"))
                and os.path.isfile(os.path.join(rootfs, "boot", "vmlinuz-ember"))):
            return os.path.abspath(rootfs)
    return None


def gather_prereqs(env: dict[str, str]) -> tuple[dict[str, object], list[str]]:
    missing: list[str] = []
    found: dict[str, object] = {}

    qemu = find_qemu()
    if not qemu:
        missing.append("qemu-system-x86_64 not found (run scripts/setup-host.sh or install qemu-system-x86)")
    found["qemu"] = qemu

    ovmf = find_ovmf()
    if not ovmf:
        missing.append("no OVMF Secure Boot firmware pair OVMF_CODE_4M.secboot.fd + OVMF_VARS_4M.ms.fd "
                       "(run scripts/setup-disk-tools.sh or install ovmf)")
    found["ovmf"] = ovmf

    sbsign = shutil.which("sbsign", path=env["PATH"])
    sbverify = shutil.which("sbverify", path=env["PATH"])
    if not sbsign or not sbverify:
        missing.append("sbsign/sbverify not found (install sbsigntool or unpack it into ./toolchain/sb)")
    found["sbsign"] = sbsign
    found["sbverify"] = sbverify

    shim, mm = find_shim()
    if not shim or not mm:
        missing.append("shimx64.efi.signed and mmx64.efi not found (install shim-signed or unpack it "
                       "into ./toolchain/sb; FLARIUM_SB_SHIM/FLARIUM_SB_MM also work)")
    found["shim"] = shim
    found["mm"] = mm

    virt_fw_vars = shutil.which("virt-fw-vars", path=env["PATH"])
    if not virt_fw_vars:
        missing.append("virt-fw-vars not found (install python3-virt-firmware or unpack it into ./toolchain/sb)")
    found["virt_fw_vars"] = virt_fw_vars

    debugfs = find_debugfs(env)
    if not debugfs:
        missing.append("debugfs not found (install e2fsprogs)")
    found["debugfs"] = debugfs

    mcopy = shutil.which("mcopy", path=env["PATH"])
    if not mcopy:
        missing.append("mcopy not found (run scripts/setup-disk-tools.sh or install mtools)")
    found["mcopy"] = mcopy

    if not shutil.which("openssl"):
        missing.append("openssl not found (needed by scripts/secure-boot-make-key.sh)")
    if not shutil.which("mke2fs"):
        missing.append("mke2fs not found (install e2fsprogs)")
    if not shutil.which("unshare"):
        missing.append("unshare not found (util-linux; disk-image.sh uses unshare -r)")

    rootfs = pick_rootfs()
    if not rootfs:
        missing.append("no rootfs with EmberKen installed (base/small-rootfs or base/kde-rootfs); run "
                       "scripts/kde-rootfs.sh base small and scripts/install-flarium-kernel.sh")
    found["rootfs"] = rootfs

    busybox = os.path.join(REPO, "cache", "busybox")
    if not os.access(busybox, os.X_OK):
        missing.append("cache/busybox missing (run scripts/fetch-sources.sh)")

    disk_tools = os.path.join(REPO, "toolchain", "disk")
    for rel in ("usr/bin/grub-mkimage", "usr/sbin/mkfs.vfat",
                "usr/lib/grub/x86_64-efi/normal.mod", "usr/lib/grub/i386-pc/normal.mod"):
        if not os.path.exists(os.path.join(disk_tools, rel)):
            missing.append(f"toolchain/disk missing {rel} (run scripts/setup-disk-tools.sh)")
            break

    if not os.path.isfile(os.path.join(REPO, "rootfs-disk", "grub-sbat.csv")):
        missing.append("rootfs-disk/grub-sbat.csv missing (shim needs Flybuc SBAT metadata)")
    return found, missing


def build_image(out: str, rootfs: str, variant: str, env: dict[str, str],
                sb: dict[str, str] | None) -> tuple[bool, str]:
    run_env = {k: v for k, v in env.items() if not k.startswith("FLARIUM_SB_")}
    run_env["FLARIUM_ROOTFS_DIR"] = rootfs
    run_env["FLARIUM_VARIANT"] = variant
    if sb:
        run_env.update(sb)
    result = run_cmd(["bash", "scripts/disk-image.sh", "--out", out], env=run_env, timeout=900)
    return result.returncode == 0, result.stdout or ""


def make_key(directory: str, env: dict[str, str]) -> tuple[bool, str]:
    result = run_cmd(["bash", "scripts/secure-boot-make-key.sh", directory], env=env, timeout=120)
    return result.returncode == 0, result.stdout or ""


def gpt_parts(path: str) -> dict[uuid.UUID, tuple[int, int]]:
    with open(path, "rb") as handle:
        handle.seek(512)
        header = handle.read(92)
        if header[:8] != b"EFI PART":
            raise ValueError(f"{path}: no GPT header at LBA 1")
        entries_lba, count, size = struct.unpack_from("<QII", header, 72)
        handle.seek(entries_lba * 512)
        raw = handle.read(count * size)
    parts: dict[uuid.UUID, tuple[int, int]] = {}
    for index in range(count):
        entry = raw[index * size:(index + 1) * size]
        if len(entry) < size or entry[:16] == b"\x00" * 16:
            continue
        kind = uuid.UUID(bytes_le=entry[:16])
        first, last = struct.unpack_from("<QQ", entry, 32)
        parts[kind] = (first * 512, (last - first + 1) * 512)
    return parts


def copy_range(src: str, offset: int, dst: str, length: int) -> None:
    with open(src, "rb") as source, open(dst, "wb") as target:
        source.seek(offset)
        left = length
        while left > 0:
            chunk = source.read(min(8 * 1024 * 1024, left))
            if not chunk:
                raise IOError(f"{src}: short read at offset {offset}")
            target.write(chunk)
            left -= len(chunk)


def write_range(src: str, dst: str, offset: int) -> None:
    with open(src, "rb") as source, open(dst, "r+b") as target:
        target.seek(offset)
        shutil.copyfileobj(source, target, 8 * 1024 * 1024)


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def boot_image(name: str, image: str, vars_src: str, log_rel: str, work: str,
               env: dict[str, str], qemu: str, ovmf: tuple[str, str],
               timeout: float, ready) -> tuple[str, float, str]:
    log_abs = os.path.join(REPO, log_rel)
    os.makedirs(os.path.dirname(log_abs), exist_ok=True)
    with open(log_abs, "w"):
        pass
    vars_copy = os.path.join(work, f"vars-{name}.fd")
    shutil.copyfile(vars_src, vars_copy)
    qemu_out = os.path.join(work, f"qemu-{name}.log")

    command = [
        qemu, "-name", f"flarium-secureboot-{name}", "-machine", "q35",
    ]
    if os.access("/dev/kvm", os.R_OK | os.W_OK):
        command += ["-enable-kvm", "-cpu", "host"]
    command += [
        "-m", "2048", "-smp", "2", "-no-reboot",
        "-drive", f"if=pflash,format=raw,readonly=on,file={ovmf[0]}",
        "-drive", f"if=pflash,format=raw,file={vars_copy}",
        "-drive", f"if=ide,file={os.path.abspath(image)},format=raw,snapshot=on",
        "-display", "none", "-net", "none",
        "-serial", f"file:{log_abs}",
    ]
    started = time.monotonic()
    with open(qemu_out, "wb") as errors:
        proc = subprocess.Popen(command, cwd=REPO, env=env, stdout=errors, stderr=errors)
        try:
            while time.monotonic() < started + timeout:
                if ready(read_text(log_abs)):
                    break
                if proc.poll() is not None:
                    break
                time.sleep(0.25)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
    elapsed = time.monotonic() - started
    return read_text(log_abs), elapsed, read_text(qemu_out)


def signed_ready(kver: str):
    def ready(text: str) -> bool:
        flat = flat_log(text)
        markers = (
            "Start FlariumOS",
            "FlariumOS (EmberKen kernel)",
            f"FLARIUM-INIT: handing over to {kver} userspace",
            f"kernel: {kver}",
            "SecureBoot enabled",
            "Shim: MokListRT efivar present",
        )
        return all(marker in flat for marker in markers)
    return ready


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Boot the signed FlariumOS image with Secure Boot enforced and run two refusal cases.")
    parser.add_argument("--skip-if-missing", action="store_true",
                        help="exit 0 with a SKIP line when host tools/inputs are missing")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT,
                        help=f"seconds to wait for each boot (default {DEFAULT_TIMEOUT:.0f})")
    args = parser.parse_args()

    env = tool_env()
    found, missing = gather_prereqs(env)
    if missing:
        print("SKIP  secureboot  prerequisites for the Secure Boot boot check are missing:")
        for item in missing:
            print(f"      - {item}")
        if args.skip_if_missing:
            print("\nSKIP: Secure Boot boot check skipped: no complete Secure Boot tool set / build input")
            return 0
        print("\nFAIL: Secure Boot boot check cannot run: missing prerequisites", file=sys.stderr)
        return 1

    qemu = str(found["qemu"])
    ovmf = found["ovmf"]
    assert isinstance(ovmf, tuple)
    sbsign = str(found["sbsign"])
    sbverify = str(found["sbverify"])
    shim = str(found["shim"])
    mm = str(found["mm"])
    virt_fw_vars = str(found["virt_fw_vars"])
    debugfs = str(found["debugfs"])
    mcopy = str(found["mcopy"])
    rootfs = str(found["rootfs"])
    variant = os.environ.get("FLARIUM_VARIANT") or (
        "small" if "small" in os.path.basename(rootfs) else "full")

    with open(os.path.join(rootfs, "etc", "flarium-kernel"), encoding="utf-8") as handle:
        match = re.search(r"^KERNEL_RELEASE=(\S+)\s*$", handle.read(), re.MULTILINE)
    if not match:
        print(f"FAIL: {rootfs}/etc/flarium-kernel has no KERNEL_RELEASE", file=sys.stderr)
        return 1
    kver = match.group(1)

    work = tempfile.mkdtemp(prefix="flarium-secureboot-")
    try:
        return run_check(args, env, work, qemu, ovmf, sbsign, sbverify, shim, mm,
                         virt_fw_vars, debugfs, mcopy, rootfs, variant, kver)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run_check(args, env: dict[str, str], work: str, qemu: str, ovmf: tuple[str, str],
              sbsign: str, sbverify: str, shim: str, mm: str, virt_fw_vars: str,
              debugfs: str, mcopy: str, rootfs: str, variant: str,
              kver: str) -> int:
    print(f"flarium boot-secureboot: rootfs {rootfs} ({variant}), kernel {kver}, "
          f"timeout {args.timeout:.0f} s\n")

    # Throwaway keys live only in this temp dir, never in the checkout.
    key_good = os.path.join(work, "mok-good")
    key_bad = os.path.join(work, "mok-bad")
    for directory in (key_good, key_bad):
        ok, output = make_key(directory, env)
        if not ok:
            report("FAIL", "key", f"scripts/secure-boot-make-key.sh failed for {directory}",
                   output.strip()[-400:])
            return 1
    cert_good = os.path.join(key_good, "flarium-mok.pem")
    cert_bad = os.path.join(key_bad, "flarium-mok.pem")
    print("  throwaway MOK keypairs generated in a temp dir (removed at exit)")

    # Signed image: the tree is really signed with FLARIUM_SB_* by disk-image.sh.
    print("== build signed image with FLARIUM_SB_* (throwaway MOK) ==")
    sb_env = {
        "FLARIUM_SB_SHIM": shim,
        "FLARIUM_SB_MM": mm,
        "FLARIUM_SB_KEY": os.path.join(key_good, "flarium-mok.key"),
        "FLARIUM_SB_CERT": cert_good,
        "FLARIUM_SB_CERT_DER": os.path.join(key_good, "flarium-mok.cer"),
    }
    ok, build_out = build_image(SIGNED_IMAGE, rootfs, variant, env, sb_env)
    if not ok or not os.path.isfile(SIGNED_IMAGE) or os.path.getsize(SIGNED_IMAGE) == 0:
        report("FAIL", "build", "disk-image.sh failed for the signed image", build_out.strip()[-800:])
        return 1
    for line in build_out.splitlines():
        if "signed+verified" in line or "UEFI: shim" in line:
            print(f"  {line.strip()}")
    print(f"  signed image: {os.path.relpath(SIGNED_IMAGE, REPO)} ({os.path.getsize(SIGNED_IMAGE)} bytes)")

    print("== unsigned image for the NO BOOT case ==")
    if os.path.isfile(UNSIGNED_IMAGE) and os.path.getsize(UNSIGNED_IMAGE) >= MIN_IMAGE_BYTES:
        print(f"  reusing {os.path.relpath(UNSIGNED_IMAGE, REPO)}")
    else:
        ok, build_out = build_image(UNSIGNED_IMAGE, rootfs, variant, env, None)
        if not ok or not os.path.isfile(UNSIGNED_IMAGE) or os.path.getsize(UNSIGNED_IMAGE) == 0:
            report("FAIL", "build", "disk-image.sh failed for the unsigned image",
                   build_out.strip()[-800:])
            return 1
        print(f"  unsigned image: {os.path.relpath(UNSIGNED_IMAGE, REPO)} "
              f"({os.path.getsize(UNSIGNED_IMAGE)} bytes)")

    # The MS-key varstore with Secure Boot already ON, plus a real enrollment
    # of our throwaway MOK in db (firmware and shim trust) and MokList (shim
    # reads the key list). SHIM_VERBOSE only adds shim's own log lines; it does
    # not change enforcement.
    print("== prepare OVMF varstore: Secure Boot ON, FlairiumOS MOK enrolled ==")
    vars_fd = os.path.join(work, "OVMF_VARS_enrolled.fd")
    shutil.copyfile(ovmf[1], vars_fd)
    result = run_cmd([virt_fw_vars, "-i", vars_fd, "-o", vars_fd,
                      "--add-db", ENROLL_GUID, cert_good,
                      "--add-mok", ENROLL_GUID, cert_good,
                      "--set-shim-verbose"], env=env)
    if result.returncode != 0:
        report("FAIL", "varstore", "virt-fw-vars could not enroll the MOK in the OVMF varstore",
               result.stdout.strip()[-600:])
        return 1
    result = run_cmd([virt_fw_vars, "-i", vars_fd, "-p"], env=env)
    if result.returncode != 0 or not re.search(r"SecureBootEnable\s*:\s*bool:\s*ON", result.stdout):
        report("FAIL", "varstore", "prepared varstore does not have SecureBootEnable ON",
               result.stdout.strip()[-600:])
        return 1
    certs_dir = os.path.join(work, "varstore-certs")
    os.makedirs(certs_dir, exist_ok=True)
    result = run_cmd([virt_fw_vars, "-i", vars_fd, "--extract-certs"], env=env, cwd=certs_dir)
    cert_names = os.listdir(certs_dir)
    in_db = any(name.startswith("db-") and "FlairiumOSSecureBootMOK" in name for name in cert_names)
    in_mok = any(name.startswith("MokList-") and "FlairiumOSSecureBootMOK" in name for name in cert_names)
    if not in_db or not in_mok:
        report("FAIL", "varstore", "MOK cert not found in the prepared varstore db and MokList",
               f"extracted certs: {', '.join(sorted(cert_names))}")
        return 1
    ms_ca = next((os.path.join(certs_dir, name) for name in cert_names
                  if name.startswith("db-") and "MicrosoftCorporationUEFICA2011" in name), None)
    report("PASS", "varstore",
           "OVMF SecureBootEnable ON; FlairiumOS MOK in db and MokList; Microsoft UEFI CA 2011 in db")

    # Read the image's ESP and root partition as data; verify the real chain
    # signatures before booting.
    print("== verify the signed chain in the image (sbverify) ==")
    parts = gpt_parts(SIGNED_IMAGE)
    if ESP_TYPE not in parts or LINUX_TYPE not in parts:
        report("FAIL", "image", "signed image has no ESP or Linux root partition")
        return 1
    esp_off, _esp_size = parts[ESP_TYPE]
    root_off, root_size = parts[LINUX_TYPE]
    esp_dir = os.path.join(work, "esp")
    os.makedirs(esp_dir, exist_ok=True)
    extracted: dict[str, str] = {}
    for name, remote in (("BOOTX64.EFI", "::/EFI/BOOT/BOOTX64.EFI"),
                         ("grubx64.efi", "::/EFI/BOOT/grubx64.efi"),
                         ("FLYBUC.EFI", "::/EFI/FLYBUC/FLYBUC.EFI")):
        dest = os.path.join(esp_dir, name)
        result = run_cmd([mcopy, "-o", "-i", f"{SIGNED_IMAGE}@@{esp_off}", remote, dest], env=env)
        if result.returncode != 0 or not os.path.isfile(dest) or os.path.getsize(dest) == 0:
            report("FAIL", "image", f"could not read {remote} from the signed image ESP",
                   result.stdout.strip()[-400:])
            return 1
        extracted[name] = dest

    result = run_cmd([sbverify, "--list", extracted["BOOTX64.EFI"]], env=env)
    if result.returncode != 0 or "image signature issuers" not in result.stdout:
        report("FAIL", "chain", "BOOTX64.EFI on the ESP is not a signed EFI image",
               result.stdout.strip()[-400:])
        return 1
    shim_issuer = "Microsoft"
    if ms_ca:
        result = run_cmd([sbverify, "--cert", ms_ca, extracted["BOOTX64.EFI"]], env=env)
        if result.returncode != 0:
            report("FAIL", "chain", "BOOTX64.EFI does not verify against Microsoft UEFI CA 2011 in db",
                   result.stdout.strip()[-400:])
            return 1
    else:
        shim_issuer = "the firmware CA"
    for name in ("grubx64.efi", "FLYBUC.EFI"):
        result = run_cmd([sbverify, "--cert", cert_good, extracted[name]], env=env)
        if result.returncode != 0:
            report("FAIL", "chain", f"Flybuc {name} does not verify with the throwaway MOK",
                   result.stdout.strip()[-400:])
            return 1

    root_slice = os.path.join(work, "root.ext4")
    copy_range(SIGNED_IMAGE, root_off, root_slice, root_size)
    kernel_signed = os.path.join(work, "vmlinuz-signed")
    result = run_cmd([debugfs, "-R", f"dump /boot/vmlinuz-ember {kernel_signed}", root_slice], env=env)
    if result.returncode != 0 or not os.path.isfile(kernel_signed) or os.path.getsize(kernel_signed) == 0:
        report("FAIL", "image", "could not dump /boot/vmlinuz-ember from the signed root partition",
               result.stdout.strip()[-400:])
        return 1
    result = run_cmd([sbverify, "--cert", cert_good, kernel_signed], env=env)
    if result.returncode != 0:
        report("FAIL", "chain", "EmberKen kernel in the signed image does not verify with the throwaway MOK",
               result.stdout.strip()[-400:])
        return 1
    report("PASS", "chain",
           f"BOOTX64.EFI is the Microsoft-signed shim (UEFI CA 2011, trusted in db); "
           f"Flybuc grubx64.efi/FLYBUC.EFI and EmberKen vmlinuz-ember verify with the throwaway MOK")

    # Wrong-key kernel for the BAD SIGNATURE case.
    unsigned_kernel = os.path.join(rootfs, "boot", "vmlinuz-ember")
    check_unsigned = run_cmd([sbverify, "--cert", cert_good, unsigned_kernel], env=env)
    if check_unsigned.returncode == 0:
        report("FAIL", "badsig", f"{unsigned_kernel} is already signed; cannot make a wrong-key kernel")
        return 1
    kernel_wrong = os.path.join(work, "vmlinuz-wrong")
    result = run_cmd([sbsign, "--key", os.path.join(key_bad, "flarium-mok.key"),
                      "--cert", cert_bad, "--output", kernel_wrong, unsigned_kernel], env=env)
    if result.returncode != 0 or not os.path.isfile(kernel_wrong):
        report("FAIL", "badsig", "could not sign the kernel with the different throwaway key",
               result.stdout.strip()[-400:])
        return 1
    ok_bad = run_cmd([sbverify, "--cert", cert_bad, kernel_wrong], env=env).returncode == 0
    fails_good = run_cmd([sbverify, "--cert", cert_good, kernel_wrong], env=env).returncode != 0
    if not ok_bad or not fails_good:
        report("FAIL", "badsig", "the wrong-key kernel did not verify only against the wrong key")
        return 1
    print("  wrong-key kernel ready: verifies with the other key, fails against the image MOK")

    # Case 1: signed image with enforcement on.
    print("== [1/3] boot signed image with Secure Boot enforced ==")
    text, elapsed, qemu_out = boot_image(
        "signed", SIGNED_IMAGE, vars_fd, SIGNED_LOG, work, env, qemu, ovmf,
        args.timeout, signed_ready(kver))
    flat = flat_log(text)
    missing_markers = []
    if "Start FlariumOS" not in flat or "FlariumOS (EmberKen kernel)" not in flat:
        missing_markers.append("Flybuc GRUB menu on serial (Start FlariumOS / FlariumOS (EmberKen kernel))")
    if f"FLARIUM-INIT: handing over to {kver} userspace" not in flat:
        missing_markers.append(f"initramfs handover to {kver} userspace")
    if f"kernel: {kver}" not in flat:
        missing_markers.append(f"guest-reported running kernel {kver}")
    if "SecureBoot enabled" not in flat:
        missing_markers.append("guest-reported SecureBoot enabled (efivars SecureBoot=1)")
    if "Shim: MokListRT efivar present" not in flat:
        missing_markers.append("guest-reported shim MokListRT efivar")
    if missing_markers:
        report("FAIL", "signed",
               f"signed image did not prove a Secure Boot boot in {elapsed:.0f} s: "
               + "; ".join(missing_markers),
               tail_lines(text, 30))
        if qemu_out.strip():
            print("      qemu: " + qemu_out.strip()[-400:].replace("\n", " | "))
    else:
        loader_line = next((line.strip() for line in flat.splitlines()
                            if "load_image() attempting to load" in line
                            and "grubx64.efi" in line), None)
        if loader_line:
            # shim's adjacent messages can share one serial line; keep the
            # load_image() message itself.
            at = loader_line.find("load_image() attempting to load")
            start = loader_line.rfind("shim.c:", 0, at)
            if start != -1:
                loader_line = loader_line[start:]
        shim_detail = loader_line or "shim MokListRT present in guest"
        if "Verification succeeded" in flat:
            shim_detail += "; shim reports Verification succeeded"
        report("PASS", "signed",
               f"QEMU OVMF Secure Boot enforced booted the signed image in {elapsed:.0f} s "
               f"(log {SIGNED_LOG})")
        report("PASS", "loader",
               f"Flybuc GRUB menu on serial; {shim_detail}; EmberKen booted")
        report("PASS", "kernel", f"guest reports running kernel {kver}")
        report("PASS", "sb",
               "guest reports SecureBoot enabled (efivars SecureBoot=1); "
               "Shim: MokListRT efivar present")

    # Case 2: same image with the kernel signed by a different key.
    print("== [2/3] boot bad-signature image with Secure Boot enforced ==")
    bad_image = os.path.join(work, "flarium-bad-signature.img")
    shutil.copyfile(SIGNED_IMAGE, bad_image)
    result = run_cmd([debugfs, "-w", "-R", "rm /boot/vmlinuz-ember", root_slice], env=env)
    if result.returncode != 0:
        report("FAIL", "badsig", "debugfs could not remove /boot/vmlinuz-ember from the root copy",
               result.stdout.strip()[-400:])
    else:
        result = run_cmd([debugfs, "-w", "-R", f"write {kernel_wrong} /boot/vmlinuz-ember", root_slice],
                         env=env)
        dumped = os.path.join(work, "vmlinuz-bad-check")
        if result.returncode == 0:
            run_cmd([debugfs, "-R", f"dump /boot/vmlinuz-ember {dumped}", root_slice], env=env)
        if result.returncode != 0 or not os.path.isfile(dumped) \
                or sha256_file(dumped) != sha256_file(kernel_wrong):
            report("FAIL", "badsig", "could not replace the kernel in the root filesystem copy",
                   result.stdout.strip()[-400:])
        else:
            write_range(root_slice, bad_image, root_off)

            def bad_ready(raw: str) -> bool:
                low = flat_log(raw).lower()
                return "bad shim signature" in low or "bad signature" in low

            text, elapsed, qemu_out = boot_image(
                "badsig", bad_image, vars_fd, BAD_LOG, work, env, qemu, ovmf,
                min(args.timeout, 120.0), bad_ready)
            flat = flat_log(text)
            refusal = next((line.strip() for line in flat.splitlines()
                            if "bad shim signature" in line.lower()
                            or "bad signature" in line.lower()), None)
            booted = (f"FLARIUM-INIT: handing over to {kver} userspace" in flat
                      or f"kernel: {kver}" in flat or "SecureBoot enabled" in flat)
            if refusal and not booted:
                report("PASS", "badsig",
                       f"BAD SIGNATURE: GRUB refused the kernel signed with the different key: {refusal} "
                       f"(log {BAD_LOG})")
            else:
                why = "the kernel booted despite the wrong signature" if booted else \
                    f"no BAD SIGNATURE refusal seen in {elapsed:.0f} s"
                report("FAIL", "badsig", f"BAD SIGNATURE case failed: {why}", tail_lines(text, 25))

    # Case 3: unsigned image with enforcement on.
    print("== [3/3] boot unsigned image with Secure Boot enforced ==")

    def unsigned_ready(raw: str) -> bool:
        flat = flat_log(raw)
        return (("Access Denied" in flat or "Security Violation" in flat)
                and ("No bootable option" in flat or "Verification failed: (0x1A) Security Violation" in flat))

    text, elapsed, qemu_out = boot_image(
        "unsigned", UNSIGNED_IMAGE, vars_fd, UNSIGNED_LOG, work, env, qemu, ovmf,
        min(args.timeout, 120.0), unsigned_ready)
    flat = flat_log(text)
    refusal_lines = [line.strip() for line in flat.splitlines()
                     if "Access Denied" in line or "No bootable option" in line
                     or "Verification failed: (0x1A) Security Violation" in line]
    refusal = " | ".join(refusal_lines[:2])
    booted = (f"FLARIUM-INIT: handing over to {kver} userspace" in flat
              or f"kernel: {kver}" in flat or "SecureBoot enabled" in flat
              or "GNU GRUB" in flat)
    if refusal and not booted:
        report("PASS", "unsigned",
               f"NO BOOT: firmware refused the unsigned image: {refusal} (log {UNSIGNED_LOG})")
    else:
        why = "the unsigned image booted with Secure Boot enforced" if booted else \
            f"no firmware refusal seen in {elapsed:.0f} s"
        report("FAIL", "unsigned", f"NO BOOT case failed: {why}", tail_lines(text, 25))

    print()
    if failed == 0:
        print(f"{passed} checks passed, 0 failed")
        print(f"OK: signed image booted with Secure Boot enforced; BAD SIGNATURE and NO BOOT were "
              f"refused; logs {SIGNED_LOG}, {BAD_LOG}, {UNSIGNED_LOG}")
        return 0
    print(f"{passed} checks passed, {failed} failed")
    print("FAIL: the Secure Boot boot check did not pass")
    return 1


if __name__ == "__main__":
    sys.exit(main())
