#!/usr/bin/env bash
# Build a hybrid ISO from the FlariumOS disk image.
#
#   scripts/make-iso.sh dist/flarium-disk.img dist/release/flariumos.iso
#
# The ISO is the same system as the .img, packaged for optical media and
# VM CD drives as well as USB sticks:
#
#   ISO9660 tree   /boot/grub/grub.cfg, kernel, initramfs, EFI loaders,
#                  El Torito boot images for BIOS and UEFI
#   GPT partition 1  the ISO9660 filesystem itself (isohybrid-gpt-basdat)
#   GPT partition 2  the ESP from the disk image (FAT32, Flybuc/GRUB EFI)
#   GPT partition 3  the ext4 root (LABEL=flarium) from the disk image
#
# Written to a USB stick with dd, firmware boots partition 2 (UEFI) or the
# hybrid MBR (BIOS) and GRUB finds the root by label, exactly like the .img.
# Booted as a CD, El Torito loads the same GRUB, which searches for the
# flarium label and falls back to the kernel/initramfs in the ISO tree.
#
# Nothing is rebuilt: the ESP and root partitions are lifted out of the
# disk image byte for byte, so the ISO can never drift from the .img it
# was made from. The result is a plain, uncompressed .iso (Alyshia,
# 2026-12-12: no .xz/.gz wrapping) -- burn it, boot it as a VM CD, or
# dd it to a USB stick as-is.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

IMG=${1:-}
OUT=${2:-}
if [ -z "$IMG" ] || [ -z "$OUT" ]; then
    echo "usage: scripts/make-iso.sh <disk.img> <out.iso>" >&2
    exit 1
fi
[ -s "$IMG" ] || { echo "make-iso: $IMG missing or empty" >&2; exit 1; }

TOOLS="$ROOT/toolchain/disk"
export LD_LIBRARY_PATH="$TOOLS/usr/lib/x86_64-linux-gnu:$TOOLS/usr/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export PATH="$TOOLS/usr/bin:$TOOLS/usr/sbin:$PATH"

for t in xorriso grub-mkimage mcopy debugfs; do
    if ! command -v "$t" >/dev/null 2>&1; then
        echo "make-iso: $t not found (run scripts/setup-disk-tools.sh; debugfs is e2fsprogs)" >&2
        exit 1
    fi
done
GRUB_PC="$TOOLS/usr/lib/grub/i386-pc"
[ -d "$GRUB_PC" ] || GRUB_PC=/usr/lib/grub/i386-pc
[ -f "$GRUB_PC/boot_hybrid.img" ] || {
    echo "make-iso: $GRUB_PC/boot_hybrid.img missing" >&2
    exit 1
}

mkdir -p "$ROOT/dist"
WORK=$(mktemp -d "${TMPDIR:-$ROOT/dist}/flarium-iso.XXXXXX")
trap 'rm -rf "$WORK"' EXIT

# Partition layout from the image's own GPT: ESP by type GUID, root as the
# Linux-filesystem partition. No hard-coded LBAs, so a layout change in
# scripts/mkgpt.py cannot silently desync the ISO.
layout=$(python3 - "$IMG" <<'PY'
import struct, sys, uuid
path = sys.argv[1]
ESP = uuid.UUID("C12A7328-F81F-11D2-BA4B-00A0C93EC93B")
LINUX = uuid.UUID("0FC63DAF-8483-4772-8E79-3D69D8477DE4")
with open(path, "rb") as f:
    f.seek(512)
    hdr = f.read(92)
    if hdr[:8] != b"EFI PART":
        sys.exit("make-iso: no GPT header in " + path)
    entries_lba, count, size = struct.unpack("<QII", hdr[72:88])
    found = {}
    for i in range(count):
        f.seek(entries_lba * 512 + i * size)
        e = f.read(size)
        if len(e) < 56 or e[:16] == b"\x00" * 16:
            continue
        t = uuid.UUID(bytes_le=e[:16])
        first, last = struct.unpack("<QQ", e[32:48])
        if t == ESP:
            found["esp"] = (first * 512, (last - first + 1) * 512)
        elif t == LINUX:
            found["root"] = (first * 512, (last - first + 1) * 512)
    if "esp" not in found or "root" not in found:
        sys.exit("make-iso: ESP or root partition not found in " + path)
    for k in ("esp", "root"):
        off, sz = found[k]
        print(f"{k}_offset={off}")
        print(f"{k}_size={sz}")
PY
)
eval "$layout"
# shellcheck disable=SC2154
echo "make-iso: ESP $((esp_size / 1048576)) MiB at $esp_offset, root $((root_size / 1048576)) MiB at $root_offset"

dd if="$IMG" of="$WORK/esp.img" bs=1M iflag=skip_bytes,count_bytes \
    skip="$esp_offset" count="$esp_size" conv=sparse status=none
