#!/bin/sh
# Write $1/etc/flarium-build: the build block the About Flarium window reads.
#
#   scripts/build-info.sh base/kde-rootfs
#
# The values are the ones `flarium version` prints: NAME and ID from VERSION, and
# the commit, branch and date from git. Nothing is typed in here, so the window
# on a booted image names the build that image was made from.
set -u

DIR=${1:-}
if [ -z "$DIR" ]; then
    echo "usage: $0 DIR" >&2
    exit 2
fi

ROOT=$(cd "$(dirname "$0")/.." && pwd)

name=$(sed -n 's/^NAME=//p' "$ROOT/VERSION" 2>/dev/null | head -1)
id=$(sed -n 's/^ID=//p' "$ROOT/VERSION" 2>/dev/null | head -1)
[ -n "$name" ] || name=unknown
[ -n "$id" ] || id=unknown

commit=unknown
branch=unknown
date=unknown
if git -C "$ROOT" rev-parse --git-dir >/dev/null 2>&1; then
    commit=$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo unknown)
    branch=$(git -C "$ROOT" rev-parse --abbrev-ref HEAD 2>/dev/null || echo unknown)
    date=$(git -C "$ROOT" log -1 --format='%ci' 2>/dev/null || echo unknown)
fi
built=$(date -u '+%Y-%m-%d %H:%M:%S UTC')
arch=$(uname -m)

mkdir -p "$DIR/etc" || exit 1
cat > "$DIR/etc/flarium-build" <<EOF
# FlariumOS build block. Written by scripts/build-info.sh; read by
# /usr/local/bin/flarium-about. One key=value per line.
NAME=$name
ID=$id
COMMIT=$commit
BRANCH=$branch
DATE=$date
BUILT=$built
ARCH=$arch
EOF
short=$(printf '%s' "$commit" | cut -c1-7)
echo "  build:  $name $id, $short on $branch, built $built"
