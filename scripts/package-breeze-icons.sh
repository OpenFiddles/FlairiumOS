#!/usr/bin/env bash
# Build the Breeze icon theme as local .airp packages, split by context.
#
#   scripts/package-breeze-icons.sh
#
# Source: Alpine v3.22 community breeze-icons 6.13.0-r0, pinned by SHA-256.
# The upstream theme has 16,446 entries in /usr/share/icons/breeze (7,947
# regular files and 8,499 symlinks), over AirCake's 10,000-entry unpack limit.
# Each context becomes its own system-scope package:
#
#   breeze-icons-{actions,animations,applets,apps,categories,devices,
#                 emblems,emotes,mimetypes,places,preferences,status}
#
# breeze-icons is the meta package: it requires libkf6breezeicons and every
# context package, and ships the theme's index.theme and breeze-icons.rcc.
# breeze-dark is not shipped: Flarium inherits breeze, not breeze-dark, and
# the KDE layer keeps its own Plasma icon look.
#
# Result:
#   packages/local/files/breeze-icons*.airp
#   packages/local/meta/breeze-icons*/package.json
#   packages/local/files/xfce4.airp (meta now requires breeze-icons)
#   packages/local/checksums.txt (updated entries)
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

export PATH="$ROOT/cache/rust/cargo/bin:$HOME/.cargo/bin:/tmp/rust/cargo/bin:$PATH"
if [ -d "$ROOT/cache/rust/cargo" ]; then
    export CARGO_HOME="${CARGO_HOME:-$ROOT/cache/rust/cargo}"
    export RUSTUP_HOME="${RUSTUP_HOME:-$ROOT/cache/rust/rustup}"
fi

AIRP_BIN="${AIRP_BIN:-$ROOT/cache/airp/bin/airp}"
OUT_FILES="$ROOT/packages/local/files"
OUT_META="$ROOT/packages/local/meta"
STAGE="$ROOT/base/airp"
URL_BASE="http://127.0.0.1:18080"
VERSION="6.13.0"
APK_FILE="breeze-icons-6.13.0-r0.apk"
APK_URL="https://dl-cdn.alpinelinux.org/alpine/v3.22/community/x86_64/$APK_FILE"
APK_SHA="d8c76dfa5bf2334b9e31b348a096baa709175712d90c2e474406d20b696b2970"
CONTEXTS="actions animations applets apps categories devices emblems emotes mimetypes places preferences status"

if [ ! -x "$AIRP_BIN" ]; then
    echo "package-breeze-icons: missing $AIRP_BIN" >&2
    exit 1
fi

mkdir -p "$ROOT/cache/breeze-icons"
APK="$ROOT/cache/breeze-icons/$APK_FILE"
if [ ! -s "$APK" ]; then
    echo "package-breeze-icons: downloading $APK_URL"
    curl -fLsS --retry 3 -o "$APK.part" "$APK_URL"
    mv "$APK.part" "$APK"
fi
actual=$(sha256sum "$APK" | awk '{print $1}')
if [ "$actual" != "$APK_SHA" ]; then
    echo "package-breeze-icons: FATAL: $APK SHA-256 mismatch" >&2
    echo "  expected $APK_SHA" >&2
    echo "  actual   $actual" >&2
    exit 1
fi

SRC="$ROOT/.build/breeze-icons"
rm -rf "$SRC"
mkdir -p "$SRC"
tar --warning=no-unknown-keyword -xzf "$APK" -C "$SRC" --no-same-owner
THEME="$SRC/usr/share/icons/breeze"
[ -f "$THEME/index.theme" ] || {
    echo "package-breeze-icons: FATAL: $THEME/index.theme missing" >&2
    exit 1
}

write_meta() {  # write_meta <staging-dir> <airp-name>
    local staged="$1" name="$2" airp="packages/local/files/$2" sha size
    sha=$(sha256sum "$ROOT/$airp" | awk '{print $1}')
    size=$(stat -c %s "$ROOT/$airp")
    mkdir -p "$OUT_META/$(basename "$staged")"
    python3 - "$staged/package.json" "$OUT_META/$(basename "$staged")/package.json" \
        "$URL_BASE/$name" "$sha" "$size" <<'PY'
import json
import sys

src, dst, url, sha, size = sys.argv[1:6]
with open(src, encoding="utf-8") as handle:
    meta = json.load(handle)
meta.pop("sha256", None)
meta["url"] = url
meta["sha256"] = sha
meta["size"] = int(size)
with open(dst, "w", encoding="utf-8") as handle:
    json.dump(meta, handle, indent=2, sort_keys=True)
    handle.write("\n")
PY
}

make_package() {  # make_package <staging-dir> <airp-name>
    local dir="$1" name="$2" airp="packages/local/files/$2"
    HOME="${HOME:-$ROOT/.build/tmp}" "$AIRP_BIN" make "$dir" --out "$ROOT/$airp"
    "$AIRP_BIN" verify "$ROOT/$airp"
    write_meta "$dir" "$name"
}

mkdir -p "$OUT_FILES" "$OUT_META" "$STAGE"

