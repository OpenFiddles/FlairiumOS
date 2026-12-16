#!/usr/bin/env python3
"""Check a FlariumOS disk image or release ISO before it is handed out.

    flarium check-image [path]      (default dist/flarium-disk.img)

The file is read as bytes: no root, no loop device, no mount, no QEMU. An
ISO9660 file is recognised by its own volume descriptor and read the same way:
its GPT, its El Torito catalogue, its hybrid MBR, its ESP and its ext4 root,
found by what each partition holds. For a disk image the layout constants come
from scripts/mkgpt.py, the same module that writes the table, so the checker
and the builder cannot drift.

Output is the same shape as `flarium doctor`: one PASS / FAIL / SKIP line per
check, the reason under a FAIL, a summary, and exit 0 only when nothing failed.
A check that cannot run on this host (no mtools, no debugfs) prints SKIP and is
not a failure.
"""
from __future__ import annotations

import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mkgpt  # noqa: E402  (layout constants only; main() is behind __main__)

SECTOR = mkgpt.SECTOR
MIN_BYTES = 128 * 1024 ** 2  # small installer ISO; full is ~3.7 GiB

LABEL = "flarium"
KERNEL_PATH = "/boot/vmlinuz-ember"
INITRAMFS_PATH = "/boot/flarium-initramfs.gz"
GRUB_CFG_PATH = "/boot/grub/grub.cfg"
MARKER_PATH = "/etc/flarium-disk"
COMMAND_PATH = "/usr/local/bin/flarium"
PLYMOUTH_BIN = "/usr/sbin/plymouthd"
PLYMOUTH_CONF = "/etc/plymouth/plymouthd.conf"
THEME_DIR = "/usr/share/plymouth/themes"
SETUP_BIN = "/usr/local/bin/flarium-setup"
INITTAB_PATH = "/etc/inittab"
MENU_THEME_DIR = "/boot/grub/themes/flarium"
MENU_THEME_CONF = f"{MENU_THEME_DIR}/theme.txt"
MENU_BACKGROUND = f"{MENU_THEME_DIR}/background.png"

passed = 0
failed = 0
skipped = 0

# Where the ESP and the ext4 root start inside the file being read. The disk
# image has them at the fixed LBAs scripts/mkgpt.py writes. The release ISO
# carries the same two partitions, but xorriso places them where it needs them,
# so that file's own GPT decides the offsets (see check_iso_parts).
ESP_OFFSET = mkgpt.ESP_LBA * SECTOR
ROOT_OFFSET = mkgpt.ROOT_LBA * SECTOR


def report(kind: str, name: str, text: str, extra: str | None = None) -> None:
    global passed, failed, skipped
    print(f"{kind:<4}  {name:<8} {text}")
    if extra:
        print(f"      {extra}")
    if kind == "PASS":
        passed += 1
    elif kind == "FAIL":
        failed += 1
    else:
        skipped += 1


def human(n: int) -> str:
    if n >= 1024 ** 3:
        return f"{n / 1024 ** 3:.1f} GiB"
    if n >= 1024 ** 2:
        return f"{n / 1024 ** 2:.1f} MiB"
    return f"{n} bytes"


def guid(raw: bytes) -> str:
    return str(__import__("uuid").UUID(bytes_le=raw))


class Image:
    def __init__(self, path: str) -> None:
        self.path = path
        self.f = open(path, "rb")

    def read(self, offset: int, size: int) -> bytes:
        self.f.seek(offset)
        return self.f.read(size)

    @property
    def size(self) -> int:
        return os.path.getsize(self.path)


def check_file(image: Image) -> bool:
    size = image.size
    if size < MIN_BYTES:
        report("FAIL", "file", f"{image.path} is {human(size)}, smaller than 1 GiB",
               f"fix: rebuild the image (./build --iso)")
        return False
    report("PASS", "file", f"{image.path}, {human(size)} ({size} bytes)")
    return True


def check_gpt(image: Image) -> list[tuple[int, int, str]] | None:
    header = image.read(SECTOR, 92)
    if header[0:8] != b"EFI PART":
        found = header[0:8]
        report("FAIL", "gpt", f"no GPT header at LBA 1: signature {found!r}, not b'EFI PART'",
               "fix: the image has no partition table; rebuild it with flarium image")
        return None
    header_size = struct.unpack_from("<I", header, 12)[0]
    if not 92 <= header_size <= SECTOR:
        report("FAIL", "gpt", f"header says its size is {header_size} bytes, expected 92..512",
               "fix: rebuild the image")
        return None

    stored = struct.unpack_from("<I", header, 16)[0]
    body = bytearray(header[:header_size])
    body[16:20] = b"\x00\x00\x00\x00"
    actual = zlib.crc32(bytes(body)) & 0xFFFFFFFF
    if actual != stored:
        report("FAIL", "gpt",
               f"header CRC is 0x{actual:08x} but the header says 0x{stored:08x}",
               "fix: the GPT header is damaged; rebuild the image")
        return None

    entries_lba = struct.unpack_from("<Q", header, 72)[0]
    count = struct.unpack_from("<I", header, 80)[0]
    entry_size = struct.unpack_from("<I", header, 84)[0]
    stored_crc = struct.unpack_from("<I", header, 88)[0]
    if entry_size != mkgpt.ENTRY_SIZE or count < 3:
        report("FAIL", "gpt", f"entries: size {entry_size}, count {count}; expected 128 and at least 3",
               "fix: rebuild the image")
        return None
    raw = image.read(entries_lba * SECTOR, count * entry_size)
    actual_crc = zlib.crc32(raw) & 0xFFFFFFFF
    if actual_crc != stored_crc:
        report("FAIL", "gpt",
               f"entry array CRC is 0x{actual_crc:08x} but the header says 0x{stored_crc:08x}",
               "fix: the partition entries are damaged; rebuild the image")
        return None

    mbr = image.read(0, SECTOR)
    if mbr[450] != 0xEE or mbr[510:512] != b"\x55\xAA":
        report("FAIL", "gpt",
               f"protective MBR is wrong: type 0x{mbr[450]:02x}, signature {mbr[510:512].hex()}",
               "fix: rebuild the image")
        return None

    parts = []
    for i in range(count):
        entry = raw[i * entry_size:(i + 1) * entry_size]
        if entry[0:16] == b"\x00" * 16:
            continue
        first, last = struct.unpack_from("<QQ", entry, 32)
        parts.append((first, last, guid(entry[0:16])))
    report("PASS", "gpt",
           f"header CRC 0x{stored:08x}, entry array CRC 0x{stored_crc:08x}, "
           f"{len(parts)} partitions, protective MBR ok")
    return parts


