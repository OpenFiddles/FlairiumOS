#!/bin/sh
# Install a built EmberKen kernel artifact into a rootfs, so the disk image can
# offer it as a boot entry.
#
#   scripts/install-flarium-kernel.sh --artifact DIR [--rootfs DIR]
#
# The artifact is the folder an EmberKen build produces: vmlinuz-*, a modules
# tarball holding lib/modules/<release>/, and config-*. This script does not
# build anything and does not guess: it fails if a file is missing or if the
# modules tarball holds more than one kernel release.
#
# What lands in the rootfs, all of it from that artifact:
#   /boot/vmlinuz-ember                 the kernel image (the file
#                                       scripts/disk-image.sh looks for before
#                                       it writes the "FlariumOS (EmberKen
#                                       kernel)" menu entry)
#   /boot/config-<release>              the .config it was built from
#   /lib/modules/<release>/             its modules, with modules.dep
#   /etc/flarium-kernel                 the release string and those paths
#
# The release (for example 6.12.121-flarium-ember) is read from the modules
# tarball, not invented here. EmberKen is the image's only kernel: any
# Alpine /boot/vmlinuz-lts in the rootfs is removed (Alyshia,
# 2026-12-12: drop the Alpine kernel). Fetch the pinned release with
# scripts/fetch-emberken.sh; see EMBERKEN_VERSION.
set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
ART=""
R="$ROOT/base/kde-rootfs"
NAME="vmlinuz-ember"

usage() {
    cat <<'EOF'
usage: scripts/install-flarium-kernel.sh --artifact DIR [--rootfs DIR]

  --artifact DIR   folder with vmlinuz-*, a modules tarball and config-*
  --rootfs DIR     rootfs to install into (default: base/kde-rootfs, the
                   root filesystem scripts/disk-image.sh packs into the image)
EOF
}

while [ $# -gt 0 ]; do
    case $1 in
        --artifact) ART=${2:-}; shift ;;
        --rootfs)   R=${2:-}; shift ;;
        -h|--help)  usage; exit 0 ;;
        *) echo "install-flarium-kernel: unknown argument '$1'" >&2; usage >&2; exit 2 ;;
    esac
    shift
done

[ -n "$ART" ] || { echo "install-flarium-kernel: --artifact DIR is required" >&2; usage >&2; exit 2; }
[ -d "$ART" ] || { echo "install-flarium-kernel: no artifact folder at $ART" >&2; exit 1; }
[ -d "$R/etc" ] || { echo "install-flarium-kernel: no rootfs at $R" >&2; exit 1; }

vmlinuz=$(find "$ART" -maxdepth 1 -type f -name 'vmlinuz-*' 2>/dev/null | head -1)
modules=$(find "$ART" -maxdepth 1 -type f -name 'modules-*.tar.gz' 2>/dev/null | head -1)
config=$(find "$ART" -maxdepth 1 -type f -name 'config-*' 2>/dev/null | head -1)

[ -n "$vmlinuz" ] || { echo "install-flarium-kernel: no vmlinuz-* in $ART" >&2; exit 1; }
[ -n "$modules" ] || { echo "install-flarium-kernel: no modules-*.tar.gz in $ART" >&2; exit 1; }
[ -s "$vmlinuz" ] || { echo "install-flarium-kernel: $vmlinuz is empty" >&2; exit 1; }

# A real kernel image, not an error page or a truncated download.
size=$(stat -c %s "$vmlinuz")
[ "$size" -gt 1000000 ] || {
    echo "install-flarium-kernel: $vmlinuz is $size bytes, too small for a kernel" >&2
    exit 1
}

# The release string comes from the artifact: the one directory under
# lib/modules in the tarball. More than one means the artifact is not one kernel.
release=$(tar -tzf "$modules" 2>/dev/null |
          sed -n 's|^lib/modules/\([^/]*\)/.*|\1|p' | sort -u)
