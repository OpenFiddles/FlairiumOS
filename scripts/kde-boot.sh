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
install -m 0755 rootfs-kde/flarium-x11     "$R/usr/local/bin/flarium-x11"
# The phone shell policy: apps open full screen with no title bar. Ships as a
# KWin script so the same behaviour applies to Xorg on hardware and to the
# emulator; the session copies it into place and enables it.
mkdir -p "$R/usr/share/flarium/kwin-script/contents/code"
install -m 0644 rootfs-kde/kwin-script/metadata.json            "$R/usr/share/flarium/kwin-script/metadata.json"
install -m 0644 rootfs-kde/kwin-script/contents/code/main.js    "$R/usr/share/flarium/kwin-script/contents/code/main.js"
echo "  kwin script -> /usr/share/flarium/kwin-script"

# The navigation bar: Plasma's own minimise-all, show-desktop and window-list
# applets in the bottom panel, plus the layout that places them.
mkdir -p "$R/usr/share/flarium"
install -m 0644 rootfs-kde/plasma-appletsrc "$R/usr/share/flarium/plasma-appletsrc"
# Boot screen: a small wordmark and status line shown while Plasma starts.
install -m 0644 rootfs-kde/bootscreen.qml          "$R/usr/share/flarium/bootscreen.qml"
install -m 0755 rootfs-kde/flarium-wait-plasma    "$R/usr/local/bin/flarium-wait-plasma"
install -m 0755 aircake.py "$R/usr/local/bin/aircake"
# Package sources: the private Bitbucket flarium-packages repo. The config names
# the token variable; the token itself comes from the environment.
install -m 0644 packages.conf "$R/etc/aircake.conf"
echo "  aircake -> /usr/local/bin/aircake (sources: /etc/aircake.conf)"
echo "  nav bar -> minimizeall + showdesktop + windowlist panel layout"
echo "  boot screen -> /usr/share/flarium/bootscreen.qml (qmlscene-qt5)"
if ! grep -q 'flarium-session' "$R/etc/inittab"; then
    sed -i 's|^tty1::respawn:.*|tty1::respawn:/usr/local/bin/flarium-session|' "$R/etc/inittab"
fi
grep -q 'flarium-session' "$R/etc/inittab" || echo "tty1::respawn:/usr/local/bin/flarium-session" >> "$R/etc/inittab"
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
    echo "FATAL: no kernel modules in the rootfs. Install linux-lts:" >&2
    echo "  scripts/kde-rootfs.sh packages   (includes linux-lts)" >&2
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
( cd "$I" && find . -print | "$ROOT/cache/busybox" cpio -o -H newc ) | gzip -9 > "$INITRD.part"
mv "$INITRD.part" "$INITRD"
echo "  $INITRD  $(du -h "$INITRD" | cut -f1)"

KERNEL="$R/boot/vmlinuz-lts"
[ -s "$KERNEL" ] || { echo "FATAL: $KERNEL missing (install linux-lts)" >&2; exit 1; }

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