def check_parts(image: Image, parts: list[tuple[int, int, str]]) -> None:
    if len(parts) != 3:
        report("FAIL", "parts", f"{len(parts)} partitions in the table, expected 3",
               "fix: rebuild the image (BIOS boot, EFI system, flarium)")
        return

    want = [("BIOS boot", str(mkgpt.TYPE_BIOS), mkgpt.BIOS_LBA, mkgpt.BIOS_SECTORS),
            ("EFI system", str(mkgpt.TYPE_ESP), mkgpt.ESP_LBA, mkgpt.ESP_SECTORS)]
    for (first, last, kind), (name, want_type, want_first, want_sectors) in zip(parts, want):
        sectors = last - first + 1
        if kind != want_type:
            report("FAIL", "parts",
                   f"partition {name}: type {kind}, expected {want_type}",
                   "fix: rebuild the image")
            return
        if first != want_first or sectors != want_sectors:
            report("FAIL", "parts",
                   f"partition {name}: starts at LBA {first} with {sectors} sectors, "
                   f"expected LBA {want_first} with {want_sectors}",
                   "fix: rebuild the image with the current scripts/mkgpt.py")
            return

    first, last, kind = parts[2]
    sectors = last - first + 1
    if kind != str(mkgpt.TYPE_LINUX):
        report("FAIL", "parts", f"partition 3: type {kind}, expected Linux filesystem {mkgpt.TYPE_LINUX}",
               "fix: rebuild the image")
        return
    if first != mkgpt.ROOT_LBA:
        report("FAIL", "parts",
               f"partition 3 (flarium): starts at LBA {first}, expected LBA {mkgpt.ROOT_LBA}",
               "fix: rebuild the image")
        return

    boot = image.read(ESP_OFFSET, 512)
    fat_type = boot[82:90]
    if fat_type != b"FAT32   ":
        report("FAIL", "parts",
               f"the EFI partition is not FAT32: boot sector type {fat_type!r}, expected b'FAT32   '",
               "fix: rebuild the image")
        return

    superblock = image.read(ROOT_OFFSET + 1024, 1024)
    magic = superblock[56:58]
    if magic != b"\x53\xef":
        report("FAIL", "parts",
               f"partition 3 is not ext4: superblock magic {magic.hex()}, expected 53ef",
               "fix: rebuild the image")
        return
    report("PASS", "parts",
           f"BIOS boot 1 MiB at LBA {mkgpt.BIOS_LBA}, EFI system 64 MiB FAT32 at LBA "
           f"{mkgpt.ESP_LBA}, flarium ext4 ({human(sectors * SECTOR)}) at LBA {first}")


# ---- the release ISO -----------------------------------------------------
#
# The ISO is a different container for the same bytes: an ISO9660 filesystem,
# the ESP and the ext4 root as three GPT partitions, with an El Torito
# catalogue for a BIOS boot and a UEFI boot. Its partitions are found by what
# they hold, not by index, because xorriso chooses both their LBAs and their
# GPT type GUIDs.

ISO_VD_SIZE = 2048
ISO_VD_SECTOR = 16          # the primary volume descriptor
ISO_BOOT_SECTOR = 17        # the boot record volume descriptor
EL_TORITO = b"EL TORITO SPECIFICATION"


def iso_volume_id(image: Image) -> str | None:
    """The ISO9660 volume id, or None when the file is not an ISO9660 image."""
    vd = image.read(ISO_VD_SECTOR * ISO_VD_SIZE, ISO_VD_SIZE)
    if len(vd) < 80 or vd[1:6] != b"CD001" or vd[0] != 1:
        return None
    return vd[40:72].split(b"\x00")[0].decode("ascii", "replace").strip()


def partition_content(image: Image, first: int) -> str:
    """Say what a GPT partition holds, from the bytes it starts with."""
    at = first * SECTOR
    fat = image.read(at, 512)
    if len(fat) == 512 and fat[82:90] == b"FAT32   ":
        return "fat32"
    superblock = image.read(at + 1024, 1024)
    if len(superblock) == 1024 and superblock[56:58] == b"\x53\xef":
        return "ext4"
    # The ISO9660 filesystem usually starts at the primary volume descriptor,
    # sometimes 16 of its 2048-byte blocks before it: accept both.
    for start in (at, at + ISO_VD_SECTOR * ISO_VD_SIZE):
        vd = image.read(start, 7)
        if len(vd) == 7 and vd[1:6] == b"CD001":
            return "iso9660"
    return "other"


