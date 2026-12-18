#!/usr/bin/env bash
# Install the Flairium KDE packages into a staged root filesystem with AirCake.
#
#   scripts/kde-packages.sh <rootfs> [package...]
#
# The KDE desktop, apps, theme, motion, about and Mobile shell live in the
# public GitHub package repository github:OpenFiddles/Flairium-KDE, not in this
# repo. This script seeds AirCake and its package sources into the rootfs, then
# runs AirCake inside a user namespace chroot so the ownership database records
# the guest paths (/usr/local/...) and not the build host paths.
#
# Default packages: flarium-kde-desktop (the Full/Plasma layer, pulling
# flarium-kde-theme, flarium-kde-motion and flarium-kde-about) and
# flarium-kde-mobile (the Plasma Mobile layer). The sixth package,
# flarium-kde-apps, is a meta package for converted system-scope Alpine app
# packages; AirCake now installs scope=system under / with a pinned hash, and
# its real result (for example the missing hwdata in the Bitbucket index) is
# reported. See docs/aircake.md and docs/replacing-apk.md.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

R=${1:-}
if [ -z "$R" ]; then
    echo "usage: $0 <rootfs> [package...]" >&2
    exit 2
fi
shift
[ $# -gt 0 ] || set -- flarium-kde-desktop flarium-kde-mobile
[ -d "$R/etc" ] || { echo "kde-packages: $R is not a root filesystem" >&2; exit 1; }

mkdir -p "$R/usr/local/bin" "$R/etc/aircake" "$R/etc/aircake/trusted-keys" "$R/var/lib/aircake"
install -m 0755 aircake.py "$R/usr/local/bin/aircake"
install -m 0644 packages.conf "$R/etc/aircake.conf"
install -m 0644 aircake-sources.json "$R/etc/aircake/sources.json"
install -m 0644 trusted-keys/openfiddles.pub "$R/etc/aircake/trusted-keys/openfiddles.pub"

in_rootfs() {
    unshare -rm /bin/sh -c "
        mount -t proc  proc  '$R/proc' 2>/dev/null || true
        mount -t sysfs sysfs '$R/sys'  2>/dev/null || true
        mount -t tmpfs tmpfs '$R/dev'  2>/dev/null || true
        for n in 'null c 1 3' 'zero c 1 5' 'full c 1 7' 'random c 1 8' 'urandom c 1 9' 'tty c 5 0'; do
            set -- \$n
            mknod -m 666 \"'$R'/dev/\$1\" \$2 \$3 \$4 2>/dev/null || true
        done
        exec chroot '$R' /usr/bin/env -i \
            PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
            HOME=/root TERM=dumb /usr/bin/python3 /usr/local/bin/aircake $1
    "
}

echo "== KDE packages: $* =="
in_rootfs "init"
in_rootfs "--refresh update"
# shellcheck disable=SC2086  # package names are a word list on purpose
in_rootfs "-y install $*"

# flarium-kde-apps: try it and report the real result. Its requirements are
# converted Alpine packages with "scope": "system" (files/ mirrors /); AirCake
# now installs those under / when their hash is pinned. The image still boots
# with the Plasma/app packages that Alpine apk installed.
if [ "${FLARIUM_KDE_APPS:-1}" = 1 ]; then
    echo "== KDE apps meta package (flarium-kde-apps) =="
    apps_log="$ROOT/.build/kde-apps-install.log"
    mkdir -p "$(dirname "$apps_log")"
    if in_rootfs "-y install flarium-kde-apps" >"$apps_log" 2>&1; then
        echo "  flarium-kde-apps: installed"
    else
        echo "  flarium-kde-apps: NOT installed; AirCake said:"
        tail -n 6 "$apps_log" | sed 's/^/    /'
    fi
fi

# skel defaults shipped in the theme package seed new users'
# /etc/skel/.config, the same path the old built-in image copied them to.
if [ -d "$R/usr/local/share/flarium/skel/config" ]; then
    mkdir -p "$R/etc/skel/.config"
    cp -a "$R/usr/local/share/flarium/skel/config/." "$R/etc/skel/.config/"
fi
# Flair Notes, Flair Shot and Flair Archive own the text, screenshot and
# archive defaults; the theme skel copy still names Kate, Ark and Spectacle.
if [ -f "$R/usr/local/share/flarium/defaults/mimeapps.list" ]; then
    mkdir -p "$R/etc/skel/.config" "$R/etc/xdg"
    install -m 0644 "$R/usr/local/share/flarium/defaults/mimeapps.list" \
        "$R/etc/skel/.config/mimeapps.list"
    install -m 0644 "$R/usr/local/share/flarium/defaults/mimeapps.list" \
        "$R/etc/xdg/mimeapps.list"
fi

# Keep the legacy /usr/share look paths that check-image.py and older session
# scripts still read. AirCake itself installs under /usr/local/share.
mkdir -p "$R/usr/share/wallpapers" "$R/usr/share/color-schemes" \
         "$R/usr/share/flarium" "$R/usr/share/applications"
rm -rf "$R/usr/share/wallpapers/Flarium"
cp -a "$R/usr/local/share/wallpapers/Flarium" "$R/usr/share/wallpapers/Flarium"
install -m 0644 "$R/usr/local/share/color-schemes/Flarium.colors" \
    "$R/usr/share/color-schemes/Flarium.colors"
install -m 0644 "$R/usr/local/share/flarium/flarium-about.qml" \
    "$R/usr/share/flarium/flarium-about.qml"
install -m 0644 "$R/usr/local/share/flarium/flarium-setup.qml" \
    "$R/usr/share/flarium/flarium-setup.qml"
install -m 0644 "$R/usr/local/share/applications/flarium-about.desktop" \
    "$R/usr/share/applications/flarium-about.desktop"
