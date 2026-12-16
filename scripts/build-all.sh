#!/usr/bin/env bash
# Build FlairiumOS in one command. Alyshia, 2026-12-12: "The FlairiumOS
# repo bundles the kernel, and more. So it'll be simple as 123 build."
#
#   ./build              # everything below, artifact in dist/release/
#   ./build --iso        # plain hybrid .iso artifact (no .xz/.gz wrapping)
#   ./build --check      # dry run: print the plan, verify pins/tools, build nothing
#
# 1. Fetch: pinned sources (BusyBox) + the pinned EmberKen kernel release
#    (EMBERKEN_VERSION, checksum-verified; no Alpine kernel fallback).
# 2. Bundle: Plasma rootfs (reused if base/kde-rootfs exists), EmberKen
#    installed as the only kernel, payloads if given, disk image.
# 3. Verify + package: check-image reads the image back, then the
#    artifact + SHA256SUMS land in dist/release/. With --iso that is a
#    plain hybrid .iso (El Torito BIOS+UEFI, Flybuc/GRUB, EmberKen,
#    live/installer root) and nothing else; without it, the .img.xz.
#    A .iso is then booted in QEMU as a CD-ROM: a CD that does not reach
#    the desktop fails the build (issue #30).
#
# Options:
#   --check            dry run / plan only (no downloads, no build)
#   --rebuild-rootfs   rebuild base/kde-rootfs even if it exists
#   --payloads DIR     bundle payloads (payloads.json + chunks) from DIR;
#                      default: ./payloads if it has payloads.json
#   --iso              plain .iso artifact only (raw .iso + SHA256SUMS)
#   --small            DEFAULT: cage installer, setup downloads everything
#   --full             Plasma+apps baked in (~3.3 GB, secondary)
#   --no-compress      skip xz; artifact is the raw .img + SHA256SUMS
#   --out PATH         image path (default dist/flarium-disk.img)
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

CHECK=0
REBUILD_ROOTFS=0
COMPRESS=1
ISO=0
VARIANT=small  # default: setup downloads everything (Alyshia)
PAYLOADS_DIR=""
OUT="dist/flarium-disk.img"

while [ $# -gt 0 ]; do
    case "$1" in
        --check|--dry-run) CHECK=1; shift ;;
        --rebuild-rootfs) REBUILD_ROOTFS=1; shift ;;
        --payloads) PAYLOADS_DIR=${2:?--payloads needs a directory}; shift 2 ;;
        --no-compress) COMPRESS=0; shift ;;
        --iso) ISO=1; shift ;;
        --small) VARIANT=small; shift ;;
        --full) VARIANT=full; shift ;;
        --out) OUT=${2:?--out needs a path}; shift 2 ;;
        -h|--help) sed -n '2,27p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "build: unknown argument '$1' (try ./build --help)" >&2; exit 2 ;;
    esac
done

# Payloads: explicit flag wins; else ./payloads when it carries a manifest.
if [ -z "$PAYLOADS_DIR" ] && [ -f payloads/payloads.json ]; then
    PAYLOADS_DIR=payloads
fi

# shellcheck disable=SC1091
. ./EMBERKEN_VERSION
VERSION_ID=$(sed -n 's/^ID=//p' VERSION)
SHORT_SHA=$(git rev-parse --short=7 HEAD 2>/dev/null || echo local)
ARTIFACT="flariumos-${VERSION_ID}-ember-${VARIANT}-${SHORT_SHA}"
ROOTFS_DIR=base/kde-rootfs; [ "$VARIANT" = small ] && ROOTFS_DIR=base/small-rootfs

step() { printf '\n== %s ==\n' "$*"; }
plan() { printf '  %s\n' "$*"; }

step "FlairiumOS ${VERSION_ID} Ember — 1-2-3 build"
plan "kernel:   EmberKen ${EMBERKEN_VERSION}${EMBERKEN_LOCALVERSION} (${EMBERKEN_RELEASE_TAG}, pinned + checksum-verified)"
plan "variant:  $VARIANT$([ "$VARIANT" = small ] && echo ' (cage installer; setup downloads desktop/apps/runtimes)')"
plan "rootfs:   $ROOTFS_DIR$([ "$REBUILD_ROOTFS" = 1 ] && echo ' (rebuild)' || echo ' (reuse if present)')"
plan "payloads: ${PAYLOADS_DIR:-none (small image; desktops/runtimes download on setup)}"
plan "image:    $OUT"
if [ "$ISO" = 1 ]; then
    plan "artifact: dist/release/${ARTIFACT}.iso (plain, no compression) + SHA256SUMS"
