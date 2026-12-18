# AirBase Stage 3: desktop base configuration as AirCake packages

`scripts/airbase-desktop-rootfs.sh` extends the stage 2 AirBase rootfs with a
second real `.airp` package, `flarium-desktop-config-0.3.0.airp`, built by
AirP and installed by AirCake. It contains the Alpine-free desktop integration
scripts and configuration from `rootfs-kde/` (`flarium-audio`, `flarium-clock`,
`flarium-login`, `flarium-network`, `flarium-payloads`, `flarium-secureboot`,
`flarium-xfce-seed`, the doas configuration and Plymouth configuration).

The rootfs tree stays Alpine-free: no Alpine minirootfs, no `apk`, no
`/etc/apk`, no Alpine keys, no BusyBox and no apk2airp-converted payloads.
AirCake's database records both `flarium-userland` and `flarium-desktop-config`.

`scripts/test-airbase-desktop-rootfs.sh` boots the resulting initramfs under
QEMU with EmberKen and checks the real serial log: PID 1 is the AirLibc-linked
`flarium-init`, the desktop package file is present, AirCake lists both
packages, no Alpine file or string is present, and the guest powers off cleanly.

## Update after issue #54

`scripts/kde-rootfs.sh` now builds the desktop rootfs on top of AirBase and
installs Plasma 6, Xorg, Firefox, Plymouth, NetworkManager and the other
desktop packages with the Rust AirCake from the signed OpenFiddles indexes. No
Alpine minirootfs, `apk`, `/etc/apk` or `/etc/alpine-release` is used; the
packages missing from the indexes are converted `.airp` files under
`packages/local/`. The third-party desktop binaries are converted packages, not
yet built from source, and the `qml` runner for the cage installer is still to
be added to the local package set. `scripts/build-all.sh`,
`scripts/disk-image.sh` and `scripts/make-iso.sh` use this AirBase desktop
rootfs for full Plasma images.
