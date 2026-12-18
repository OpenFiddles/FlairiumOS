fetch-local-packages: FATAL: could not download $ASSET
  $BASE/$ASSET
The local packages are published as a GitHub Release asset on
OpenFiddles/FlairiumOS. Check that the release and the asset exist, or set
FLARIUM_LOCAL_PACKAGES_BASE_URL to a mirror with the same file.
EOF
    exit 1
fi
mv "$TMP" "$OUT"

expected=$(tr -d '[:space:]' < "$BUNDLE_SHA")
actual=$(sha256sum "$OUT" | awk '{print $1}')
if [ "$actual" != "$expected" ]; then
    echo "fetch-local-packages: FATAL: bundle SHA-256 mismatch" >&2
    echo "  expected $expected" >&2
    echo "  actual   $actual" >&2
    exit 1
fi
echo "fetch-local-packages: bundle SHA-256 ok ($actual)"

tar -xzf "$OUT" -C "$ROOT/packages/local" --no-same-owner files
if ! verify_all; then
    echo "fetch-local-packages: FATAL: unpacked packages failed checksum verification" >&2
    exit 1
fi
echo "fetch-local-packages: done"
