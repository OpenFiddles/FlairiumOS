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

## Still Alpine / unfinished

The Plasma 6 desktop itself, Xorg, Firefox, Plymouth daemon, NetworkManager and
the other third-party desktop binaries are still installed by
`scripts/kde-rootfs.sh` from Alpine packages. They are not yet built from
source or shipped as `.airp` packages. `scripts/build-all.sh`,
`scripts/disk-image.sh` and `scripts/make-iso.sh` still default to the Alpine
desktop rootfs for full Plasma images; the new AirBase desktop rootfs is not yet
the source of a complete Plasma image or ISO.
