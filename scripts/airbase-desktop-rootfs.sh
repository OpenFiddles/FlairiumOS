#!/usr/bin/env bash
# Stage 3: AirBase desktop base rootfs built from scratch, with desktop
# integration files shipped as a real .airp package and installed by AirCake.
# No Alpine minirootfs, no apk, no keys, no BusyBox, no apk2airp payloads.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

R="$ROOT/base/airbase/airbase-rootfs"
DIST="$ROOT/dist"
PKGDIR="$ROOT/base/airp/flarium-desktop-config"
PKG="$DIST/packages/flarium-desktop-config-0.3.0.airp"
INITRD="$DIST/flarium-airbase-desktop-rootfs.cpio.gz"
AIRCAKE_BIN="${AIRCAKE_BIN:-$ROOT/cache/aircake/bin/aircake}"
AIRP_BIN="${AIRP_BIN:-$ROOT/cache/airp/bin/airp}"

step() { printf '\n== %s ==\n' "$*"; }

step "AirBase rootfs base (AirLibc userland + AirCake)"
bash scripts/airbase-rootfs.sh

step "flarium-desktop-config .airp package (AirP)"
rm -rf "$PKGDIR"
mkdir -p "$PKGDIR/files/usr/local/bin" "$PKGDIR/files/etc/plymouth" \
    "$PKGDIR/files/etc/doas.d" "$PKGDIR/files/usr/share/flarium"
for f in flarium-audio flarium-clock flarium-login flarium-network \
         flarium-payloads flarium-secureboot flarium-xfce-seed; do
    install -m 0755 "rootfs-kde/$f" "$PKGDIR/files/usr/local/bin/$f"
done
install -m 0644 rootfs-kde/doas-flarium.conf "$PKGDIR/files/etc/doas.d/flarium.conf"
install -m 0644 rootfs-kde/plymouthd.conf "$PKGDIR/files/etc/plymouth/plymouthd.conf"
cat > "$PKGDIR/files/usr/share/flarium/airbase-desktop.txt" <<'EOF'
FlairiumOS AirBase desktop base configuration package.
Installed from a real .airp built by AirP and installed by AirCake.
The Plasma 6 desktop binaries are not yet shipped as .airp packages.
EOF
cat > "$PKGDIR/package.json" <<'EOF'
{
  "format": 2,
  "name": "flarium-desktop-config",
  "version": "0.3.0",
  "release": 1,
  "arch": "x86_64",
  "license": "MIT",
  "maintainer": "OpenFiddles",
  "description": "FlairiumOS desktop integration configuration for AirBase",
  "scope": "system",
  "requires": [],
  "conflicts": [],
  "provides": []
}
EOF
if grep -RIn -iE 'alpine|/lib/apk|apk-tools' "$PKGDIR" >/dev/null 2>&1; then
    echo "airbase-desktop-rootfs: FATAL: Alpine trace in desktop package payload" >&2
    exit 1
fi
mkdir -p "$DIST/packages"
HOME="${HOME:-/root}" "$AIRP_BIN" make "$PKGDIR" --out "$PKG"
"$AIRP_BIN" verify "$PKG"

step "install flarium-desktop-config with AirCake"
AIRCAKE_ROOT="$R" "$AIRCAKE_BIN" -y install "$PKG"
for f in flarium-audio flarium-clock flarium-login flarium-network \
         flarium-payloads flarium-secureboot flarium-xfce-seed; do
    [ -x "$R/usr/local/bin/$f" ] || {
        echo "airbase-desktop-rootfs: AirCake did not install $f" >&2
        exit 1
    }
done
[ -f "$R/usr/share/flarium/airbase-desktop.txt" ] || {
    echo "airbase-desktop-rootfs: AirCake did not install desktop marker" >&2
    exit 1
}

step "verify AirCake database and Alpine-free tree"
grep -q '"flarium-desktop-config"' "$R/var/lib/aircake/db.json"
grep -q '"flarium-userland"' "$R/var/lib/aircake/db.json"
trace_count=$( { grep -rIl -i 'alpine\|/lib/apk\|apk-tools' "$R" 2>/dev/null || true; } | wc -l)
echo "  Alpine traces in rootfs tree: $trace_count files"
if [ "$trace_count" != 0 ] || [ -e "$R/etc/apk" ] || [ -e "$R/bin/busybox" ] || [ -e "$R/lib/apk" ]; then
    echo "airbase-desktop-rootfs: FATAL: Alpine path or string in AirBase desktop rootfs" >&2
    exit 1
fi
printf '  airbase-desktop: %s\n' "$(sed -n '1p' "$R/usr/share/flarium/airbase-desktop.txt")"

step "initramfs image"
python3 scripts/make-airbase-cpio.py "$R" "$INITRD"
ls -la "$INITRD" "$PKG"
