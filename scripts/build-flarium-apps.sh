#!/usr/bin/env bash
# Build the five FlairiumOS default apps from apps/ as static musl binaries.
# Std-only Rust: no crates.io download, no C.
#
#   scripts/build-flarium-apps.sh
#
# Result: cache/flarium-apps/bin/flarium-{notes,store,settings,shot,archive}
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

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
    echo "build-flarium-apps: FATAL: cargo not found. Install Rust and run: rustup target add x86_64-unknown-linux-musl" >&2
    exit 1
fi

TARGET="${FLARIUM_APPS_TARGET:-x86_64-unknown-linux-musl}"
if command -v rustup >/dev/null 2>&1; then
    if ! rustup target list --installed 2>/dev/null | grep -qx "$TARGET"; then
        echo "build-flarium-apps: FATAL: Rust target $TARGET is not installed." >&2
        echo "  run: rustup target add $TARGET" >&2
        exit 1
    fi
fi

APPS=(flarium-notes flarium-store flarium-settings flarium-shot flarium-archive)
OUT="${FLARIUM_APPS_OUT:-$ROOT/cache/flarium-apps/bin}"
mkdir -p "$OUT"

for app in "${APPS[@]}"; do
    src="apps/$app"
    [ -f "$src/Cargo.toml" ] || { echo "build-flarium-apps: FATAL: missing $src/Cargo.toml" >&2; exit 1; }
    echo "  cargo build $app ($TARGET, std-only musl)"
    CARGO_TARGET_DIR="$ROOT/apps/$app/target" \
        cargo build --manifest-path "$src/Cargo.toml" --release --offline --target "$TARGET"
    binary="$ROOT/apps/$app/target/$TARGET/release/$app"
    [ -x "$binary" ] || { echo "build-flarium-apps: FATAL: $binary was not built" >&2; exit 1; }
    install -m 0755 "$binary" "$OUT/$app"
done
echo "  built: ${#APPS[@]} Flair apps in cache/flarium-apps/bin (musl, std-only)"
