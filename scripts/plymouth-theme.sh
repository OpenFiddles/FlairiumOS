#!/usr/bin/env bash
# Put the Flarium Plymouth theme into a staged root filesystem.
#
#   scripts/plymouth-theme.sh base/kde-rootfs
#
# scripts/kde-boot.sh and scripts/disk-image.sh both call this, so the QEMU
# boot and the USB stick show the same splash.
#
# The theme files come from rootfs-kde/plymouth-themes/flarium. Its background
# is not a file in the repository: it is rendered here from the Flarium
# wallpaper SVG by scripts/boot-theme.py, the same render the GRUB menu uses, so
# the splash and the desktop cannot drift apart and the SVG stays the one
# source of the picture.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

R=${1:-}
if [ -z "$R" ]; then
    echo "usage: $0 <rootfs>" >&2
    exit 2
fi
[ -d "$R/etc" ] || { echo "plymouth-theme: $R is not a root filesystem" >&2; exit 1; }

SRC="$ROOT/rootfs-kde/plymouth-themes/flarium"
# The wallpaper comes from the installed flarium-kde-theme AirCake package.
SVG="$R/usr/local/share/wallpapers/Flarium/contents/images/flarium-wallpaper.svg"
DST="$R/usr/share/plymouth/themes/flarium"

[ -r "$SRC/flarium.plymouth" ] || {
    echo "plymouth-theme: $SRC/flarium.plymouth is missing" >&2
    exit 1
}
[ -r "$SRC/flarium.script" ] || {
    echo "plymouth-theme: $SRC/flarium.script is missing" >&2
    exit 1
}
[ -r "$SVG" ] || {
    echo "plymouth-theme: $SVG is missing (install flarium-kde-desktop first)" >&2
    exit 1
}

rm -rf "$DST"
mkdir -p "$(dirname "$DST")"
cp -a "$SRC" "$DST"

# 1920x1080 gives the theme a sharp picture on a landscape panel; the script
# scales it to cover the screen, so a portrait boot crops the sides and keeps
# the wallpaper's circle round.
python3 "$ROOT/scripts/boot-theme.py" --svg "$SVG" --out "$DST/background.png" \
    --width 1920 --height 1080 >/dev/null
if [ ! -s "$DST/background.png" ]; then
    echo "plymouth-theme: the background render is empty, so the splash would" >&2
    echo "  have no picture; check python3 and $SVG" >&2
    exit 1
fi

echo "  boot splash: theme flarium, $(stat -c%s "$DST/background.png") byte background from the Flarium wallpaper"
