#!/usr/bin/env bash
# Build a single raw disk image that boots FlariumOS on a real x86_64 machine.
#
#   scripts/disk-image.sh                 -> dist/flarium-disk.img
#   scripts/disk-image.sh --out /path/to/flarium.img
#
# Write the result to a USB stick with dd and boot it on a PC. The image is a
# GPT disk:
#
#   1  BIOS boot     1 MiB   GRUB core.img, for a machine that boots in BIOS mode
#   2  EFI system   64 MiB   FAT32 with /EFI/BOOT/BOOTX64.EFI, for UEFI
#   3  Flarium      rest     ext4, LABEL=flarium: Plasma rootfs, kernel, initramfs
#
# Both bootloaders are real GRUB, built with grub-mkimage for i386-pc and
# x86_64-efi, and both read the same /boot/grub/grub.cfg from the ext4
# partition. The rootfs is the one scripts/kde-rootfs.sh builds, not a copy; the
# kernel is EmberKen at /boot/vmlinuz-ember, the only kernel in the
# image (Alpine's linux-lts is dropped; see EMBERKEN_VERSION).
#
# No root is needed: the ext4 filesystem is built in a plain file with
# mke2fs -d, the FAT ESP is written into the image with mkfs.vfat --offset and
# mtools, and the partition table with scripts/mkgpt.py. The QEMU/noVNC path is
# not used here at all.
# image_bytes, root_lba, esp_lba, bios_lba and bios_bytes are set by the eval of
# the scripts/mkgpt.py output below. shellcheck cannot follow that, so SC2154 is
# off for this file.
# shellcheck disable=SC2154
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

R="${FLARIUM_ROOTFS_DIR:-$ROOT/base/kde-rootfs}"
VARIANT="${FLARIUM_VARIANT:-full}"
WORK="$ROOT/.build/disk"
OUT="$ROOT/dist/flarium-disk.img"
KEEP_STAGE=0

while [ $# -gt 0 ]; do
    case "$1" in
        --out) OUT="$2"; shift 2 ;;
        --keep-stage) KEEP_STAGE=1; shift ;;
        -h|--help)
            sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
            exit 0 ;;
        *) echo "disk-image: unknown argument '$1'" >&2; exit 1 ;;
    esac
done

[ -d "$R/etc" ] || {
    echo "disk-image: no Plasma rootfs at $R" >&2
    echo "  run: scripts/kde-rootfs.sh base packages (or base small)" >&2
    exit 1
}
[ -s "$R/boot/vmlinuz-ember" ] || {
    echo "disk-image: FATAL: $R/boot/vmlinuz-ember missing." >&2
    echo "  The image boots EmberKen only; Alpine's linux-lts is dropped" >&2
    echo "  and there is no fallback. Fetch + install the pinned kernel:" >&2
    echo "    scripts/fetch-emberken.sh" >&2
    echo "    scripts/install-flarium-kernel.sh --artifact cache/emberken/<tag>" >&2
    exit 1
}
[ -x "$ROOT/cache/busybox" ] || {
    echo "disk-image: cache/busybox missing: run ./scripts/fetch-sources.sh" >&2
    exit 1
}

TOOLS="$ROOT/toolchain/disk"
export LD_LIBRARY_PATH="$TOOLS/usr/lib/x86_64-linux-gnu:$TOOLS/usr/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
# GRUB, mkfs.vfat and mtools come from ./toolchain/disk (scripts/setup-disk-tools.sh).
export PATH="$TOOLS/usr/bin:$TOOLS/usr/sbin:$PATH"
MKE2FS=$(command -v mke2fs || true)
[ -n "$MKE2FS" ] || { echo "disk-image: mke2fs not found (install e2fsprogs)" >&2; exit 1; }

if [ ! -x "$TOOLS/usr/bin/grub-mkimage" ] || [ ! -x "$TOOLS/usr/sbin/mkfs.vfat" ] \
   || [ ! -x "$TOOLS/usr/bin/mcopy" ]; then
    echo "== [0/6] host tools for the disk image =="
    bash scripts/setup-disk-tools.sh
fi

# The module tree must be EmberKen's, named by the install step -- not
# whatever tree a stale rootfs happens to hold first.
KVER=$(sed -n 's/^KERNEL_RELEASE=//p' "$R/etc/flarium-kernel" 2>/dev/null | head -1)
if [ -z "$KVER" ] || [ ! -d "$R/lib/modules/$KVER" ]; then
    echo "disk-image: FATAL: no EmberKen module tree in $R (KERNEL_RELEASE='${KVER:-unset}')." >&2
    echo "  Run scripts/fetch-emberken.sh + scripts/install-flarium-kernel.sh." >&2
    exit 1
fi
case "$KVER" in
    # Trailing + is setlocalversion's dirty-tree marker from the
    # EmberKen Actions build (6.12.121-flarium-ember+).
    *-flarium-ember|*-flarium-ember+) ;;
    *) echo "disk-image: FATAL: KERNEL_RELEASE=$KVER is not an EmberKen release" >&2; exit 1 ;;
esac

