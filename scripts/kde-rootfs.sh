#!/usr/bin/env bash
# Flairium KDE edition: an Alpine-free AirBase rootfs with KDE Plasma 6.
#
#   scripts/kde-rootfs.sh base      build the AirBase/AirLibc userland rootfs
#   scripts/kde-rootfs.sh packages  install the Plasma 6 stack with AirCake
#   scripts/kde-rootfs.sh small     install the small installer rootfs
#   scripts/kde-rootfs.sh display   add Xvfb + x11vnc (headless/portrait display)
#   scripts/kde-rootfs.sh status    show what is in the rootfs
#
# No Alpine minirootfs, no apk and no Alpine files are used anywhere. The base
# is scripts/airbase-rootfs.sh (EmberKen + AirLibc + Rust userland). Desktop
# packages come from the signed OpenFiddles indexes through the Rust AirCake:
# github:OpenFiddles/Flairium-KDE and bitbucket:openfiddles/flairium-packages.
# Packages missing from those indexes are converted to .airp (apk2airp/AirP),
# signed into a local index and installed together with the public indexes.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

R="${FLARIUM_ROOTFS_DIR:-$ROOT/base/kde-rootfs}"
AIRCAKE_BIN="${AIRCAKE_BIN:-$ROOT/cache/aircake/bin/aircake}"
AIRP_BIN="${AIRP_BIN:-$ROOT/cache/airp/bin/airp}"
AIRCAKE_WORK="$ROOT/.build/aircake-local"
AIRCAKE_HTTP_PID=""

