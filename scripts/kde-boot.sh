#!/usr/bin/env bash
# Build the KDE-edition initramfs and boot the Plasma rootfs under QEMU.
#
#   scripts/kde-boot.sh headless   boot to serial console, no graphics
#   scripts/kde-boot.sh vnc        boot the portrait desktop, noVNC on port 3000
#
# Set FLARIUM_ORIENTATION=landscape before the command to boot 1280x720 instead;
# FLARIUM_SCREEN=WxH overrides both when an exact scanout is wanted.
#
# The root filesystem is shared with virtio-9p rather than baked into a disk
# image: no 2 GiB copy, and edits inside base/kde-rootfs show up on next boot.
#
# The guest gets a bochs-display scanout sized to the portrait screen, so the
# desktop it renders is what QEMU's -vnc shows on 127.0.0.1:5900, and noVNC
# bridges that to the browser on :3000.
#
# Everything the emulator needs is announced on the kernel command line
# (flarium.emulated=1, flarium.screen=720x1280); a real machine boots the same
# rootfs without them and gets Xorg on vt7 at its native resolution, rotated to
# portrait.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

MODE="${1:-headless}"
# Orientation is the one thing the shell needs to know about the panel: the
# emulator sizes its scanout from it, and the session rotates a landscape panel
# when portrait is asked for (and back again for landscape).
ORIENT="${FLARIUM_ORIENTATION:-portrait}"
if [ -n "${FLARIUM_SCREEN:-}" ]; then
    SCREEN="$FLARIUM_SCREEN"
elif [ "$ORIENT" = "landscape" ]; then
    SCREEN="1280x720"
else
    SCREEN="720x1280"
fi
R="$ROOT/base/kde-rootfs"
I="$ROOT/.build/kde-initramfs"
QEMU="toolchain/bin/qemu-system-x86_64"
PORT="${FLARIUM_PREVIEW_PORT:-3000}"

[ -d "$R/etc" ] || { echo "no Plasma rootfs: run scripts/kde-rootfs.sh base packages" >&2; exit 1; }
[ -x "$QEMU" ] || { echo "host toolchain missing: run scripts/setup-host.sh" >&2; exit 1; }

echo "== [0/3] session launcher + inittab =="
install -m 0755 rootfs-kde/flarium-session "$R/usr/local/bin/flarium-session"
install -m 0755 rootfs-kde/flarium-login   "$R/usr/local/bin/flarium-login"
install -m 0755 rootfs-kde/flarium-setup   "$R/usr/local/bin/flarium-setup"
install -m 0755 rootfs-kde/flarium-mode    "$R/usr/local/bin/flarium-mode"
install -m 0755 rootfs-kde/flarium-update  "$R/usr/local/bin/flarium-update"
install -m 0755 rootfs-kde/flarium-update-notify "$R/usr/local/bin/flarium-update-notify"
install -m 0755 rootfs-kde/flarium-x11     "$R/usr/local/bin/flarium-x11"
install -m 0755 rootfs-kde/flarium-spacecheck "$R/usr/local/bin/flarium-spacecheck"
install -m 0755 rootfs-kde/flarium-network    "$R/usr/local/bin/flarium-network"
install -m 0755 rootfs-kde/flarium-secureboot    "$R/usr/local/bin/flarium-secureboot"
install -m 0755 rootfs-kde/flarium-clock      "$R/usr/local/bin/flarium-clock"
install -m 0755 rootfs-kde/flarium-audio      "$R/usr/local/bin/flarium-audio"
install -m 0755 rootfs-kde/flarium-waydroid   "$R/usr/local/bin/flarium-waydroid"
mkdir -p "$R/etc/flarium"
# The desktop is the packaged Plasma 6 one: no Flarium panel layout or KWin
# script is installed here.
# Plymouth reads its theme from this file, both in the initramfs and here.
mkdir -p "$R/etc/plymouth"
install -m 0644 rootfs-kde/plymouthd.conf "$R/etc/plymouth/plymouthd.conf"
# The Flarium splash: the theme directory and its background, rendered from the
# wallpaper. Theme=flarium above is the name of that directory.
scripts/plymouth-theme.sh "$R"
install -m 0755 aircake.py "$R/usr/local/bin/aircake"
# Package sources: the private Bitbucket flarium-packages repo. The config names
# the token variable; the token itself comes from the environment.
install -m 0644 packages.conf "$R/etc/aircake.conf"