else
    plan "artifact: dist/release/${ARTIFACT}.img$([ "$COMPRESS" = 1 ] && echo .xz) + SHA256SUMS"
fi
step "bundle manifest — everything in the image"
plan "kernel:    EmberKen release (only kernel, no Alpine fallback)"
plan "boot:      Flybuc = regular GNU GRUB for now, themed/named (BIOS+UEFI, /EFI/FLYBUC/FLYBUC.EFI)"
plan "splash:    Plymouth + Flarium theme"
if [ "$VARIANT" = small ]; then plan "rootfs:    Alpine + cage installer + NetworkManager (NO Plasma/Firefox baked)"; else plan "rootfs:    Alpine + Plasma 6 (Full) + apps + NetworkManager"; fi
plan "apps:      $([ "$VARIANT" = small ] && echo 'downloaded by setup (apk + AirCake)' || echo 'Firefox/Kate/Gwenview/Ark/Okular/Spectacle') + AirCake + flarium tools"
plan "installer: cage/seatd single-window wizard + Rust/Python engine + payload verifier"
plan "setup:     first-boot wizard, desktop profiles, runtimes, Flarium Motion presets"
plan "payloads:  ${PAYLOADS_DIR:-none — small image, large packages download on setup}"

if [ "$CHECK" = 1 ]; then
    step "check (dry run — nothing downloaded or built)"
    fail=0
    for tool in bash curl python3 sha256sum xz git; do
        if command -v "$tool" >/dev/null 2>&1; then
            plan "ok    $tool"
        else
            plan "MISS  $tool"; fail=1
        fi
    done
    for f in EMBERKEN_VERSION VERSION scripts/fetch-emberken.sh \
             scripts/fetch-sources.sh scripts/kde-rootfs.sh \
             scripts/install-flarium-kernel.sh scripts/disk-image.sh \
             scripts/check-image.py scripts/setup-disk-tools.sh scripts/make-iso.sh \
             scripts/smoke.py \
             rootfs-disk/grub-theme/theme.txt rootfs-disk/grub-theme/logo.png \
             scripts/grub-theme-assets.py scripts/plymouth-theme.sh \
             rootfs-kde/plymouthd.conf rootfs-kde/flarium-installer.qml \
             rootfs-kde/flarium-installer rootfs-kde/flarium-installer-session \
             rootfs-kde/flarium-payloads rootfs-kde/flarium-install.rs \
             rootfs-kde/flarium-setup.qml rootfs-kde/flarium-session \
             rootfs-kde/flarium-login rootfs-kde/flarium-x11 \
             rootfs-kde/flarium-update-notify.rs rootfs-kde/flarium-update-notify \
             rootfs-kde/flarium-network rootfs-kde/flarium-runtimes \
             rootfs-kde/motion/FlariumMotionPresets.qml \
             rootfs-kde/xfce/themes/Flarium/index.theme \
             rootfs-kde/wallpapers/Flarium/contents/images/flarium-wallpaper.svg \
             rootfs-kde/color-schemes/Flarium.colors aircake.py packages.conf; do
        if [ -e "$f" ]; then plan "ok    $f"; else plan "MISS  $f"; fail=1; fi
    done
    if [ -n "${EMBERKEN_SHA256SUMS_SHA256:-}" ]; then
        plan "ok    EmberKen SHA256SUMS itself is pinned"
    else
        plan "warn  EMBERKEN_SHA256SUMS_SHA256 empty (assets still verified)"
    fi
    if [ -d "$ROOTFS_DIR/etc" ]; then
        plan "ok    rootfs present (will be reused)"
    else
        plan "note  no rootfs yet — step 2 builds it"
    fi
    if [ -n "$PAYLOADS_DIR" ]; then
        if [ -f "$PAYLOADS_DIR/payloads.json" ]; then
            plan "ok    $PAYLOADS_DIR/payloads.json"
        else
            plan "MISS  $PAYLOADS_DIR/payloads.json"; fail=1
        fi
    fi
    if [ -n "$PAYLOADS_DIR" ] && [ -f "$PAYLOADS_DIR/payloads.json" ]; then
        if FLARIUM_PAYLOADS_DIR="$PAYLOADS_DIR" rootfs-kde/flarium-payloads verify >/dev/null 2>&1; then
            plan "ok    payloads hash-verified"
        else
            plan "warn  payload verify needs built payloads (see flarium-payloads verify)"
        fi
    fi
    if [ "$fail" = 0 ]; then
        echo "build --check: ready. Run ./build"
    else
        echo "build --check: fix the MISS lines above" >&2; exit 1
    fi
    exit 0