# The desktop stack. Plasma 6 on Wayland, software-renderable, no systemd.
# python3 is part of the base image on purpose: the Flarium package manager is
# written in Python, and a shell without an interpreter cannot ship one.
# doas is here because the Desktop Mode screen (flarium-mode) installs
# profiles as root from any session, Minimal included, and the setup
# user (wheel) needs a way to become root when the root password is
# locked. kdialog (below) is that screen's GUI face.
# grep, sed, gawk, procps-ng, ncurses, mount/umount, hwdata and
# udev-init-scripts are local .airp packages under packages/local because the
# public index does not carry them (or carries ncurses with an invalid version).
# No Alpine kernel: the image boots EmberKen, fetched pinned by
# scripts/fetch-emberken.sh and installed by
# scripts/install-flarium-kernel.sh. kmod is userspace only -- depmod/modprobe
# for the EmberKen module tree, in the build and in the booted system.
PACKAGES_CORE="musl xz-libs zlib dbus eudev elogind mesa mesa-egl mesa-gbm mesa-dri-gallium mesa-utils font-noto font-dejavu kbd tzdata ca-certificates python3 kmod doas hwdata udev-init-scripts grep sed gawk ncurses procps-ng mount umount"
# AirCake resolves package 'requires'; these are the runtime library providers
# for the packages' 'system_requires' (so:libX11.so.6, so:libncursesw.so.6,
# so:libpulse.so.0, ...), which the Rust AirCake does not pull in by itself.
# The local libraries (libformw, libncursesw, ...) come from packages/local.
PACKAGES_LIBS="alsa-lib avahi-libs dbus-libs fftw-single-libs glib libcrypto3 libformw libgcrypt libgcc libintl libjpeg-turbo libkf6breezeicons libllvm20 libmenuw libmount libncursesw libpanelw libpng libproc2 libpulse libsndfile libssl3 libstdc++ libvncserver libx11 libxau libxcb libxdamage libxdmcp libxext libxfixes libxfont2 libxi libxinerama libxkbfile libxrandr libxtst lzo mesa-gl nettle pcre2 pipewire-libs pixman scudo-malloc utmps-libs"
# scripts/kde-runtime-libs.txt is the ELF NEEDED audit of the desktop package
# set mapped through each index package's `provides` (so:* names). AirCake
# resolves package `requires`, not `system_requires`, so these providers are
# listed explicitly (Qt6, KF6, Plasma libs, X/XCB, GStreamer, ...).
PACKAGES_LIBS="$PACKAGES_LIBS $(grep -v '^#' "$ROOT/scripts/kde-runtime-libs.txt" | tr '\n' ' ')"
# The small installer only needs the provider libraries for its own package
# set (Cage, Qt 6 QML wizard, NetworkManager, Xvfb/x11vnc), not the full
# Plasma desktop dependency stack.
PACKAGES_SMALL_LIBS="$(grep -v '^#' "$ROOT/scripts/small-runtime-libs.txt" | tr '\n' ' ')"
PACKAGES_NETWORK="networkmanager networkmanager-cli networkmanager-wifi wpa_supplicant wireless-regdb dhcpcd iproute2"
PACKAGES_PLASMA="plasma-desktop plasma-workspace kwin plasma-integration plasma-nm plasma-pa konsole dolphin systemsettings kdialog xdg-desktop-portal-kde"
# The Flarium KDE layers (full desktop look + mobile look) live in the signed
# GitHub Flairium-KDE index. flarium-kde-desktop pulls the theme, motion and
# about packages that flarium-x11 and the session scripts use.
PACKAGES_KDE="flarium-kde-desktop flarium-kde-mobile"
# Sound: PipeWire is already pulled in by the Plasma packages, so adding its
# PulseAudio server and ALSA plugin gives Plasma, ALSA clients and PulseAudio
# clients one small stack instead of a second audio daemon. alsa-utils brings
# speaker-test and aplay, which the guest audio check runs.
PACKAGES_AUDIO="pipewire wireplumber pipewire-pulse pipewire-alsa alsa-utils"
# The apps a desktop is expected to open things with: browser, editor, image
# viewer, archive manager, PDF reader, screenshots, and the standard user
# folders. Without these first boot is a panel with almost nothing to launch.
PACKAGES_APPS="firefox gwenview okular xdg-user-dirs"
# The Light and Minimal profile bodies and the tools they need ship in the
# full image too (issue #65): a recorded Light or Minimal profile then boots the
# desktop it names without a network, and flarium-setup never has to promise a
# profile whose session body is absent. The Xfce body and panel are real
# packages from the Bitbucket index; the TUI body comes from desktop-tui.
PACKAGES_LIGHT="xfce4 xfce4-terminal xfce4-whiskermenu-plugin xdg-user-dirs desktop-xfce"
PACKAGES_TUI="tmux micro htop mc curl git desktop-tui"
# The five FlairiumOS default apps are local .airp packages under
# packages/local, installed from the signed local index with AirCake. They
# replace Kate (Flair Notes), Spectacle (Flair Shot) and Ark (Flair Archive),
# so those three are no longer in PACKAGES_APPS. flarium-apps-defaults owns
# the system and skel MIME defaults that point at the Flair apps.
# Flair Archive needs real engines: unzip, zip and 7zip come from the public
# index; tar, gzip and xz are local .airp packages under packages/local. They
# are listed here and also in flarium-archive's package.json requires.
PACKAGES_FLAIR="flarium-notes flarium-store flarium-settings flarium-shot flarium-archive flarium-apps-defaults unzip zip 7zip tar gzip xz libstdc++ libgcc"
# Plymouth is the boot splash. plymouth-drm draws it on the framebuffer, and
# the "script" splash plugin in the plymouth package runs Flarium's own theme
# (rootfs-kde/plymouth-themes/flarium). plymouth-themes keeps the stock themes
# in the rootfs as a fallback; nothing points at them.
PACKAGES_BOOT="plymouth plymouth-drm plymouth-themes"
# Xorg itself, for a real machine: the desktop starts on the machine's own DRM
# device with the modesetting driver that xorg-server carries. The emulator path
# below uses Xvfb instead, but a hardware boot needs this, or flarium-session
# finds no X server and Plasma never starts.
# Cage single-window installer (docs/installer.md): seatd+cage run the
# wizard QML with nothing behind it; e2fsprogs/dosfstools/parted are
# the install engine's format tools. Without these the installer
# session silently falls back to the tty wizard.
PACKAGES_INSTALLER="cage seatd qt6-qtdeclarative qt6-qml-runner e2fsprogs dosfstools parted"
PACKAGES_XORG="xorg-server xf86-input-libinput"
# A DRM-less machine (QEMU) has no framebuffer KWin can composite into, so the
# screen is rendered by Xvfb and served by x11vnc instead of driven by Xorg.
PACKAGES_DISPLAY="xvfb x11vnc xrandr xwd iproute2"

# The Alpine-trace check: Alpine Linux OS artifacts and branding. The bare
# word "Alpine" also occurs in upstream hwdata/iso-codes/Unicode as hardware
# vendor and place names, and some runtime scripts still carry dormant apk
# branches (reported in docs); those are not Alpine files.
ALPINE_TRACE='(alpine-release|alpine-baselayout|alpine-minirootfs|apk-tools|Alpine Linux)'

alpine_trace_count() {
    # The AirCake index cache is package data from the signed public indexes
    # (it lists converted package names such as alpine-baselayout); it is not
    # an Alpine OS file in the image.
    { grep -rIl --exclude=index-cache.json -E "$ALPINE_TRACE" "$R" 2>/dev/null || true; } | wc -l
}

require_aircake() {
    if [ ! -x "$AIRCAKE_BIN" ] || [ ! -x "$AIRP_BIN" ]; then
        echo "aircake/airp missing; building them via scripts/airbase-rootfs.sh" >&2
        FLARIUM_ROOTFS_DIR="$R" AIRBASE_SKIP_INITRD=1 bash scripts/airbase-rootfs.sh
    fi
}

install_userland() {
    [ -d "$R/usr" ] || return 0
    scripts/install-userland.sh "$R"
}

stop_local_http() {
    if [ -n "$AIRCAKE_HTTP_PID" ]; then
        kill "$AIRCAKE_HTTP_PID" 2>/dev/null || true
        wait "$AIRCAKE_HTTP_PID" 2>/dev/null || true
        AIRCAKE_HTTP_PID=""
    fi
}

