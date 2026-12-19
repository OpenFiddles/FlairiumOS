#!/usr/bin/env bash
# Build and package the five FlairiumOS default apps as real .airp packages
# with AirP, plus the MIME defaults package.
#
#   scripts/package-flarium-apps.sh
#
# Result:
#   packages/local/files/flarium-{notes,store,settings,shot,archive}.airp
#   packages/local/files/flarium-apps-defaults.airp
#   packages/local/meta/<name>/package.json (local index metadata)
#   packages/local/checksums.txt (updated entries)
#
# The .airp files and metadata are committed, so an image build installs them
# with AirCake and needs no Rust build. Run this script after changing apps/.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

export PATH="$ROOT/cache/rust/cargo/bin:$HOME/.cargo/bin:/tmp/rust/cargo/bin:$PATH"
if [ -d "$ROOT/cache/rust/cargo" ]; then
    export CARGO_HOME="${CARGO_HOME:-$ROOT/cache/rust/cargo}"
    export RUSTUP_HOME="${RUSTUP_HOME:-$ROOT/cache/rust/rustup}"
fi

AIRP_BIN="${AIRP_BIN:-$ROOT/cache/airp/bin/airp}"
AIRCAKE_BIN="${AIRCAKE_BIN:-$ROOT/cache/aircake/bin/aircake}"
APPS=(flarium-notes flarium-store flarium-settings flarium-shot flarium-archive)
VERSION="0.2.0"
OUT_FILES="$ROOT/packages/local/files"
OUT_META="$ROOT/packages/local/meta"
STAGE="$ROOT/base/airp"
URL_BASE="http://127.0.0.1:18080"

if [ ! -x "$AIRP_BIN" ]; then
    if [ ! -d "$ROOT/cache/airp/src-repo" ]; then
        git clone --quiet https://github.com/OpenFiddles/AirP.git "$ROOT/cache/airp/src-repo"
    fi
    cargo build --quiet --release --manifest-path "$ROOT/cache/airp/src-repo/Cargo.toml"
    mkdir -p "$(dirname "$AIRP_BIN")"
    install -m 0755 "$ROOT/cache/airp/src-repo/target/release/airp" "$AIRP_BIN"
fi

BIN="${FLARIUM_APPS_OUT:-$ROOT/cache/flarium-apps/bin}"
need_build=0
for app in "${APPS[@]}" flarium-window-proof; do
    if [ ! -x "$BIN/$app" ]; then
        need_build=1
    elif [ -n "$(find "apps/$app/src" "apps/$app/Cargo.toml" -newer "$BIN/$app" 2>/dev/null | head -n 1)" ]; then
        need_build=1
    fi
done
if [ "$need_build" = 1 ]; then
    bash "$ROOT/scripts/build-flarium-apps.sh"
fi

# The system-wide and skel MIME defaults. Flair Notes handles text files and
# Flair Archive handles archives, and both desktop entries pass the clicked
# file with %f. PNG (and other images) stay in Gwenview: Flair Shot is a
# screenshot tool, not an image viewer. Firefox, Gwenview, Okular and Dolphin
# stay the defaults for what Flair does not replace yet.
write_mimeapps() {
    cat <<'EOF'
[Default Applications]
text/html=firefox.desktop
x-scheme-handler/http=firefox.desktop
x-scheme-handler/https=firefox.desktop
text/plain=flarium-notes.desktop
text/markdown=flarium-notes.desktop
text/csv=flarium-notes.desktop
application/x-shellscript=flarium-notes.desktop
image/png=org.kde.gwenview.desktop
image/jpeg=org.kde.gwenview.desktop
image/gif=org.kde.gwenview.desktop
image/webp=org.kde.gwenview.desktop
image/svg+xml=org.kde.gwenview.desktop
application/pdf=org.kde.okular.desktop
application/zip=flarium-archive.desktop
application/x-tar=flarium-archive.desktop
application/gzip=flarium-archive.desktop
application/x-xz=flarium-archive.desktop
application/x-7z-compressed=flarium-archive.desktop
application/x-bzip2=flarium-archive.desktop
application/x-compressed-tar=flarium-archive.desktop
inode/directory=org.kde.dolphin.desktop

[Added Associations]
text/plain=flarium-notes.desktop;
text/markdown=flarium-notes.desktop;
text/csv=flarium-notes.desktop;
application/x-shellscript=flarium-notes.desktop;
image/png=org.kde.gwenview.desktop;
application/zip=flarium-archive.desktop;
application/x-tar=flarium-archive.desktop;
application/gzip=flarium-archive.desktop;
application/x-xz=flarium-archive.desktop;
application/x-7z-compressed=flarium-archive.desktop;
application/x-bzip2=flarium-archive.desktop;
application/x-compressed-tar=flarium-archive.desktop;
EOF
}