# Secure Boot (docs/secure-boot.md): signed only when the full set is given
# (shim + MokManager + MOK key/cert, normally from CI secrets). Unset = the
# unsigned fallback image, unchanged. Partial config fails, never half-signs.
SB=0
if [ -n "${FLARIUM_SB_SHIM:-}${FLARIUM_SB_MM:-}${FLARIUM_SB_KEY:-}${FLARIUM_SB_CERT:-}" ]; then
    for v in FLARIUM_SB_SHIM FLARIUM_SB_MM FLARIUM_SB_KEY FLARIUM_SB_CERT; do
        eval "val=\${$v:-}"
        [ -s "$val" ] || { echo "disk-image: FATAL: $v='$val' missing (Secure Boot needs shim+mm+key+cert, docs/secure-boot.md)" >&2; exit 1; }
    done
    command -v sbsign >/dev/null || { echo "disk-image: FATAL: sbsign not found (apt install sbsigntool)" >&2; exit 1; }
    SB=1
    echo "Secure Boot: signing Flybuc + EmberKen with MOK (shim chain)"
else
    echo "Secure Boot: unsigned image (fallback; set FLARIUM_SB_* to sign, docs/secure-boot.md)"
fi

echo "== [1/6] stage the root filesystem =="
# Fresh rootfs may not have /usr/local/bin yet; install(1) without -D
# fails instantly on a missing destination directory.
mkdir -p "$R/usr/local/bin" "$R/usr/local/share" "$R/etc" "$R/boot"
# The image must boot by itself, so it gets the same session files
# scripts/kde-boot.sh installs into the rootfs before a QEMU boot. The desktop
# is the packaged Plasma 6 one: no panel layout and no KWin script are
# installed. The boot splash is Flarium's own theme, installed below.
install -m 0755 rootfs-kde/flarium-session "$R/usr/local/bin/flarium-session"
install -m 0755 rootfs-kde/flarium-login   "$R/usr/local/bin/flarium-login"
install -m 0755 rootfs-kde/flarium-setup   "$R/usr/local/bin/flarium-setup"
install -m 0755 rootfs-kde/flarium-mode    "$R/usr/local/bin/flarium-mode"
install -m 0755 rootfs-kde/flarium-update  "$R/usr/local/bin/flarium-update"
install -m 0755 rootfs-kde/flarium-update-notify "$R/usr/local/bin/flarium-update-notify"
install -m 0755 rootfs-kde/flarium-x11     "$R/usr/local/bin/flarium-x11"
install -m 0755 rootfs-kde/flarium-spacecheck "$R/usr/local/bin/flarium-spacecheck"
install -m 0755 rootfs-kde/flarium-network    "$R/usr/local/bin/flarium-network"
install -m 0755 rootfs-kde/flarium-secureboot "$R/usr/local/bin/flarium-secureboot"
install -m 0755 rootfs-kde/flarium-clock      "$R/usr/local/bin/flarium-clock"
install -m 0755 rootfs-kde/flarium-audio      "$R/usr/local/bin/flarium-audio"
# Android apps via Waydroid (docs/waydroid.md): the wrapper ships in
# the image, waydroid itself installs on demand -- the Android image
# is several hundred MB and needs a Wayland session + real boot.
install -m 0755 rootfs-kde/flarium-waydroid   "$R/usr/local/bin/flarium-waydroid"
# The flarium command, so `flarium version` and `flarium report` work on the
# booted machine: there is no VERSION file and no git there, so it reads the
# build block scripts/build-info.sh writes below.
install -m 0755 flarium "$R/usr/local/bin/flarium"
mkdir -p "$R/etc/flarium"
install -m 0755 aircake.py "$R/usr/local/bin/aircake"
install -m 0644 packages.conf "$R/etc/aircake.conf"

# Plymouth reads its theme from here, in the initramfs and in the booted system.
mkdir -p "$R/etc/plymouth"
install -m 0644 rootfs-kde/plymouthd.conf "$R/etc/plymouth/plymouthd.conf"
# The Flarium splash: the theme directory and its background, rendered from the
# wallpaper. Theme=flarium above is the name of that directory.
scripts/plymouth-theme.sh "$R"

# Flarium's look: one wallpaper, one colour scheme, and the About entry with
# this build's version block. The wallpaper is a real SVG in the repository, so
# it is sharp at every screen size; nothing is drawn at boot.
WALL="$ROOT/rootfs-kde/wallpapers/Flarium"
if [ ! -r "$WALL/contents/images/flarium-wallpaper.svg" ]; then
    echo "disk-image: $WALL/contents/images/flarium-wallpaper.svg is missing" >&2
    exit 1
fi
mkdir -p "$R/usr/share/wallpapers" "$R/usr/share/color-schemes" \
         "$R/usr/share/applications" "$R/usr/share/flarium"