fi

step "1/3 fetch — pinned sources + EmberKen kernel"
./detect-arch.sh
./scripts/fetch-sources.sh
./scripts/fetch-emberken.sh

step "2/3 bundle — rootfs + kernel + payloads + image"
if [ "$REBUILD_ROOTFS" = 1 ] || [ ! -d "$ROOTFS_DIR/etc" ]; then
    if [ "$VARIANT" = small ]; then
        FLARIUM_ROOTFS_DIR="$ROOT/$ROOTFS_DIR" ./scripts/kde-rootfs.sh base small
    else
        ./scripts/kde-rootfs.sh base packages
    fi
else
    echo "rootfs: reusing $ROOTFS_DIR (--rebuild-rootfs to redo it)"
fi
./scripts/install-flarium-kernel.sh \
    --artifact "cache/emberken/$EMBERKEN_RELEASE_TAG" --rootfs "$ROOTFS_DIR"
test -s "$ROOTFS_DIR/boot/vmlinuz-ember"
test ! -e "$ROOTFS_DIR/boot/vmlinuz-lts"
if [ "$VARIANT" = small ]; then
    test ! -e "$ROOTFS_DIR/usr/bin/firefox"
    test ! -e "$ROOTFS_DIR/usr/bin/plasmashell"
    test -x "$ROOTFS_DIR/usr/bin/cage"
fi
bash scripts/setup-disk-tools.sh
mkdir -p dist "$(dirname "$OUT")"
FLARIUM_VARIANT="$VARIANT" FLARIUM_ROOTFS_DIR="$ROOT/$ROOTFS_DIR" \
    FLARIUM_PAYLOADS_DIR="$PAYLOADS_DIR" ./flarium image --out "$OUT"

step "3/3 verify + package artifact"
./flarium check-image "$OUT"
mkdir -p dist/release
if [ "$ISO" = 1 ]; then
    # Plain hybrid ISO only: no .xz/.gz wrapping (Alyshia, 2026-12-12).
    bash scripts/make-iso.sh "$OUT" "dist/release/${ARTIFACT}.iso"
    (cd dist/release && sha256sum "${ARTIFACT}.iso" > SHA256SUMS)
    step "3b/3 the release .iso boots — the file people download"
    # The .iso is the artifact, so the .iso is what gets booted: attached as a
    # CD-ROM, UEFI with OVMF, proven by the guest's own report. This runs after
    # the file is built and before the build says it is done, so a CD that does
    # not reach the desktop fails the build instead of shipping. Issue #30.
    ./flarium check-image "dist/release/${ARTIFACT}.iso"
    # Small variant boots the cage installer, not a desktop: prove that.
    if [ "$VARIANT" = small ]; then
        ./flarium smoke --iso="dist/release/${ARTIFACT}.iso" --profile installer
    else
        ./flarium smoke --iso="dist/release/${ARTIFACT}.iso"
    fi
elif [ "$COMPRESS" = 1 ]; then
    xz -T0 -6 -c "$OUT" > "dist/release/${ARTIFACT}.img.xz"
    (cd dist/release && sha256sum "${ARTIFACT}.img.xz" > SHA256SUMS)
else
    cp "$OUT" "dist/release/${ARTIFACT}.img"
    (cd dist/release && sha256sum "${ARTIFACT}.img" > SHA256SUMS)
fi
ls -lh dist/release/
cat dist/release/SHA256SUMS
echo
echo "Done. Artifact: dist/release/ (image: $OUT)"
if [ "$ISO" = 1 ]; then
    echo "Burn it, boot it as a VM CD, or dd it to a USB stick (>=8 GB) as-is."
else
    echo "Write it to a USB stick (>=8 GB): ./flarium flash, or dd/Rufus (DD mode)/Etcher."
fi
echo "Unsigned image: disable Secure Boot, or use legacy BIOS boot."