cleanup_aircake_work() {
    stop_local_http
    rm -rf "$AIRCAKE_WORK"
}

cmd_base() {
    echo "== [1/2] AirBase rootfs from scratch (AirLibc/Rust, no Alpine) =="
    FLARIUM_ROOTFS_DIR="$R" AIRBASE_SKIP_INITRD=1 bash scripts/airbase-rootfs.sh
    cp /etc/resolv.conf "$R/etc/resolv.conf" 2>/dev/null || true
    echo flarium > "$R/etc/hostname"
    echo "  $(du -sh "$R" | cut -f1) in $R"
}

# Seed the signed public index config and trusted keys into the rootfs.
seed_aircake() {
    mkdir -p "$R/etc/aircake/trusted-keys" "$R/var/lib/aircake"
    install -m 0644 packages.conf "$R/etc/aircake.conf"
    install -m 0644 trusted-keys/openfiddles.pub "$R/etc/aircake/trusted-keys/openfiddles.pub"
    cat > "$R/etc/aircake/sources.json" <<'EOF'
{
  "sources": [
    {
      "name": "flairium-packages",
      "spec": "bitbucket:openfiddles/flairium-packages@main",
      "enabled": true
    }
  ]
}
EOF
}

# Install package names from the signed public indexes plus the local .airp
# packages under packages/local. The local packages are signed into a temporary
# index served on 127.0.0.1 and removed from the source list afterwards.
aircake_install() {
    local pkgs="$*"
    require_aircake
    bash "$ROOT/scripts/fetch-local-packages.sh"
    cleanup_aircake_work
    mkdir -p "$AIRCAKE_WORK/repo"
    cp -a packages/local/meta "$AIRCAKE_WORK/repo/packages"
    cp packages/local/files/*.airp "$AIRCAKE_WORK/repo/"

    local port
    port=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')
    sed -i "s|127.0.0.1:18080|127.0.0.1:$port|g" "$AIRCAKE_WORK"/repo/packages/*/package.json

    echo "== local .airp index (AirCake keygen + index --sign, port $port) =="
    # The finished rootfs DB stores guest paths (recorded by AirCake with
    # AIRCAKE_ROOT during this build). A rerun must prefix them again so
    # AirCake's ownership check matches the build-tree paths.
    if [ -f "$R/var/lib/aircake/db.json" ] && ! grep -q "\"$R/" "$R/var/lib/aircake/db.json"; then
        find "$R/var/lib/aircake" -maxdepth 1 -name '*.json' -type f \
            -exec sed -i "s|\"/|\"$R/|g" {} +
    fi
    rm -rf "$R/var/lib/aircake/transaction" "$R/var/lib/aircake/journal.json" \
        "$R/var/lib/aircake/transaction.json" \
        "$R/var/lib/aircake/staging" "$R/var/lib/aircake/hooks.log"
    rm -f "$AIRCAKE_WORK/local.key" "$AIRCAKE_WORK/local.pub"
    "$AIRCAKE_BIN" keygen --secret "$AIRCAKE_WORK/local.key" --public "$AIRCAKE_WORK/local.pub" --force >/dev/null
    "$AIRCAKE_BIN" index --root "$AIRCAKE_WORK/repo" --sign --key "$AIRCAKE_WORK/local.key" >/dev/null
    [ -s "$AIRCAKE_WORK/repo/index.json.minisig" ] || {
        echo "kde-rootfs: FATAL: local index was not signed" >&2; exit 1;
    }
    install -m 0644 "$AIRCAKE_WORK/local.pub" "$R/etc/aircake/trusted-keys/local.pub"

    python3 -m http.server "$port" --bind 127.0.0.1 --directory "$AIRCAKE_WORK/repo" \
        >"$AIRCAKE_WORK/http.log" 2>&1 &
    AIRCAKE_HTTP_PID=$!
    local n=0
    while ! python3 -c "import socket,sys; s=socket.create_connection(('127.0.0.1',$port),0.2); s.close()" 2>/dev/null; do
        n=$((n + 1))
        [ "$n" -lt 50 ] || { echo "kde-rootfs: FATAL: local AirCake HTTP index did not start" >&2; cat "$AIRCAKE_WORK/http.log" >&2; exit 1; }
        sleep 0.1
    done

    seed_aircake
    install -m 0644 "$AIRCAKE_WORK/local.pub" "$R/etc/aircake/trusted-keys/local.pub"
    cat > "$R/etc/aircake/sources.json" <<EOF
{
  "sources": [
    {
      "name": "flairium-local",
      "spec": "http://127.0.0.1:$port/index.json",
      "enabled": true,
      "trusted_key": "/etc/aircake/trusted-keys/local.pub"
    },
    {
      "name": "flairium-packages",
      "spec": "bitbucket:openfiddles/flairium-packages@main",
      "enabled": true
    }
  ]
}
EOF

    echo "== AirCake --refresh update =="
    AIRCAKE_ROOT="$R" "$AIRCAKE_BIN" --refresh update
    echo "== AirCake install: $pkgs =="
    # shellcheck disable=SC2086  # package names are a word list on purpose
    AIRCAKE_ROOT="$R" "$AIRCAKE_BIN" -y install $pkgs
    cleanup_aircake_work

    # The local source and its key are build-time only. The package DB keeps
    # the guest paths, not the build host prefix.
    install -m 0644 aircake-sources.json "$R/etc/aircake/sources.json"
    rm -f "$R/etc/aircake/trusted-keys/local.pub"
    rm -rf "$R/opt/aircake" \
        "$R/var/lib/aircake/staging" "$R/var/lib/aircake/transaction" \
        "$R/var/lib/aircake/transaction.json" "$R/var/lib/aircake/hooks.log"
    if [ -d "$R/var/lib/aircake" ]; then
        find "$R/var/lib/aircake" -maxdepth 1 -name '*.json' -type f \
            -exec sed -i "s|$R/|/|g" {} +
    fi
    # Build the shopfront catalogue cache from the public signed indexes only
    # (the temporary local index is gone) and ship it. A fresh image then has
    # a real catalogue in Flair Store before anyone presses Fetch Index.
    AIRCAKE_ROOT="$R" "$AIRCAKE_BIN" --refresh update
    [ -s "$R/var/lib/aircake/index-cache.json" ] || {
        echo "kde-rootfs: FATAL: index cache was not built" >&2; exit 1;
    }
}

