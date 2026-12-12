#!/usr/bin/env bash
# Fetch and verify the pinned sources for the current target: the statically
# linked BusyBox (hashed in sources.lock) and the pinned EmberKen kernel release
# (scripts/fetch-emberken.sh, pinned in EMBERKEN_VERSION). Downloads are cached.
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
fetch_verified "${FLARIUM_ARCH}.busybox" "$FLARIUM_BUSYBOX_URL" cache/busybox
chmod +x cache/busybox

# The kernel is not fetched from a URL of its own: it is the pinned EmberKen
# release, downloaded and checked against its SHA256SUMS by fetch-emberken.sh.
echo "== EmberKen kernel (pin: EMBERKEN_VERSION) =="
scripts/fetch-emberken.sh | sed 's/^/  /'
# shellcheck disable=SC1091
. "$ROOT/EMBERKEN_VERSION"
EMBER_REL="${EMBERKEN_VERSION}${EMBERKEN_LOCALVERSION}"
EMBER_KERNEL="cache/emberken/${EMBERKEN_RELEASE_TAG}/vmlinuz-$EMBER_REL"


echo "== sanity =="
printf '  kernel:  %s bytes -- %s -- %s\n' "$(stat -c%s "$EMBER_KERNEL")" "$(file -b "$EMBER_KERNEL" | cut -c1-60)" "EmberKen $EMBER_REL"
printf '  busybox: %s -- %s\n' "$(cache/busybox 2>/dev/null | head -1)" "$(file -b cache/busybox | cut -c1-40)"
if cache/busybox --list | grep -qx cpio; then
    echo "  busybox cpio applet: present"
else
    echo "  busybox has no cpio applet; scripts/mkcpio.py packs the initramfs"
fi