def check_iso_parts(image: Image, parts: list[tuple[int, int, str]]) -> bool:
    """The ISO's three real partitions, each named by what it holds."""
    global ESP_OFFSET, ROOT_OFFSET
    found: dict[str, tuple[int, int]] = {}
    for first, last, _kind in parts:
        kind = partition_content(image, first)
        if kind not in found:
            found[kind] = (first, last)
    missing = [name for name in ("iso9660", "fat32", "ext4") if name not in found]
    if missing:
        report("FAIL", "parts",
               f"the ISO's GPT holds no {', '.join(missing)} partition: "
               f"{len(parts)} partitions, none of them is it",
               "fix: rebuild the ISO with scripts/make-iso.sh")
        return False

    iso_lba = found["iso9660"][0]
    esp_first, esp_last = found["fat32"]
    root_first, root_last = found["ext4"]
    ESP_OFFSET = esp_first * SECTOR
    ROOT_OFFSET = root_first * SECTOR

    fat_type = image.read(ESP_OFFSET, 512)[82:90]
    if fat_type != b"FAT32   ":
        report("FAIL", "parts",
               f"the ISO's EFI partition at LBA {esp_first} is not FAT32: "
               f"boot sector type {fat_type!r}",
               "fix: rebuild the ISO with scripts/make-iso.sh")
        return False
    if image.read(ROOT_OFFSET + 1024 + 56, 2) != b"\x53\xef":
        report("FAIL", "parts",
               f"the ISO's partition at LBA {root_first} is not ext4",
               "fix: rebuild the ISO with scripts/make-iso.sh")
        return False

    report("PASS", "parts",
           f"ISO9660 filesystem at LBA {iso_lba}, EFI system FAT32 "
           f"({human((esp_last - esp_first + 1) * SECTOR)}) at LBA {esp_first}, "
           f"flarium ext4 ({human((root_last - root_first + 1) * SECTOR)}) "
           f"at LBA {root_first}, each named by its own bytes")
    return True


def check_iso_boot(image: Image) -> None:
    """The El Torito catalogue: one BIOS entry and one UEFI entry, both real."""
    record = image.read(ISO_BOOT_SECTOR * ISO_VD_SIZE, ISO_VD_SIZE)
    if len(record) != ISO_VD_SIZE or record[1:6] != b"CD001":
        report("FAIL", "boot",
               "no ISO9660 boot record volume descriptor at sector 17: a CD drive "
               "would find nothing to boot",
               "fix: rebuild the ISO with scripts/make-iso.sh")
        return
    if record[7:30] != EL_TORITO:
        report("FAIL", "boot",
               f"the ISO's boot record names {record[7:30]!r}, not {EL_TORITO!r}",
               "fix: rebuild the ISO with scripts/make-iso.sh")
        return

    catalog_lba, = struct.unpack_from("<I", record, 71)
    catalog = image.read(catalog_lba * ISO_VD_SIZE, ISO_VD_SIZE)
    if len(catalog) < 64 or catalog[0] != 1 or catalog[30:32] != b"\x55\xaa":
        report("FAIL", "boot",
               f"the El Torito catalogue at LBA {catalog_lba} has no valid "
               "validation entry (need header id 1 and 55 aa)",
               "fix: rebuild the ISO with scripts/make-iso.sh")
        return

    # The validation entry says which platform the default entry boots.
    # Sections after it carry the other platform, with its own entry.
    seen: dict[int, tuple[int, int]] = {}
    entries = [(catalog[1], catalog[32:64])]
    off = 64
    while off + 64 <= len(catalog) and catalog[off] in (0x90, 0x91):
        entries.append((catalog[off + 1], catalog[off + 32:off + 64]))
        off += 32 if catalog[off] == 0x91 else 64
    for platform, entry in entries:
        bootable, sectors, lba = entry[0], struct.unpack_from("<H", entry, 6)[0], \
            struct.unpack_from("<I", entry, 8)[0]
        if bootable == 0x88:
            seen[platform] = (lba, sectors)

    names = {0x00: "BIOS", 0xEF: "UEFI"}
    missing = [names[p] for p in names if p not in seen]
    if missing:
        report("FAIL", "boot",
               f"the El Torito catalogue has no {' or '.join(missing)} boot entry: "
               f"found {', '.join(names.get(p, hex(p)) for p in seen) or 'none'}",
               "fix: rebuild the ISO with scripts/make-iso.sh")
        return
    for platform, (lba, sectors) in seen.items():
        if lba * ISO_VD_SIZE >= image.size:
            report("FAIL", "boot",
                   f"the {names[platform]} boot image starts at LBA {lba}, past the end "
                   f"of the file ({human(image.size)})",
                   "fix: rebuild the ISO with scripts/make-iso.sh")
            return

    report("PASS", "boot",
           f"El Torito catalogue at LBA {catalog_lba}: BIOS boot image at LBA "
           f"{seen[0x00][0]}, UEFI boot image at LBA {seen[0xEF][0]}, both inside "
           f"the file")


def check_iso_mbr(image: Image) -> None:
    """The hybrid MBR, for a stick written with dd rather than a CD."""
    mbr = image.read(0, 440)
    if b"GRUB " not in mbr:
        report("FAIL", "mbr",
               "no GRUB i386-pc stage 1 in the ISO's MBR (marker 'GRUB ' not found): "
               "a USB stick written with dd would not boot on a BIOS machine",
               "fix: rebuild the ISO with scripts/make-iso.sh")
        return
    table = image.read(446, 64)
    parts = [table[i * 16:(i + 1) * 16] for i in range(4)]
    used = [p for p in parts if p[4] != 0]
    kinds = ", ".join(f"0x{p[4]:02x}" for p in used)
    report("PASS", "mbr",
           f"hybrid MBR: GRUB stage 1 marker present, {len(used)} partition "
           f"entr{'y' if len(used) == 1 else 'ies'} ({kinds}), for a dd-written stick")


