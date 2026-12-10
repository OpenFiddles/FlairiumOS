# FlairiumOS

Flarium is a small Linux system built from Alpine. It runs KDE Plasma 6 and
installs its applications with `aircake` from a package repository on Bitbucket.

The build makes two images:

- **base** — BusyBox userspace, a prebuilt Alpine kernel, one initramfs. Boots in
  about a second and proves the toolchain works.
- **KDE edition** — the Alpine rootfs with Plasma 6, shared into the guest over
  virtio-9p, shown in a browser with noVNC on port 3000.

## Facts

| Item | Value |
| --- | --- |
| Base | Alpine Linux 3.22.8 |
| Kernel | 6.12.119-lts (Alpine `vmlinuz-lts`) |
| Arch | amd64 (x86_64) |
| Screen | 720x1280 portrait (`FLARIUM_ORIENTATION=landscape` gives 1280x720) |
| Desktop | KDE Plasma 6, X11 session, KWin + plasmashell |
| Package manager | `aircake` (Python 3, musl) |
| Preview | noVNC on port 3000, QEMU VNC on 127.0.0.1:5900 |

## Repository layout

```
build.sh                     base image: rootfs/ + kernel + BusyBox -> initramfs
detect-arch.sh               writes .build/target.env (kernel and BusyBox URLs)
sources.lock                 sha256 pins for kernel, BusyBox, minirootfs
aircake.py                   the package manager, installed as /usr/local/bin/aircake
packages.conf                aircake package sources, installed as /etc/aircake.conf
rootfs/                      BusyBox image: /init, os-release, motd, flarium command
rootfs-kde/                  KDE edition: initramfs /init, session, X11 body, KWin script
scripts/kde-rootfs.sh        Alpine minirootfs + Plasma packages in a chroot
scripts/kde-boot.sh          builds the KDE initramfs, boots QEMU, starts noVNC
scripts/setup-host.sh        QEMU, noVNC and websockify into ./toolchain and ./.venv
scripts/fetch-debs.py        unpacks Ubuntu .deb files into a local prefix, no root
scripts/fetch-sources.sh     downloads and verifies the pinned kernel and BusyBox
scripts/boot.sh              headless self-test boot of the base image
scripts/preview.sh           boot the base image and publish it over noVNC
scripts/shot.py              save the QEMU screen as a PNG
scripts/xwd2png.py           convert an XWD dump to PNG
```

`base/`, `cache/`, `dist/`, `run/`, `toolchain/`, `third_party/` and `.venv/` are
build output and are not in this repository.

## Host requirements

- Linux x86_64, bash, curl, python3 with `venv`, `dpkg-deb`
- About 6 GB of free disk (the Plasma rootfs is 3.1 GiB)
- `/dev/kvm` for speed. Without it QEMU uses TCG and boots slowly.

No root is needed. QEMU is unpacked into `./toolchain`, noVNC into
`./third_party/novnc`, and websockify into `./.venv`.

## Build and boot the base image

```sh
./scripts/setup-host.sh          # QEMU, noVNC, websockify
./detect-arch.sh                 # writes .build/target.env
./scripts/fetch-sources.sh       # kernel + BusyBox, hashes checked
./build.sh                       # writes dist/flarium-0.1-amd64-initrd.gz
./scripts/boot.sh                # headless boot, prints PASS or FAIL
./scripts/preview.sh             # boot again, noVNC on port 3000
```

## Build and boot the KDE edition

```sh
./scripts/setup-host.sh
./scripts/kde-rootfs.sh base       # Alpine 3.22.8 minirootfs -> base/kde-rootfs
./scripts/kde-rootfs.sh packages   # Plasma 6, python3, Xvfb, x11vnc (takes a while)
bash scripts/kde-boot.sh vnc       # portrait 720x1280, noVNC on port 3000
```

Open <http://127.0.0.1:3000/vnc.html>. The console password is in
`run/vnc.pass`; the serial log is `run/kde-serial.log`.

Other modes:

```sh
bash scripts/kde-boot.sh headless              # serial only, prints the boot log
FLARIUM_ORIENTATION=landscape bash scripts/kde-boot.sh vnc
FLARIUM_SCREEN=1080x1920 bash scripts/kde-boot.sh vnc   # exact scanout
```

`kde-boot.sh` copies `rootfs-kde/flarium-session` and `rootfs-kde/flarium-x11`
into the rootfs, installs `aircake.py` as `/usr/local/bin/aircake`, installs
`packages.conf` as `/etc/aircake.conf`, and starts the session on tty1.

To change the image itself, edit `rootfs-kde/` and run `kde-boot.sh vnc` again.

## Packages: aircake and Bitbucket

Packages come from the private Bitbucket repository
`openfiddles/flairium-packages`. There is one folder per package under
`packages/`, and `index.json` at the root lists them all:

```
packages/<name>/package.json    name, version, description, icon, requires
packages/<name>/aircake.sh      optional install script
packages/<name>/<files>         the program, launcher and icon
index.json                      what `aircake search` and `aircake list` read
```

`aircake` reads `/etc/aircake.conf` (from `packages.conf`):

```
index = bitbucket:openfiddles/flairium-packages@main
bitbucket_token_env = AIRCAKE_BITBUCKET_TOKEN
bitbucket_user_env = AIRCAKE_BITBUCKET_USER
```

The repository is private, so aircake needs a token in the environment. Set the
secret **`AIRCAKE_BITBUCKET_TOKEN`** to an Atlassian API token that has the
`read:repository:bitbucket` scope. If Bitbucket asks for basic auth, also set
`AIRCAKE_BITBUCKET_USER` to the Atlassian account email.

Tokens are read from the environment only. They are never written to the
repository, to a manifest, or to a log. Do not commit a token to this project.

In the guest:

```sh
aircake search                 # list every package in index.json
aircake search hello           # filter
aircake install bitbucket:openfiddles/flairium-packages/hello@main
aircake remove  bitbucket:openfiddles/flairium-packages/hello@main
aircake fetch   bitbucket:openfiddles/flairium-packages@main README.md
```

`aircake index --root <checkout of flairium-packages>` rebuilds `index.json`
from the package folders. GitHub and GitLab work as sources too
(`github:owner/repo/path@ref`, `gitlab:owner/repo/path@ref`); they use
`AIRCAKE_TOKEN`.

Without the token, aircake stops with a clear error that names the variable:

```
Error: Bitbucket said no (HTTP 404). The flairium-packages repository is private, so
aircake needs a token: set AIRCAKE_BITBUCKET_TOKEN to an Atlassian API token with the
read:repository:bitbucket scope.
```

## Status

Verified in the KDE guest:

- Base image boots and the self-test passes.
- KDE edition boots to Plasma 6, portrait 720x1280, noVNC on port 3000.
- `aircake` fails cleanly with no token and with a wrong token, and writes nothing.
- `aircake install` and `remove` work against a public Bitbucket repository.

Not verified yet: install of a package from the private `flairium-packages`
repository inside the guest, because that needs the real token.