# The same look files the disk image gets, so this boot shows what a stick
# shows: the Flarium wallpaper, the Flarium colour scheme and the About entry
# with this build's version block.
WALL="$ROOT/rootfs-kde/wallpapers/Flarium"
if [ ! -r "$WALL/contents/images/flarium-wallpaper.svg" ]; then
    echo "kde-boot: $WALL/contents/images/flarium-wallpaper.svg is missing" >&2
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
echo "  aircake -> /usr/local/bin/aircake (sources: /etc/aircake.conf)"
echo "  boot splash -> plymouth, theme $(sed -n 's/^Theme=//p' rootfs-kde/plymouthd.conf)"
# tty1 runs the first-boot setup, which execs flarium-login once the machine
# is named. On a boot whose /etc/flarium/setup.conf says DONE=1 it goes
# straight to the login prompt, and the session starts after the password check.
if ! grep -q 'flarium-setup' "$R/etc/inittab"; then
    sed -i 's|^tty1::respawn:.*|tty1::respawn:/usr/local/bin/flarium-setup|' "$R/etc/inittab"
fi
grep -q 'flarium-setup' "$R/etc/inittab" || echo "tty1::respawn:/usr/local/bin/flarium-setup" >> "$R/etc/inittab"
echo "  tty1 -> $(grep '^tty1' "$R/etc/inittab")"

mkdir -p "$R/home/flarium"
chown -R 1000:1000 "$R/home/flarium" 2>/dev/null || true

# Without a timezone the panel opens with "Time zone is not set".
[ -e "$R/etc/localtime" ] || ln -sf /usr/share/zoneinfo/UTC "$R/etc/localtime"
echo UTC > "$R/etc/timezone"

# /run, /tmp and /dev/shm are mounted as tmpfs by the session script; make sure the
# directories exist before 9p is mounted over them.
mkdir -p "$R/run/dbus" "$R/run/user" "$R/dev/shm" "$R/var/log"

