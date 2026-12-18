#!/usr/bin/env bash
# Build the Alpine-free AirBase root filesystem: EmberKen + AirLibc + Rust
# userland, with our tools installed as a real .airp package by AirCake.
# No Alpine minirootfs, no apk, no BusyBox, no musl in the image.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

AIRLIBC_REPO="https://github.com/OpenFiddles/AirLibc.git"
AIRLIBC_COMMIT="${AIRLIBC_COMMIT:-b756604e8cbd67bbdc3976ecfb17f9d3c3e6ed46}"
AIRLIBC_DIR="${AIRLIBC_DIR:-$ROOT/cache/airlibc}"
OUT="$ROOT/base/airbase"
R="${FLARIUM_ROOTFS_DIR:-$ROOT/base/airbase/airbase-rootfs}"
DIST="$ROOT/dist"
INITRD="$DIST/flarium-airbase-rootfs.cpio.gz"
PKGDIR="$ROOT/base/airp/flarium-userland"
AIRCAKE_BIN="${AIRCAKE_BIN:-$ROOT/cache/aircake/bin/aircake}"
AIRP_BIN="${AIRP_BIN:-$ROOT/cache/airp/bin/airp}"
export PATH="$HOME/.cargo/bin:$PATH"

step() { printf '\n== %s ==\n' "$*"; }

step "AirLibc"
if [ "${AIRLIBC_LOCAL:-0}" != 1 ]; then
    if [ ! -f "$AIRLIBC_DIR/Cargo.toml" ]; then
        mkdir -p "$(dirname "$AIRLIBC_DIR")"
        git clone --quiet "$AIRLIBC_REPO" "$AIRLIBC_DIR"
    fi
    git -C "$AIRLIBC_DIR" fetch --quiet origin "$AIRLIBC_COMMIT" 2>/dev/null || true
    git -C "$AIRLIBC_DIR" checkout --quiet "$AIRLIBC_COMMIT"
fi
if [ ! -f "$AIRLIBC_DIR/out/libairlibc.a" ] || [ ! -f "$AIRLIBC_DIR/out/crt1.o" ]; then
    (cd "$AIRLIBC_DIR" && cargo run --quiet --release --bin airlibc-build)
fi

step "AirBase no_std init + shell"
RUSTFLAGS="-C link-arg=-nostdlib -C link-arg=-static -C link-arg=-no-pie" \
    cargo build --manifest-path airbase/Cargo.toml --release --quiet

step "Rust userland linked against AirLibc"
AIRLIBC_DIR="$AIRLIBC_DIR" AIRLIBC_LOCAL=1 bash scripts/build-userland.sh

step "airhello: C program linked against AirLibc"
mkdir -p "$OUT/airbase-gen"
cat > "$OUT/airbase-gen/airhello.c" <<'CEOF'
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/utsname.h>
int main(void) {
    char *hello = malloc(64);
    if (!hello) return 1;
    snprintf(hello, 64, "hello from AirLibc (pid %d)", (int)getpid());
    struct utsname u;
    if (uname(&u) == 0)
        printf("airhello: %s on %s %s (%s)\n", hello, u.sysname, u.release, u.machine);
    int n = 0;
    for (int i = 1; i <= 10; i++) n += i * i;
    printf("airhello: sum of squares 1..10 = %d, strlen=%d, malloc-free ok\n", n, (int)strlen(hello));
    free(hello);
    return 0;
}
CEOF
gcc -nostdlib -static -no-pie -fno-stack-protector -fno-builtin -O2 \
    -I "$AIRLIBC_DIR/out/include" "$OUT/airbase-gen/airhello.c" \
    "$AIRLIBC_DIR/out/crt1.o" "$AIRLIBC_DIR/out/libairlibc.a" \
    "$(gcc -print-libgcc-file-name)" -o "$OUT/airbase-gen/airhello"

step "AirP + AirCake"
if [ ! -x "$AIRCAKE_BIN" ] || [ ! -x "$AIRP_BIN" ]; then
    mkdir -p "$ROOT/cache/aircake/bin" "$ROOT/cache/airp/bin"
    [ -d "$ROOT/cache/aircake/src-repo" ] || \
        git clone --quiet https://github.com/OpenFiddles/AirCake.git "$ROOT/cache/aircake/src-repo"
    [ -d "$ROOT/cache/airp/src-repo" ] || \
        git clone --quiet https://github.com/OpenFiddles/AirP.git "$ROOT/cache/airp/src-repo"
    if [ ! -x "$AIRCAKE_BIN" ]; then
        cargo build --manifest-path "$ROOT/cache/aircake/src-repo/Cargo.toml" --release --quiet
        install -m 0755 "$ROOT/cache/aircake/src-repo/target/release/aircake" "$AIRCAKE_BIN"
    fi
    if [ ! -x "$AIRP_BIN" ]; then
        cargo build --manifest-path "$ROOT/cache/airp/src-repo/Cargo.toml" --release --quiet
        install -m 0755 "$ROOT/cache/airp/src-repo/target/release/airp" "$AIRP_BIN"
    fi
fi
"$AIRCAKE_BIN" --version | sed 's/^/  aircake: /'
"$AIRP_BIN" --version | sed 's/^/  airp: /'

step "flarium-userland .airp package (AirP)"
rm -rf "$PKGDIR"
mkdir -p "$PKGDIR/files/usr/bin" "$PKGDIR/files/usr/lib/flarium"
for b in flarium-init flarium-initrd flarium-useradd flarium-addgroup \
         flarium-passwd flarium-chpasswd flarium-auth flarium-su \
         flarium-dhcp flarium-ntpd flarium-power; do
    install -m 0755 "cache/userland/bin/$b" "$PKGDIR/files/usr/bin/$b"
