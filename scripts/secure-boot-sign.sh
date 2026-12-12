#!/usr/bin/env bash
# Sign EFI binaries / the EmberKen kernel with the FlairiumOS MOK.
#
#   scripts/secure-boot-sign.sh KEY CERT_PEM FILE...
#
# Each FILE is signed in place (via a temp file in the same directory, so a
# failed sign never leaves a truncated binary) and verified with sbverify.
# Needs sbsigntool (Debian/Ubuntu: apt install sbsigntool). See
# docs/secure-boot.md.
set -euo pipefail

[ $# -ge 3 ] || { echo "usage: $0 KEY CERT_PEM FILE..." >&2; exit 1; }
KEY="$1"; CERT="$2"; shift 2
[ -s "$KEY" ]  || { echo "secure-boot-sign: key $KEY missing" >&2; exit 1; }
[ -s "$CERT" ] || { echo "secure-boot-sign: cert $CERT missing" >&2; exit 1; }
command -v sbsign >/dev/null || {
    echo "secure-boot-sign: sbsign not found (apt install sbsigntool)" >&2; exit 1; }
command -v sbverify >/dev/null || {
    echo "secure-boot-sign: sbverify not found (apt install sbsigntool)" >&2; exit 1; }

for f in "$@"; do
    [ -s "$f" ] || { echo "secure-boot-sign: $f missing" >&2; exit 1; }
    tmp="$f.signed.$$"
    sbsign --key "$KEY" --cert "$CERT" --output "$tmp" "$f" >/dev/null
    sbverify --cert "$CERT" "$tmp" >/dev/null
    chmod --reference="$f" "$tmp" 2>/dev/null || chmod 644 "$tmp"
    mv "$tmp" "$f"
    echo "  signed+verified: $f"
done
