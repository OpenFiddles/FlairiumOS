#!/usr/bin/env bash
# Boot Flarium headless with the unattended self-test and report the verdict.
# This is the check that proves the distro boots; noVNC is for looking at it.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

[ -f .build/target.env ] || ./detect-arch.sh
# shellcheck disable=SC1091
. .build/target.env

QEMU="toolchain/bin/qemu-system-x86_64"
KERNEL="dist/vmlinuz-${FLARIUM_ARCH}"
INITRD="dist/flarium-${FLARIUM_VERSION_ID}-${FLARIUM_ARCH}-initrd.gz"

[ -x "$QEMU" ] || { echo "host toolchain missing: run scripts/setup-host.sh" >&2; exit 1; }
if [ ! -s "$KERNEL" ] || [ ! -s "$INITRD" ]; then
    ./build.sh
fi

mkdir -p run
: > run/serial.log

KVM_ARGS=()
if [ -r /dev/kvm ]; then
    KVM_ARGS=(-enable-kvm -cpu "$FLARIUM_QEMU_CPU")
else
    echo "note: /dev/kvm unavailable, falling back to TCG (slow)" >&2
fi

echo "== booting Flarium $FLARIUM_VERSION_ID ($FLARIUM_ARCH) headless =="
set +e
timeout 180 "$QEMU" \
    -machine "$FLARIUM_QEMU_MACHINE" "${KVM_ARGS[@]}" \
    -m 512 -smp 2 -no-reboot \
    -kernel "$KERNEL" \
    -initrd "$INITRD" \
    -append "console=${FLARIUM_CONSOLE_SERIAL} console=${FLARIUM_CONSOLE_VIDEO} flarium.autotest=1" \
    -display none \
    -serial "file:run/serial.log" \
    >run/qemu-boot.log 2>&1
rc=$?
set -e

echo "== serial log =="
sed -n '/FLARIUM SELFTEST: begin/,/FLARIUM SELFTEST: end/p' run/serial.log || true
echo

if grep -q 'FLARIUM SELFTEST: PASS' run/serial.log; then
    echo "== RESULT: PASS (qemu exit $rc) =="
    exit 0
fi

if grep -q 'FLARIUM SELFTEST: FAIL' run/serial.log; then
    echo "== RESULT: FAIL (qemu exit $rc) =="
    exit 1
fi

echo "== RESULT: NO SELFTEST SEEN (qemu exit $rc) =="
echo "-- last 40 lines of serial log --"
tail -40 run/serial.log
echo "-- qemu stderr --"
tail -20 run/qemu-boot.log
exit 2
