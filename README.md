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
flarium                      host command: ./flarium doctor checks this machine
packages.conf                aircake package sources, installed as /etc/aircake.conf
rootfs/                      BusyBox image: /init, os-release, motd, flarium command
rootfs-kde/                  KDE edition: initramfs /init, session, X11 body, KWin script,
                             boot screen (bootscreen.qml) and its Plasma wait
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

## flarium doctor

One command checks this host before a build or a boot:

```sh
./flarium doctor
```

It prints one line per check, `PASS` or `FAIL`, with a short fix under each
`FAIL` line, then a summary such as `4 checks passed, 1 failed`. It exits 0 when
every check passes and 1 when any check fails. It uses only POSIX sh and makes
no network calls.

| Check | What it looks for |
| --- | --- |
| qemu | `qemu-system-x86_64` on `PATH`, or `./toolchain/bin/qemu-system-x86_64` |
| python3 | `python3` on `PATH`, version 3.8 or newer |
| novnc | the `novnc` or `websockify` command on `PATH`, or `./.venv/bin/websockify` |
| disk | at least 4 GB free in this folder (`df -Pk .`) |
| token | `AIRCAKE_BITBUCKET_TOKEN` is set; the token is never printed |

The QEMU and websockify locations are the ones `scripts/setup-host.sh` uses, so
a host it has prepared passes without changing `PATH`.

`artifacts/flarium-doctor.log` is a real run of the command.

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
`packages.conf` as `/etc/aircake.conf`, installs the boot screen, and starts the
session on tty1.

To change the image itself, edit `rootfs-kde/` and run `kde-boot.sh vnc` again.

## Boot screen

While KDE starts, the guest shows a small Flarium wordmark, a short accent bar
and one status line, `Starting Plasma...`, instead of plain console text. Then
Plasma takes the screen.

- `rootfs-kde/bootscreen.qml` is the screen. It is drawn by `qmlscene-qt5`,
  which comes with the Plasma packages, so it needs no new package.
- `rootfs-kde/flarium-x11` starts it before KWin and stops it when the desktop
  has painted. `rootfs-kde/flarium-wait-plasma` waits for that: the screen is
  four pixels shorter than the display, and that last row tells the session when
  the Plasma wallpaper is on screen. If Plasma never paints, the screen closes
  after 180 seconds anyway, so it can never sit on top of the desktop.
- The screen is portrait 720x1280 with the default orientation and 1280x720
  with `FLARIUM_ORIENTATION=landscape`; it sizes itself to the display.

`artifacts/flarium-bootscreen.png` was taken from the running guest with
`scripts/shot.py`. It is scaled from 720x1280 to 360x640 to keep the file small.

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
- The boot screen shows the Flarium wordmark and the `Starting Plasma...` line
  on the guest display, then Plasma replaces it (see
  `artifacts/flarium-bootscreen.png`).
- `aircake` fails cleanly with no token and with a wrong token, and writes nothing.
- `aircake install` and `remove` work against a public Bitbucket repository.

Not verified yet: install of a package from the private `flairium-packages`
repository inside the guest, because that needs the real token.
