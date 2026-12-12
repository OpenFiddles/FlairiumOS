#!/usr/bin/env bash
# Flarium host toolchain setup. Idempotent: safe to re-run any time.
#
# The sandbox runs with "no new privileges", so there is no sudo and no
# apt-get. Everything QEMU needs is unpacked into ./toolchain instead, and
# noVNC/websockify are fetched/vendored. Re-run this after a workspace
# restore: installed system packages and venvs do not survive archiving.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

PREFIX="$ROOT/toolchain/qemu"
DEBCACHE="$ROOT/cache/debs"
NOVNC_DIR="$ROOT/third_party/novnc"
NOVNC_VER="v1.6.0"
VENV="$ROOT/.venv"

mkdir -p "$DEBCACHE" third_party run .build

echo "== [1/4] QEMU into $PREFIX =="
if [ -x "$PREFIX/usr/bin/qemu-system-x86_64" ] && [ -f "$PREFIX/usr/share/qemu/bios-256k.bin" ]; then
    echo "   already unpacked"
else
    # seabios supplies bios-256k.bin, which QEMU needs before it can start any
    # machine and which the qemu packages only recommend, not require.
    python3 scripts/fetch-debs.py \
        --prefix "$PREFIX" --cache "$DEBCACHE" \
        qemu-system-x86 qemu-system-data seabios ipxe-qemu
fi

# Wrapper: points QEMU at the prefix's libraries and its BIOS/data dir.
mkdir -p toolchain/bin
cat > toolchain/bin/qemu-system-x86_64 <<WRAP
#!/bin/sh
P="$PREFIX"
export LD_LIBRARY_PATH="\$P/usr/lib/x86_64-linux-gnu:\$P/usr/lib:\$P/lib/x86_64-linux-gnu\${LD_LIBRARY_PATH:+:\$LD_LIBRARY_PATH}"
exec "\$P/usr/bin/qemu-system-x86_64" -L "\$P/usr/share/qemu" "\$@"
WRAP
chmod +x toolchain/bin/qemu-system-x86_64

# SeaBIOS and iPXE are separate packages that QEMU normally finds through
# compiled-in system paths. Without root we cannot put them there, so link the
# firmware into the prefix's own data dir and point -L at it.
for fwdir in "$PREFIX/usr/share/seabios" "$PREFIX/usr/lib/ipxe/qemu"; do
    [ -d "$fwdir" ] || continue
    for f in "$fwdir"/*; do
        [ -f "$f" ] && ln -sf "$f" "$PREFIX/usr/share/qemu/$(basename "$f")"
    done
done
if [ -f "$PREFIX/usr/share/qemu/bios-256k.bin" ]; then
    echo "   firmware present (bios-256k.bin)"
else
    echo "FATAL: bios-256k.bin still missing" >&2
    exit 1
fi

if ! toolchain/bin/qemu-system-x86_64 --version >/dev/null 2>&1; then
    echo "FATAL: qemu wrapper cannot run. Missing libraries:" >&2
    LD_LIBRARY_PATH="$PREFIX/usr/lib/x86_64-linux-gnu:$PREFIX/usr/lib" \
        ldd "$PREFIX/usr/bin/qemu-system-x86_64" 2>&1 | grep 'not found' >&2 || true
    exit 1
fi
toolchain/bin/qemu-system-x86_64 --version | head -1

echo "== [2/4] noVNC $NOVNC_VER =="
if [ -f "$NOVNC_DIR/vnc.html" ]; then
    echo "   already vendored"
else
    mkdir -p third_party
    curl -fsSL --retry 3 -o third_party/novnc.tar.gz \
        "https://github.com/novnc/noVNC/archive/refs/tags/${NOVNC_VER}.tar.gz"
    rm -rf third_party/novnc
    mkdir -p third_party/novnc
    tar -xzf third_party/novnc.tar.gz -C third_party/novnc --strip-components=1
    rm -f third_party/novnc.tar.gz
    [ -f "$NOVNC_DIR/vnc.html" ] || { echo "FATAL: noVNC layout unexpected" >&2; exit 1; }
fi
# Landing page: the preview panel points at the server root, so make / land
# straight in the live console instead of noVNC's file listing.
cat > "$NOVNC_DIR/index.html" <<'HTML'
<!DOCTYPE html>
<meta charset="utf-8">
<title>Flarium</title>
<meta http-equiv="refresh" content="0; url=vnc.html?autoconnect=1&resize=scale&path=websockify">
<style>
  html,body{height:100%;margin:0;background:#0f2b3d;color:#f2762e;
    font:14px/1.6 ui-monospace,SFMono-Regular,Menlo,monospace;
    display:flex;align-items:center;justify-content:center}
</style>
<p>Flarium is booting&hellip; <a style="color:#ffb27a" href="vnc.html?autoconnect=1&resize=scale&path=websockify">open the console</a></p>
HTML
echo "   $NOVNC_DIR/vnc.html"

echo "== [3/4] websockify (venv) =="
if [ -x "$VENV/bin/websockify" ]; then
    echo "   already present"
else
    python3 -m venv "$VENV"
    "$VENV/bin/pip" install --quiet --disable-pip-version-check websockify
fi
"$VENV/bin/websockify" --help >/dev/null 2>&1 && echo "   websockify OK"

echo "== [4/4] readiness =="
printf '   kvm:        %s\n' "$([ -r /dev/kvm ] && echo yes || echo 'no (TCG fallback)')"
printf '   port 3000:  %s\n' "$(ss -ltn 2>/dev/null | grep -q ':3000 ' && echo BUSY || echo free)"
echo "== host toolchain ready =="
