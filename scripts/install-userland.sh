#!/usr/bin/env bash
# Install the Rust userland into a root filesystem tree.
#
#   scripts/install-userland.sh ROOTFS
#
# - uutils coreutils (static musl multicall) replaces every BusyBox applet it
#   provides: /usr/bin/coreutils plus applet links in /bin and /usr/bin.
# - brush replaces /bin/sh (and /bin/ash).
# - flarium-init replaces /sbin/init.
# - flarium-su (setuid root) replaces su, flarium-useradd/-addgroup/-passwd/
#   -chpasswd/-auth replace the login/user tools, flarium-dhcp replaces udhcpc,
#   flarium-ntpd replaces ntpd and flarium-power replaces poweroff/reboot/halt.
#
# BusyBox stays for applets no Rust replacement exists for (mount, umount,
# grep, sed, awk, getty, pkill/pgrep, vi, ...) and is no longer setuid.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
R=${1:?usage: install-userland.sh ROOTFS}

if [ ! -x "$ROOT/cache/userland/bin/coreutils" ] || [ ! -x "$ROOT/cache/userland/bin/brush" ]; then
    bash "$ROOT/scripts/fetch-userland.sh"
fi
if [ ! -x "$ROOT/cache/userland/bin/flarium-init" ]; then
    bash "$ROOT/scripts/build-userland.sh"
fi
U="$ROOT/cache/userland/bin"

mkdir -p "$R/bin" "$R/sbin" "$R/usr/bin" "$R/usr/sbin" "$R/usr/lib/flarium" "$R/usr/local/bin" "$R/usr/local/sbin"

# Standard groups the sessions and setup expect (seatd -g wheel, doas wheel,
# and the wheel/audio/video/input/tty/dialout memberships added for the user).
# The minimal AirBase /etc/group only carries root.
if [ -f "$R/etc/group" ]; then
    for entry in wheel:10 tty:5 audio:18 dialout:20 video:29 input:63; do
        group=${entry%%:*}
        gid=${entry##*:}
        if ! grep -q "^$group:" "$R/etc/group"; then
            printf '%s:x:%s:\n' "$group" "$gid" >> "$R/etc/group"
        fi
    done
fi

# --- coreutils -------------------------------------------------------------
install -m 0755 "$U/coreutils" "$R/usr/bin/coreutils"
applets=$("$U/coreutils" --list)
linked=0
for a in $applets; do
    # Never replace /bin/sh with coreutils; the shell is brush.
    [ "$a" = "sh" ] && continue
    for d in /bin /usr/bin; do
        p="$R$d/$a"
        if [ -L "$p" ]; then
            tgt=$(readlink "$p" || true)
            case "$tgt" in
                *busybox*)
                    ln -sfn /usr/bin/coreutils "$p"
                    linked=$((linked + 1))
                    ;;
            esac
        elif [ ! -e "$p" ]; then
            ln -sfn /usr/bin/coreutils "$p"
            linked=$((linked + 1))
        fi
    done
done
echo "  coreutils: /usr/bin/coreutils, $linked applet links"

# --- brush shell -----------------------------------------------------------
install -m 0755 "$U/brush" "$R/bin/brush"
rm -f "$R/bin/sh" "$R/bin/ash"
ln -sfn /bin/brush "$R/bin/sh"
ln -sfn /bin/brush "$R/bin/ash"
if [ -e "$R/usr/bin/sh" ] || [ -L "$R/usr/bin/sh" ]; then
    rm -f "$R/usr/bin/sh"
    ln -sfn /bin/brush "$R/usr/bin/sh"
fi
echo "  shell:     /bin/sh -> /bin/brush ($("$U/brush" --version | head -1))"

# --- OpenFiddles Rust tools ------------------------------------------------
for b in flarium-init flarium-initrd flarium-useradd flarium-addgroup \
         flarium-passwd flarium-chpasswd flarium-auth flarium-su \
         flarium-dhcp flarium-ntpd flarium-power; do
    install -m 0755 "$U/$b" "$R/usr/bin/$b"
done
install -m 0755 "$U/flarium-initrd" "$R/usr/lib/flarium/flarium-initrd"
# Non-setuid copy for root-invoked su (flarium-session): works even when the
# rootfs is a 9p preview owned by a host user, where a setuid bit would make
# the binary run as that user instead of root.
install -m 0755 "$U/flarium-su" "$R/usr/lib/flarium/flarium-su"

# init, su, login/user/naming tools
rm -f "$R/sbin/init"
ln -sfn /usr/bin/flarium-init "$R/sbin/init"
chmod 4755 "$R/usr/bin/flarium-su"
rm -f "$R/bin/su" "$R/usr/bin/su"
ln -sfn /usr/bin/flarium-su "$R/bin/su"
ln -sfn /usr/bin/flarium-su "$R/usr/bin/su"

# udhcpc-style name and ntpd name point at the Rust tools too.
for old in /sbin/udhcpc /usr/sbin/udhcpc /bin/udhcpc /usr/bin/udhcpc; do
    if [ -L "$R$old" ]; then rm -f "$R$old"; fi
done
ln -sfn /usr/bin/flarium-dhcp "$R/usr/sbin/udhcpc"
for old in /sbin/ntpd /usr/sbin/ntpd /bin/ntpd /usr/bin/ntpd; do
    if [ -L "$R$old" ]; then rm -f "$R$old"; fi
done
ln -sfn /usr/bin/flarium-ntpd "$R/usr/sbin/ntpd"
ln -sfn /usr/bin/flarium-ntpd "$R/usr/bin/ntpd"

# poweroff / reboot / halt
for n in poweroff reboot halt; do
    for d in /bin /sbin /usr/bin /usr/sbin; do
        p="$R$d/$n"
        if [ -L "$p" ] || [ ! -e "$p" ]; then
            rm -f "$p"
            ln -sfn /usr/bin/flarium-power "$p"
        fi
    done
done

# BusyBox remains only for applets without a Rust replacement; it is no
# longer setuid because flarium-su is the setuid helper now.
if [ -e "$R/bin/busybox" ]; then
    chmod 0755 "$R/bin/busybox"
fi
echo "  init:      /sbin/init -> $(readlink "$R/sbin/init" 2>/dev/null || echo flarium-init)"
echo "  su:        /bin/su -> $(readlink "$R/bin/su" 2>/dev/null || echo flarium-su) (setuid $(stat -c %a "$R/usr/bin/flarium-su"))"

# FlairiumOS's own default apps: build from apps/ (std-only Rust, musl) and
# install them with their QML windows, .desktop entries and icons. This runs
# for every image variant, so Minimal/tty and the installer image carry them.
if [ -x "$ROOT/scripts/install-flarium-apps.sh" ]; then
    bash "$ROOT/scripts/install-flarium-apps.sh" "$R"
fi
