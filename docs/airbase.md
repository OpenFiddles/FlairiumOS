# AirBase: the Alpine-free boot stage

AirBase is the first Alpine-free FlairiumOS image. It boots the pinned
EmberKen kernel with a root filesystem built from scratch:

- **Kernel**: EmberKen `6.12.121-flarium-ember` from the pinned GitHub
  Release (`scripts/fetch-emberken.sh`, checksum-verified).
- **Init**: `airinit` - Rust `no_std` PID 1 (`airbase/src/bin/airinit.rs`).
  Mounts `/proc`, `/sys`, `/dev`, `/tmp`, `/run`; sets the hostname;
  prints the kernel identity from `uname` and `/proc/version`; runs
  `/bin/airsh`.
- **Shell and tools**: `airsh` - Rust `no_std` shell and builtins
  (`help`, `version`, `echo`, `cat`, `ls`, `uname`, `hostname`, `mounts`,
  `airhello`, `poweroff`, `reboot`, `exit`). No BusyBox, no musl.
- **C runtime**: AirLibc (`OpenFiddles/AirLibc`, MIT). `/usr/lib/airlibc`
  ships `libairlibc.a` and `crt1.o`; `/usr/include` ships its headers.
  `/usr/bin/airhello` is a C program compiled and linked against AirLibc that
  runs inside the VM (printf, snprintf, malloc/free, uname).
- **Base config**: our own `/etc/os-release` (`ID=flairium`), `/etc/motd`,
  `/etc/passwd`, `/etc/group`, `/etc/hostname`.

The build never downloads an Alpine minirootfs, never runs `apk`, and the
staged rootfs contains no `/lib/apk`, no Alpine keys/repos, no BusyBox and no
musl. `scripts/build-airbase.sh` checks the staged tree for Alpine traces.

## Build and boot

```sh
scripts/build-airbase.sh      # builds AirLibc, airbase, AirLibc test C program, initramfs
scripts/test-airbase-boot.sh  # boots in QEMU, drives airsh, checks the serial log
```

Outputs (gitignored):

- `dist/vmlinuz-ember`
- `dist/flarium-airbase-initramfs.cpio.gz`
- `base/airbase/airbase-rootfs/`

The GitHub Actions workflow `.github/workflows/airbase.yml` runs the same
build and QEMU boot on every push that touches the stage and uploads the
serial log.

## What is verified

`scripts/test-airbase-boot.sh` boots the image with QEMU and checks the real
serial log:

- EmberKen kernel booted (`Linux version 6.12.121-flarium-ember`)
- Rust PID 1 `airinit` started
- `uname` from `airsh` reports `Linux flairium 6.12.121-flarium-ember`
- `/etc/os-release` is FlairiumOS AirBase
- the AirLibc-linked `airhello` ran (printf/malloc/uname)
- `libairlibc.a` is present in `/usr/lib/airlibc`
- no kernel panic, no crash marker
- `poweroff` reaches ACPI power down; QEMU exits 0

## Honest scope

This stage proves the Alpine-free base: a FlairiumOS rootfs built only from
EmberKen, AirLibc, Rust `no_std` init/shell and our own configs boots to a
working shell in QEMU and runs a real C program on AirLibc.

It is not the full desktop image yet:

- The existing **KDE / Plasma image path** (`scripts/kde-rootfs.sh`,
  `scripts/build-all.sh`, `rootfs-kde/`) still builds on the Alpine
  minirootfs and `apk` packages for Plasma, X11, Firefox and the installer.
  That path is unchanged by this stage and still needs to be replaced by
  AirCake `.airp` packages built from our own sources.
- The full #51 Rust userland (`userland/`: `flarium-init`, `flarium-auth`,
  `uutils coreutils`, `brush`) still targets static musl; moving it onto
  AirLibc and the AirBase rootfs is the next step.
- AirBase currently boots from an initramfs (rootfs in RAM). Disk image,
  installer, AirCake package installation and the KDE payload are not in
  this stage yet.
