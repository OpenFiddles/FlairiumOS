#!/usr/bin/env bash
# Flarium target gatherer.
#
# Works out which kernel, which statically linked userspace and which QEMU
# invocation belong to a target, and writes the result to .build/target.env so
# nothing downstream has to guess (the classic failure: booting an aarch64
# guest with console=ttyS0 and concluding the kernel is dead).
#
#   ./detect-arch.sh               probe the host, write .build/target.env
#   ./detect-arch.sh --for amd64   force a target
#   ./detect-arch.sh --list        show the target matrix
set -euo pipefail

ROOT=$(cd "$(dirname "$0")" && pwd)
cd "$ROOT"

# The release comes from VERSION at the root, the same file `./flarium version`
# prints, so the target file and the build cannot name different versions.
FLARIUM_VERSION_ID=$(sed -n 's/^ID=//p' VERSION)
FLARIUM_VERSION_NAME=$(sed -n 's/^NAME=//p' VERSION)
ALPINE_BASE="https://dl-cdn.alpinelinux.org/alpine/v3.22/releases"

usage() {
    cat <<'EOF'
Flarium target gatherer

  detect-arch.sh                 probe host, write .build/target.env
  detect-arch.sh --for <target>  force a target
  detect-arch.sh --list          show the target matrix
  detect-arch.sh --show          print the current target.env

Targets implemented in M1: amd64.
EOF
}

native_target() {
    case "$(uname -m)" in
        x86_64|amd64) echo amd64 ;;
        *) echo amd64 ;;  # M1 is amd64-only; cross targets come later
    esac
}

list_targets() {
    cat <<'EOF'
target   status        kernel source                        qemu
amd64    implemented   Alpine 3.22 netboot vmlinuz-lts      qemu-system-x86_64 -M pc
i386     later         Alpine 3.22 x86 netboot              qemu-system-i386
arm64    later         Alpine 3.22 aarch64 netboot          qemu-system-aarch64 -M virt
armhf    later         Alpine 3.22 armhf netboot            qemu-system-arm -M virt
riscv64  later         Alpine riscv64 edge netboot          qemu-system-riscv64
EOF
}

emit() {
    local arch="$1"
    case "$arch" in
        amd64)
            cat <<EOF
FLARIUM_ARCH=amd64
FLARIUM_VERSION_ID=${FLARIUM_VERSION_ID}
FLARIUM_VERSION_NAME="${FLARIUM_VERSION_NAME}"
FLARIUM_KERNEL_URL="${ALPINE_BASE}/x86_64/netboot/vmlinuz-lts"
FLARIUM_BUSYBOX_URL="https://busybox.net/downloads/binaries/1.35.0-x86_64-linux-musl/busybox"
FLARIUM_QEMU="toolchain/bin/qemu-system-x86_64"
FLARIUM_QEMU_MACHINE="pc"
FLARIUM_QEMU_CPU="host"
FLARIUM_VGA="std"
FLARIUM_KVM_SUPPORTED=1
FLARIUM_CONSOLE_VIDEO="tty1"
FLARIUM_CONSOLE_SERIAL="ttyS0,115200"
EOF
            ;;
        *)
            echo "detect-arch: target '$arch' is not implemented yet (M1 is amd64 only)" >&2
            echo "  see: ./detect-arch.sh --list" >&2
            return 1
            ;;
    esac
}

case "${1:-}" in
    --list) list_targets; exit 0 ;;
    --show) cat .build/target.env 2>/dev/null || { echo "no target.env yet" >&2; exit 1; }; exit 0 ;;
    --for)
        [ $# -ge 2 ] || { usage; exit 1; }
        TARGET="$2"
        ;;
    ""|--detect)
        TARGET=$(native_target)
        ;;
    -h|--help)
        usage; exit 0
        ;;
    *)
        echo "detect-arch: unknown argument '$1'" >&2
        usage >&2
        exit 1
        ;;
esac

mkdir -p .build
emit "$TARGET" > .build/target.env.tmp
mv .build/target.env.tmp .build/target.env

echo "Flarium target: $TARGET"
grep -E 'KERNEL_URL|BUSYBOX_URL|QEMU=' .build/target.env | sed 's/^/  /'
echo "  -> .build/target.env"
