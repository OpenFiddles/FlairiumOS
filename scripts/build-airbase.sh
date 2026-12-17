#!/usr/bin/env bash
# Build the Alpine-free AirBase boot stage: EmberKen + AirLibc + Rust airbase.
#
# Produces a root filesystem from scratch (no Alpine minirootfs, no apk, no
# BusyBox, no musl) and packs it as an initramfs for a real QEMU boot:
#
#   base/airbase/airbase-rootfs/           staged root tree
#   dist/flarium-airbase-initramfs.cpio.gz
#   dist/vmlinuz-ember                     (EmberKen, fetched pinned)
#
# Contents:
#   /sbin/airinit, /bin/airsh     Rust no_std PID 1 + shell (airbase/)
#   /usr/bin/airhello             C program compiled against AirLibc
#   /usr/lib/airlibc/             AirLibc static library + crt1.o
#   /usr/include/                 AirLibc headers
#   /etc/os-release, motd, ...    our own base config, no Alpine branding
#
# Environment:
#   AIRLIBC_DIR       path to a local AirLibc checkout (default: cache/airlibc;
#                     cloned from GitHub at AIRLIBC_COMMIT if missing)
#   AIRLIBC_COMMIT    AirLibc commit to fetch (default below)
#   EMBERKEN_KERNEL   use this vmlinuz instead of fetching the pinned release
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

AIRLIBC_REPO="https://github.com/OpenFiddles/AirLibc.git"
AIRLIBC_COMMIT="${AIRLIBC_COMMIT:-574f3adc3901671085934e137591e7fff1645246}"
AIRLIBC_DIR="${AIRLIBC_DIR:-$ROOT/cache/airlibc}"
OUT="$ROOT/base/airbase"
INITRD="$ROOT/dist/flarium-airbase-initramfs.cpio.gz"
R="$OUT/airbase-rootfs"

export PATH="$HOME/.cargo/bin:$PATH"
if ! command -v cargo >/dev/null 2>&1; then
    echo "build-airbase: FATAL: cargo not found" >&2
    exit 1
fi

step() { printf '\n== %s ==\n' "$*"; }

step "AirLibc (Rust libc replacement)"
if [ ! -f "$AIRLIBC_DIR/Cargo.toml" ]; then
    mkdir -p "$(dirname "$AIRLIBC_DIR")"
    git clone --quiet "$AIRLIBC_REPO" "$AIRLIBC_DIR"
fi
git -C "$AIRLIBC_DIR" fetch --quiet origin "$AIRLIBC_COMMIT" 2>/dev/null || true
git -C "$AIRLIBC_DIR" checkout --quiet "$AIRLIBC_COMMIT" 2>/dev/null || true
(cd "$AIRLIBC_DIR" && cargo run --quiet --release --bin airlibc-build)
ls -la "$AIRLIBC_DIR/out/libairlibc.a" "$AIRLIBC_DIR/out/crt1.o"

step "AirBase Rust no_std init + shell (no libc, no C)"
RUSTFLAGS="-C link-arg=-nostdlib -C link-arg=-static -C link-arg=-no-pie" \
    cargo build --manifest-path airbase/Cargo.toml --release --quiet
file airbase/target/release/airinit airbase/target/release/airsh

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
    else
        printf("airhello: %s\n", hello);
    int n = 0;
    for (int i = 1; i <= 10; i++) n += i * i;
    printf("airhello: sum of squares 1..10 = %d, strlen=%d, malloc-free ok\n",
           n, (int)strlen(hello));
    free(hello);
    return 0;
}
CEOF
gcc -nostdlib -static -no-pie -fno-stack-protector -fno-builtin -O2 \
    -I "$AIRLIBC_DIR/out/include" \
    "$OUT/airbase-gen/airhello.c" \
    "$AIRLIBC_DIR/out/crt1.o" "$AIRLIBC_DIR/out/libairlibc.a" \
    "$(gcc -print-libgcc-file-name)" \
    -o "$OUT/airbase-gen/airhello"
file "$OUT/airbase-gen/airhello"

step "root filesystem from scratch"
rm -rf "$R"
mkdir -p "$R"/{bin,sbin,etc,proc,sys,dev,tmp,run,root,var,usr/bin,usr/sbin,usr/lib/airlibc,usr/include}
install -m 0755 airbase/target/release/airinit "$R/sbin/airinit"
install -m 0755 airbase/target/release/airsh "$R/bin/airsh"
install -m 0755 "$OUT/airbase-gen/airhello" "$R/usr/bin/airhello"
install -m 0644 "$AIRLIBC_DIR/out/libairlibc.a" "$R/usr/lib/airlibc/libairlibc.a"
install -m 0644 "$AIRLIBC_DIR/out/crt1.o" "$R/usr/lib/airlibc/crt1.o"
cp -R "$AIRLIBC_DIR/out/include/." "$R/usr/include/"
ln -sfn /sbin/airinit "$R/init"
ln -sfn /bin/airsh "$R/bin/sh"

cat > "$R/etc/os-release" <<'EOF'
NAME="FlairiumOS"
ID=flairium
ID_LIKE=flairium
PRETTY_NAME="FlairiumOS AirBase"
VERSION_ID="0.1-airbase"
HOME_URL="https://github.com/OpenFiddles/FlairiumOS"
EOF
cat > "$R/etc/motd" <<'EOF'
FlairiumOS AirBase: EmberKen kernel, AirLibc runtime, Rust no_std init/shell.
Built from scratch. Try: help, uname, ls /, cat /etc/os-release, airhello.
EOF
echo "flairium" > "$R/etc/hostname"
cat > "$R/etc/passwd" <<'EOF'
root:x:0:0:root:/root:/bin/airsh
EOF
cat > "$R/etc/group" <<'EOF'
root:x:0:
EOF

echo "  staged files:"
(cd "$R" && find . -type f -o -type l | sort | sed 's/^/    /' | head -20)
echo "    ... total entries: $(cd "$R" && find . | wc -l)"
echo "  Alpine traces in rootfs tree: $(grep -rIl -i 'alpine\|/lib/apk\|apk-tools' "$R" 2>/dev/null | wc -l) files"

step "initramfs cpio.gz (newc)"
mkdir -p "$ROOT/dist"
python3 scripts/make-airbase-cpio.py "$R" "$INITRD"
ls -la "$INITRD"

step "EmberKen kernel"
if [ -n "${EMBERKEN_KERNEL:-}" ]; then
    install -m 0644 "$EMBERKEN_KERNEL" "$ROOT/dist/vmlinuz-ember"
elif [ ! -s "$ROOT/dist/vmlinuz-ember" ]; then
    scripts/fetch-emberken.sh --out "$OUT/emberken-rel"
    cp "$(find "$OUT/emberken-rel" -name 'vmlinuz-*' | head -1)" "$ROOT/dist/vmlinuz-ember"
fi
ls -la "$ROOT/dist/vmlinuz-ember"
echo
echo "AirBase boot stage ready:"
echo "  kernel:    $ROOT/dist/vmlinuz-ember"
echo "  initramfs: $INITRD"
