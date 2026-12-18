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

echo "== [0/3] session launcher + Rust userland + inittab =="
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
install -m 0755 rootfs-kde/flarium-runtimes   "$R/usr/local/bin/flarium-runtimes"
install -m 0755 rootfs-kde/flarium-waydroid   "$R/usr/local/bin/flarium-waydroid"
mkdir -p "$R/etc/flarium"
# Rust userland: flarium-init as /sbin/init, brush as /bin/sh, uutils
# coreutils, and the OpenFiddles login/user/DHCP/NTP tools.
scripts/install-userland.sh "$R"
# Package sources: the GitHub Flairium-KDE main index and the Bitbucket
# flarium-packages converted-app source in aircake-sources.json.
install -m 0644 packages.conf "$R/etc/aircake.conf"
# Install the KDE desktop and mobile layers from github:OpenFiddles/Flairium-KDE
# when the rootfs was not already built by scripts/kde-rootfs.sh (which installs
# them with the Rust AirCake).
if grep -q '"flarium-kde-desktop"' "$R/var/lib/aircake/db.json" 2>/dev/null; then
    echo "  KDE layers: already installed by AirCake"
else
    bash scripts/kde-packages.sh "$R" flarium-kde-desktop flarium-kde-mobile
fi
# Plymouth reads its theme from this file, both in the initramfs and here.
mkdir -p "$R/etc/plymouth"
install -m 0644 rootfs-kde/plymouthd.conf "$R/etc/plymouth/plymouthd.conf"
# The Flarium splash: the theme directory and its background, rendered from the
# installed wallpaper. Theme=flarium above is the name of that directory.
scripts/plymouth-theme.sh "$R"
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
# doas for wheel: the setup user can become root with their own
# password, which is how the Desktop Mode screen installs a profile
# on a machine whose root password may be locked.
mkdir -p "$R/etc/doas.d"
install -m 0644 rootfs-kde/doas-flarium.conf "$R/etc/doas.d/flarium.conf"
# Light (Xfce) branding: Flarium GTK/xfwm4 theme, ember icon theme, wallpaper,
# panel/menu/terminal seeds. The desktop-xfce package carries the same files
# for machines that switch to Light later.
mkdir -p "$R/usr/share/themes" "$R/usr/share/icons" \
    "$R/usr/share/flarium/xfce" "$R/usr/share/backgrounds/flarium"
rm -rf "$R/usr/share/themes/Flarium" "$R/usr/share/icons/Flarium"
cp -a rootfs-kde/xfce/themes/Flarium "$R/usr/share/themes/Flarium"
cp -a rootfs-kde/xfce/icons/Flarium "$R/usr/share/icons/Flarium"
cp -a rootfs-kde/xfce/xfconf rootfs-kde/xfce/terminal "$R/usr/share/flarium/xfce/"
install -m 0644 "$R/usr/local/share/wallpapers/Flarium/contents/images/flarium-wallpaper.svg" \
    "$R/usr/share/backgrounds/flarium/flarium-wallpaper.svg"
install -m 0644 rootfs-kde/xfce/wallpaper/flarium-wallpaper.png \
    "$R/usr/share/backgrounds/flarium/flarium-wallpaper.png"

sh scripts/build-info.sh "$R"
echo "  aircake -> /usr/local/bin/aircake (sources: /etc/aircake.conf, /etc/aircake/sources.json)"
echo "  boot splash -> plymouth, theme $(sed -n 's/^Theme=//p' rootfs-kde/plymouthd.conf)"
# tty1 runs the first-boot setup, which execs flarium-login once the machine
# is named. On a boot whose /etc/flarium/setup.conf says DONE=1 it goes
# straight to the login prompt, and the session starts after the password check.
if ! grep -q 'flarium-setup' "$R/etc/inittab"; then
    sed -i 's|^tty1::respawn:.*|tty1::respawn:/usr/local/bin/flarium-setup|' "$R/etc/inittab"
fi
grep -q 'flarium-setup' "$R/etc/inittab" || echo "tty1::respawn:/usr/local/bin/flarium-setup" >> "$R/etc/inittab"
# Serial console for headless boots (disk-image.sh does the same). getty is
# only used when the rootfs carries it; the AirBase rootfs uses a rescue shell.
local_serial="ttyS0::respawn:/bin/sh"
[ -x "$R/sbin/getty" ] && local_serial="ttyS0::respawn:/sbin/getty -L 115200 ttyS0 vt100"
if ! grep -q '^ttyS0::respawn:' "$R/etc/inittab" 2>/dev/null; then
    echo "$local_serial" >> "$R/etc/inittab"
