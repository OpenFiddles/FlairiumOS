#!/usr/bin/env bash
# Flarium KDE edition: an Alpine-based rootfs with KDE Plasma 6.
#
#   scripts/kde-rootfs.sh base      fetch + unpack the Alpine minirootfs
#   scripts/kde-rootfs.sh packages  install the Plasma 6, X11 and Plymouth stack
#   scripts/kde-rootfs.sh display   add Xvfb + x11vnc (headless/portrait display)
#   scripts/kde-rootfs.sh status    show what is in the rootfs
#
# We have no root, but user namespaces are enabled, so `unshare -r` gives us a
# throwaway uid 0 that can chroot and run package maintainer scripts. That is
# what makes a real desktop possible at all: a BusyBox initramfs cannot host
# Qt + KWin + dbus, so the userspace base is replaced wholesale.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

ALPINE_VER="3.22"
R="${FLARIUM_ROOTFS_DIR:-$ROOT/base/kde-rootfs}"
LOCK="$ROOT/sources.lock"
CACHE="$ROOT/cache"

# The desktop stack. Plasma 6 on Wayland, software-renderable, no systemd.
# python3 is part of the base image on purpose: the Flarium package manager is
# written in Python, and a shell without an interpreter cannot ship one.
# doas is here because the Desktop Mode screen (flarium-mode) installs
# profiles as root from any session, Minimal included, and the setup
# user (wheel) needs a way to become root when the root password is
# locked. kdialog (below) is that screen's GUI face.
# No Alpine kernel: the image boots EmberKen, fetched pinned by
# scripts/fetch-emberken.sh and installed by
# scripts/install-flarium-kernel.sh (Alyshia, 2026-12-12: drop the
# Alpine kernel). kmod is userspace only -- depmod/modprobe for the
# EmberKen module tree, in the build and in the booted system.
PACKAGES_CORE="dbus dbus-openrc eudev elogind elogind-openrc mesa mesa-egl mesa-gbm mesa-dri-gallium mesa-utils font-noto font-dejavu kbd tzdata ca-certificates python3 kmod doas"
PACKAGES_NETWORK="networkmanager networkmanager-cli networkmanager-wifi wpa_supplicant wireless-regdb dhcpcd iproute2"
PACKAGES_PLASMA="plasma-desktop plasma-workspace kwin plasma-integration plasma-nm plasma-pa konsole dolphin systemsettings kdialog"
# Sound: PipeWire is already pulled in by the Plasma packages, so adding its
# PulseAudio server and ALSA plugin gives Plasma, ALSA clients and PulseAudio
# clients one small stack instead of a second audio daemon. alsa-utils brings
# speaker-test and aplay, which the guest audio check runs.
PACKAGES_AUDIO="pipewire wireplumber pipewire-pulse pipewire-alsa alsa-utils"
# The apps a desktop is expected to open things with: browser, editor, image
# viewer, archive manager, PDF reader, screenshots, and the standard user
# folders. Without these first boot is a panel with almost nothing to launch.
PACKAGES_APPS="firefox kate gwenview ark okular spectacle xdg-user-dirs"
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
PACKAGES_INSTALLER="cage seatd qt6-qtdeclarative e2fsprogs dosfstools parted"
PACKAGES_XORG="xorg-server xf86-input-libinput"
# A DRM-less machine (QEMU) has no framebuffer KWin can composite into, so the
# screen is rendered by Xvfb and served by x11vnc instead of driven by Xorg.
PACKAGES_DISPLAY="xvfb x11vnc xrandr xwd iproute2"
# apk runs under `unshare -r` here, and that namespace maps one gid. A package
# file that belongs to a group (linux-pam's unix_chkpwd is group shadow) then
# cannot be chowned: apk stops with "Failed to set ownership ... Invalid
# argument" and does not install the file. The image build records this user as
# root under its own `unshare -r`, so the owner is right without apk's chown.
# --no-chown keeps the mode (setuid included) and leaves every file root, which
# is what the image gets anyway.
APK_ADD="apk add --no-cache --no-chown"

# Alpine ships /bin/busybox as 0755 and nothing in the minirootfs or an apk
# package sets the setuid bit. The image starts Plasma as the setup user, and
# that user's su only works when the one busybox binary is setuid root. Run
# this after every step that writes /bin/busybox. chmod works as the build user,
# and scripts/disk-image.sh records the owner as root under `unshare -r`, so the
# bit means root in the image.
# BusyBox is no longer the setuid helper: flarium-su (Rust) is setuid root,
# and BusyBox stays at 0755 for the leftover applets only. Run this after every
# step that writes /bin/busybox or installs packages.
fix_busybox_suid() {
    [ -f "$R/bin/busybox" ] || return 0
    chmod 0755 "$R/bin/busybox"
    echo "  busybox:    $(stat -c '%A' "$R/bin/busybox") ($(stat -c '%a' "$R/bin/busybox"))"
}

