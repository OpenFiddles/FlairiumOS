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
  ships the static `libairlibc.a` + `crt1.o`, the shared `libairlibc.so` +
  `crt1_dyn.o` + `libairsample.so`, and `/lib/ld-airlibc.so` is the Rust ELF
  dynamic linker (`PT_INTERP`). `/usr/include` ships its headers.
  `/usr/bin/airhello` is a statically linked C program on AirLibc that
  runs inside the VM (printf, snprintf, malloc/free, uname).
- **Base config**: our own `/etc/os-release` (`ID=flairium`), `/etc/motd`,
  `/etc/passwd`, `/etc/group`, `/etc/hostname`.

The build never downloads an Alpine minirootfs, never runs `apk`, and the
staged rootfs contains no `/lib/apk`, no Alpine keys/repos, no BusyBox and no
musl. `scripts/build-airbase.sh` checks the staged tree for Alpine traces.

## Build and boot

```sh
scripts/build-airbase.sh      # builds AirLibc (static + dynamic linker + .so), airbase, C/Rust test programs, initramfs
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
- `/lib/ld-airlibc.so` and `/usr/lib/airlibc/libairlibc.so` are in the rootfs
- `airhello_dyn` (C, linked against `libairlibc.so` + `libairsample.so`) ran:
  malloc/stdio, shared library constructor/TLS/ifunc, versioned symbols,
  dtor, and dlopen/dlsym/dlclose
- `airrust_dyn` (Rust `std`, linked against `libairlibc.so`) ran: malloc/stdio
  via Rust std and dlopen/dlsym into the shared library
- `airjson_dyn` linked against upstream cJSON v1.7.18 built as `libcjson.so`
  on `libairlibc.so`: parse, print and round-trip compare passed
- `libairlibc.a` is present in `/usr/lib/airlibc`
- no kernel panic, no crash marker
- `poweroff` reaches ACPI power down; QEMU exits 0

## Honest scope

This stage proves the Alpine-free base: a FlairiumOS rootfs built only from
EmberKen, AirLibc, Rust `no_std` init/shell and our own configs boots to a
working shell in QEMU and runs a real C program on AirLibc.

What came after this stage (issue #54):

- **The KDE / Plasma rootfs now builds on AirBase too.**
  `scripts/kde-rootfs.sh base` calls `scripts/airbase-rootfs.sh`, and
  `packages` installs Plasma 6, X11, Firefox, Plymouth and the installer with
the Rust AirCake from the signed OpenFiddles indexes. There is no Alpine
  minirootfs and no `apk`; packages missing from the indexes are converted
  `.airp` files under `packages/local/`.
- `scripts/install-userland.sh` still installs the #51 userland (flarium-init,
  brush, uutils coreutils and the OpenFiddles tools) into the desktop rootfs.
- The AirBase initramfs boot remains the minimal boot proof for this stage;
  the desktop rootfs adds the installer, AirCake packages and the KDE payload.
- Third-party desktop binaries are installed as converted `.airp` packages,
  not yet built from source.