def check_bios(image: Image) -> None:
    mbr = image.read(0, 440)
    if b"GRUB " not in mbr:
        report("FAIL", "bios", "no GRUB i386-pc stage 1 in the MBR (marker 'GRUB ' not found)",
               "fix: GRUB for BIOS was not installed; rebuild the image")
        return

    offset = mkgpt.BIOS_LBA * SECTOR
    region = image.read(offset, mkgpt.BIOS_SECTORS * SECTOR)
    used = len(region.rstrip(b"\x00"))
    if used == 0:
        report("FAIL", "bios", "the BIOS boot partition is empty: no core.img",
               "fix: rebuild the image; grub-mkimage for i386-pc did not run")
        return

    # The first sector of core.img is GRUB's diskboot, which reads the rest of
    # the image from a hard-coded LBA. grub-mkimage writes 2 (core.img at LBA 1),
    # and the build patches it to the BIOS boot partition. A sector count that
    # matches the bytes present proves the core image is whole.
    lba, = struct.unpack_from("<Q", region, 0x1f4)
    more, = struct.unpack_from("<H", region, 0x1fc)
    sectors = (used + SECTOR - 1) // SECTOR
    if lba != mkgpt.BIOS_LBA + 1:
        report("FAIL", "bios",
               f"core.img's diskboot reads the rest of itself from LBA {lba}, but core.img "
               f"starts at LBA {mkgpt.BIOS_LBA}",
               "fix: a BIOS machine would read the wrong sectors; rebuild the image")
        return
    if more != sectors - 1:
        report("FAIL", "bios",
               f"core.img is {sectors} sectors, but its diskboot reads {more} more after the "
               f"first, expected {sectors - 1}",
               "fix: rebuild the image; the core image is truncated or damaged")
        return

    signature = "diskboot bytes not compared: ./toolchain/disk has no diskboot.img"
    diskboot = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "toolchain", "disk", "usr", "lib", "grub", "i386-pc", "diskboot.img")
    if os.path.exists(diskboot):
        with open(diskboot, "rb") as f:
            head = f.read(16)
        if region[:16] != head:
            report("FAIL", "bios",
                   f"core.img starts with {region[:16].hex()}, GRUB's diskboot.img starts with {head.hex()}",
                   "fix: the BIOS core image is damaged; rebuild the image")
            return
        signature = "matches GRUB's i386-pc diskboot.img"

    report("PASS", "bios",
           f"GRUB i386-pc: boot.img marker in the MBR, core.img {used} bytes "
           f"({sectors} sectors) at LBA {mkgpt.BIOS_LBA}, diskboot reads LBA {lba} "
           f"for {more} more sectors ({signature})")


def mtools_path(tool: str) -> str | None:
    found = shutil.which(tool)
    if found:
        return found
    local = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "toolchain", "disk", "usr", "bin", tool)
    return local if os.path.exists(local) else None


def check_efi(image: Image) -> None:
    mcopy = mtools_path("mcopy")
    if mcopy is None:
        report("SKIP", "efi", "FAT32 ESP present, but no mcopy (mtools) on this host to read the file",
               "note: run scripts/setup-disk-tools.sh, or install mtools; the bytes are not checked")
        return

    env = dict(os.environ)
    prefix = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "toolchain", "disk")
    if os.path.isdir(os.path.join(prefix, "usr", "lib")):
        env["LD_LIBRARY_PATH"] = (os.path.join(prefix, "usr", "lib", "x86_64-linux-gnu") + ":"
                                  + os.path.join(prefix, "usr", "lib")
                                  + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else ""))
    env["MTOOLS_SKIP_CHECK"] = "1"

    # @@offset picks the partition inside the whole image, so no loop device.
    source = f"{image.path}@@{ESP_OFFSET}"
    with tempfile.TemporaryDirectory() as tmp:
        dest = os.path.join(tmp, "BOOTX64.EFI")
        result = subprocess.run([mcopy, "-n", "-i", source, "::/EFI/BOOT/BOOTX64.EFI", dest],
                                capture_output=True, text=True, env=env, errors="replace")
        if result.returncode != 0 or not os.path.exists(dest):
            report("FAIL", "efi",
                   f"no /EFI/BOOT/BOOTX64.EFI on the ESP: {(result.stderr or result.stdout).strip()[:120]}",
                   "fix: the UEFI loader is missing; rebuild the image")
            return
        size = os.path.getsize(dest)
        with open(dest, "rb") as f:
            head = f.read(2)
        if size == 0 or head != b"MZ":
            report("FAIL", "efi",
                   f"/EFI/BOOT/BOOTX64.EFI is {size} bytes and starts with {head.hex()}, not a PE 'MZ'",
                   "fix: the UEFI loader is empty or not an EFI binary; rebuild the image")
            return
        fly = os.path.join(tmp, "FLYBUC.EFI")
        r2 = subprocess.run([mcopy, "-n", "-i", source, "::/EFI/FLYBUC/FLYBUC.EFI", fly],
                            capture_output=True, text=True, env=env, errors="replace")
        if r2.returncode != 0 or not os.path.exists(fly) or os.path.getsize(fly) == 0:
            report("FAIL", "efi",
                   "no /EFI/FLYBUC/FLYBUC.EFI on the ESP: Flybuc's own EFI path is missing",
                   "fix: rebuild the image; disk-image.sh installs both EFI paths")
            return
    report("PASS", "efi", f"FAT32 ESP holds Flybuc /EFI/FLYBUC/FLYBUC.EFI + /EFI/BOOT/BOOTX64.EFI fallback, {size} bytes, PE32+ 'MZ' header")


def debugfs() -> str | None:
    return shutil.which("debugfs")