n=$(printf '%s\n' "$release" | grep -c . || true)
[ "$n" -eq 1 ] || {
    echo "install-flarium-kernel: $modules holds $n kernel releases, expected 1: $(printf '%s ' "$release")" >&2
    exit 1
}

echo "install-flarium-kernel: $release from $ART"
mkdir -p "$R/boot"
install -m 0644 "$vmlinuz" "$R/boot/$NAME"
echo "  $R/boot/$NAME ($size bytes)"

tar -xzf "$modules" -C "$R" || {
    echo "install-flarium-kernel: could not unpack $modules into $R" >&2
    exit 1
}
[ -d "$R/lib/modules/$release" ] || {
    echo "install-flarium-kernel: $R/lib/modules/$release is missing after unpacking" >&2
    exit 1
}
echo "  $R/lib/modules/$release ($(find "$R/lib/modules/$release" -name '*.ko*' | wc -l) modules)"

if [ -n "$config" ] && [ -s "$config" ]; then
    install -m 0644 "$config" "$R/boot/config-$release"
    echo "  $R/boot/config-$release"
else
    echo "install-flarium-kernel: no config-* in $ART, so no /boot/config-$release" >&2
fi

# modules.dep for the new tree, so modprobe works in the booted system. Use
# the rootfs's own depmod when there is one: Alpine's kmod reads the .ko.gz
# modules, and it runs through the rootfs's musl loader without root. The
# host's depmod cannot read .ko.gz at all, so it is only the fallback and an
# empty modules.dep is reported as a failure, never accepted.
tmp=$(mktemp)
if [ -x "$R/sbin/depmod" ] && [ -e "$R/lib/ld-musl-x86_64.so.1" ]; then
    if "$R/lib/ld-musl-x86_64.so.1" --library-path "$R/lib:$R/usr/lib" \
            "$R/sbin/depmod" -b "$R" "$release" 2>"$tmp"; then
        echo "  depmod: $R/sbin/depmod ($("$R/lib/ld-musl-x86_64.so.1" --library-path "$R/lib:$R/usr/lib" "$R/sbin/depmod" -V 2>&1 | head -1))"
    else
        echo "install-flarium-kernel: $R/sbin/depmod failed: $(head -1 "$tmp")" >&2
        rm -f "$tmp"
        exit 1
    fi
elif command -v depmod >/dev/null 2>&1; then
    if ! depmod -b "$R" "$release" 2>"$tmp"; then
        echo "install-flarium-kernel: depmod failed: $(head -1 "$tmp")" >&2
        rm -f "$tmp"
        exit 1
    fi
    echo "  depmod: host $(depmod -V 2>&1 | head -1), which reads uncompressed modules only"
else
    echo "install-flarium-kernel: no depmod here or in $R, so modules.dep was not written" >&2
    rm -f "$tmp"
    exit 1
fi
rm -f "$tmp"
if [ ! -s "$R/lib/modules/$release/modules.dep" ]; then
    echo "install-flarium-kernel: $R/lib/modules/$release/modules.dep is empty, so modprobe would find no module" >&2
    exit 1
fi
echo "  $R/lib/modules/$release/modules.dep ($(stat -c %s "$R/lib/modules/$release/modules.dep") bytes)"

mkdir -p "$R/etc"
cat > "$R/etc/flarium-kernel" <<EOF
# The EmberKen kernel installed in this image's /boot.
# Written by scripts/install-flarium-kernel.sh from a built kernel artifact;
# every value names a file that script put in this rootfs.
KERNEL_RELEASE=$release
KERNEL_IMAGE=/boot/$NAME
KERNEL_CONFIG=/boot/config-$release
KERNEL_MODULES=/lib/modules/$release
EOF
echo "  $R/etc/flarium-kernel (KERNEL_RELEASE=$release)"
if [ -e "$R/boot/vmlinuz-lts" ]; then
    rm -f "$R/boot/vmlinuz-lts"
    echo "  removed Alpine /boot/vmlinuz-lts (dropped; EmberKen is the only kernel)"
fi
echo "install-flarium-kernel: done. EmberKen $release is the only kernel."
