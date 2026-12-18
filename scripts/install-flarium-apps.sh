#!/usr/bin/env bash
# Install the five FlairiumOS default apps into a root filesystem tree.
#
#   scripts/install-flarium-apps.sh ROOTFS
#
# Binaries go to /usr/local/bin, QML windows to /usr/local/share/flarium
# (and /usr/share/flarium), .desktop entries and hicolor icons to both
# /usr/local/share and /usr/share so Plasma, Plasma Mobile, Xfce, Minimal/tty
# and every other profile find them.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
R=${1:?usage: install-flarium-apps.sh ROOTFS}

APPS=(flarium-notes flarium-store flarium-settings flarium-shot flarium-archive)
BIN="${FLARIUM_APPS_OUT:-$ROOT/cache/flarium-apps/bin}"

need_build=0
for app in "${APPS[@]}"; do
    [ -x "$BIN/$app" ] || need_build=1
done
if [ "$need_build" = 1 ]; then
    bash "$ROOT/scripts/build-flarium-apps.sh"
fi

for app in "${APPS[@]}"; do
    install -D -m 0755 "$BIN/$app" "$R/usr/local/bin/$app"
    install -D -m 0644 "apps/$app/qml/main.qml" "$R/usr/local/share/flarium/$app.qml"
    install -D -m 0644 "apps/$app/qml/main.qml" "$R/usr/share/flarium/$app.qml"
    install -D -m 0644 "apps/$app/share/$app.desktop" "$R/usr/local/share/applications/$app.desktop"
    install -D -m 0644 "apps/$app/share/$app.desktop" "$R/usr/share/applications/$app.desktop"
    install -D -m 0644 "apps/$app/share/$app.svg" "$R/usr/local/share/icons/hicolor/scalable/apps/$app.svg"
    install -D -m 0644 "apps/$app/share/$app.svg" "$R/usr/share/icons/hicolor/scalable/apps/$app.svg"
done
install -D -m 0755 "$ROOT/scripts/flarium-apps-check.sh" "$R/usr/local/bin/flarium-apps-check"
echo "  Flair apps: ${#APPS[@]} installed in $R (bin, QML, .desktop, icons)"