else
    sed -i "s|^ttyS0::respawn:.*|$local_serial|" "$R/etc/inittab"
fi
echo "  tty1 -> $(grep '^tty1' "$R/etc/inittab")"

mkdir -p "$R/home/flarium"
chown -R 1000:1000 "$R/home/flarium" 2>/dev/null || true

# Without a timezone the panel opens with "Time zone is not set".
[ -e "$R/etc/localtime" ] || ln -sf /usr/share/zoneinfo/UTC "$R/etc/localtime"
echo UTC > "$R/etc/timezone"

# /run, /tmp and /dev/shm are mounted as tmpfs by the session script; make sure the
# directories exist before 9p is mounted over them.
mkdir -p "$R/run/dbus" "$R/run/user" "$R/dev/shm" "$R/var/log"

echo "== [1/3] initramfs (Rust flarium-initrd + 9p + drm modules) =="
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
MD="$R/lib/modules/$KVER"
mkdir -p "$I/bin" "$I/sbin" "$I/usr/bin" "$I/lib/modules" "$I/proc" "$I/sys" "$I/dev" "$I/newroot"
# Rust initramfs: flarium-initrd (static musl), with a brush + coreutils
# rescue shell if the 9p mount fails.
install -m 0755 "$ROOT/cache/userland/bin/flarium-initrd" "$I/init"
chmod +x "$I/init"
install -m 0755 "$ROOT/cache/userland/bin/brush" "$I/bin/brush"
ln -sfn /bin/brush "$I/bin/sh"
install -m 0755 "$ROOT/cache/userland/bin/coreutils" "$I/usr/bin/coreutils"
for a in $("$ROOT/cache/userland/bin/coreutils" --list); do ln -sfn /usr/bin/coreutils "$I/bin/$a"; done
install -m 0755 "$ROOT/cache/userland/bin/flarium-power" "$I/usr/bin/flarium-power"
for n in poweroff reboot halt; do ln -sfn /usr/bin/flarium-power "$I/bin/$n"; done
mkdir -p "$I/lib/modules/$KVER/flarium"
# virtio_pci/virtio_ring/virtio are built into EmberKen, so only these modules
# are needed in the initramfs.
for name in netfs 9pnet 9pnet_virtio 9p ttm drm_ttm_helper drm_vram_helper bochs fuse; do
    f=$(find "$MD" -name "$name.ko*" -print -quit 2>/dev/null)
    [ -n "$f" ] || { echo "  ! module not found: $name" >&2; continue; }
    out="$I/lib/modules/$KVER/flarium/$name.ko"
    case "$f" in
        *.gz) gunzip -c "$f" > "$out" ;;   # flarium-initrd loads uncompressed .ko
        *)    cp "$f" "$out" ;;
    esac
    echo "  module: $name ($(stat -c%s "$out") bytes)"
done

mkdir -p dist
INITRD="dist/flarium-kde-amd64-initrd.gz"
python3 scripts/mkcpio.py "$I" | gzip -9 > "$INITRD.part"
mv "$INITRD.part" "$INITRD"
echo "  $INITRD  $(du -h "$INITRD" | cut -f1)"

KERNEL="$R/boot/vmlinuz-ember"
[ -s "$KERNEL" ] || { echo "FATAL: $KERNEL missing (fetch + install EmberKen; Alpine kernel is dropped)" >&2; exit 1; }

KVM_ARGS=(-enable-kvm -cpu host)
[ -r /dev/kvm ] || KVM_ARGS=()

mkdir -p run
if [ "$MODE" = "headless" ]; then
    APPEND="console=ttyS0,115200 console=tty1 root=flarium rootfstype=9p rootflags=trans=virtio,version=9p2000.L,msize=104857600 rw panic=10"
    echo "== [2/3] boot (headless, 512 MiB) =="
    : > run/kde-serial.log
    set +e
    timeout "${FLARIUM_BOOT_TIMEOUT:-180}" "$QEMU" \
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