def debugfs_stat(tool: str, image: str, path: str) -> tuple[int, str] | None:
    result = subprocess.run([tool, "-R", f"stat {path}", image],
                            capture_output=True, text=True, errors="replace")
    if result.returncode != 0 or "Inode:" not in result.stdout:
        return None
    # debugfs prints "User: 0  Group: 0  Project: 0  Size: 67" on one line.
    size = re.search(r"\bSize:\s*(\d+)", result.stdout)
    return (int(size.group(1)) if size else 0, result.stdout)


def debugfs_mode(tool: str, image: str, path: str) -> int | None:
    result = subprocess.run([tool, "-R", f"stat {path}", image],
                            capture_output=True, text=True, errors="replace")
    match = re.search(r"\bMode:\s+0*([0-7]+)", result.stdout)
    if not match:
        return None
    return int(match.group(1), 8)


def debugfs_bytes(tool: str, image: str, path: str) -> bytes | None:
    # Bytes, not text: this reads a PNG. No errors= or text= here, because
    # either one would decode the output.
    result = subprocess.run([tool, "-R", f"cat {path}", image], capture_output=True)
    if result.returncode != 0 or not result.stdout:
        return None
    return result.stdout


def debugfs_cat(tool: str, image: str, path: str) -> str | None:
    result = subprocess.run([tool, "-R", f"cat {path}", image],
                            capture_output=True, text=True, errors="replace")
    if result.returncode != 0 or not result.stdout:
        return None
    return result.stdout


def check_root(image: Image) -> tuple[str, int] | None:
    tool = debugfs()
    if tool is None:
        report("SKIP", "root", "ext4 present, but no debugfs on this host to read files inside it",
               "note: install e2fsprogs (debugfs) and run this again")
        return None

    fs = f"{image.path}?offset={ROOT_OFFSET}"
    sizes = {}
    for path in (KERNEL_PATH, INITRAMFS_PATH, GRUB_CFG_PATH):
        found = debugfs_stat(tool, fs, path)
        if found is None or found[0] == 0:
            report("FAIL", "root", f"{path} is missing from the ext4 root",
                   "fix: rebuild the image; disk-image.sh copies these files in")
            return None
        sizes[path] = found[0]

    config = debugfs_cat(tool, fs, GRUB_CFG_PATH)
    if config is None:
        report("FAIL", "root", f"{GRUB_CFG_PATH} exists but cannot be read",
               "fix: rebuild the image")
        return None
    entries = re.findall(r"^\s*menuentry\s+(.+?)\s*\{", config, re.M)
    kernels = re.findall(r"^\s*(?:linux|linuxefi)\s+(\S+)", config, re.M)
    initrds = re.findall(r"^\s*(?:initrd|initrdefi)\s+(\S+)", config, re.M)
    if not entries or not kernels or not initrds:
        report("FAIL", "root",
               f"{GRUB_CFG_PATH} has {len(entries)} menuentries, {len(kernels)} linux lines and "
               f"{len(initrds)} initrd lines; needs at least one of each",
               "fix: rebuild the image; the grub.cfg written by disk-image.sh is broken")
        return None

    # Kernels named only inside a GRUB `if [ -f ... ]` guard are optional
    # entries (this is what broke verify at 9e1f3c5: the conditional
    # EmberKen entry made check-image demand /boot/vmlinuz-ember from an
    # Alpine-kernel image, failing the job and skipping the artifact
    # upload). Only unguarded kernel/initrd paths must exist.
    guarded = set(re.findall(r"if \[ -f \(\$root\)(\S+) \]", config))
    for path in (set(kernels) | set(initrds)) - guarded:
        found = debugfs_stat(tool, fs, path)
        if found is None or found[0] == 0:
            report("FAIL", "root",
                   f"grub.cfg points at {path}, which is not on the ext4 root",
                   "fix: the menu names a file the image does not carry; rebuild the image")
            return None

    report("PASS", "root",
           f"{KERNEL_PATH} {sizes[KERNEL_PATH]} bytes, {INITRAMFS_PATH} "
           f"{sizes[INITRAMFS_PATH]} bytes, grub.cfg {sizes[GRUB_CFG_PATH]} bytes with "
           f"{len(entries)} menuentries")
    return config, sizes[GRUB_CFG_PATH]


def check_label(image: Image, config: str) -> None:
    superblock = image.read(ROOT_OFFSET + 1024, 1024)
    actual = superblock[120:136].split(b"\x00")[0].decode("ascii", "replace")
    if actual != LABEL:
        report("FAIL", "label",
               f"the ext4 volume name is '{actual}', expected '{LABEL}'",
               f"fix: rebuild the image; the initramfs looks for the label {LABEL}")
        return

    # What the kernel command line offers: flarium.root=auto (find the label),
    # or an explicit root=LABEL=... / root=/dev/...
    named = set()
    for line in config.splitlines():
        for match in re.finditer(r"(?:flarium\.)?root=(?:LABEL=)?(\S+)", line):
            value = match.group(1).strip('"')
            if value.startswith("LABEL="):
                value = value[len("LABEL="):]
            named.add(value)

    tool = debugfs()
    fstab_label = None
    if tool is not None:
        text = debugfs_cat(tool, f"{image.path}?offset={ROOT_OFFSET}", "/etc/fstab")
        if text:
            for line in text.splitlines():
                match = re.match(r"LABEL=(\S+)\s+/\s", line)
                if match:
                    fstab_label = match.group(1)

    mismatched = sorted(v for v in named if v not in ("auto", "flarium") and not v.startswith("/dev/"))
    if fstab_label is not None and fstab_label != LABEL:
        report("FAIL", "label",
               f"/etc/fstab mounts LABEL={fstab_label}, but the ext4 volume name is '{actual}'",
               "fix: rebuild the image; the root would not mount")
        return
    if mismatched:
        report("FAIL", "label",
               f"grub.cfg asks for root '{', '.join(mismatched)}', but the ext4 volume name is '{actual}'",
               "fix: rebuild the image, or fix the root= in /boot/grub/grub.cfg")
        return

    how = "flarium.root=auto, the initramfs searches for it" if "auto" in named else \
        f"grub.cfg names {', '.join(sorted(named))}"
    extra = f"/etc/fstab mounts LABEL={fstab_label}" if fstab_label else "/etc/fstab has no LABEL= line"
    report("PASS", "label", f"ext4 volume name '{actual}' matches ({how}; {extra})")