# Write the metadata the local index (AirCake `index --root packages/local`)
# turns into an external-artifact entry with url, sha256 and size.
write_meta() {  # write_meta <staging-dir> <staged-airp> <out-airp-name>
    local staged="$1" airp="$2" name
    name=$(basename "$airp")
    local sha size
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

make_package() {  # make_package <staging-dir>
    local dir="$1" name airp
    name=$(basename "$dir")
    airp="packages/local/files/$name.airp"
    HOME="${HOME:-$ROOT/.build/tmp}" "$AIRP_BIN" make "$dir" --out "$ROOT/$airp"
    "$AIRP_BIN" verify "$ROOT/$airp"
    write_meta "$dir" "$airp" "$name.airp"
}

mkdir -p "$OUT_FILES" "$OUT_META"

declare -A DESCRIPTIONS=(
    [flarium-notes]="Flair Notes, the FlairiumOS notebook app"
    [flarium-store]="Flair Store, the FlairiumOS AirCake frontend"
    [flarium-settings]="Flair Settings, everyday FlairiumOS settings"
    [flarium-shot]="Flair Shot, the FlairiumOS screenshot tool"
    [flarium-archive]="Flair Archive, the FlairiumOS archive manager"
)

for app in "${APPS[@]}"; do
    dir="$STAGE/$app"
    rm -rf "$dir"
    mkdir -p "$dir/files/usr/local/bin" \
             "$dir/files/usr/local/share/flarium" \
             "$dir/files/usr/local/share/applications" \
             "$dir/files/usr/local/share/icons/hicolor/scalable/apps" \
             "$dir/files/usr/share/flarium" \
             "$dir/files/usr/share/applications" \
             "$dir/files/usr/share/icons/hicolor/scalable/apps"
    install -m 0755 "$BIN/$app" "$dir/files/usr/local/bin/$app"
    for share in usr/local/share usr/share; do
        install -m 0644 "apps/$app/qml/main.qml" "$dir/files/$share/flarium/$app.qml"
        install -m 0644 "apps/$app/share/$app.desktop" "$dir/files/$share/applications/$app.desktop"
        install -m 0644 "apps/$app/share/$app.svg" \
            "$dir/files/$share/icons/hicolor/scalable/apps/$app.svg"
    done
    install -m 0644 "apps/$app/share/$app.svg" "$dir/$app.svg"
    if [ "$app" = flarium-settings ]; then
        # Breeze Dark is a real choice in Flair Settings. The image does not
        # ship the breeze package, so the official BreezeDark.colors scheme
        # (KDE plasma/breeze, LGPL-2.0-or-later) ships with Flair Settings.
        mkdir -p "$dir/files/usr/share/color-schemes" "$dir/files/usr/local/share/color-schemes"
        install -m 0644 apps/flarium-settings/share/BreezeDark.colors \
            "$dir/files/usr/share/color-schemes/BreezeDark.colors"
        install -m 0644 apps/flarium-settings/share/BreezeDark.colors \
            "$dir/files/usr/local/share/color-schemes/BreezeDark.colors"
    fi
    requires='{}'
    if [ "$app" = flarium-archive ]; then
        # Flair Archive drives these engines. unzip, zip, 7zip, libstdc++ and
        # libgcc are in the public index; tar, gzip and xz are local .airp
        # packages under packages/local.
        requires='{
    "unzip": "",
    "zip": "",
    "7zip": "",
    "tar": "",
    "gzip": "",
    "xz": "",
    "libstdc++": "",
    "libgcc": ""
  }'
    fi
    cat > "$dir/package.json" <<EOF
{
  "format": 2,
  "name": "$app",
  "version": "$VERSION",
  "release": 1,
  "arch": ["x86_64"],
  "license": "MIT",
  "maintainer": "OpenFiddles",
  "homepage": "https://gitlab.com/openfiddles/flairiumos",
  "description": "${DESCRIPTIONS[$app]}",
  "icon": "$app.svg",
  "scope": "system",
  "requires": $requires,
  "conflicts": [],
  "provides": ["cmd:$app"]
}
EOF
    make_package "$dir"
