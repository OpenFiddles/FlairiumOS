#!/usr/bin/env bash
# Build Flarium: assemble the rootfs around the pinned EmberKen kernel and the
# Rust userland (flarium-init, brush shell, uutils coreutils), then pack it into
# a bootable initramfs. BusyBox is not used in this console image.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")" && pwd)
cd "$ROOT"

echo "== [1/3] target =="
[ -f .build/target.env ] || ./detect-arch.sh
# shellcheck disable=SC1091
. .build/target.env
echo "  $FLARIUM_ARCH -- Flarium $FLARIUM_VERSION_ID ($FLARIUM_VERSION_NAME)"

echo "== [2/3] sources =="
if [ ! -x cache/userland/bin/coreutils ] || [ ! -x cache/userland/bin/brush ]; then
    scripts/fetch-userland.sh
fi
if [ ! -x cache/userland/bin/flarium-init ]; then
    scripts/build-userland.sh
fi
# The kernel is the pinned EmberKen release, the same one the disk image uses.
# The pin is EMBERKEN_VERSION and scripts/fetch-emberken.sh verifies the release
# against its own SHA256SUMS; there is no Alpine kernel here.
# shellcheck disable=SC1091
. "$PWD/EMBERKEN_VERSION"
EMBER_REL="${EMBERKEN_VERSION}${EMBERKEN_LOCALVERSION}"
EMBER_DIR="cache/emberken/${EMBERKEN_RELEASE_TAG}"
scripts/fetch-emberken.sh --out "$EMBER_DIR" | sed 's/^/  /'
EMBER_KERNEL="$EMBER_DIR/vmlinuz-$EMBER_REL"
[ -s "$EMBER_KERNEL" ] || { echo "build: FATAL: no EmberKen kernel at $EMBER_KERNEL" >&2; exit 1; }
echo "  kernel    $(stat -c%s "$EMBER_KERNEL") bytes -- EmberKen $EMBER_REL"
echo "  coreutils $(cache/userland/bin/coreutils --version | head -1)"
echo "  brush     $(cache/userland/bin/brush --version | head -1)"
echo "  init      $(cache/userland/bin/flarium-init --version)"

echo "== [3/3] rootfs + initramfs =="
R=.build/rootfs
rm -rf "$R"
mkdir -p "$R"
cp -a rootfs/. "$R"/
mkdir -p "$R/bin" "$R/sbin" "$R/usr/bin" "$R/usr/sbin" "$R/usr/lib/flarium" \
         "$R/etc" "$R/tmp" "$R/root" "$R/run" "$R/var/log" "$R/dev" "$R/proc" "$R/sys"
chmod 1777 "$R/tmp"

# The Rust userland: brush as /bin/sh, uutils coreutils, flarium-init.
scripts/install-userland.sh "$R"
install -m 0755 cache/userland/bin/flarium-init "$R/init"
chmod +x "$R/usr/bin/flarium" "$R/usr/lib/flarium/selftest"

mkdir -p dist
KVER="${FLARIUM_VERSION_ID}"
INITRD="dist/flarium-${KVER}-${FLARIUM_ARCH}-initrd.gz"
python3 scripts/mkcpio.py "$R" | gzip -9 > "$INITRD.part"
mv "$INITRD.part" "$INITRD"
cp "$EMBER_KERNEL" dist/vmlinuz-ember

echo "  userland: flarium-init, brush, uutils coreutils (no BusyBox)"
printf '  %s  %s bytes\n' "$INITRD" "$(stat -c%s "$INITRD")"
printf '  %s  %s bytes (EmberKen %s)\n' dist/vmlinuz-ember "$(stat -c%s dist/vmlinuz-ember)" "$EMBER_REL"
echo "== build ok =="