rm -rf "$R/usr/share/wallpapers/Flarium"
cp -a "$WALL" "$R/usr/share/wallpapers/Flarium"
install -m 0644 rootfs-kde/color-schemes/Flarium.colors "$R/usr/share/color-schemes/Flarium.colors"
install -m 0644 rootfs-kde/flarium-about.qml "$R/usr/share/flarium/flarium-about.qml"
install -m 0644 rootfs-kde/flarium-about.desktop "$R/usr/share/applications/flarium-about.desktop"
install -m 0755 rootfs-kde/flarium-about "$R/usr/local/bin/flarium-about"
install -m 0644 rootfs-kde/flarium-setup.qml "$R/usr/share/flarium/flarium-setup.qml"
install -m 0755 rootfs-kde/flarium-runtimes "$R/usr/local/bin/flarium-runtimes"
install -m 0755 rootfs-kde/flarium-setup-window "$R/usr/local/bin/flarium-setup-window"
# Cage single-window installer wizard + large-payload mechanism
# (docs/installer.md): wizard QML, launcher, payload verifier/installer.
install -m 0644 rootfs-kde/flarium-installer.qml "$R/usr/share/flarium/flarium-installer.qml"
install -m 0755 rootfs-kde/flarium-installer "$R/usr/local/bin/flarium-installer"
install -m 0755 rootfs-kde/flarium-payloads "$R/usr/local/bin/flarium-payloads"
install -m 0755 rootfs-kde/flarium-install "$R/usr/local/bin/flarium-install.py"
# AirDrivers (.aird) installer tools + the real driver catalogue (docs/aird.md).
install -m 0755 scripts/flarium-aird.py "$R/usr/local/bin/flarium-aird.py"
install -m 0755 scripts/flarium-installer-essentials.py "$R/usr/local/bin/flarium-installer-essentials.py"
mkdir -p "$R/usr/share/flarium/drivers"
cp -a drivers/. "$R/usr/share/flarium/drivers/"
install -m 0644 rootfs-kde/flarium-install.rs "$R/usr/share/flarium/flarium-install.rs"
install -m 0755 rootfs-kde/flarium-installer-session "$R/usr/local/bin/flarium-installer-session"
# Large .airp payloads on the medium (android-runtime, desktops, ...):
# included only when the build provides a payloads/ directory.
if [ -n "${FLARIUM_PAYLOADS_DIR:-}" ] && [ -f "$FLARIUM_PAYLOADS_DIR/payloads.json" ]; then
    mkdir -p "$R/usr/share/flarium/payloads"
    cp -a "$FLARIUM_PAYLOADS_DIR"/. "$R/usr/share/flarium/payloads/"
fi
# Mobile session body + Ember seed (wallpaper/scheme/home icons on
# first boot); the desktop-mobile package carries the same script
# for machines that switch to Mobile after install.
install -m 0755 rootfs-kde/flarium-mobile "$R/usr/local/bin/flarium-mobile"
install -m 0755 rootfs-kde/flarium-mobile-run "$R/usr/local/bin/flarium-mobile-run"
# Light (Xfce) branding: Flarium GTK/xfwm4 theme, ember icon theme,
# wallpaper, panel/menu/terminal seeds. The desktop-xfce package
# carries the same files for machines that switch to Light later;
# flarium-xfce-seed applies them once per home.
mkdir -p "$R/usr/share/themes" "$R/usr/share/icons" \
    "$R/usr/share/flarium/xfce" "$R/usr/share/backgrounds/flarium"
rm -rf "$R/usr/share/themes/Flarium" "$R/usr/share/icons/Flarium"
cp -a rootfs-kde/xfce/themes/Flarium "$R/usr/share/themes/Flarium"
cp -a rootfs-kde/xfce/icons/Flarium "$R/usr/share/icons/Flarium"
cp -a rootfs-kde/xfce/xfconf rootfs-kde/xfce/terminal "$R/usr/share/flarium/xfce/"
install -m 0644 rootfs-kde/wallpapers/Flarium/contents/images/flarium-wallpaper.svg \
    "$R/usr/share/backgrounds/flarium/flarium-wallpaper.svg"
install -m 0644 rootfs-kde/xfce/wallpaper/flarium-wallpaper.png \
    "$R/usr/share/backgrounds/flarium/flarium-wallpaper.png"
# No /usr/local/bin/flarium-xfce-seed here: the desktop-xfce
# package owns that path (AirCake refuses to overwrite unowned
# files), and setup installs the package before applying Light.
# Mobile shell Ember overrides: status bar + navigation/task bar
# containments (solid ink, ember line), Flarium Plasma theme and
# look-and-feel. /usr/local/share is searched before /usr/share, so
# these shadow Alpine's stock Plasma Mobile QML without forking it.
mkdir -p "$R/usr/local/share/plasma"
cp -a rootfs-kde/mobile-shell/plasmoids "$R/usr/local/share/plasma/"
cp -a rootfs-kde/mobile-shell/desktoptheme "$R/usr/local/share/plasma/"
cp -a rootfs-kde/mobile-shell/look-and-feel "$R/usr/local/share/plasma/"
cp -a rootfs-kde/mobile-shell/shells "$R/usr/local/share/plasma/"
mkdir -p "$R/usr/local/share/kwin/effects"
cp -a rootfs-kde/mobile-shell/kwin-effects/mobiletaskswitcher "$R/usr/local/share/kwin/effects/"
# Flarium Motion: spring window open/close KWin effect + QML spring
# (docs/motion.md). Solid, blur-free; skel kwinrc enables it.
cp -a rootfs-kde/kwin-effects/flarium-motion "$R/usr/local/share/kwin/effects/"
mkdir -p "$R/usr/local/share/flarium/motion"
install -m 0644 rootfs-kde/motion/FlariumSpring.qml "$R/usr/local/share/flarium/motion/FlariumSpring.qml"
install -m 0644 rootfs-kde/motion/FlariumMotionPresets.qml "$R/usr/local/share/flarium/motion/FlariumMotionPresets.qml"
mkdir -p "$R/usr/share/icons/hicolor/256x256/apps" "$R/usr/share/icons/hicolor/128x128/apps" "$R/usr/share/icons/hicolor/64x64/apps"
install -m 0644 assets/logo/ember-logo-256.png "$R/usr/share/icons/hicolor/256x256/apps/flarium-ember.png"
install -m 0644 assets/logo/ember-logo-128.png "$R/usr/share/icons/hicolor/128x128/apps/flarium-ember.png"
install -m 0644 assets/logo/ember-logo-64.png "$R/usr/share/icons/hicolor/64x64/apps/flarium-ember.png"
install -m 0644 rootfs-kde/flarium-mode.desktop "$R/usr/share/applications/flarium-mode.desktop"
install -m 0644 rootfs-kde/flarium-update.desktop "$R/usr/share/applications/flarium-update.desktop"
install -m 0644 rootfs-kde/flarium-waydroid.desktop "$R/usr/share/applications/flarium-waydroid.desktop"
# doas for wheel: the setup user can become root with their own
# password, which is how the Desktop Mode screen installs a profile
# on a machine whose root password may be locked.
mkdir -p "$R/etc/doas.d"
install -m 0644 rootfs-kde/doas-flarium.conf "$R/etc/doas.d/flarium.conf"
install -m 0755 rootfs-kde/flarium-desktop "$R/usr/local/bin/flarium-desktop"
# Flarium desktop defaults: panel layout with working pins (stock pins
# Discover, which is not installed) and /etc/skel user defaults (mimeapps,
# night light, user dirs). /usr/local/share is searched before /usr/share,
# so the layout template overrides Plasma's stock one.
mkdir -p "$R/usr/local/share/plasma/layout-templates/org.kde.plasma.desktop.defaultPanel/contents" "$R/etc/skel"
install -m 0644 rootfs-kde/layout-templates/org.kde.plasma.desktop.defaultPanel/contents/layout.js \
    "$R/usr/local/share/plasma/layout-templates/org.kde.plasma.desktop.defaultPanel/contents/layout.js"
