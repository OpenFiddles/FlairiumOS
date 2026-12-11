#!/usr/bin/env bash
# Fetch and verify the pinned kernel and statically linked BusyBox for the
# current target. Downloads are cached; hashes are pinned in sources.lock.
#
# First run records a hash for any key it has not seen before (trust on first
# use, printed loudly). After that, a mismatch is a hard failure.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

[ -f .build/target.env ] || { echo "run ./detect-arch.sh first" >&2; exit 1; }
# shellcheck disable=SC1091
. .build/target.env

mkdir -p cache dist
LOCK=sources.lock
touch "$LOCK"

pin() { grep -m1 "^$1 " "$LOCK" 2>/dev/null | awk '{print $2}' || true; }

fetch_verified() {
    local key="$1" url="$2" dest="$3"
    local expect actual
    expect=$(pin "$key")

    if [ ! -s "$dest" ]; then
        echo "  fetching $key"
        curl -fL --retry 3 --retry-delay 2 -o "$dest.part" "$url"
        mv "$dest.part" "$dest"
    else
        echo "  cached   $key"
    fi

    actual=$(sha256sum "$dest" | awk '{print $1}')
    if [ -z "$expect" ]; then
        printf '%s %s\n' "$key" "$actual" >> "$LOCK"
        echo "  PINNED   $key = $actual"
    elif [ "$actual" != "$expect" ]; then
        echo "FATAL: $key hash mismatch" >&2
        echo "  expected $expect" >&2
        echo "  actual   $actual" >&2
        echo "  delete $dest to re-fetch, or update $LOCK deliberately" >&2
        exit 1
    else
        echo "  verified $key"
    fi
}

echo "== fetching Flarium $FLARIUM_VERSION_ID ($FLARIUM_ARCH) sources =="
fetch_verified "${FLARIUM_ARCH}.kernel"  "$FLARIUM_KERNEL_URL"  cache/kernel
fetch_verified "${FLARIUM_ARCH}.busybox" "$FLARIUM_BUSYBOX_URL" cache/busybox
chmod +x cache/busybox

echo "== sanity =="
printf '  kernel:  %s bytes -- %s\n' "$(stat -c%s cache/kernel)" "$(file -b cache/kernel | cut -c1-60)"
printf '  busybox: %s -- %s\n' "$(cache/busybox 2>/dev/null | head -1)" "$(file -b cache/busybox | cut -c1-40)"
if cache/busybox --list | grep -qx cpio; then
    echo "  busybox cpio applet: present"
else
    echo "FATAL: busybox lacks the cpio applet, cannot pack the initramfs" >&2
    exit 1
fi