done

# MIME defaults package: installed next to the apps, owns the system mimeapps
# file and the skel source the image build merges into /etc/skel.
dir="$STAGE/flarium-apps-defaults"
rm -rf "$dir"
mkdir -p "$dir/files/etc/xdg" "$dir/files/usr/local/share/flarium/defaults" \
         "$dir/files/usr/local/bin"
write_mimeapps > "$dir/files/etc/xdg/mimeapps.list"
write_mimeapps > "$dir/files/usr/local/share/flarium/defaults/mimeapps.list"
install -m 0755 "$ROOT/scripts/flarium-apps-check.sh" \
    "$dir/files/usr/local/bin/flarium-apps-check"
install -m 0755 "$ROOT/scripts/flarium-store-check.sh" \
    "$dir/files/usr/local/bin/flarium-store-check"
install -m 0755 "$BIN/flarium-window-proof" \
    "$dir/files/usr/local/bin/flarium-window-proof"
chmod 0644 "$dir/files/etc/xdg/mimeapps.list" \
           "$dir/files/usr/local/share/flarium/defaults/mimeapps.list"
cat > "$dir/package.json" <<EOF
{
  "format": 2,
  "name": "flarium-apps-defaults",
  "version": "$VERSION",
  "release": 1,
  "arch": ["x86_64"],
  "license": "MIT",
  "maintainer": "OpenFiddles",
  "homepage": "https://gitlab.com/openfiddles/flairiumos",
  "description": "Default handlers for Flair Notes and Flair Archive",
  "icon": "",
  "scope": "system",
  "requires": {
    "flarium-notes": "",
    "flarium-shot": "",
    "flarium-archive": ""
  },
  "conflicts": [],
  "provides": []
}
EOF
make_package "$dir"

# The Full desktop meta package without kate, ark and spectacle. The public
# desktop-plasma package still requires those three; setup, Desktop Mode and
# the installer use this local replacement, which pulls the Flair apps and
# their MIME defaults instead.
dir="$STAGE/desktop-plasma-flair"
rm -rf "$dir"
mkdir -p "$dir/files/usr/share/flarium"
cat > "$dir/files/usr/share/flarium/desktop-plasma-flair.txt" <<'EOF'
FlairiumOS Full desktop profile: KDE Plasma 6 and the Flair apps, without
kate, ark or spectacle. Installed from the local .airp index.
EOF
chmod 0644 "$dir/files/usr/share/flarium/desktop-plasma-flair.txt"
cat > "$dir/package.json" <<EOF
{
  "format": 2,
  "name": "desktop-plasma-flair",
  "version": "1.0.0",
  "release": 1,
  "arch": ["x86_64"],
  "license": "MIT",
  "maintainer": "OpenFiddles",
  "homepage": "https://gitlab.com/openfiddles/flairiumos",
  "description": "Full desktop profile: KDE Plasma 6 with the Flair apps instead of kate, ark and spectacle",
  "icon": "",
  "scope": "system",
  "requires": {
    "plasma-desktop": "",
    "plasma-workspace": "",
    "kwin": "",
    "plasma-integration": "",
    "plasma-nm": "",
    "plasma-pa": "",
    "konsole": "",
    "dolphin": "",
    "systemsettings": "",
    "kdialog": "",
    "firefox": "",
    "gwenview": "",
    "okular": "",
    "xdg-user-dirs": "",
    "flarium-kde-desktop": "",
    "flarium-notes": "",
    "flarium-store": "",
    "flarium-settings": "",
    "flarium-shot": "",
    "flarium-archive": "",
    "flarium-apps-defaults": "",
    "xdg-desktop-portal-kde": ""
  },
  "conflicts": [],
  "provides": []
}
EOF
make_package "$dir"

# Refresh checksum entries for the packages built here; every other entry stays.
python3 - "$OUT_FILES" "$ROOT/packages/local/checksums.txt" <<'PY'
import hashlib
import os
import sys

files_dir, checksum_path = sys.argv[1], sys.argv[2]
ours = {
    "flarium-notes.airp", "flarium-store.airp", "flarium-settings.airp",
    "flarium-shot.airp", "flarium-archive.airp", "flarium-apps-defaults.airp",
    "desktop-plasma-flair.airp",
}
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

echo "  packaged: ${#APPS[@]} Flair apps + flarium-apps-defaults + desktop-plasma-flair in packages/local"