# Install the Rust userland (flarium-init, brush shell, uutils coreutils,
# flarium-su/-useradd/-addgroup/-passwd/-chpasswd/-auth, flarium-dhcp,
# flarium-ntpd, flarium-power) into the rootfs. scripts/install-userland.sh
# fetches the pinned releases and builds the OpenFiddles tools when needed.
install_userland() {
    [ -d "$R/usr" ] || return 0
    scripts/install-userland.sh "$R"
}

# The minirootfs ships Alpine's /etc/inittab, which is written for openrc:
# three lines run /sbin/openrc and one runs it at shutdown. The minirootfs does
# not contain openrc, so BusyBox init (PID 1 is /sbin/init -> /bin/busybox) tries
# to run a program that is not there and prints "can't run '/sbin/openrc'" on
# every boot. The image has no service manager on purpose: the initramfs mounts
# /proc, /sys, /dev, /run, /tmp and /dev/shm before switch_root, and
# flarium-session starts dbus and elogind. So drop the calls instead of adding
# a manager the image does not use.
fix_inittab() {
    local f="$R/etc/inittab"
    [ -f "$f" ] || return 0
    grep -q '/sbin/openrc' "$f" || return 0
    sed -i '/\/sbin\/openrc/d' "$f"
    sed -i '1a # flarium-init (Rust, /sbin/init -> /usr/bin/flarium-init) runs this file.\n# There is no service manager: the initramfs mounts /proc, /sys, /dev, /run,\n# /tmp and /dev/shm before switch_root, and flarium-session starts dbus and\n# elogind. openrc is not installed, so nothing calls it.' "$f"
    echo "  inittab:    flarium-init, no openrc lines"
}

pin() { grep -m1 "^$1 " "$LOCK" 2>/dev/null | awk '{print $2}' || true; }

pin_write() { printf '%s %s\n' "$1" "$2" >> "$LOCK"; }

cmd_base() {
    echo "== [1/3] Alpine $ALPINE_VER minirootfs =="
    mkdir -p "$ROOT/base" "$CACHE"
    local listing tgz
    listing=$(curl -fsSL --retry 3 "https://dl-cdn.alpinelinux.org/alpine/v${ALPINE_VER}/releases/x86_64/")
    tgz=$(printf '%s' "$listing" | grep -oE "alpine-minirootfs-${ALPINE_VER}\.[0-9]+-x86_64\.tar\.gz" | sort -V | tail -1)
    [ -n "$tgz" ] || { echo "FATAL: could not find a minirootfs in the listing" >&2; exit 1; }
    echo "  $tgz"

    local f="$CACHE/$tgz"
    if [ ! -s "$f" ]; then
        curl -fL --retry 3 -o "$f.part" "https://dl-cdn.alpinelinux.org/alpine/v${ALPINE_VER}/releases/x86_64/$tgz"
        mv "$f.part" "$f"
    fi

    local actual expect
    actual=$(sha256sum "$f" | awk '{print $1}')
    expect=$(pin alpine.minirootfs)
    if [ -z "$expect" ]; then
        pin_write alpine.minirootfs "$actual"; echo "  PINNED alpine.minirootfs = $actual"
    elif [ "$actual" != "$expect" ]; then
        echo "FATAL: minirootfs hash mismatch (expected $expect, got $actual)" >&2; exit 1
    else
        echo "  verified alpine.minirootfs"
    fi

    echo "== [2/3] unpack =="
    rm -rf "$R"
    mkdir -p "$R"
    tar -xzf "$f" -C "$R"
    echo "  $(du -sh "$R" | cut -f1) in $R"

    echo "== [3/3] repos + resolv =="
    cat > "$R/etc/apk/repositories" <<EOF
https://dl-cdn.alpinelinux.org/alpine/v${ALPINE_VER}/main
https://dl-cdn.alpinelinux.org/alpine/v${ALPINE_VER}/community
EOF
    cp /etc/resolv.conf "$R/etc/resolv.conf"
    echo flarium > "$R/etc/hostname"
    sed 's/^/  /' "$R/etc/apk/repositories"
    fix_inittab
    fix_busybox_suid
}

# Run a command as fake-root inside the rootfs. -m gives us a mount namespace so
# /proc can be mounted for the package scripts; -r maps us to uid 0.
in_rootfs() {
    # /dev cannot be bind-mounted from the host without real privileges, but a
    # tmpfs mounted inside our own namespace belongs to our userns, so mknod
    # works there. apk's maintainer scripts need at least /dev/null.
    unshare -rm /bin/sh -c "
        mount -t proc  proc  '$R/proc' 2>/dev/null || true
        mount -t sysfs sysfs '$R/sys'  2>/dev/null || true
        mount -t tmpfs tmpfs '$R/dev'  2>/dev/null || true
        for n in 'null c 1 3' 'zero c 1 5' 'full c 1 7' 'random c 1 8' 'urandom c 1 9' 'tty c 5 0'; do
            set -- \$n
            mknod -m 666 \"'$R'/dev/\$1\" \$2 \$3 \$4 2>/dev/null || true
        done
        exec chroot '$R' /bin/sh -c '$1'
    "
}