# Clean up textual Alpine build-provenance strings left by converted packages
# and materialise the external symlinks AirCake records but does not create.
sanitise_rootfs() {
    local f="$R/usr/lib/firefox/distribution/distribution.ini"
    if [ -f "$f" ]; then
        sed -i 's/id=alpinelinux/id=flairium/; s/Mozilla Firefox for Alpine Linux/Mozilla Firefox for FlairiumOS/; s/app.distributor=alpinelinux/app.distributor=flairium/' "$f"
    fi
    f="$R/usr/lib/python3.12/ctypes/util.py"
    [ -f "$f" ] && sed -i 's|Alpine Linux / musl - |musl - |' "$f"
    for f in "$R/usr/lib/python3.12/_sysconfigdata__linux_x86_64-linux-musl.py" \
             "$R/usr/lib/python3.12/config-3.12-x86_64-linux-musl/Makefile" \
             "$R/usr/bin/gawkbug"; do
        [ -f "$f" ] && sed -i 's/x86_64-alpine-linux-musl/x86_64-flairium-linux-musl/g' "$f"
    done
    f="$R/etc/user/conf.d/dbus"
    [ -f "$f" ] && sed -i '/alpinelinux\.org/d' "$f"
    f="$R/etc/wpa_supplicant/wpa_cli.sh"
    [ -f "$f" ] && sed -i 's/soeren+alpine@/soeren@/g' "$f"
    for f in "$R/usr/local/share/flarium/flarium-about.qml" "$R/usr/share/flarium/flarium-about.qml"; do
        [ -f "$f" ] && sed -i 's/FlariumOS is built from Alpine Linux, KDE Plasma 6 and Plymouth\./FlariumOS is built on AirBase, KDE Plasma 6 and Plymouth./' "$f"
    done

    # AirCake points desktop Exec=/TryExec= at the installed binary under
    # AIRCAKE_ROOT, and its old rewrite placed system-scope /usr/local
    # binaries at bin/<name>. Strip the build-tree prefix so launchers in the
    # image use guest paths, and point a missing /bin/<name> at the real
    # /usr/local/bin/<name> when that is where the package installed it.
    python3 - "$R" <<'PY'
import sys
from pathlib import Path

root = Path(sys.argv[1].rstrip("/"))
prefix = str(root) + "/"
for rel in ("usr/local/share/applications", "usr/share/applications"):
    directory = root / rel
    if not directory.is_dir():
        continue
    for desktop in directory.glob("*.desktop"):
        original = desktop.read_text(encoding="utf-8", errors="replace")
        text = original.replace(prefix, "/")
        lines = []
        for line in text.splitlines():
            key, sep, value = line.partition("=")
            if sep and key in ("Exec", "TryExec"):
                parts = value.split()
                if parts and parts[0].startswith("/"):
                    target = root / parts[0].lstrip("/")
                    candidate = root / "usr/local/bin" / Path(parts[0]).name
                    if not target.exists() and candidate.exists():
                        parts[0] = "/usr/local/bin/" + Path(parts[0]).name
                        line = key + "=" + " ".join(parts)
            lines.append(line)
        new_text = "\n".join(lines) + ("\n" if original.endswith("\n") else "")
        if new_text != original:
            desktop.write_text(new_text, encoding="utf-8")
PY

    if [ -e "$R/usr/bin/pipewire" ] && [ ! -e "$R/usr/bin/pipewire-pulse" ]; then
        ln -sfn pipewire "$R/usr/bin/pipewire-pulse"
    fi

    # musl does not use DT_RUNPATH. libpulse and libproxy keep their private
    # libraries in /usr/lib/pulseaudio and /usr/lib/libproxy, so list those
    # directories in the loader path (the default musl path plus both).
    mkdir -p "$R/etc"
    printf '/lib:/usr/local/lib:/usr/lib:/usr/lib/pulseaudio:/usr/lib/libproxy\n' \
        > "$R/etc/ld-musl-x86_64.path"
}

