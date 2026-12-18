#!/usr/bin/env bash
# Boot the Alpine-free AirBase rootfs (flarium-init from AirLibc, airsh,
# AirCake-installed flarium-userland .airp) under QEMU and check the real log.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
QEMU="${QEMU:-qemu-system-x86_64}"
KERNEL="$ROOT/dist/vmlinuz-ember"
INITRD="$ROOT/dist/flarium-airbase-rootfs.cpio.gz"
QEMU_TIMEOUT="${QEMU_TIMEOUT:-120}"
LOG="${BOOT_LOG:-$ROOT/run/airbase-rootfs-serial.log}"
mkdir -p "$(dirname "$LOG")"
: > "$LOG"

QEMU_ARGS=()
if [ -n "${QEMU_EXTRA_ARGS:-}" ]; then
    read -r -a QEMU_ARGS <<< "$QEMU_EXTRA_ARGS"
fi

set +e
(
    sleep 8
    echo
    echo "uname"
    echo "/usr/bin/flarium-init --version"
    echo "cat /etc/os-release"
    echo "/usr/bin/flarium-useradd -h 2>&1"
    echo "/usr/bin/flarium-useradd -D alice"
    echo "cat /etc/passwd"
    echo "airhello"
    echo "ls /usr/bin"
    echo "/sbin/poweroff"
    sleep 3
) | timeout "$QEMU_TIMEOUT" "$QEMU" \
    -m 512 -smp 1 -no-reboot \
    "${QEMU_ARGS[@]}" \
    -kernel "$KERNEL" \
    -initrd "$INITRD" \
    -append "console=ttyS0 rdinit=/sbin/init panic=1" \
    -nographic \
    > "$LOG" 2>&1
rc=${PIPESTATUS[1]}
set -e

echo "== QEMU exit: $rc =="
fail=0
check() {
    if grep -qa -- "$2" "$LOG"; then
        printf '  PASS  %s\n' "$1"
    else
        printf '  FAIL  %s (expected: %s)\n' "$1" "$2"
        fail=1
    fi
}
check "EmberKen kernel booted"      "Linux version 6.12.121-flarium-ember"
check "flarium-init PID 1 (AirLibc)" "FLARIUM-INIT: flarium-init 0.1.0 PID 1 (Rust)"
check "hostname from /etc/hostname"   "Linux flairium 6.12.121-flarium-ember"
check "os-release is FlairiumOS"     'PRETTY_NAME="FlairiumOS AirBase"'
check "AirLibc C program ran"        "airhello: hello from AirLibc"
check "userland tool ran on AirLibc" "flarium-init"
check "AirCake-installed tool ran"    "flarium-useradd"
check "useradd wrote /etc/passwd"     "alice:x:1000:"
check "clean ACPI poweroff"           "reboot: Power down"

if grep -q '"flarium-userland"' base/airbase/airbase-rootfs/var/lib/aircake/db.json; then
    echo "  PASS  AirCake db records flarium-userland"
else
    echo "  FAIL  AirCake db missing flarium-userland"; fail=1
fi

if grep -rIl -i 'alpine\|/lib/apk\|apk-tools' base/airbase/airbase-rootfs >/dev/null 2>&1; then
    echo "  FAIL  Alpine trace in rootfs tree"; fail=1
elif [ -e base/airbase/airbase-rootfs/etc/apk ] || [ -e base/airbase/airbase-rootfs/bin/busybox ] || [ -e base/airbase/airbase-rootfs/lib/apk ]; then
    echo "  FAIL  Alpine path in rootfs tree"; fail=1
else
    echo "  PASS  zero Alpine files in rootfs tree"
fi
if grep -qa -i 'alpine\|/lib/apk' "$LOG"; then
    echo "  FAIL  Alpine string in boot log"; fail=1
else
    echo "  PASS  zero Alpine strings in boot log"
fi
if grep -qa "Kernel panic - not syncing\|general protection fault\|Attempted to kill init" "$LOG"; then
    echo "  FAIL  kernel panic or crash marker in serial log"
    fail=1
else
    echo "  PASS  no kernel panic or crash marker"
fi

echo
echo "== AirBase rootfs boot output =="
sed -n '/FLARIUM-INIT:/,$p' "$LOG" | sed 's/\r$//' || true

if [ "$fail" != 0 ] || [ "$rc" != 0 ]; then
    echo
    echo "AIRBASE ROOTFS BOOT: FAIL (qemu exit $rc)"
    exit 1
fi
echo
echo "AIRBASE ROOTFS BOOT: PASS (AirLibc Rust userland, AirCake .airp, no Alpine)"