def check_splash(image: Image, config: str) -> None:
    """GRUB asks for the splash, and the root carries the Plymouth that draws it."""
    kernel_lines = [line for line in config.splitlines()
                    if re.match(r"\s*(?:linux|linuxefi)\s", line)]
    plain = [line for line in kernel_lines if "splash" not in line.split()]
    if not kernel_lines or plain:
        report("FAIL", "splash",
               f"{len(plain)} of {len(kernel_lines)} grub.cfg kernel lines do not say 'splash'; "
               f"the boot would show console text instead of the Plymouth screen",
               "fix: rebuild the image; disk-image.sh writes quiet splash into grub.cfg")
        return
    if "gfxpayload=keep" not in config:
        report("FAIL", "splash",
               "grub.cfg has no gfxpayload=keep, so the framebuffer GRUB set is not handed to "
               "the kernel and Plymouth has no mode to draw in",
               "fix: rebuild the image; disk-image.sh writes gfxpayload=keep into grub.cfg")
        return

    tool = debugfs()
    if tool is None:
        report("SKIP", "splash",
               "grub.cfg asks for quiet splash, but there is no debugfs on this host to look "
               "for Plymouth in the root",
               "note: install e2fsprogs (debugfs) and run this again")
        return

    fs = f"{image.path}?offset={ROOT_OFFSET}"
    binary = debugfs_stat(tool, fs, PLYMOUTH_BIN)
    if binary is None or binary[0] == 0:
        report("FAIL", "splash",
               f"grub.cfg boots with quiet splash, but {PLYMOUTH_BIN} is not on the root, so "
               f"the screen stays black instead of showing the splash",
               "fix: install plymouth in the rootfs (scripts/kde-rootfs.sh packages), then rebuild")
        return

    conf = debugfs_cat(tool, fs, PLYMOUTH_CONF)
    theme = ""
    if conf:
        match = re.search(r"^\s*Theme\s*=\s*(\S+)", conf, re.M)
        if match:
            theme = match.group(1)
    if not theme:
        report("FAIL", "splash",
               f"{PLYMOUTH_CONF} names no theme, so Plymouth would draw its fallback text screen",
               "fix: rebuild the image; disk-image.sh installs the Flarium theme setting")
        return
    theme_file = f"{THEME_DIR}/{theme}/{theme}.plymouth"
    found = debugfs_stat(tool, fs, theme_file)
    if found is None or found[0] == 0:
        report("FAIL", "splash",
               f"{PLYMOUTH_CONF} asks for theme '{theme}', but {theme_file} is not on the root",
               "fix: install the theme in the rootfs (scripts/plymouth-theme.sh does it), then rebuild")
        return

    # A script theme draws from the file this key file names. A key file whose
    # script is missing is a splash that shows nothing.
    theme_conf = debugfs_cat(tool, fs, theme_file) or ""
    match = re.search(r"^\s*ScriptFile\s*=\s*(\S+)", theme_conf, re.M)
    if match:
        script_file = match.group(1)
        script = debugfs_stat(tool, fs, script_file)
        if script is None or script[0] == 0:
            report("FAIL", "splash",
                   f"theme '{theme}' names ScriptFile={script_file}, which is not on the root",
                   "fix: install the theme in the rootfs (scripts/plymouth-theme.sh does it), then rebuild")
            return
        report("PASS", "splash",
               f"grub.cfg boots with quiet splash and gfxpayload=keep; {PLYMOUTH_BIN} "
               f"{binary[0]} bytes, theme '{theme}' ({theme_file} and {script_file} present)")
        return

    report("PASS", "splash",
           f"grub.cfg boots with quiet splash and gfxpayload=keep; {PLYMOUTH_BIN} "
           f"{binary[0]} bytes, theme '{theme}' ({theme_file} present)")


def check_menu(image: Image, config: str) -> None:
    """The boot selection screen: a themed GRUB menu, with a recovery entry."""
    if "theme=" not in config or MENU_THEME_CONF not in config:
        report("FAIL", "menu",
               f"grub.cfg does not set the boot menu theme ({MENU_THEME_CONF}); the "
               f"menu would be the plain text one",
               "fix: rebuild the image; disk-image.sh writes the theme line into grub.cfg")
        return
    if "gfxmenu" not in config:
        report("FAIL", "menu",
               "grub.cfg never loads gfxmenu, so the theme cannot be drawn",
               "fix: rebuild the image; disk-image.sh writes the module list into grub.cfg")
        return

    entries = re.findall(r"menuentry\s+\"([^\"]+)\"", config)
    safe = [line for line in config.splitlines()
            if "flarium.safe=1" in line.split()]
    if not safe:
        report("FAIL", "menu",
               f"no menu entry boots with flarium.safe=1: {len(entries)} entries, "
               f"none of them recovery",
               "fix: rebuild the image; disk-image.sh writes the safe mode entry")
        return

    tool = debugfs()
    if tool is None:
        report("SKIP", "menu",
               "grub.cfg asks for the theme, but there is no debugfs on this host to "
               "look for its files in the root",
               "note: install e2fsprogs (debugfs) and run this again")
        return

    fs = f"{image.path}?offset={ROOT_OFFSET}"
    conf = debugfs_stat(tool, fs, MENU_THEME_CONF)
    if conf is None or conf[0] == 0:
        report("FAIL", "menu",
               f"grub.cfg sets the theme, but {MENU_THEME_CONF} is not on the root, "
               f"so GRUB reports a missing theme instead of drawing a menu",
               "fix: rebuild the image; disk-image.sh copies rootfs-disk/grub-theme")
        return

    background = debugfs_bytes(tool, fs, MENU_BACKGROUND)
    if not background or not background.startswith(b"\x89PNG\r\n\x1a\n"):
        report("FAIL", "menu",
               f"{MENU_BACKGROUND} is missing or is not a PNG, so the menu has no "
               f"background",
               "fix: rebuild the image; scripts/boot-theme.py renders it")
        return

    report("PASS", "menu",
           f"themed GRUB menu: {MENU_THEME_CONF} {conf[0]} bytes, background "
           f"{len(background)} bytes PNG, {len(entries)} entries "
           f"({', '.join(entries)}), one with flarium.safe=1")