dd if="$IMG" of="$WORK/root.img" bs=1M iflag=skip_bytes,count_bytes \
    skip="$root_offset" count="$root_size" conv=sparse status=none

# ISO9660 tree: enough to boot from CD alone. Kernel, initramfs and the
# menu are dumped out of the root partition itself, so they are the exact
# files the disk image boots.
TREE="$WORK/tree"
mkdir -p "$TREE/boot/grub/i386-pc" "$TREE/EFI/BOOT" "$TREE/EFI/FLYBUC"
dump() {
    # $1 = path in root partition, $2 = destination file
    rm -f "$2"
    debugfs -R "dump $1 $2" "$WORK/root.img" >/dev/null 2>&1 || true
    [ -s "$2" ]
}
dump /boot/vmlinuz-ember "$TREE/boot/vmlinuz-ember" || {
    echo "make-iso: /boot/vmlinuz-ember not in root partition" >&2
    exit 1
}
dump /boot/flarium-initramfs.gz "$TREE/boot/flarium-initramfs.gz" || {
    echo "make-iso: /boot/flarium-initramfs.gz not in root partition" >&2
    exit 1
}
if ! dump /boot/grub/grub.cfg "$TREE/boot/grub/grub.cfg"; then
    # Same early config the disk image embeds: find root by label.
    cat > "$TREE/boot/grub/grub.cfg" <<'CFG'
search --no-floppy --label --set=root flarium
configfile ($root)/boot/grub/grub.cfg
CFG
fi
MTOOLS_SKIP_CHECK=1 mcopy -i "$WORK/esp.img" ::/EFI/BOOT/BOOTX64.EFI "$TREE/EFI/BOOT/BOOTX64.EFI"
# Flybuc's own path from the ESP (when Secure Boot signed, BOOTX64.EFI is
# shim and FLYBUC.EFI is the signed GRUB -- they are not the same binary).
if ! MTOOLS_SKIP_CHECK=1 mcopy -i "$WORK/esp.img" ::/EFI/FLYBUC/FLYBUC.EFI "$TREE/EFI/FLYBUC/FLYBUC.EFI" 2>/dev/null; then
    cp "$TREE/EFI/BOOT/BOOTX64.EFI" "$TREE/EFI/FLYBUC/FLYBUC.EFI"
fi
# Secure Boot chain (docs/secure-boot.md): carry shim's companions into the
# ISO tree when the ESP has them; absent = unsigned fallback ISO.
for f in grubx64.efi mmx64.efi; do
    MTOOLS_SKIP_CHECK=1 mcopy -i "$WORK/esp.img" "::/EFI/BOOT/$f" "$TREE/EFI/BOOT/$f" 2>/dev/null || true
done
MTOOLS_SKIP_CHECK=1 mcopy -i "$WORK/esp.img" ::/EFI/FLYBUC/flarium-mok.cer "$TREE/EFI/FLYBUC/flarium-mok.cer" 2>/dev/null || true
cp "$WORK/esp.img" "$TREE/boot/grub/efi.img"

# BIOS El Torito core: same modules as the disk image, plus iso9660 so
# GRUB can read the CD it was loaded from.
cat > "$WORK/grub-early.cfg" <<'CFG'
serial --unit=0 --speed=115200
terminal_input console serial
terminal_output console serial
search --no-floppy --label --set=root flarium
configfile ($root)/boot/grub/grub.cfg
CFG
grub-mkimage -O i386-pc-eltorito -o "$TREE/boot/grub/i386-pc/eltorito.img" \
    -c "$WORK/grub-early.cfg" -d "$GRUB_PC" -p /boot/grub \
    biosdisk iso9660 part_gpt ext2 search search_label configfile \
    normal linux echo test sleep boot minicmd serial terminal all_video \
    video vga gfxterm font gfxmenu png

mkdir -p "$(dirname "$OUT")"
rm -f "$OUT"
xorriso -as mkisofs \
    -r -V "FLARIUMOS_EMBER" -J -joliet-long -l \
    -b boot/grub/i386-pc/eltorito.img \
    -no-emul-boot -boot-load-size 4 -boot-info-table \
    --grub2-boot-info --grub2-mbr "$GRUB_PC/boot_hybrid.img" \
    -eltorito-alt-boot -e boot/grub/efi.img -no-emul-boot \
    -isohybrid-gpt-basdat \
    -append_partition 2 0xef "$WORK/esp.img" \
    -append_partition 3 0x83 "$WORK/root.img" \
    -appended_part_as_gpt \
    -o "$OUT" "$TREE"

[ -s "$OUT" ] || { echo "make-iso: xorriso produced no ISO" >&2; exit 1; }
echo "make-iso: $OUT $(stat -c%s "$OUT") bytes"
xorriso -indev "$OUT" -report_el_torito plain 2>/dev/null | grep -i "el torito" || true
