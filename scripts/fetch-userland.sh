#!/bin/sh
# Fetch the pinned Rust userland tools into cache/userland.
#
#   scripts/fetch-userland.sh
#
# Downloads the uutils coreutils and brush shell static musl releases, both
# pinned by SHA-256 in sources.lock, and unpacks their binaries into
# cache/userland/bin. The OpenFiddles Rust tools (userland/) are built from
# source by scripts/build-userland.sh.
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
CACHE=cache/userland
LOCK=sources.lock

pin() {
    grep -m1 "^$1 " "$LOCK" 2>/dev/null | awk '{print $2}'
}

fetch() {
    key=$1
    url=$2
    out=$3
    expect=$(pin "$key")
    if [ -z "$expect" ]; then
        echo "fetch-userland: FATAL: $key is not pinned in sources.lock" >&2
        exit 1
    fi
    if [ -s "$out" ]; then
        actual=$(sha256sum "$out" | awk '{print $1}')
        if [ "$actual" = "$expect" ]; then
            echo "  verified $out"
            return 0
        fi
        rm -f "$out"
    fi
    echo "  fetch $out"
    curl -fsSL --retry 3 -o "$out.part" "$url" || {
        rm -f "$out.part"
        echo "fetch-userland: FATAL: download failed: $url" >&2
        exit 1
    }
    actual=$(sha256sum "$out.part" | awk '{print $1}')
    if [ "$actual" != "$expect" ]; then
        rm -f "$out.part"
        echo "fetch-userland: FATAL: $key hash mismatch (expected $expect, got $actual)" >&2
        exit 1
    fi
    mv "$out.part" "$out"
    echo "  verified $out"
}

mkdir -p "$CACHE/bin" "$CACHE/unpack"
fetch amd64.coreutils \
    "https://github.com/uutils/coreutils/releases/download/0.13.0/coreutils-0.13.0-x86_64-unknown-linux-musl.tar.gz" \
    "$CACHE/coreutils.tar.gz"
fetch amd64.brush \
    "https://github.com/reubeno/brush/releases/download/brush-shell-v0.5.0/brush-x86_64-unknown-linux-musl.tar.gz" \
    "$CACHE/brush.tar.gz"

rm -rf "$CACHE/unpack/coreutils" "$CACHE/unpack/brush"
mkdir -p "$CACHE/unpack/coreutils" "$CACHE/unpack/brush"
tar -xzf "$CACHE/coreutils.tar.gz" -C "$CACHE/unpack/coreutils"
tar -xzf "$CACHE/brush.tar.gz" -C "$CACHE/unpack/brush"
install -m 0755 "$CACHE/unpack/coreutils/coreutils-0.13.0-x86_64-unknown-linux-musl/coreutils" "$CACHE/bin/coreutils"
install -m 0755 "$CACHE/unpack/brush/brush" "$CACHE/bin/brush"
echo "  coreutils $("$CACHE/bin/coreutils" --version | head -1)"
echo "  brush     $("$CACHE/bin/brush" --version | head -1)"
