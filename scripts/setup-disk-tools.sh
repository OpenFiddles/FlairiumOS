#!/usr/bin/env bash
# Host tools for the hardware disk image, unpacked into ./toolchain/disk.
#
# scripts/disk-image.sh needs GRUB for both firmware types, the FAT tools for
# the EFI system partition, and (for the UEFI test only) OVMF. None of that is
# installed on this sandbox and there is no root, so the Ubuntu packages are
# unpacked into a prefix with scripts/fetch-debs.py, the same way QEMU is.
#
# Idempotent: safe to re-run any time.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

PREFIX="$ROOT/toolchain/disk"
CACHE="$ROOT/cache/debs"

mkdir -p "$PREFIX" "$CACHE"

need() {
    for f in \
        "$PREFIX/usr/bin/grub-mkimage" \
        "$PREFIX/usr/lib/grub/i386-pc/boot.img" \
        "$PREFIX/usr/lib/grub/i386-pc/normal.mod" \
        "$PREFIX/usr/lib/grub/x86_64-efi/normal.mod" \
        "$PREFIX/usr/sbin/mkfs.vfat" \
        "$PREFIX/usr/bin/mcopy" \
        "$PREFIX/usr/bin/xorriso" \
        "$PREFIX/usr/share/OVMF/OVMF_CODE_4M.fd"; do
        [ -e "$f" ] || return 1
    done
    return 0
}

echo "== [1/2] GRUB (i386-pc + x86_64-efi), FAT tools, OVMF =="
if need; then
    echo "   already unpacked"
else
    python3 scripts/fetch-debs.py --prefix "$PREFIX" --cache "$CACHE" \
        grub-pc-bin grub-efi-amd64-bin grub-common dosfstools mtools ovmf xorriso
fi

echo "== [2/2] check =="
export LD_LIBRARY_PATH="$PREFIX/usr/lib/x86_64-linux-gnu:$PREFIX/usr/lib"
missing=0
for t in usr/bin/grub-mkimage usr/sbin/mkfs.vfat usr/bin/mcopy usr/bin/xorriso; do
    if [ -x "$PREFIX/$t" ]; then
        echo "   $t"
    else
        echo "   MISSING $t" >&2
        missing=1
    fi
done
for d in i386-pc x86_64-efi; do
    if [ -d "$PREFIX/usr/lib/grub/$d" ]; then
        echo "   grub modules: $d"
    else
        echo "   MISSING grub modules: $d" >&2
        missing=1
    fi
done
[ "$missing" -eq 0 ] || { echo "FATAL: disk tools incomplete" >&2; exit 1; }
echo "== disk tools ready =="
