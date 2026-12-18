#!/usr/bin/env bash
# Build the OpenFiddles Rust userland tools from userland/ into
# cache/userland/bin, linked against AirLibc (not musl, not glibc).
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

AIRLIBC_REPO="https://github.com/OpenFiddles/AirLibc.git"
AIRLIBC_COMMIT="${AIRLIBC_COMMIT:-b756604e8cbd67bbdc3976ecfb17f9d3c3e6ed46}"
AIRLIBC_DIR="${AIRLIBC_DIR:-$ROOT/cache/airlibc}"

if ! command -v cargo >/dev/null 2>&1; then
    if [ -x "$HOME/.cargo/bin/cargo" ]; then
        export PATH="$HOME/.cargo/bin:$PATH"
    elif [ -x /tmp/rust/cargo/bin/cargo ]; then
        export PATH="/tmp/rust/cargo/bin:$PATH"
        export RUSTUP_HOME=${RUSTUP_HOME:-/tmp/rust/rustup}
        export CARGO_HOME=${CARGO_HOME:-/tmp/rust/cargo}
    fi
fi
if ! command -v cargo >/dev/null 2>&1; then
    echo "build-userland: FATAL: cargo not found." >&2
    exit 1
fi

echo "== AirLibc (Rust C runtime) =="
if [ "${AIRLIBC_LOCAL:-0}" != 1 ]; then
    if [ ! -f "$AIRLIBC_DIR/Cargo.toml" ]; then
        mkdir -p "$(dirname "$AIRLIBC_DIR")"
        git clone --quiet "$AIRLIBC_REPO" "$AIRLIBC_DIR"
    fi
    git -C "$AIRLIBC_DIR" fetch --quiet origin "$AIRLIBC_COMMIT" 2>/dev/null || true
    git -C "$AIRLIBC_DIR" checkout --quiet "$AIRLIBC_COMMIT"
fi
(cd "$AIRLIBC_DIR" && cargo run --quiet --release --bin airlibc-build)
if [ ! -f "$AIRLIBC_DIR/out/libairlibc.a" ] || [ ! -f "$AIRLIBC_DIR/out/crt1.o" ]; then
    echo "build-userland: FATAL: AirLibc did not build in $AIRLIBC_DIR" >&2
    exit 1
fi

chmod +x "$ROOT/scripts/airlibc-link.sh"
export AIRLIBC_DIR
export CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER="$ROOT/scripts/airlibc-link.sh"
export RUSTFLAGS="-C target-feature=+crt-static -C relocation-model=static -C panic=abort"

echo "== build Rust userland (linked against AirLibc) =="
cargo build --manifest-path userland/Cargo.toml --release --locked \
    --target x86_64-unknown-linux-gnu

mkdir -p cache/userland/bin
for b in flarium-init flarium-initrd flarium-useradd flarium-addgroup \
         flarium-passwd flarium-chpasswd flarium-auth flarium-su \
         flarium-dhcp flarium-ntpd flarium-power; do
    install -m 0755 "userland/target/x86_64-unknown-linux-gnu/release/$b" \
        "cache/userland/bin/$b"
done
echo "  built: $(find cache/userland/bin -maxdepth 1 -type f -name 'flarium-*' | wc -l) binaries in cache/userland/bin (AirLibc)"