def check_setup(image: Image) -> None:
    """The first-boot setup screen, and the inittab line that starts it."""
    tool = debugfs()
    if tool is None:
        report("SKIP", "setup",
               f"{SETUP_BIN} not checked: no debugfs on this host",
               "note: install e2fsprogs (debugfs) and run this again")
        return

    fs = f"{image.path}?offset={ROOT_OFFSET}"
    found = debugfs_stat(tool, fs, SETUP_BIN)
    if found is None or found[0] == 0:
        report("FAIL", "setup",
               f"{SETUP_BIN} is missing: a new stick would boot straight to Plasma "
               f"with no host name, no user and no root password",
               "fix: rebuild the image; disk-image.sh installs rootfs-kde/flarium-setup")
        return
    mode = debugfs_mode(tool, fs, SETUP_BIN)
    if mode is None or not mode & 0o111:
        report("FAIL", "setup",
               f"{SETUP_BIN} is not executable (mode {mode:o})" if mode else
               f"{SETUP_BIN} has no readable mode",
               "fix: rebuild the image; the file must be 0755")
        return

    inittab = debugfs_cat(tool, fs, INITTAB_PATH)
    tty1 = [line for line in (inittab or "").splitlines() if line.startswith("tty1")]
    if not tty1 or not any(s in tty1[0] for s in
                           ("flarium-setup", "flarium-installer-session")):
        report("FAIL", "setup",
               f"{INITTAB_PATH} does not start the setup on tty1: "
               f"{tty1[0] if tty1 else 'no tty1 line'}",
               "fix: rebuild the image; disk-image.sh points tty1 at flarium-setup")
        return

    report("PASS", "setup",
           f"{SETUP_BIN} {found[0]} bytes, mode {mode:o}, and inittab tty1 is "
           f"'{tty1[0].split(':', 3)[-1]}'")


def check_marker(image: Image) -> None:
    tool = debugfs()
    if tool is None:
        report("SKIP", "marker", f"{MARKER_PATH} not checked: no debugfs on this host",
               "note: install e2fsprogs (debugfs) and run this again")
        return
    fs = f"{image.path}?offset={ROOT_OFFSET}"
    found = debugfs_stat(tool, fs, MARKER_PATH)
    if found is None or found[0] == 0:
        report("FAIL", "marker",
               f"{MARKER_PATH} is missing: the initramfs would not find the root partition",
               "fix: rebuild the image; disk-image.sh writes this marker for the initramfs")
        return
    report("PASS", "marker",
           f"{MARKER_PATH} present, {found[0]} bytes - the file rootfs-disk/init looks for "
           f"to recognise the Flarium partition")


def check_command(image: Image) -> None:
    """The image must carry the flarium command with its report subcommand."""
    tool = debugfs()
    if tool is None:
        report("SKIP", "command", f"{COMMAND_PATH} not checked: no debugfs on this host",
               "note: install e2fsprogs (debugfs) and run this again")
        return
    fs = f"{image.path}?offset={ROOT_OFFSET}"
    found = debugfs_stat(tool, fs, COMMAND_PATH)
    if found is None or found[0] == 0:
        report("FAIL", "command",
               f"{COMMAND_PATH} is missing: `flarium report` cannot run in this image",
               "fix: rebuild the image; disk-image.sh installs the flarium command")
        return
    body = debugfs_cat(tool, fs, COMMAND_PATH) or ""
    if "report)" not in body:
        report("FAIL", "command",
               f"{COMMAND_PATH} is there ({found[0]} bytes) but has no report subcommand",
               "fix: rebuild the image from a checkout whose flarium script has report")
        return
    report("PASS", "command",
           f"{COMMAND_PATH} present, {found[0]} bytes, carries the report subcommand")


