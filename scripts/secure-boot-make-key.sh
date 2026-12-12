#!/usr/bin/env bash
# Generate the FlairiumOS MOK (Machine Owner Key) keypair for Secure Boot.
#
#   scripts/secure-boot-make-key.sh [output-dir]   (default: ~/.flarium-mok)
#
# Writes flarium-mok.key (PRIVATE), flarium-mok.pem (cert), flarium-mok.cer
# (DER cert, the file MokManager enrolls). The private key must never enter
# git: it is gitignored, and CI receives it only as an Actions secret
# (base64). See docs/secure-boot.md. Refuses to overwrite an existing key --
# rotating a key is a deliberate act, not an accident.
set -euo pipefail

DIR="${1:-$HOME/.flarium-mok}"
mkdir -p "$DIR"
chmod 700 "$DIR"

for f in flarium-mok.key flarium-mok.pem flarium-mok.cer; do
    if [ -e "$DIR/$f" ]; then
        echo "secure-boot-make-key: $DIR/$f already exists; refusing to overwrite." >&2
        echo "  To rotate, move the old key aside first (docs/secure-boot.md)." >&2
        exit 1
    fi
done

command -v openssl >/dev/null || { echo "secure-boot-make-key: openssl not found" >&2; exit 1; }

openssl req -newkey rsa:2048 -nodes -keyout "$DIR/flarium-mok.key" \
    -new -x509 -sha256 -days 3650 \
    -subj "/CN=FlairiumOS Secure Boot MOK/O=OpenFiddles/" \
    -out "$DIR/flarium-mok.pem" 2>/dev/null
openssl x509 -in "$DIR/flarium-mok.pem" -outform DER -out "$DIR/flarium-mok.cer"
chmod 600 "$DIR/flarium-mok.key"
chmod 644 "$DIR/flarium-mok.pem" "$DIR/flarium-mok.cer"

echo "MOK keypair in $DIR:"
openssl x509 -in "$DIR/flarium-mok.pem" -noout -subject -fingerprint -sha256
echo
echo "Next: store flarium-mok.key in a password manager, and add CI secrets"
echo "  FLARIUM_MOK_KEY_B64   = base64 -w0 $DIR/flarium-mok.key"
echo "  FLARIUM_MOK_CERT_B64  = base64 -w0 $DIR/flarium-mok.pem"
echo "Never commit the private key. Public cert (.cer) ships on the ESP."
