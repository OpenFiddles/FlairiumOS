#!/usr/bin/env bash
# Fetch the local .airp packages from their public GitHub Release asset.
#
# The Issue #55 packages are too large for Git (git.airp is 225 MB and
# wine.airp is 131 MB, over GitHub's 100 MB file limit), so all 170 local
# packages live in the FlairiumOS release "local-packages-v1" as
# flairium-local-packages-170.tar.gz. This script downloads that asset into
# cache/, checks its pinned SHA-256, unpacks files/ into packages/local/ and
# verifies every .airp against packages/local/checksums.txt. The 170 meta/
# folders are tracked in Git and are not overwritten by the bundle.
#
#   scripts/fetch-local-packages.sh          fetch only when a file is missing
#   scripts/fetch-local-packages.sh --force  always download again
#
# No Alpine apk and no Alpine mirror are used.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

FILES="$ROOT/packages/local/files"
CHECKSUMS="$ROOT/packages/local/checksums.txt"
BUNDLE_SHA="$ROOT/packages/local/local-packages.tar.gz.sha256"
TAG="${FLARIUM_LOCAL_PACKAGES_TAG:-local-packages-v1}"
ASSET="${FLARIUM_LOCAL_PACKAGES_ASSET:-flairium-local-packages-170.tar.gz}"
BASE="${FLARIUM_LOCAL_PACKAGES_BASE_URL:-https://github.com/OpenFiddles/FlairiumOS/releases/download/$TAG}"
FORCE=0

while [ $# -gt 0 ]; do
    case "$1" in
        --force) FORCE=1 ;;
        -h|--help) sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "fetch-local-packages: unknown argument '$1'" >&2; exit 2 ;;
    esac
    shift
done

verify_all() {
    [ -s "$CHECKSUMS" ] || return 1
    [ -d "$FILES" ] || return 1
    python3 - "$CHECKSUMS" "$FILES" <<'PY'
import hashlib
import os
import sys

checksums, files = sys.argv[1], sys.argv[2]
bad = 0
total = 0
with open(checksums) as handle:
    for line in handle:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        digest, name = line.split(None, 1)
        name = name.lstrip("*")
        path = os.path.join(files, name)
        total += 1
        try:
            with open(path, "rb") as f:
                got = hashlib.sha256(f.read()).hexdigest()
        except OSError:
            print(f"  missing: {name}")
            bad += 1
            continue
        if got != digest:
            print(f"  hash mismatch: {name}")
            bad += 1
if bad:
    raise SystemExit(1)
print(f"  local packages: {total} files, checksums ok")
PY
}

if [ "$FORCE" = 0 ] && verify_all >/dev/null 2>&1; then
    echo "fetch-local-packages: all local .airp packages present, checksums ok"
    exit 0
fi

mkdir -p "$FILES" "$ROOT/cache/local-packages"
TMP="$ROOT/cache/local-packages/$ASSET.part"
OUT="$ROOT/cache/local-packages/$ASSET"
echo "fetch-local-packages: downloading $BASE/$ASSET"
if ! curl -fL --retry 3 -o "$TMP" "$BASE/$ASSET"; then
    rm -f "$TMP"
    cat >&2 <<EOF
fetch-local-packages: FATAL: could not download $ASSET
  $BASE/$ASSET
The local packages are published as a GitHub Release asset on
OpenFiddles/FlairiumOS. Check that the release and the asset exist, or set
FLARIUM_LOCAL_PACKAGES_BASE_URL to a mirror with the same file.
EOF
    exit 1
fi
mv "$TMP" "$OUT"

expected=$(tr -d '[:space:]' < "$BUNDLE_SHA")
actual=$(sha256sum "$OUT" | awk '{print $1}')
if [ "$actual" != "$expected" ]; then
    echo "fetch-local-packages: FATAL: bundle SHA-256 mismatch" >&2
    echo "  expected $expected" >&2
    echo "  actual   $actual" >&2
    exit 1
fi
echo "fetch-local-packages: bundle SHA-256 ok ($actual)"

# Keep package files already in Git (the Breeze packages and other later
# additions or updates); the old bundle only supplies the 170 release files.
tar -xzf "$OUT" -C "$ROOT/packages/local" --no-same-owner --skip-old-files files
if ! verify_all; then
    echo "fetch-local-packages: FATAL: unpacked packages failed checksum verification" >&2
    exit 1
fi
echo "fetch-local-packages: done"