cmd_packages() {
    [ -d "$R/etc" ] || { echo "run 'base' first" >&2; exit 1; }
    echo "== sanity =="
    in_rootfs 'cat /etc/alpine-release; apk --version | head -1'

    echo "== core system packages =="
    in_rootfs "$APK_ADD $PACKAGES_CORE"

    echo "== plasma 6 =="
    in_rootfs "$APK_ADD $PACKAGES_NETWORK"
    in_rootfs "$APK_ADD $PACKAGES_PLASMA"

    echo "== audio (PipeWire)"
    in_rootfs "$APK_ADD $PACKAGES_AUDIO"

    echo "== default apps =="
    in_rootfs "$APK_ADD $PACKAGES_APPS"

    echo "== boot splash (plymouth) =="
    in_rootfs "$APK_ADD $PACKAGES_BOOT"

    echo "== xorg (real hardware) =="
    in_rootfs "$APK_ADD $PACKAGES_INSTALLER"
    in_rootfs "$APK_ADD $PACKAGES_XORG"

    install_qml_runner

    echo "== display (Xvfb + x11vnc) =="
    in_rootfs "$APK_ADD $PACKAGES_DISPLAY"

    # apk may replace /bin/busybox and reset the mode; fix the leftovers and
    # install the Rust userland last so it wins over BusyBox applets.
    fix_inittab
    fix_busybox_suid
    install_userland
    cmd_status
}

# Alpine ships the qml runner binary only in qt6-qtdeclarative-dev, a
# ~350 MiB package whose /usr/lib/qt6/bin/qml symlink is dangling on a non-merged
# /usr. The installer needs exactly one 89 KiB binary from it, so fetch the
# .apk and extract just that, into the path flarium-installer looks for.
install_qml_runner() {
    [ -x "$R/usr/lib/qt6/bin/qml" ] && return 0
    echo "== qml runner (extracted from qt6-qtdeclarative-dev) =="
    in_rootfs 'cd /tmp && apk fetch --no-cache qt6-qtdeclarative-dev >/dev/null && mkdir -p /usr/lib/qt6/bin && tar -xzf qt6-qtdeclarative-dev-*.apk -C / usr/lib/qt6/bin/qml && rm -f qt6-qtdeclarative-dev-*.apk'
    [ -x "$R/usr/lib/qt6/bin/qml" ] || { echo "FATAL: qml runner extraction failed" >&2; exit 1; }
    echo "  present:    /usr/lib/qt6/bin/qml"
}

cmd_small() {
    [ -d "$R/etc" ] || { echo "run 'base' first" >&2; exit 1; }
    echo "== small installer rootfs (setup downloads everything) =="
    pkgs=$(grep -v '^#' "$ROOT/scripts/small-base-packages.txt" | grep -v '^$' | tr '\n' ' ')
    in_rootfs "$APK_ADD $pkgs"
    install_qml_runner
    fix_inittab
    fix_busybox_suid
    install_userland
    cmd_status
}

cmd_display() {
    [ -d "$R/etc" ] || { echo "run 'base' first" >&2; exit 1; }
    echo "== display packages =="
    in_rootfs "$APK_ADD $PACKAGES_DISPLAY"
    fix_busybox_suid
    install_userland
    cmd_status
}

cmd_status() {
    [ -d "$R/etc" ] || { echo "no rootfs yet" >&2; exit 1; }
    echo "== rootfs status =="
    echo "  size:       $(du -sh "$R" 2>/dev/null | cut -f1)"
    echo "  release:    $(cat "$R/etc/alpine-release" 2>/dev/null || echo '?')"
    pkgs=0
    if [ -f "$R/lib/apk/db/installed" ]; then
        pkgs=$(grep -c '^P:' "$R/lib/apk/db/installed" || true)
    fi
    echo "  packages:   $pkgs"
    for b in /usr/bin/cage /usr/bin/seatd /usr/lib/qt6/bin/qml /usr/bin/startplasma-wayland \
             /usr/bin/plasmashell /usr/bin/Xorg /usr/bin/dbus-daemon \
             /usr/bin/pipewire /usr/bin/wireplumber /usr/bin/pipewire-pulse \
             /usr/bin/speaker-test \
             /usr/sbin/plymouthd /usr/bin/plymouth; do
        if [ -x "$R$b" ]; then echo "  present:    $b"; else echo "  MISSING:    $b"; fi
    done
    mods=""
    for d in "$R"/lib/modules/*/; do
        [ -d "$d" ] || continue
        mods="$mods $(basename "$d")"
    done
    echo "  kernel mods:${mods:- none}"
}

# One or more subcommands, in order, so the command the docs give works:
# `scripts/kde-rootfs.sh base packages` unpacks the minirootfs and then
# installs the Plasma stack. Before this loop only the first one ran.
[ $# -gt 0 ] || set -- status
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