cp -a rootfs-kde/skel/. "$R/etc/skel/"

sh scripts/build-info.sh "$R"
echo "  look:   wallpaper Flarium (SVG), colour scheme Flarium, About Flarium menu entry"

if [ ! -x "$R/usr/sbin/plymouthd" ]; then
    echo "disk-image: plymouth is not in $R, so the root has no boot splash" >&2
    echo "  run: scripts/kde-rootfs.sh base packages" >&2
    exit 1
fi
# tty1 runs the first-boot setup, which execs flarium-login once the machine
# is named. A boot whose /etc/flarium/setup.conf says DONE=1 goes straight to
# the login prompt, and the session starts after the password check.
# Small image boots straight into the cage installer (setup downloads
# the desktop); full image keeps the tty setup wizard.
TTY1_BIN=flarium-setup
[ "$VARIANT" = small ] && TTY1_BIN=flarium-installer-session
sed -i "s|^tty1::respawn:.*|tty1::respawn:/usr/local/bin/$TTY1_BIN|" "$R/etc/inittab"
grep -q "^tty1::respawn:/usr/local/bin/$TTY1_BIN" "$R/etc/inittab" || echo "tty1::respawn:/usr/local/bin/$TTY1_BIN" >> "$R/etc/inittab"
echo "  tty1 -> $(grep '^tty1' "$R/etc/inittab")"
# A serial console login on ttyS0. The boot already writes its log to the first
# serial port, and a machine with no working display can then be reached
# with a null-modem cable. Alpine ships the line commented; uncomment or add it.
if ! grep -q '^ttyS0::respawn:.*getty' "$R/etc/inittab" 2>/dev/null; then
    sed -i 's|^#\?ttyS0::respawn:.*|ttyS0::respawn:/sbin/getty -L 115200 ttyS0 vt100|' "$R/etc/inittab"
fi
grep -q '^ttyS0::respawn:.*getty' "$R/etc/inittab" || echo "ttyS0::respawn:/sbin/getty -L 115200 ttyS0 vt100" >> "$R/etc/inittab"
echo "  ttyS0 -> $(grep '^ttyS0' "$R/etc/inittab")"

echo "== [2/6] initramfs (busybox + storage drivers) =="
I="$WORK/initramfs"
rm -rf "$I"
mkdir -p "$I/bin" "$I/sbin" "$I/lib/modules/$KVER" "$I/proc" "$I/sys" "$I/dev" "$I/newroot"
install -m 0755 "$ROOT/cache/busybox" "$I/bin/busybox"
# losetup is for the release CD: the Flarium root there is a partition of the
# optical device, which Linux only exposes through a loop device with -P.
for a in sh mount umount switch_root cat ls sleep cut tr head grep insmod modprobe mkdir chmod sed mknod uname chroot pgrep losetup; do
    ln -sf /bin/busybox "$I/bin/$a"
done
ln -sf /bin/busybox "$I/sbin/modprobe"
ln -sf /bin/busybox "$I/sbin/switch_root"

# Every driver a disk or a USB stick needs before the real root exists, with
# its dependency closure taken from the rootfs's own module tree.
# The transport modules matter as much as the drivers: virtio_blk alone gives
# no device without virtio_pci, and a USB stick needs xhci-hcd plus usb-storage.
# drm, simpledrm and the two emulator display drivers are for the boot splash:
# Plymouth needs a DRM node before the real root exists, and on a UEFI machine
# simpledrm is the framebuffer the firmware hands over.
# cdrom, sr_mod, loop and isofs are for the release ISO: booted from a CD the
# Flarium root is a partition of the optical device, which Linux exposes only
# through a loop device with partition scanning (see the CD branch in
# rootfs-disk/init).
modules="ext4 virtio_blk virtio_pci virtio_pci_legacy_dev virtio_pci_modern_dev \
         ahci ata_piix sd_mod cdrom sr_mod loop isofs nvme usb-storage uas xhci-hcd ehci-pci ohci-pci uhci-hcd \
         drm drm_kms_helper simpledrm bochs virtio-gpu"