done
install -m 0755 cache/userland/bin/flarium-initrd "$PKGDIR/files/usr/lib/flarium/flarium-initrd"
cat > "$PKGDIR/package.json" <<'EOF'
{
  "format": 2,
  "name": "flarium-userland",
  "version": "0.2.0",
  "release": 1,
  "arch": "x86_64",
  "license": "MIT",
  "maintainer": "OpenFiddles",
  "description": "FlairiumOS Rust userland linked against AirLibc",
  "scope": "system",
  "requires": [],
  "conflicts": [],
  "provides": []
}
EOF
mkdir -p "$DIST/packages"
HOME="${HOME:-/root}" "$AIRP_BIN" make "$PKGDIR" --out "$DIST/packages/flarium-userland-0.2.0.airp"
"$AIRP_BIN" verify "$DIST/packages/flarium-userland-0.2.0.airp"

step "root filesystem from scratch (AirBase, no Alpine)"
rm -rf "$R"
mkdir -p "$R"/{bin,sbin,etc,proc,sys,dev,tmp,run,root,home,var/lib/aircake,usr/bin,usr/sbin,usr/lib/airlibc,usr/lib/flarium,usr/include,usr/local/bin,etc/skel}
install -m 0755 airbase/target/release/airinit "$R/sbin/airinit"
install -m 0755 airbase/target/release/airsh "$R/bin/airsh"
install -m 0755 "$OUT/airbase-gen/airhello" "$R/usr/bin/airhello"
install -m 0644 "$AIRLIBC_DIR/out/libairlibc.a" "$R/usr/lib/airlibc/libairlibc.a"
install -m 0644 "$AIRLIBC_DIR/out/crt1.o" "$R/usr/lib/airlibc/crt1.o"
cp -R "$AIRLIBC_DIR/out/include/." "$R/usr/include/"

AIRCAKE_ROOT="$R" "$AIRCAKE_BIN" init
AIRCAKE_ROOT="$R" "$AIRCAKE_BIN" -y install "$DIST/packages/flarium-userland-0.2.0.airp"
for b in flarium-init flarium-useradd flarium-passwd flarium-auth flarium-su flarium-dhcp flarium-ntpd flarium-power; do
    [ -x "$R/usr/bin/$b" ] || { echo "airbase-rootfs: AirCake did not install $b" >&2; exit 1; }
done

ln -sfn /usr/bin/flarium-init "$R/sbin/init"
ln -sfn /usr/bin/flarium-init "$R/init"
ln -sfn /bin/airsh "$R/bin/sh"
ln -sfn /usr/bin/flarium-power "$R/sbin/poweroff"
ln -sfn /usr/bin/flarium-power "$R/sbin/reboot"
ln -sfn /usr/bin/flarium-power "$R/sbin/halt"

cat > "$R/etc/os-release" <<'EOF'
NAME="FlairiumOS"
ID=flairium
ID_LIKE=flairium
PRETTY_NAME="FlairiumOS AirBase"
VERSION_ID="0.2-airbase"
HOME_URL="https://github.com/OpenFiddles/FlairiumOS"
EOF
cat > "$R/etc/motd" <<'EOF'
FlairiumOS AirBase: EmberKen kernel, AirLibc runtime, Rust userland.
Built from scratch with AirBase, AirP and AirCake.
EOF
echo flairium > "$R/etc/hostname"
cat > "$R/etc/passwd" <<'EOF'
root:x:0:0:root:/root:/bin/airsh
EOF
cat > "$R/etc/group" <<'EOF'
root:x:0:
EOF
cat > "$R/etc/shadow" <<'EOF'
root:!:20000:0:99999:7:::
EOF
chmod 600 "$R/etc/shadow"
cat > "$R/etc/inittab" <<'EOF'
# FlairiumOS AirBase inittab for flarium-init (Rust PID 1)
ttyS0::respawn:/bin/sh
EOF
cp /etc/resolv.conf "$R/etc/resolv.conf" 2>/dev/null || true

echo "  Alpine traces in rootfs tree: $(grep -rIl -i 'alpine\|/lib/apk\|apk-tools' "$R" 2>/dev/null | wc -l) files"
echo "  /etc/apk present: $([ -e "$R/etc/apk" ] && echo yes || echo no), busybox present: $([ -e "$R/bin/busybox" ] && echo yes || echo no)"

if [ "${AIRBASE_SKIP_INITRD:-0}" = 1 ]; then
    echo "  initramfs image skipped (AIRBASE_SKIP_INITRD=1)"
else
    step "initramfs image"
    python3 scripts/make-airbase-cpio.py "$R" "$INITRD"
fi

step "EmberKen kernel"
if [ -n "${EMBERKEN_KERNEL:-}" ]; then
    install -m 0644 "$EMBERKEN_KERNEL" "$DIST/vmlinuz-ember"
elif [ ! -s "$DIST/vmlinuz-ember" ]; then
    scripts/fetch-emberken.sh --out "$OUT/emberken-rel"
    cp "$(find "$OUT/emberken-rel" -name 'vmlinuz-*' | head -1)" "$DIST/vmlinuz-ember"
fi
ls -la "$DIST/vmlinuz-ember" "$DIST/packages/flarium-userland-0.2.0.airp" || true
[ "${AIRBASE_SKIP_INITRD:-0}" = 1 ] || ls -la "$INITRD"