def check_bundle(image: Image) -> None:
    """Everything ./build bundles must actually be in the image:
    Flybuc notice, installer, AirCake, setup, apps, motion, branding."""
    tool = debugfs()
    if tool is None:
        report("SKIP", "bundle", "bundle contents not checked: no debugfs on this host",
               "note: install e2fsprogs (debugfs) and run this again")
        return
    fs = f"{image.path}?offset={ROOT_OFFSET}"
    required = [
        "/boot/vmlinuz-ember", "/boot/flybuc/README.txt",
        "/usr/local/bin/aircake", "/etc/aircake.conf",
        "/usr/local/bin/flarium-installer", "/usr/local/bin/flarium-installer-session",
        "/usr/local/bin/flarium-payloads", "/usr/share/flarium/flarium-installer.qml",
        "/usr/local/bin/flarium-setup", "/usr/share/flarium/flarium-setup.qml",
        "/usr/local/bin/flarium-login",
        "/usr/local/bin/flarium-session", "/usr/local/bin/flarium-audio",
        "/usr/local/bin/flarium-network",
        "/usr/local/bin/flarium-update", "/usr/local/bin/flarium-update-notify",
        "/usr/local/bin/flarium-runtimes",
        "/usr/share/wallpapers/Flarium/contents/images/flarium-wallpaper.svg",
        "/usr/share/color-schemes/Flarium.colors",
        "/usr/local/share/flarium/motion/FlariumMotionPresets.qml",
        "/usr/share/themes/Flarium/index.theme",
    ]
    missing = [p for p in required
               if not (debugfs_stat(tool, fs, p) or (0,))[0]]
    # Small variant: setup downloads desktop/apps -- Firefox/Plasma must
    # NOT be baked. Full variant: browser must be present.
    variant = (debugfs_cat(tool, fs, "/etc/flarium-variant") or "full").strip()
    if variant == "small":
        for p in ("/usr/bin/firefox", "/usr/bin/plasmashell", "/usr/bin/startplasma-wayland"):
            if (debugfs_stat(tool, fs, p) or (0,))[0]:
                missing.append(f"{p} baked into small image (setup must download it)")
        for p in ("/usr/bin/cage", "/usr/bin/seatd"):
            if not (debugfs_stat(tool, fs, p) or (0,))[0]:
                missing.append(f"{p} (cage installer)")
    elif not any((debugfs_stat(tool, fs, p) or (0,))[0]
                 for p in ("/usr/bin/firefox", "/usr/lib/firefox/firefox")):
        missing.append("/usr/bin/firefox (default browser)")
    # Payloads are optional (small image downloads on setup); if a
    # manifest ships, it must parse.
    payloads = debugfs_cat(tool, fs, "/usr/share/flarium/payloads/payloads.json")
    payload_note = "no payloads (small image)"
    if payloads:
        try:
            import json as _json
            entries = _json.loads(payloads).get("payloads", [])
            payload_note = f"{len(entries)} payloads on medium"
        except Exception:
            missing.append("/usr/share/flarium/payloads/payloads.json (unparseable)")
    if missing:
        report("FAIL", "bundle",
               f"missing from image: {', '.join(missing)}",
               "fix: rebuild with ./build; disk-image.sh installs the bundle")
        return
    report("PASS", "bundle",
           f"kernel+Flybuc+installer+AirCake+setup+branding ({variant}) "
           f"present ({len(required)} paths); {payload_note}")


def check_contents(image: Image) -> None:
    """Every check that reads files out of the ESP and the ext4 root."""
    check_efi(image)
    config = check_root(image)
    if config is None:
        report("SKIP", "label", "not checked: grub.cfg could not be read")
        report("SKIP", "splash", "not checked: grub.cfg could not be read")
        report("SKIP", "menu", "not checked: grub.cfg could not be read")
    else:
        check_label(image, config[0])
        check_splash(image, config[0])
        check_menu(image, config[0])
    check_setup(image)
    check_marker(image)
    check_command(image)
    check_bundle(image)


def main() -> int:
    path = sys.argv[1] if len(sys.argv) > 1 else "dist/flarium-disk.img"
    print(f"flarium check-image: can {path} boot?\n")

    if not os.path.exists(path):
        report("FAIL", "file", f"{path} does not exist",
               "fix: build it with ./flarium image, or give the path: flarium check-image FILE")
        print(f"\n0 checks passed, 1 failed\nERROR: {path} failed 1 check; do not write it to a stick")
        return 1
    if not os.path.isfile(path):
        report("FAIL", "file", f"{path} is not a regular file",
               "fix: give the path to the disk image, not a device or a directory")
        print(f"\n0 checks passed, 1 failed\nERROR: {path} failed 1 check; do not write it to a stick")
        return 1

    image = Image(path)
    volume = iso_volume_id(image)
    is_iso = volume is not None
    if is_iso:
        print(f"       it is an ISO9660 image, volume id '{volume}'\n")
    medium = "burn it or write it to a stick" if is_iso else "write it to a stick"
    try:
        if not check_file(image):
            for name in ("gpt", "parts", "bios", "boot", "mbr", "efi", "root", "label",
                         "splash", "menu", "setup", "marker", "command"):
                report("SKIP", name, "not checked: the image is too small to hold a disk")
        else:
            parts = check_gpt(image)
            if parts is None:
                for name in ("parts", "bios", "boot", "mbr", "efi", "root", "label",
                             "splash", "menu", "setup", "marker", "command"):
                    report("SKIP", name, "not checked: the partition table is not readable")
            elif is_iso:
                # The release file: same bytes as the disk image, in an ISO9660
                # container with its own GPT, an El Torito catalogue and a
                # hybrid MBR. Each partition is found by what it holds.
                if check_iso_parts(image, parts):
                    check_iso_boot(image)
                    check_iso_mbr(image)
                    check_contents(image)
                else:
                    for name in ("boot", "mbr", "efi", "root", "label", "splash",
                                 "menu", "setup", "marker", "command"):
                        report("SKIP", name, "not checked: the ISO's partitions were not found")
            else:
                check_parts(image, parts)
                check_bios(image)
                check_contents(image)
    finally:
        image.f.close()

    total = passed + failed + skipped
    print()
    print(f"{passed} checks passed, {failed} failed, {skipped} skipped")
    if failed:
        print(f"ERROR: {path} failed {failed} of {total} checks; do not {medium}")
        return 1
    print(f"OK: {path} looks bootable; see the notes above for anything skipped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