for ctx in $CONTEXTS; do
    dir="$STAGE/breeze-icons-$ctx"
    rm -rf "$dir"
    mkdir -p "$dir/files/usr/share/icons/breeze"
    cp -a "$THEME/$ctx" "$dir/files/usr/share/icons/breeze/$ctx"
    # .airp payloads carry files and symlinks, not empty directories. Keep the
    # upstream empty 24/ folders with a real marker file so the 24@2x/24@3x
    # symlinks in animations and emotes resolve to a directory.
    while IFS= read -r empty; do
        [ -n "$empty" ] && printf 'Breeze icon directory marker\n' > "$empty/.keep"
    done < <(find "$dir/files" -type d -empty)
    cat > "$dir/package.json" <<EOF
{
  "format": 2,
  "name": "breeze-icons-$ctx",
  "version": "$VERSION",
  "release": 1,
  "arch": ["x86_64"],
  "license": "LGPL-3.0-or-later",
  "maintainer": "OpenFiddles",
  "homepage": "https://invent.kde.org/frameworks/breeze-icons",
  "description": "Breeze icon theme $VERSION - $ctx context icons",
  "icon": "",
  "scope": "system",
  "requires": {},
  "conflicts": [],
  "provides": []
}
EOF
    make_package "$dir" "breeze-icons-$ctx.airp"
done

# Meta package: requires the icon library and every context package, and owns
# the theme's index.theme and compiled resource bundle.
dir="$STAGE/breeze-icons"
rm -rf "$dir"
mkdir -p "$dir/files/usr/share/icons/breeze"
install -m 0644 "$THEME/index.theme" "$dir/files/usr/share/icons/breeze/index.theme"
install -m 0644 "$THEME/breeze-icons.rcc" "$dir/files/usr/share/icons/breeze/breeze-icons.rcc"
python3 - "$dir/package.json" "$CONTEXTS" "$VERSION" <<'PYMETA'
import json
import sys

path, contexts, version = sys.argv[1], sys.argv[2].split(), sys.argv[3]
requires = {"libkf6breezeicons": ""}
for ctx in contexts:
    requires[f"breeze-icons-{ctx}"] = ""
meta = {
    "format": 2,
    "name": "breeze-icons",
    "version": version,
    "release": 2,
    "arch": ["x86_64"],
    "license": "LGPL-3.0-or-later",
    "maintainer": "OpenFiddles",
    "homepage": "https://invent.kde.org/frameworks/breeze-icons",
    "description": f"Breeze icon theme {version} (meta package: index.theme, breeze-icons.rcc and all context packages)",
    "icon": "",
    "scope": "system",
    "requires": requires,
    "conflicts": [],
    "provides": [],
}
with open(path, "w", encoding="utf-8") as handle:
    json.dump(meta, handle, indent=2)
    handle.write("\n")
PYMETA
make_package "$dir" "breeze-icons.airp"

# The Light meta package installs the icon theme, so every Light install and
# image carries Breeze without changing any profile package list.
dir="$STAGE/xfce4"
rm -rf "$dir"
mkdir -p "$dir/files"
python3 - "$OUT_FILES/xfce4.airp" "$dir" <<'PY'
import json
import os
import stat
import sys
import zipfile

archive, dest = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(archive) as zf:
    for info in zf.infolist():
        if not info.filename.startswith("files/") or info.filename.endswith("/"):
            continue
        rel = info.filename[len("files/"):]
        out = os.path.join(dest, "files", rel)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "wb") as handle:
            handle.write(zf.read(info))
        mode = (info.external_attr >> 16) & 0o777
        os.chmod(out, mode or 0o644)
with open("packages/local/meta/xfce4/package.json", encoding="utf-8") as handle:
    meta = json.load(handle)
for key in ("url", "sha256", "size"):
    meta.pop(key, None)
meta["release"] = 2
meta.setdefault("requires", {})["breeze-icons"] = ""
with open(os.path.join(dest, "package.json"), "w", encoding="utf-8") as handle:
    json.dump(meta, handle, indent=2, sort_keys=True)
    handle.write("\n")
PY
make_package "$dir" "xfce4.airp"

python3 - "$OUT_FILES" "$ROOT/packages/local/checksums.txt" <<'PY'
import hashlib
import os
import sys

files_dir, checksum_path = sys.argv[1], sys.argv[2]
ours = {
    "breeze-icons.airp",
    "xfce4.airp",
}
for ctx in "actions animations applets apps categories devices emblems emotes mimetypes places preferences status".split():
    ours.add(f"breeze-icons-{ctx}.airp")
entries = {}
with open(checksum_path, encoding="utf-8") as handle:
    for line in handle:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        digest, name = line.split(None, 1)
        name = name.lstrip("*")
        if name not in ours:
            entries[name] = digest
for name in sorted(ours):
    path = os.path.join(files_dir, name)
    with open(path, "rb") as handle:
        entries[name] = hashlib.sha256(handle.read()).hexdigest()
with open(checksum_path, "w", encoding="utf-8") as handle:
    for name in sorted(entries):
        handle.write(f"{entries[name]}  {name}\n")
PY

echo "  packaged: 12 breeze-icons context packages + breeze-icons meta; xfce4 requires breeze-icons"