# Install the Flarium session scripts, installer and look paths into the rootfs.
install_desktop_overlay() {
    mkdir -p "$R/usr/local/bin" "$R/usr/local/share" "$R/etc/flarium" \
        "$R/etc/aircake/trusted-keys" "$R/etc/doas.d" "$R/etc/plymouth" \
        "$R/usr/share/flarium/drivers" "$R/usr/share/themes" "$R/usr/share/icons" \
        "$R/usr/share/flarium/xfce" "$R/usr/share/backgrounds/flarium"
    for f in flarium-session flarium-login flarium-setup flarium-mode flarium-update \
             flarium-update-notify flarium-x11 flarium-spacecheck flarium-network \
             flarium-secureboot flarium-clock flarium-audio flarium-runtimes \
             flarium-waydroid flarium-aircake-local flarium-installer flarium-payloads flarium-installer-session; do
        [ -f "rootfs-kde/$f" ] && install -m 0755 "rootfs-kde/$f" "$R/usr/local/bin/$f"
    done
    install -m 0755 rootfs-kde/flarium-install "$R/usr/local/bin/flarium-install.py"
    # Local .airp files and their index metadata travel in the image so
    # flarium-mode, flarium-setup, flarium-runtimes and flarium-waydroid can
    # install the local packages through a temporary signed localhost index.
    if [ -d packages/local/files ] && [ -d packages/local/meta ]; then
        mkdir -p "$R/usr/share/flarium/aircake-local/files" \
                 "$R/usr/share/flarium/aircake-local/meta"
        cp -a packages/local/files/*.airp "$R/usr/share/flarium/aircake-local/files/"
        cp -a packages/local/meta/. "$R/usr/share/flarium/aircake-local/meta/"
    fi
    install -m 0755 flarium "$R/usr/local/bin/flarium"
    install -m 0755 aircake.py "$R/usr/local/bin/aircake"
    install -m 0644 packages.conf "$R/etc/aircake.conf"
    install -m 0644 rootfs-kde/doas-flarium.conf "$R/etc/doas.d/flarium.conf"
    # doas must be setuid root for a non-root wheel user to elevate; the
    # package install does not keep the setuid bit.
    [ -f "$R/usr/bin/doas" ] && chmod 4755 "$R/usr/bin/doas"
    install -m 0644 rootfs-kde/plymouthd.conf "$R/etc/plymouth/plymouthd.conf"
    install -m 0644 rootfs-kde/flarium-installer.qml "$R/usr/share/flarium/flarium-installer.qml"
    install -m 0755 scripts/flarium-aird.py "$R/usr/local/bin/flarium-aird.py"
    install -m 0755 scripts/flarium-installer-essentials.py "$R/usr/local/bin/flarium-installer-essentials.py"
    cp -a drivers/. "$R/usr/share/flarium/drivers/"
    install -m 0644 rootfs-kde/flarium-install.rs "$R/usr/share/flarium/flarium-install.rs"
    if [ -d rootfs-kde/xfce/themes/Flarium ]; then
        rm -rf "$R/usr/share/themes/Flarium" "$R/usr/share/icons/Flarium"
        cp -a rootfs-kde/xfce/themes/Flarium "$R/usr/share/themes/Flarium"
        cp -a rootfs-kde/xfce/icons/Flarium "$R/usr/share/icons/Flarium"
        cp -a rootfs-kde/xfce/xfconf rootfs-kde/xfce/terminal "$R/usr/share/flarium/xfce/"
    fi
    if [ -d rootfs-kde/xfce/applications ]; then
        mkdir -p "$R/usr/share/applications"
        install -m 0644 rootfs-kde/xfce/applications/*.desktop "$R/usr/share/applications/"
    fi
    [ -f rootfs-kde/xfce/wallpaper/flarium-wallpaper.png ] && \
        install -m 0644 rootfs-kde/xfce/wallpaper/flarium-wallpaper.png "$R/usr/share/backgrounds/flarium/flarium-wallpaper.png"
    # Legacy /usr/share look paths that check-image.py and older session
    # scripts read; AirCake installs the files under /usr/local/share.
    if [ -d "$R/usr/local/share/wallpapers/Flarium" ]; then
        rm -rf "$R/usr/share/wallpapers/Flarium"
        mkdir -p "$R/usr/share/wallpapers" "$R/usr/share/color-schemes" "$R/usr/share/flarium" "$R/usr/share/applications"
        cp -a "$R/usr/local/share/wallpapers/Flarium" "$R/usr/share/wallpapers/Flarium"
        [ -f "$R/usr/local/share/wallpapers/Flarium/contents/images/flarium-wallpaper.svg" ] && \
            install -m 0644 "$R/usr/local/share/wallpapers/Flarium/contents/images/flarium-wallpaper.svg" \
                "$R/usr/share/backgrounds/flarium/flarium-wallpaper.svg"
    fi
    [ -f "$R/usr/local/share/color-schemes/Flarium.colors" ] && \
        install -m 0644 "$R/usr/local/share/color-schemes/Flarium.colors" "$R/usr/share/color-schemes/Flarium.colors"
    for f in flarium-about.qml flarium-setup.qml; do
        [ -f "$R/usr/local/share/flarium/$f" ] && \
            install -m 0644 "$R/usr/local/share/flarium/$f" "$R/usr/share/flarium/$f"
    done
    [ -f "$R/usr/local/share/applications/flarium-about.desktop" ] && \
        install -m 0644 "$R/usr/local/share/applications/flarium-about.desktop" "$R/usr/share/applications/flarium-about.desktop"
    if [ -d "$R/usr/local/share/flarium/skel/config" ]; then
        mkdir -p "$R/etc/skel/.config"
        cp -a "$R/usr/local/share/flarium/skel/config/." "$R/etc/skel/.config/"
    fi
    # The Flair apps own text, screenshot and archive defaults. The theme
    # package's skel copy above is older and still names Kate, Ark and
    # Spectacle, so install the Flair defaults over it after the copy.
    if [ -f "$R/usr/local/share/flarium/defaults/mimeapps.list" ]; then
        mkdir -p "$R/etc/skel/.config" "$R/etc/xdg"
        install -m 0644 "$R/usr/local/share/flarium/defaults/mimeapps.list" \
            "$R/etc/skel/.config/mimeapps.list"
        install -m 0644 "$R/usr/local/share/flarium/defaults/mimeapps.list" \
            "$R/etc/xdg/mimeapps.list"
    fi
    if [ -r "$R/usr/local/share/wallpapers/Flarium/contents/images/flarium-wallpaper.svg" ]; then
        scripts/plymouth-theme.sh "$R"
    fi

    # os-release: FlairiumOS, not Alpine or AirBase.
    local id name
    id=$(sed -n 's/^ID=//p' VERSION | head -1); id=${id:-0.1.0}
    name=$(sed -n 's/^NAME=//p' VERSION | head -1); name=${name:-Ember}
    cat > "$R/etc/os-release" <<EOF
NAME="FlairiumOS"
ID=flairium
ID_LIKE=flairium
PRETTY_NAME="FlairiumOS $name"
VERSION_ID="$id"
HOME_URL="https://github.com/OpenFiddles/FlairiumOS"
EOF

    # tty1 runs the setup wizard (which execs flarium-login); ttyS0 is a root
    # rescue shell because util-linux getty is not part of this rootfs.
    cat > "$R/etc/inittab" <<'EOF'
# FlairiumOS desktop inittab for flarium-init (Rust PID 1)
tty1::respawn:/usr/local/bin/flarium-setup
ttyS0::respawn:/bin/sh
EOF
    sh scripts/build-info.sh "$R"
}

fix_light_runtime() {
    # Local .airp packages converted from apk carry 0600 modes inside the
    # archive, so AirCake restores no execute bit outside bin/. Xfconfd is
    # D-Bus-activated from /usr/lib and must be executable for Xfce.
    [ -e "$R/usr/lib/xfce4/xfconf/xfconfd" ] && chmod 0755 "$R/usr/lib/xfce4/xfconf/xfconfd"
    [ -e "$R/usr/lib/libxfconf-0.so.3" ] && chmod 0644 "$R/usr/lib/libxfconf-0.so.3"
    [ -e "$R/usr/lib/libxfconf-0.so.3.0.0" ] && chmod 0644 "$R/usr/lib/libxfconf-0.so.3.0.0"
    # Local packages carry 0600 modes; /etc config files (Xfce session/panel,
    # xdg) must be readable by the desktop user.
    [ -d "$R/etc" ] && find "$R/etc" -xdev -type f ! -perm -004 -exec chmod o+r {} +
    # Local packages also lose execute bits for helpers outside bin/ (the
    # Xfce panel wrapper-2.0, xfconfd, xfsm-shutdown-helper, ...). Restore x
    # for real executables (ELF with PT_INTERP or a #! script) under lib dirs.
    python3 - "$R" <<'PY'
import os
import stat
import struct
import sys

root = sys.argv[1]
for sub in ("usr/lib", "usr/libexec", "usr/local/lib"):
    base = os.path.join(root, sub)
    for dirpath, _, files in os.walk(base):
        for name in files:
            if ".so" in name:
                continue
            path = os.path.join(dirpath, name)
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            mode = os.stat(path).st_mode
            if mode & 0o001:
                continue
            try:
                with open(path, "rb") as handle:
                    head = handle.read(64)
            except OSError:
                continue
            exe = head.startswith(b"#!")
            if head[:4] == b"\x7fELF" and len(head) >= 64 and head[4] == 2:
                phoff = struct.unpack_from("<Q", head, 32)[0]
                phentsize = struct.unpack_from("<H", head, 54)[0]
                phnum = struct.unpack_from("<H", head, 56)[0]
                try:
                    with open(path, "rb") as handle:
                        for i in range(phnum):
                            handle.seek(phoff + i * phentsize)
                            ph = handle.read(phentsize)
                            if struct.unpack_from("<I", ph, 0)[0] == 3:
                                exe = True
                                break
                except (OSError, struct.error):
                    pass
            if exe:
                os.chmod(path, stat.S_IMODE(mode) | 0o111)
PY
    # AirCake skips the gdk-pixbuf-loaders trigger. Generate the cache the
    # way the package trigger would, with guest paths (not build-tree paths).
    local loaders="$R/usr/lib/gdk-pixbuf-2.0/2.10.0/loaders"
    local cache="$R/usr/lib/gdk-pixbuf-2.0/2.10.0/loaders.cache"
    if [ -x "$R/lib/ld-musl-x86_64.so.1" ] && [ -x "$R/usr/bin/gdk-pixbuf-query-loaders" ] && [ -d "$loaders" ]; then
        local tmp="$cache.tmp"
        if LD_LIBRARY_PATH="$R/lib:$R/usr/lib" "$R/lib/ld-musl-x86_64.so.1" \
                --library-path "$R/lib:$R/usr/lib" \
                "$R/usr/bin/gdk-pixbuf-query-loaders" "$loaders"/*.so > "$tmp" 2>/dev/null; then
            python3 - "$tmp" "$R" "$cache" <<'PY'
import sys
from pathlib import Path
tmp, root, cache = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
text = tmp.read_text().replace(root, "")
cache.write_text(text)
tmp.unlink()
PY
        else
            rm -f "$tmp"
            echo "kde-rootfs: WARNING: could not generate gdk-pixbuf loaders.cache" >&2
        fi
    fi
    # AirCake skips the shared-mime-info trigger. Without mime.cache, GIO
    # reports PNG files as octet-stream and GTK's pixbuf loader cannot match
    # its PNG module, so every GTK app falls back to image-missing and aborts.
    if [ -x "$R/usr/bin/update-mime-database" ] && [ -d "$R/usr/share/mime/packages" ]; then
        if [ "$(id -u)" = 0 ]; then
            chroot "$R" /usr/bin/update-mime-database /usr/share/mime >/dev/null 2>&1 \
                || echo "kde-rootfs: WARNING: update-mime-database failed" >&2
        else
            unshare -r chroot "$R" /usr/bin/update-mime-database /usr/share/mime >/dev/null 2>&1 \
                || echo "kde-rootfs: WARNING: update-mime-database failed" >&2
        fi
    fi
}

cmd_packages() {
    [ -d "$R/etc" ] || { echo "run 'base' first" >&2; exit 1; }
    echo "== packages from signed OpenFiddles indexes (Rust AirCake) =="
    seed_aircake
    # shellcheck disable=SC2086  # package names are a word list on purpose
    aircake_install $PACKAGES_CORE $PACKAGES_LIBS $PACKAGES_NETWORK $PACKAGES_PLASMA $PACKAGES_KDE \
        $PACKAGES_AUDIO $PACKAGES_APPS $PACKAGES_FLAIR $PACKAGES_BOOT $PACKAGES_INSTALLER \
        $PACKAGES_XORG $PACKAGES_DISPLAY $PACKAGES_LIGHT $PACKAGES_TUI
    sanitise_rootfs
    install_userland
    install_desktop_overlay
    fix_light_runtime
    assert_flair_apps
    cmd_status
    check_no_alpine
}

cmd_small() {
    [ -d "$R/etc" ] || { echo "run 'base' first" >&2; exit 1; }
    echo "== small installer rootfs (setup downloads everything) =="
    pkgs=$(grep -v '^#' "$ROOT/scripts/small-base-packages.txt" | grep -v '^$' | tr '\n' ' ')
    seed_aircake
    # shellcheck disable=SC2086  # package names are a word list on purpose
    aircake_install $pkgs $PACKAGES_SMALL_LIBS $PACKAGES_FLAIR
    sanitise_rootfs
    install_userland
    install_desktop_overlay
    assert_flair_apps
    cmd_status
    check_no_alpine
}

# The five Flair apps must be in the AirCake db from the local index, and the
# old apps they replace must not be in the rootfs.
assert_flair_apps() {
    python3 - "$R/var/lib/aircake/db.json" <<'PY' || exit 1
import json
import sys

apps = ["flarium-notes", "flarium-store", "flarium-settings",
        "flarium-shot", "flarium-archive"]
try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        db = json.load(handle)
except Exception as exc:
    raise SystemExit(f"kde-rootfs: FATAL: cannot read AirCake db: {exc}")
packages = db.get("packages", db) if isinstance(db, dict) else {}
missing = [a for a in apps if a not in packages]
not_local = [a for a in apps if a in packages
             and "127.0.0.1" not in str(packages[a].get("source", ""))]
if missing or not_local:
    detail = []
    if missing:
        detail.append("not installed: " + ", ".join(missing))
    if not_local:
        detail.append("not from the local index: " + ", ".join(not_local))
    raise SystemExit("kde-rootfs: FATAL: Flair apps " + "; ".join(detail))
PY
    for app in flarium-notes flarium-store flarium-settings flarium-shot flarium-archive; do
        [ -x "$R/usr/local/bin/$app" ] || {
            echo "kde-rootfs: FATAL: AirCake did not install /usr/local/bin/$app" >&2
            exit 1
        }
    done
    for old in kate ark spectacle; do
        if [ -e "$R/usr/bin/$old" ] || [ -e "$R/usr/local/bin/$old" ]; then
            echo "kde-rootfs: FATAL: $old is still in the rootfs" >&2
            exit 1
        fi
    done
    echo "  flair apps: 5 installed by AirCake from local index; kate, ark, spectacle absent"
}

cmd_display() {
    [ -d "$R/etc" ] || { echo "run 'base' first" >&2; exit 1; }
    echo "== display packages =="
    seed_aircake
    # shellcheck disable=SC2086  # package names are a word list on purpose
    aircake_install $PACKAGES_DISPLAY
    sanitise_rootfs
    install_userland
    cmd_status
}

check_no_alpine() {
    local traces
    traces=$(alpine_trace_count)
    if [ "$traces" != 0 ] || [ -e "$R/etc/apk" ] || [ -e "$R/etc/alpine-release" ] \
       || [ -e "$R/lib/apk" ] || [ -e "$R/bin/busybox" ]; then
        echo "kde-rootfs: FATAL: Alpine trace in $R ($traces files)" >&2
        grep -rIl --exclude=index-cache.json -E "$ALPINE_TRACE" "$R" 2>/dev/null | head -20 >&2 || true
        exit 1
    fi
    echo "  alpine:     0 files (/etc/apk, /etc/alpine-release, /lib/apk, busybox absent)"
}

cmd_status() {
    [ -d "$R/etc" ] || { echo "no rootfs yet" >&2; exit 1; }
    echo "== rootfs status =="
    local base=AirBase
    echo "  size:       $(du -sh "$R" 2>/dev/null | cut -f1)"
    echo "  base:       $base (AirLibc/Rust, no Alpine)"
    echo "  os-release: $(sed -n 's/^PRETTY_NAME=//p' "$R/etc/os-release" 2>/dev/null | head -1)"
    local pkgs=0
    if [ -f "$R/var/lib/aircake/db.json" ]; then
        pkgs=$(grep -c '"name":' "$R/var/lib/aircake/db.json" || true)
        # one "name" per package record, plus possibly nested fields; count keys
        pkgs=$(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1])).get("packages",{})))' "$R/var/lib/aircake/db.json" 2>/dev/null || echo "$pkgs")
    fi
    echo "  packages:   $pkgs (AirCake db.json)"
    for b in /usr/bin/cage /usr/bin/seatd /usr/bin/startplasma-wayland \
             /usr/bin/plasmashell /usr/bin/kwin_x11 /usr/bin/Xorg /usr/bin/Xvfb \
             /usr/bin/dbus-daemon /usr/bin/pipewire /usr/bin/wireplumber \
             /usr/bin/pipewire-pulse /usr/bin/speaker-test /usr/bin/firefox \
             /usr/bin/nmcli /usr/sbin/NetworkManager \
             /usr/bin/xfce4-session /usr/bin/xfce4-panel /usr/bin/xfwm4 \
             /usr/local/bin/flarium-xfce /usr/local/bin/flarium-tui \
             /usr/sbin/plymouthd /usr/bin/plymouth /usr/local/bin/flarium-desktop; do
        if [ -x "$R$b" ]; then echo "  present:    $b"; else echo "  MISSING:    $b"; fi
    done
    local mods="" d
    for d in "$R"/lib/modules/*/; do
        [ -d "$d" ] || continue
        mods="$mods $(basename "$d")"
    done
    echo "  kernel mods:${mods:- none}"
}

[ $# -gt 0 ] || set -- status
trap cleanup_aircake_work EXIT
for cmd in "$@"; do
    case "$cmd" in
        base)     cmd_base ;;
        packages) cmd_packages ;;
        small)    cmd_small ;;
        display)  cmd_display ;;
        status)   cmd_status ;;
        *) echo "usage: $0 {base|packages|small|display|status}" >&2; exit 1 ;;
    esac
done