copied=0
for m in $modules; do
    for f in $(modprobe -S "$KVER" -d "$R" --show-depends "$m" 2>/dev/null | awk '/^insmod / { print $2 }'); do
        rel=${f#"$R"}
        dest="$I$rel"
        dest=${dest%.gz}
        [ -e "$dest" ] && continue
        mkdir -p "$(dirname "$dest")"
        case "$f" in
            *.gz) gunzip -c "$f" > "$dest" ;;
            *)    cp "$f" "$dest" ;;
        esac
        copied=$((copied + 1))
    done
done
[ "$copied" -gt 0 ] || { echo "disk-image: no modules copied from $R/lib/modules/$KVER" >&2; exit 1; }
depmod -b "$I" "$KVER" 2>/dev/null || true
echo "  $copied modules ($KVER), modules.dep $(stat -c%s "$I/lib/modules/$KVER/modules.dep") bytes"

install -m 0755 rootfs-disk/init "$I/init"
mkdir -p dist
INITRD="$WORK/flarium-initramfs.gz"
python3 scripts/mkcpio.py "$I" | gzip -9 > "$INITRD"
echo "  $INITRD $(du -h "$INITRD" | cut -f1)"

echo "== [3/6] root filesystem tree =="
S="$WORK/root"
rm -rf "$S"
# Packages can install setuid helpers with no owner-read bit (for example
# /bin/bbsuid).  GNU cp is allowed to copy execute-only files with root
# privileges, but this build intentionally runs as the CI user, so make all
# staged regular files readable before copying while preserving their other
# modes (including setuid/setgid).
find "$R" -xdev -type f -exec chmod u+r {} +
cp -a --no-preserve=ownership --reflink=auto "$R/." "$S/"
# The rootfs doubles as the build/test chroot, so it accumulates cargo
# caches, scratch builds and screenshots. None of that ships.
# The Alpine kernel is dropped: even a stale local rootfs must not
# smuggle vmlinuz-lts or its module tree into the image. EmberKen
# ($KVER) is the only kernel that ships.
rm -f "$S/boot/vmlinuz-lts"
for d in "$S"/lib/modules/*/; do
    [ -d "$d" ] || continue
    [ "$(basename "$d")" = "$KVER" ] || rm -rf "$d"
done
[ ! -e "$S/boot/vmlinuz-lts" ] || { echo "disk-image: FATAL: vmlinuz-lts still staged" >&2; exit 1; }
rm -rf "$S"/tmp/* "$S"/home/*/.cargo "$S"/home/*/.cache \
       "$S"/root/flarium-setup "$S"/root/flarium-notes "$S"/root/crate-test \
       "$S"/root/*.xwd "$S"/var/cache/apk/*
install -m 0644 "$INITRD" "$S/boot/flarium-initramfs.gz"
printf 'FlariumOS disk image. Built by scripts/disk-image.sh; do not edit.\n' > "$S/etc/flarium-disk"
printf '%s\n' "$VARIANT" > "$S/etc/flarium-variant"

cat > "$S/etc/fstab" <<'FSTAB'
# FlariumOS disk image. The root is mounted by the initramfs.
LABEL=flarium   /          ext4    rw,relatime              0 1
proc            /proc      proc    defaults                 0 0
sysfs           /sys       sysfs   defaults                 0 0
devpts          /dev/pts   devpts  defaults                 0 0
tmpfs           /dev/shm   tmpfs   mode=1777                0 0
tmpfs           /tmp       tmpfs   mode=1777                0 0
tmpfs           /run       tmpfs   mode=755                 0 0
FSTAB

mkdir -p "$S/boot/grub"
# Flybuc licence/source notice, shipped on every image (GPLv3 duty).
mkdir -p "$S/boot/flybuc"
cat > "$S/boot/flybuc/README.txt" <<'FLYBUC'
Flybuc - the FlairiumOS bootloader
==================================
Flybuc is OpenFiddles' name, theme and configuration layer for the
bootloader shipped with FlairiumOS. It is based on GNU GRUB, which is
free software: you can redistribute it and/or modify it under the terms
of the GNU General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any
later version. GNU GRUB is distributed WITHOUT ANY WARRANTY.

Flybuc does not relicense GRUB and claims no ownership of it; GRUB
copyright notices stay intact. Corresponding source: the GRUB version
used by the image build (see scripts/setup-disk-tools.sh), upstream at
https://www.gnu.org/software/grub/ , and FlairiumOS's own theme/config
in https://gitlab.com/openfiddles/FlairiumOS (docs/bootloader.md).
FLYBUC
# The menu font, so GRUB can use its graphical terminal. It is guarded in
# grub.cfg: if the font is missing, GRUB keeps its text menu.
if [ -f "$TOOLS/usr/share/grub/unicode.pf2" ]; then
    install -m 0644 "$TOOLS/usr/share/grub/unicode.pf2" "$S/boot/grub/unicode.pf2"
fi

# The boot selection screen: the theme directory GRUB's gfxmenu reads. The
# background is rendered from the wallpaper SVG, so the menu shows the same
# picture the desktop does and follows it when it changes. Both are guarded in
# grub.cfg, so an image built without them still boots with the text menu.
THEME="$S/boot/grub/themes/flarium"
if [ -f "$S/boot/grub/unicode.pf2" ]; then
    install -d "$THEME"
    install -m 0644 rootfs-disk/grub-theme/theme.txt "$THEME/theme.txt"
    # OpenFiddles sky/ember icons + selection/progress slices, generated flat in code.
    python3 scripts/grub-theme-assets.py "$THEME" >/dev/null
    # FlairiumOS cursive wordmark over the title; EmberKen gem-E flame
    # as the flarium/emberken menu icons (overrides the generated disc).
    install -m 0644 rootfs-disk/grub-theme/logo.png "$THEME/logo.png"
    install -m 0644 rootfs-disk/grub-theme/icons/flarium.png "$THEME/icons/flarium.png"
    install -m 0644 rootfs-disk/grub-theme/icons/emberken.png "$THEME/icons/emberken.png"
    python3 scripts/boot-theme.py --svg "$WALL/contents/images/flarium-wallpaper.svg" \
        --out "$THEME/background.png" >/dev/null
    # A theme without its background is a black menu, which is worse than the
    # text one: keep it only when the render produced a file.
    if [ -s "$THEME/background.png" ]; then
        echo "  boot menu: Flybuc themed menu, $(stat -c%s "$THEME/background.png") byte background from the Flarium wallpaper"
    else
        rm -rf "$THEME"
        echo "  boot menu: background render failed, GRUB keeps its text menu" >&2
    fi
fi

# gfxpayload=keep passes the mode GRUB set to the kernel, so the firmware
# framebuffer survives into the kernel and Plymouth has one surface from the
# menu to the desktop. quiet hides the kernel log behind the splash; splash is
# the word Plymouth and the initramfs act on. The serial console stays on for
# a machine with no display, and Flarium's own progress lines then go there.
#
# Boot selection: a themed GRUB menu, on both firmware types. It is the
# visible choice, with three short entries, instead of a hidden menu that
# needs a key at the right moment: a stick that needs a held key to recover
# is a support call, and a menu nobody sees is not a screen.
# gfxmenu is only loaded when the theme files are on the root, so a GRUB built
# without the theme modules, or a machine with no usable video mode, keeps the
# plain text menu and still boots. Plymouth then covers the wait after the entry
# is chosen.
cat > "$S/boot/grub/grub.cfg" <<'GRUBCFG'
# Flybuc - the FlairiumOS bootloader (based on GNU GRUB, GPLv3).
# Read for both BIOS and UEFI, from the ext4 root partition.
set flybuc_version="0.1"
set timeout=8
set default=0

set gfxmode=auto
set gfxpayload=keep
insmod all_video
insmod gfxterm
insmod font
insmod png
if loadfont ($root)/boot/grub/unicode.pf2; then
    terminal_output gfxterm serial
    if [ -f ($root)/boot/grub/themes/flarium/theme.txt ]; then
        insmod gfxmenu
        set theme=($root)/boot/grub/themes/flarium/theme.txt
    fi
fi
export theme

menuentry "Start FlariumOS" --class flarium {
    linux /boot/vmlinuz-ember flarium.root=auto quiet splash console=tty0 console=ttyS0,115200 rw
    initrd /boot/flarium-initramfs.gz
}

submenu "Desktop profile for this boot" --class full {
    menuentry "Full - KDE Plasma" --class full {
        linux /boot/vmlinuz-ember flarium.root=auto flarium.profile=full quiet splash console=tty0 console=ttyS0,115200 rw
        initrd /boot/flarium-initramfs.gz
    }
    menuentry "Light - Xfce" --class light {
        linux /boot/vmlinuz-ember flarium.root=auto flarium.profile=light quiet splash console=tty0 console=ttyS0,115200 rw
        initrd /boot/flarium-initramfs.gz
    }
    menuentry "Minimal - text desktop" --class minimal {
        linux /boot/vmlinuz-ember flarium.root=auto flarium.profile=minimal quiet splash console=tty0 console=ttyS0,115200 rw
        initrd /boot/flarium-initramfs.gz
    }
    menuentry "Mobile - Plasma Mobile" --class mobile {
        linux /boot/vmlinuz-ember flarium.root=auto flarium.profile=mobile flarium.orientation=portrait quiet splash console=tty0 console=ttyS0,115200 rw
        initrd /boot/flarium-initramfs.gz
    }
    menuentry "Landscape desktop" --class full {
        linux /boot/vmlinuz-ember flarium.root=auto flarium.orientation=landscape quiet splash console=tty0 console=ttyS0,115200 rw
        initrd /boot/flarium-initramfs.gz
    }
}

# EmberKen is the only kernel (Alpine linux-lts dropped 2026-12-12):
# default, profiles and safe mode all boot /boot/vmlinuz-ember.
menuentry "FlariumOS (EmberKen kernel)" --class emberken {
    linux /boot/vmlinuz-ember flarium.root=auto quiet splash console=tty0 console=ttyS0,115200 rw
    initrd /boot/flarium-initramfs.gz
}

menuentry "About Flybuc" --class flybuc {
    echo "Flybuc $flybuc_version - the FlairiumOS bootloader"
    echo "Based on GNU GRUB, free software under the GNU GPLv3."
    echo "Source and licence notices: /boot/flybuc/ on this disk,"
    echo "docs/bootloader.md in the FlairiumOS repository."
    sleep 8
}

# Recovery: the same root, but the session stops at a root shell on the console
# instead of starting Plasma. Nothing is repaired automatically.
menuentry "FlariumOS safe mode" --class safe {
    linux /boot/vmlinuz-ember flarium.root=auto flarium.safe=1 quiet splash console=tty0 console=ttyS0,115200 rw
    initrd /boot/flarium-initramfs.gz
}
GRUBCFG

# Early config, built into both GRUB images: find the root by label, then read
# the menu from it. No hard-coded partition numbers, so the stick can be sda,
# sdb or an NVMe disk and the same image still boots. Keep this to plain
# commands that are built into the image: the early config runs before the
# normal shell, so if/else and friends are not available to it.
cat > "$WORK/grub-early.cfg" <<'EARLY'
serial --unit=0 --speed=115200
terminal_input console serial
terminal_output console serial
search --no-floppy --label --set=root flarium
configfile ($root)/boot/grub/grub.cfg
EARLY

# GRUB 2.12 has no initrd module: the linux module provides both the linux and
# the initrd command. Everything the menu needs is built into the image, so the
# root partition does not have to carry a GRUB module directory.
# png is the module that reads the theme background; gfxmenu draws it. Both
# are in every image, so the menu is the same on a BIOS and on a UEFI machine.
BIOS_MODULES=(biosdisk part_gpt ext2 search search_label configfile normal linux
              echo test sleep boot minicmd serial terminal all_video video vga
              gfxterm font gfxmenu png)
EFI_MODULES=(efi_gop efi_uga part_gpt ext2 search search_label configfile normal linux
             echo test sleep boot minicmd serial terminal all_video video
             gfxterm font gfxmenu png)

grub-mkimage -O i386-pc -o "$WORK/core.img" -c "$WORK/grub-early.cfg" \
    -d "$TOOLS/usr/lib/grub/i386-pc" -p /boot/grub "${BIOS_MODULES[@]}"
# Shim 15.7+ checks the second-stage image's SBAT metadata and refuses a
# grubx64.efi with no .sbat section (docs/secure-boot.md).
grub-mkimage -O x86_64-efi -o "$WORK/BOOTX64.EFI" -c "$WORK/grub-early.cfg" \
    -s "$ROOT/rootfs-disk/grub-sbat.csv" \
    -d "$TOOLS/usr/lib/grub/x86_64-efi" -p /boot/grub "${EFI_MODULES[@]}"

if [ "$SB" -eq 1 ]; then
    bash scripts/secure-boot-sign.sh "$FLARIUM_SB_KEY" "$FLARIUM_SB_CERT" "$S/boot/vmlinuz-ember"
    install -m 0644 "$FLARIUM_SB_CERT" "$S/boot/flybuc/flarium-mok.pem"
    if [ -s "${FLARIUM_SB_CERT_DER:-}" ]; then
        install -m 0644 "$FLARIUM_SB_CERT_DER" "$S/boot/flybuc/flarium-mok.cer"
    elif command -v openssl >/dev/null; then
        openssl x509 -in "$FLARIUM_SB_CERT" -outform DER -out "$S/boot/flybuc/flarium-mok.cer"
    fi
    bash scripts/secure-boot-sign.sh "$FLARIUM_SB_KEY" "$FLARIUM_SB_CERT" "$WORK/BOOTX64.EFI"
fi

# The live root carries the real Flybuc/GRUB assets, so flarium-install can
# install the same bootloader this image uses onto an installed target disk.
BL="$S/usr/share/flarium/bootloader"
rm -rf "$BL"
install -d "$BL/bios" "$BL/efi"
install -m 0644 "$TOOLS/usr/lib/grub/i386-pc/boot.img" "$BL/bios/boot.img"
install -m 0644 "$WORK/core.img" "$BL/bios/core.img"
if [ "$SB" -eq 1 ]; then
    install -m 0644 "$FLARIUM_SB_SHIM" "$BL/efi/BOOTX64.EFI"
    install -m 0644 "$WORK/BOOTX64.EFI" "$BL/efi/grubx64.efi"
    install -m 0644 "$FLARIUM_SB_MM" "$BL/efi/mmx64.efi"
    install -m 0644 "$WORK/BOOTX64.EFI" "$BL/efi/FLYBUC.EFI"
    if [ -s "$S/boot/flybuc/flarium-mok.cer" ]; then
        install -m 0644 "$S/boot/flybuc/flarium-mok.cer" "$BL/efi/flarium-mok.cer"
    fi
else
    install -m 0644 "$WORK/BOOTX64.EFI" "$BL/efi/BOOTX64.EFI"
    install -m 0644 "$WORK/BOOTX64.EFI" "$BL/efi/FLYBUC.EFI"
fi

need_kb=$(du -sk "$S" | cut -f1)
# + 6% ext4 metadata/journal; slack 384 MiB full, 64 MiB small (the
# installed system grows its root / downloads into free disk space).
SLACK_MIB=384; [ "$VARIANT" = small ] && SLACK_MIB=64
need_bytes=$((need_kb * 1024 * 106 / 100 + SLACK_MIB * 1024 * 1024))
echo "  $(du -sh "$S" | cut -f1) staged, root filesystem sized $((need_bytes / 1048576)) MiB"

echo "== [4/6] ext4 root filesystem =="
ROOTFS_IMG="$WORK/root.ext4"
rm -f "$ROOTFS_IMG"
truncate -s "$need_bytes" "$ROOTFS_IMG"
# unshare -r maps us to uid 0, so the image records root-owned files even
# though the build itself runs as an ordinary user.
unshare -r "$MKE2FS" -q -F -t ext4 -L flarium -U "$(python3 -c 'import uuid; print(uuid.uuid5(uuid.NAMESPACE_URL, "flarium-rootfs"))')" \
    -m 0 -d "$S" "$ROOTFS_IMG"
e2fsck -fn "$ROOTFS_IMG" >/dev/null 2>&1 || { echo "disk-image: e2fsck reports errors in $ROOTFS_IMG" >&2; exit 1; }
echo "  ext4 LABEL=flarium, $(stat -c%s "$ROOTFS_IMG") bytes, e2fsck clean"

echo "== [5/6] partition table, copy the filesystem in =="
mkdir -p "$(dirname "$OUT")"
rm -f "$OUT"
layout=$(python3 scripts/mkgpt.py --image "$OUT" --root-bytes "$(stat -c%s "$ROOTFS_IMG")")
eval "$layout"
echo "  $OUT $((image_bytes / 1048576)) MiB, GPT, 3 partitions"
dd if="$ROOTFS_IMG" of="$OUT" bs=512 seek="$root_lba" conv=notrunc status=none
rm -f "$ROOTFS_IMG"

MTOOLS_SKIP_CHECK=1
export MTOOLS_SKIP_CHECK
# mkfs.vfat writes the ESP inside the image at the partition offset, so the ESP
# never has to be a separate file.
mkfs.vfat --offset "$esp_lba" -F 32 -n FLARIUM "$OUT" >/dev/null
mmd -i "$OUT@@$((esp_lba * 512))" ::/EFI ::/EFI/BOOT ::/EFI/FLYBUC
echo "  FAT32 ESP at LBA $esp_lba"

echo "== [6/6] Flybuc (GRUB) for BIOS and UEFI =="
# The first sector of core.img is GRUB's diskboot, and grub-mkimage builds it
# for a core image that starts at LBA 1: it reads the rest from LBA 2. This
# image puts core.img in the BIOS boot partition instead, so write the real LBA
# into that sector, the same field grub-bios-setup patches. Without this the
# diskboot reads its own sectors from LBA 2 and the machine resets.
python3 - "$WORK/core.img" "$bios_lba" <<'PATCH'
import struct, sys
path, lba = sys.argv[1], int(sys.argv[2])
with open(path, "r+b") as f:
    f.seek(0x1f4)
    f.write(struct.pack("<Q", lba + 1))    # GRUB_DISKBOOT_BOOT_IMAGE_LBA + 1
PATCH

core_bytes=$(stat -c%s "$WORK/core.img")
[ "$core_bytes" -le "$bios_bytes" ] || {
    echo "disk-image: core.img is $core_bytes bytes, BIOS partition holds $bios_bytes" >&2
    exit 1
}

# BIOS: boot.img in the MBR (its first 440 bytes; the partition table stays),
# core.img at the start of the BIOS boot partition. boot.img reads the sector
# number from offset 0x5c, which grub-bios-setup would normally patch.
dd if="$TOOLS/usr/lib/grub/i386-pc/boot.img" of="$OUT" bs=440 count=1 conv=notrunc status=none
dd if="$WORK/core.img" of="$OUT" bs=512 seek="$bios_lba" conv=notrunc status=none
python3 - "$OUT" "$bios_lba" <<'PATCH'
import struct, sys
path, lba = sys.argv[1], int(sys.argv[2])
with open(path, "r+b") as f:
    f.seek(0x5c)
    f.write(struct.pack("<I", lba))      # GRUB_BOOT_MACHINE_KERNEL_SECTOR
PATCH

if [ "$SB" -eq 1 ]; then
    # Signed chain: shim at the removable path, MOK-signed Flybuc as the
    # grubx64.efi that shim loads, MokManager for first-boot MOK enrollment,
    # public cert on the ESP. BIOS core.img stays unsigned (no SB there).
    mcopy -i "$OUT@@$((esp_lba * 512))" "$FLARIUM_SB_SHIM" ::/EFI/BOOT/BOOTX64.EFI
    mcopy -i "$OUT@@$((esp_lba * 512))" "$WORK/BOOTX64.EFI" ::/EFI/BOOT/grubx64.efi
    mcopy -i "$OUT@@$((esp_lba * 512))" "$FLARIUM_SB_MM" ::/EFI/BOOT/mmx64.efi
    mcopy -i "$OUT@@$((esp_lba * 512))" "$WORK/BOOTX64.EFI" ::/EFI/FLYBUC/FLYBUC.EFI
    mcopy -i "$OUT@@$((esp_lba * 512))" "$S/boot/flybuc/flarium-mok.cer" ::/EFI/FLYBUC/flarium-mok.cer
    echo "  UEFI: shim BOOTX64.EFI -> signed Flybuc grubx64.efi/FLYBUC.EFI + mmx64.efi + flarium-mok.cer (Secure Boot)"
else
    # UEFI: the removable-media path, so no firmware boot entry is needed.
    mcopy -i "$OUT@@$((esp_lba * 512))" "$WORK/BOOTX64.EFI" ::/EFI/BOOT/BOOTX64.EFI
    # Flybuc's own EFI path (same binary): firmware boot entries can point at
    # \EFI\FLYBUC\FLYBUC.EFI; BOOTX64.EFI stays as the removable fallback.
    mcopy -i "$OUT@@$((esp_lba * 512))" "$WORK/BOOTX64.EFI" ::/EFI/FLYBUC/FLYBUC.EFI
    echo "  UEFI: Flybuc at /EFI/FLYBUC/FLYBUC.EFI + /EFI/BOOT/BOOTX64.EFI fallback ($(stat -c%s "$WORK/BOOTX64.EFI") bytes) on the ESP, unsigned"
fi
echo "  BIOS: boot.img in the MBR, core.img ($core_bytes bytes) at LBA $bios_lba"

[ "$KEEP_STAGE" -eq 1 ] || rm -rf "$S"
sync
echo
echo "== image ready =="
echo "  $OUT  $(du -h "$OUT" | cut -f1)"
echo "  write it to a USB stick:"
echo "    sudo ./flarium flash /dev/sdX"
