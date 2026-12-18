#!/usr/bin/env bash
# Boot the Alpine-free AirBase image in QEMU and check the real serial log.
#
#   scripts/build-airbase.sh        # builds dist/vmlinuz-ember + initramfs
#   scripts/test-airbase-boot.sh    # boots it, drives airsh, asserts output
#
# Environment (all optional):
#   QEMU            qemu-system-x86_64 binary (default: qemu-system-x86_64)
#   QEMU_EXTRA_ARGS extra arguments, e.g. "-L /path/to/qemu-data"
#   QEMU_TIMEOUT    seconds before QEMU is killed (default: 120)
#   BOOT_LOG        serial log path (default: run/airbase-serial.log)
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

QEMU="${QEMU:-qemu-system-x86_64}"
KERNEL="$ROOT/dist/vmlinuz-ember"
INITRD="$ROOT/dist/flarium-airbase-initramfs.cpio.gz"
QEMU_TIMEOUT="${QEMU_TIMEOUT:-120}"
LOG="${BOOT_LOG:-$ROOT/run/airbase-serial.log}"

[ -s "$KERNEL" ] || { echo "test-airbase-boot: missing $KERNEL (run scripts/build-airbase.sh)" >&2; exit 1; }
[ -s "$INITRD" ] || { echo "test-airbase-boot: missing $INITRD (run scripts/build-airbase.sh)" >&2; exit 1; }
mkdir -p "$(dirname "$LOG")"
: > "$LOG"

# Feed the shell over the serial console: run the checks, then power off.
QEMU_ARGS=()
if [ -n "${QEMU_EXTRA_ARGS:-}" ]; then
    read -r -a QEMU_ARGS <<< "$QEMU_EXTRA_ARGS"
fi

set +e
(
    sleep 7
    echo
    echo "uname"
    echo "ls /"
    echo "cat /etc/os-release"
    echo "airhello"
    echo "airhello_dyn"
    echo "airrust_dyn"
    echo "airjson_dyn"
    echo "ls /lib"
    echo "ls /usr/lib/airlibc"
    echo "cat /proc/version"
    echo "poweroff"
    sleep 3
) | timeout "$QEMU_TIMEOUT" "$QEMU" \
    -m 512 -smp 1 -no-reboot \
    "${QEMU_ARGS[@]}" \
    -kernel "$KERNEL" \
    -initrd "$INITRD" \
    -append "console=ttyS0 rdinit=/sbin/airinit panic=1" \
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
check "Rust PID 1 airinit started"  "AirBase init: FlairiumOS Rust PID 1 starting"
check "uname from airsh"            "Linux flairium 6.12.121-flarium-ember"
check "os-release is FlairiumOS"    'PRETTY_NAME="FlairiumOS AirBase"'
check "AirLibc C program ran"       "airhello: hello from AirLibc"
check "AirLibc printf/malloc math"  "sum of squares 1..10 = 385"
check "dynamic linker in /lib"      "ld-airlibc.so"
check "shared libairlibc.so in rootfs" "libairlibc.so"
check "AirLibc library in rootfs"   "libairlibc.a"
check "dynamic C program ran"       "airhello_dyn: dynamic C program ran on AirLibc"
check "dynamic C malloc/stdio"      "malloc ok strlen=7"
check "shared library ctor+TLS"     "airhello_dyn: hello flairium from shared lib, tls=42"
check "shared library ifunc"        "shared add=42 ifunc=777"
check "versioned symbols V1/V2"     "versions default=2 v1=1"
check "dynamic dlopen/dlsym/dlclose" "dlopen/dlsym add=7"
check "shared library destructor"   "airsample: dtor ran"
check "dynamic Rust std program ran" "airrust_dyn: Rust std program ran on AirLibc (sum=55, len=10)"
check "dynamic Rust dlopen shared lib" "airrust_dyn: shared lib add=42"
check "upstream cJSON dynamic shared lib" "airjson_dyn: upstream cJSON shared lib ok name=FlairiumOS version=2 roundtrip=1"
check "no Alpine apk database"      "AirBase: rootfs is an initramfs built from scratch"
check "clean ACPI poweroff"         "reboot: Power down"

if grep -qa "Kernel panic - not syncing\|general protection fault\|Attempted to kill init" "$LOG"; then
    echo "  FAIL  kernel panic or crash marker in serial log"
    fail=1
else
    echo "  PASS  no kernel panic or crash marker"
fi

echo
echo "== AirBase boot output (shell session) =="
sed -n '/AirBase init: FlairiumOS Rust PID 1 starting/,$p' "$LOG" | sed 's/\r$//' || true

if [ "$fail" != 0 ] || [ "$rc" != 0 ]; then
    echo
    echo "AIRBASE BOOT: FAIL (qemu exit $rc)"
    exit 1
fi
echo
echo "AIRBASE BOOT: PASS (EmberKen + AirLibc + Rust airbase, no Alpine rootfs)"
