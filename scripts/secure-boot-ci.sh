#!/usr/bin/env bash
# CI Secure Boot setup: turn Actions secrets into signing files, or no-op.
#
# Reads FLARIUM_MOK_KEY_B64 / FLARIUM_MOK_CERT_B64 from the environment
# (wired from GitHub Actions secrets in build-image.yml; placeholders --
# unset secrets mean an unsigned build, which is the documented fallback).
# When both are present, decodes them into $RUNNER_TEMP (mode 600), finds
# the distro shim + MokManager, and exports FLARIUM_SB_* paths for
# scripts/disk-image.sh via $GITHUB_ENV. Key material never touches the
# checkout and is never printed. See docs/secure-boot.md.
set -euo pipefail

if [ -z "${FLARIUM_MOK_KEY_B64:-}" ] || [ -z "${FLARIUM_MOK_CERT_B64:-}" ]; then
    echo "Secure Boot: no MOK secrets configured -- building UNSIGNED image (fallback)."
    echo "  To sign: add FLARIUM_MOK_KEY_B64 / FLARIUM_MOK_CERT_B64 Actions secrets"
    echo "  (scripts/secure-boot-make-key.sh, docs/secure-boot.md)."
    exit 0
fi

DEST="${RUNNER_TEMP:-/tmp}/flarium-sb"
mkdir -p "$DEST"
chmod 700 "$DEST"
printf '%s' "$FLARIUM_MOK_KEY_B64"  | base64 -d > "$DEST/flarium-mok.key"
printf '%s' "$FLARIUM_MOK_CERT_B64" | base64 -d > "$DEST/flarium-mok.pem"
chmod 600 "$DEST/flarium-mok.key"
chmod 644 "$DEST/flarium-mok.pem"
openssl x509 -in "$DEST/flarium-mok.pem" -outform DER -out "$DEST/flarium-mok.cer"

# Interim shim: the distro's Microsoft-signed shim + MokManager. Its embedded
# vendor cert is the distro's; our Flybuc is trusted via the enrolled MOK
# (docs/secure-boot.md option A). Our own shim is the shim-review path.
SHIM=""; MM=""
for p in /usr/lib/shim/shimx64.efi.signed.latest /usr/lib/shim/shimx64.efi.signed \
         /usr/lib/shim/shimx64.efi; do
    [ -s "$p" ] && { SHIM="$p"; break; }
done
for p in /usr/lib/shim/mmx64.efi /usr/lib/shim/mmx64.efi.signed; do
    [ -s "$p" ] && { MM="$p"; break; }
done
[ -n "$SHIM" ] || { echo "secure-boot-ci: no shimx64.efi found (apt install shim-signed)" >&2; exit 1; }
[ -n "$MM" ]   || { echo "secure-boot-ci: no mmx64.efi found (apt install shim-signed)" >&2; exit 1; }
command -v sbsign >/dev/null || { echo "secure-boot-ci: sbsign missing (apt install sbsigntool)" >&2; exit 1; }

if [ -n "${GITHUB_ENV:-}" ]; then
    {
        echo "FLARIUM_SB_SHIM=$SHIM"
        echo "FLARIUM_SB_MM=$MM"
        echo "FLARIUM_SB_KEY=$DEST/flarium-mok.key"
        echo "FLARIUM_SB_CERT=$DEST/flarium-mok.pem"
        echo "FLARIUM_SB_CERT_DER=$DEST/flarium-mok.cer"
    } >> "$GITHUB_ENV"
fi
echo "Secure Boot: signing enabled (shim=$SHIM, MOK cert decoded to runner temp)."
