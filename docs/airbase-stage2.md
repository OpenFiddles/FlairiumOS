# AirBase Stage 2: Alpine-free rootfs with AirLibc userland

`scripts/airbase-rootfs.sh` builds a root tree from scratch (no Alpine minirootfs, no apk, no BusyBox, no musl) and packs it for EmberKen.

- The Rust userland from `userland/` (`flarium-init`, `flarium-initrd`, `flarium-useradd`, `flarium-addgroup`, `flarium-passwd`, `flarium-chpasswd`, `flarium-auth`, `flarium-su`, `flarium-dhcp`, `flarium-ntpd`, `flarium-power`) is linked against AirLibc using `scripts/airlibc-link.sh`, not musl or glibc.
- AirLibc gained the Rust `std` symbols those tools need: auxv/getauxval, static TLS and FS base setup, `syscall`, `open64`/`stat64` family, `writev`, `dl_iterate_phdr`, pthread attribute queries.
- AirP builds `dist/packages/flarium-userland-0.2.0.airp`; AirCake installs it into the root tree and records it in `/var/lib/aircake/db.json`.
- `flarium-init` is PID 1; `airsh` is `/bin/sh` and can run external binaries from `/usr/bin` and `/bin`.

`scripts/test-airbase-rootfs.sh` boots the image in QEMU and checks the real serial log: EmberKen boot, flarium-init PID 1, `airhello`, `flarium-useradd -D alice` writing `/etc/passwd`, AirCake package database, zero Alpine files and strings, and a clean ACPI poweroff.

Update after issue #54: `scripts/kde-rootfs.sh` now builds the desktop rootfs on this AirBase rootfs and installs Plasma 6, Xorg, Firefox, Plymouth and the installer with the Rust AirCake from the signed OpenFiddles indexes (no Alpine minirootfs, no `apk`). Missing packages are converted `.airp` files under `packages/local/`; `scripts/build-all.sh` and `rootfs-kde/` use this path. The desktop apps are converted `.airp` packages, not yet built from source.
