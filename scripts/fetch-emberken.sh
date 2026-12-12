#!/bin/sh
# Fetch the pinned EmberKen kernel release -- the only kernel the image
# ships. Alyshia, 2026-12-12: drop the Alpine kernel once EmberKen gets
# through. So this script is a gate, not a convenience:
#
#   scripts/fetch-emberken.sh [--out DIR]
#
# It reads EMBERKEN_VERSION (version, release tag, commit), downloads
# vmlinuz + modules + config + SHA256SUMS from that exact GitHub
# Release of OpenFiddles/EmberKen, and verifies every asset with
# sha256sum -c. If EMBERKEN_SHA256SUMS_SHA256 is pinned, the checksum
# file itself must match it too.
#
# If the release does not exist yet (EmberKen build still running or
# failed), this fails loudly and the image build stops. It never
# falls back to Alpine's prebuilt linux-lts: that kernel is dropped.
#
# Default output: cache/emberken/<tag>/, ready for
#   scripts/install-flarium-kernel.sh --artifact cache/emberken/<tag>
# A verified cache is reused; a cache that fails verification is
# re-downloaded once and then fails if it still does not verify.
#
# EMBERKEN_RELEASE_BASE_URL overrides the download base (tests point it
# at a local directory via file://); the pin still decides the names.
set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
PIN="$ROOT/EMBERKEN_VERSION"
OUT=""

while [ $# -gt 0 ]; do
    case $1 in
        --out) OUT=${2:-}; shift ;;
        -h|--help) sed -n '2,25p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "fetch-emberken: unknown argument '$1'" >&2; exit 2 ;;
    esac
    shift
done

[ -f "$PIN" ] || { echo "fetch-emberken: no pin file at $PIN" >&2; exit 1; }
# shellcheck disable=SC1090
. "$PIN"

for v in EMBERKEN_VERSION EMBERKEN_LOCALVERSION EMBERKEN_RELEASE_TAG EMBERKEN_REPO; do
    eval "val=\${$v:-}"
    [ -n "$val" ] || { echo "fetch-emberken: $v is empty in EMBERKEN_VERSION" >&2; exit 1; }
done

REL="${EMBERKEN_VERSION}${EMBERKEN_LOCALVERSION}"
ASSETS="vmlinuz-$REL modules-$REL.tar.gz config-$REL SHA256SUMS"
BASE="${EMBERKEN_RELEASE_BASE_URL:-https://github.com/$EMBERKEN_REPO/releases/download/$EMBERKEN_RELEASE_TAG}"
[ -n "$OUT" ] || OUT="$ROOT/cache/emberken/$EMBERKEN_RELEASE_TAG"

verify() {
    # Every pinned asset present, checksum file pinned if asked, and
    # every asset matching SHA256SUMS. Quiet on success details.
    for a in $ASSETS; do
        [ -s "$OUT/$a" ] || return 1
    done
    if [ -n "${EMBERKEN_SHA256SUMS_SHA256:-}" ]; then
        actual=$(sha256sum "$OUT/SHA256SUMS" | awk '{print $1}')
        if [ "$actual" != "$EMBERKEN_SHA256SUMS_SHA256" ]; then
            echo "fetch-emberken: SHA256SUMS hash mismatch" >&2
            echo "  pinned: $EMBERKEN_SHA256SUMS_SHA256" >&2
            echo "  actual: $actual" >&2
            return 1
        fi
    fi
    (cd "$OUT" && sha256sum -c SHA256SUMS >/dev/null 2>&1)
}

if verify; then
    echo "fetch-emberken: EmberKen $REL ($EMBERKEN_RELEASE_TAG) already in $OUT, checksums ok"
    exit 0
fi

echo "fetch-emberken: EmberKen $REL, release $EMBERKEN_RELEASE_TAG"
echo "  from $BASE"
mkdir -p "$OUT"
for a in $ASSETS; do
    if ! curl -fL --retry 3 -o "$OUT/$a.part" "$BASE/$a"; then
        rm -f "$OUT/$a.part"
        cat >&2 <<EOF
fetch-emberken: FATAL: could not download $a
  $BASE/$a
The pinned EmberKen release $EMBERKEN_RELEASE_TAG does not exist (yet) or
is incomplete. Check the EmberKen build:
  https://github.com/$EMBERKEN_REPO/actions
  https://github.com/$EMBERKEN_REPO/releases
The Alpine kernel is dropped, so there is no fallback: the image build
stops here until EmberKen $REL is released. Do not re-add linux-lts.
EOF
        exit 1
    fi
    mv "$OUT/$a.part" "$OUT/$a"
    echo "  $a ($(stat -c %s "$OUT/$a") bytes)"
done

if ! verify; then
    echo "fetch-emberken: FATAL: downloaded EmberKen $REL fails checksum verification in $OUT" >&2
    (cd "$OUT" && sha256sum -c SHA256SUMS) >&2 || true
    exit 1
fi
echo "fetch-emberken: checksums ok (sha256sum -c SHA256SUMS)"
echo "fetch-emberken: done. Install with:"
echo "  scripts/install-flarium-kernel.sh --artifact $OUT"