echo "== [1/3] initramfs (busybox + 9p + drm modules) =="
KVER=""
for d in "$R"/lib/modules/*/; do
    [ -d "$d" ] || continue
    KVER=$(basename "$d")
    break
done
if [ -z "$KVER" ]; then
    echo "FATAL: no kernel modules in the rootfs. Install EmberKen:" >&2
    echo "  scripts/fetch-emberken.sh && scripts/install-flarium-kernel.sh --artifact cache/emberken/<tag>" >&2
    exit 1
fi
echo "  module tree: $KVER"

rm -rf "$I"
mkdir -p "$I/bin" "$I/sbin" "$I/lib/modules" "$I/proc" "$I/sys" "$I/dev" "$I/newroot"
# Static busybox from the original Flarium build: Alpine's /bin/busybox is
# musl-dynamic and cannot run before the real root filesystem exists.
install -m 0755 "$ROOT/cache/busybox" "$I/bin/busybox"
for a in sh mount umount switch_root cat ls sleep cut tr head grep insmod gzip mkdir chmod; do ln -sf /bin/busybox "$I/bin/$a"; done
ln -sf /bin/busybox "$I/sbin/modprobe"
ln -sf /bin/busybox "$I/sbin/insmod"
ln -sf /bin/busybox "$I/sbin/switch_root"

# Only what the handoff needs, not 109 MB of modules.
MD="$R/lib/modules/$KVER"
if [ -f "$MD/modules.dep" ]; then
    cp "$MD/modules.dep" "$I/lib/modules/$KVER/modules.dep" 2>/dev/null || true
fi
# Flat, predictable paths: the initramfs BusyBox does not reliably search a
# deep module tree, and there are only four modules that matter here.
mkdir -p "$I/lib/modules/$KVER/flarium"
for name in virtio_ring virtio virtio_pci_legacy_dev virtio_pci_modern_dev virtio_pci netfs 9pnet 9pnet_virtio 9p \
            ttm drm_ttm_helper drm_vram_helper bochs fuse; do
    f=$(find "$MD" -name "$name.ko*" -print -quit 2>/dev/null)
    [ -n "$f" ] || { echo "  ! module not found: $name" >&2; continue; }
    out="$I/lib/modules/$KVER/flarium/$name.ko"
    case "$f" in
        *.gz) gunzip -c "$f" > "$out" ;;   # BusyBox insmod cannot read .ko.gz
        *)    cp "$f" "$out" ;;
    esac
    echo "  module: $name ($(stat -c%s "$out") bytes)"
done
cp rootfs-kde/init "$I/init"
chmod +x "$I/init"

mkdir -p dist
INITRD="dist/flarium-kde-amd64-initrd.gz"
python3 scripts/mkcpio.py "$I" | gzip -9 > "$INITRD.part"
mv "$INITRD.part" "$INITRD"
echo "  $INITRD  $(du -h "$INITRD" | cut -f1)"

KERNEL="$R/boot/vmlinuz-ember"
[ -s "$KERNEL" ] || { echo "FATAL: $KERNEL missing (fetch + install EmberKen; Alpine kernel is dropped)" >&2; exit 1; }

KVM_ARGS=(-enable-kvm -cpu host)
[ -r /dev/kvm ] || KVM_ARGS=()

"$ROOT/cache/busybox" mkdir -p run
if [ "$MODE" = "headless" ]; then
    APPEND="console=ttyS0,115200 console=tty1 root=flarium rootfstype=9p rootflags=trans=virtio,version=9p2000.L,msize=104857600 rw panic=10"
    echo "== [2/3] boot (headless, 512 MiB) =="
    : > run/kde-serial.log
    set +e
    timeout 120 "$QEMU" \
        -machine pc "${KVM_ARGS[@]}" -m 512 -smp 2 -no-reboot \
        -kernel "$KERNEL" -initrd "$INITRD" -append "$APPEND" \
        -virtfs "local,path=$R,mount_tag=flarium,security_model=none" \
        -display none -serial file:run/kde-serial.log \
        >run/kde-qemu.log 2>&1
    rc=$?
    set -e
    echo "  qemu exit: $rc"
    echo "== [3/3] serial log (tail) =="
    tail -30 run/kde-serial.log
    exit 0
fi

echo "== [2/3] boot (${ORIENT} ${SCREEN}, 2 GiB, 4 cpus) =="
for p in run/qemu.pid run/websockify.pid; do
    if [ -f "$p" ]; then
        pid=$(cat "$p" || true)
        if [ -n "$pid" ]; then
            kill "$pid" 2>/dev/null || true
        fi
        rm -f "$p"
    fi
done
sleep 0.5

# One password for both screens: QEMU's console VNC and the guest's x11vnc.
PW=$(cat run/vnc.pass 2>/dev/null || true)
if [ -z "$PW" ]; then
    PW=$(python3 -c 'import secrets; print(secrets.token_hex(6))')
    printf '%s\n' "$PW" > run/vnc.pass; chmod 600 run/vnc.pass
fi
mkdir -p "$R/root/.vnc"
printf '%s\n' "$PW" > "$R/root/.vnc/pass.txt"
chmod 600 "$R/root/.vnc/pass.txt"

APPEND="console=ttyS0,115200 console=tty1 root=flarium rootfstype=9p rootflags=trans=virtio,version=9p2000.L,msize=104857600 rw panic=10 flarium.emulated=1 flarium.screen=$SCREEN flarium.orientation=$ORIENT"

: > run/kde-serial.log
nohup "$QEMU" \
    -name flarium-kde \
    -machine pc "${KVM_ARGS[@]}" -m 2048 -smp 4 -no-reboot \
    -kernel "$KERNEL" -initrd "$INITRD" -append "$APPEND" \
    -virtfs "local,path=$R,mount_tag=flarium,security_model=none" \
    -netdev user,id=net0 \
    -device virtio-net-pci,netdev=net0 \
    -device qemu-xhci,id=xhci \
    -device usb-tablet,bus=xhci.0 \
    -device usb-kbd,bus=xhci.0 \
    -vga none -device "bochs-display,xres=${SCREEN%x*},yres=${SCREEN#*x}" \
    -display none -vnc 127.0.0.1:0 \
    -monitor unix:run/monitor.sock,server,nowait \
    -serial file:run/kde-serial.log \
    >run/kde-qemu.log 2>&1 &
echo $! > run/qemu.pid

for _ in $(seq 1 60); do
    ss -ltn 2>/dev/null | grep -q '127.0.0.1:5900' && break
    sleep 0.2
done
ss -ltn 2>/dev/null | grep -q '127.0.0.1:5900' \
    || { echo "FATAL: no VNC socket" >&2; tail -20 run/kde-qemu.log >&2; exit 1; }

python3 - "$PW" <<'PY' >/dev/null 2>&1 || true
import socket, sys, time
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.connect("run/monitor.sock"); time.sleep(0.3)
s.sendall(f"change vnc password {sys.argv[1]}\n".encode()); time.sleep(0.4); s.close()
PY

# A workspace restore drops .venv, and without it the browser preview dies
# while QEMU keeps running. Rebuild it here instead.
if [ ! -x .venv/bin/websockify ]; then
    echo "  .venv/websockify missing: rebuilding the preview bridge"
    python3 -m venv .venv
    .venv/bin/python -m pip install --quiet --disable-pip-version-check websockify \
        || { echo "FATAL: could not install websockify into .venv" >&2; exit 1; }
fi

# QEMU's scanout carries the guest's framebuffer, so it is the desktop.
TARGET=127.0.0.1:5900
nohup .venv/bin/websockify --web third_party/novnc \
    "0.0.0.0:$PORT" "$TARGET" >run/websockify.log 2>&1 &
echo $! > run/websockify.pid
for _ in $(seq 1 60); do
    ss -ltn 2>/dev/null | grep -q "0.0.0.0:$PORT" && break
    sleep 0.2
done

echo "  VNC pid $(cat run/qemu.pid), bridge pid $(cat run/websockify.pid) -> $TARGET"
echo
echo "== Flarium KDE (${ORIENT} ${SCREEN}) is booting on port $PORT =="
echo "  console password: $PW"
echo "  serial log:       run/kde-serial.log"
