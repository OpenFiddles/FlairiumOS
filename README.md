<p align="center"><img src="assets/logo/flairiumos-wordmark-dark.png" width="640" alt="FlairiumOS cursive wordmark"></p>
<p align="center"><img src="assets/logo/emberken-logo-128.png" width="96" alt="EmberKen gem-E flame logo"></p>

# FlairiumOS

Flarium is a small Linux system built on **AirBase** (EmberKen + AirLibc +
Rust userland), with no Alpine minirootfs, no `apk` and no Alpine files in
the desktop rootfs. It runs KDE Plasma 6 and installs its packages with the
Rust `aircake` from signed OpenFiddles indexes. Flarium's own KDE desktop, apps
and theme live in the public GitHub repository
[OpenFiddles/Flairium-KDE](https://github.com/OpenFiddles/Flairium-KDE) as six
`.airp` packages: `flarium-kde-desktop`, `flarium-kde-apps`,
`flarium-kde-theme`, `flarium-kde-motion`, `flarium-kde-about` and
`flarium-kde-mobile`. Converted app packages stay in the public
Bitbucket repository `openfiddles/flairium-packages`; packages missing from
the public indexes are converted and kept under `packages/local/`.

The Plasma 6.3.6 binaries (Qt 6.8, KDE Frameworks 6) are the converted `.airp`
packages installed by AirCake from those signed indexes on the AirBase rootfs.
The Flarium layer comes from the Flairium-KDE packages: the Ember
wallpaper and colour scheme, the `Flarium` Plasma theme, the ember look-and-feel
and panel layout, the `flarium-motion` KWin effect, the About and setup windows,
the Flarium desktop launchers and the Plasma Mobile shell. The session applies
the look with `flarium-desktop`; there is no Plasma 5 session or widget.

The kernel is its own project: **EmberKen**
([GitLab](https://gitlab.com/openfiddles/EmberKen) ·
[GitHub](https://github.com/OpenFiddles/EmberKen)) — EmberKen is just
the kernel, this repo is just the OS. Images here ship the
pinned EmberKen kernel only; see
[docs/custom-kernel.md](docs/custom-kernel.md) and `EMBERKEN_VERSION`.

## Build it: 1-2-3

This repo bundles everything — kernel included — so one command builds
the whole OS:

```sh
./build            # that's it
./build --iso      # plain hybrid .iso, SMALL by default: cage installer
                   # only, setup downloads desktop/apps/runtimes
./build --full --iso  # secondary: Plasma+apps baked in (~3.3 GB)
./build --check    # dry run first: plan + pins/tools, builds nothing
```

1. **Fetch** — pinned sources plus the pinned **EmberKen** kernel release
   (`EMBERKEN_VERSION`, checksum-verified).
2. **Bundle** — small installer rootfs (`base/small-rootfs`, cage only;
   `--full` = Plasma rootfs in `base/kde-rootfs`;
   `--rebuild-rootfs` to redo), EmberKen as the only kernel, payloads
   (`--payloads DIR`, or `./payloads/`), and the disk image.
3. **Verify + package** — the image is read back and checked, then
   `dist/release/flariumos-<version>-ember-<sha>.img.xz` + `SHA256SUMS`
   are written as the artifact (`--iso`: plain
   `flariumos-<version>-ember-<sha>.iso` + `SHA256SUMS` only, ready to
   burn, boot as a VM CD, or dd). Write it to a USB stick (≥2 GB small, ≥8 GB full) with
   `./flarium flash`, `dd`, Rufus (DD mode) or Etcher; the image is
   unsigned, so disable Secure Boot or use legacy BIOS boot.

**Bundle manifest** — `./build --check` prints and verifies the sources for
all of it; `check-image` verifies it landed in the image:

| Piece | What ships |
| --- | --- |
| Kernel | EmberKen release, pinned + checksum-verified, only kernel |
| Bootloader | **Flybuc** — regular GNU GRUB for now, themed/named, BIOS + UEFI (`/EFI/FLYBUC/FLYBUC.EFI`) |
| Splash | Plymouth + Flarium theme |
| Rootfs | small (default): AirBase (AirLibc/Rust, no Alpine) + cage installer + NetworkManager; full: + Plasma 6 |
| Apps | AirCake packages from signed OpenFiddles indexes (plus `packages/local` .airp); baked only in `--full`, otherwise downloaded by setup |
| Installer | cage/seatd single-window wizard + install engine + payload verifier |
| Setup | first-boot wizard, desktop profiles, runtimes, Flarium Motion |
| Payloads | optional on-medium `.airp` chunks (`--payloads`); else download on setup |

GitHub Actions runs the same steps on every push to main and uploads the
same artifact; a `v*` tag publishes it as a Release.

The build makes three images:

- **base** — BusyBox userspace, the pinned EmberKen kernel
  (`dist/vmlinuz-ember`, the same kernel release as the disk image), one
  initramfs. Boots in about a second and proves the toolchain works.
- **KDE edition** — the AirBase rootfs with Plasma 6, shared into the guest over
  virtio-9p, shown in a browser with noVNC on port 3000.
- **disk image** — one raw disk with GRUB, the kernel and the same Plasma rootfs
  on ext4. Write it to a USB stick and boot a normal PC, BIOS or UEFI.

## Facts

| Item | Value |
| --- | --- |
| Base | AirBase: AirLibc + Rust userland (no Alpine minirootfs, no apk, no /etc/apk or /etc/alpine-release) |
| Kernel | EmberKen 6.12.121-flarium-ember (`/boot/vmlinuz-ember`, pinned in `EMBERKEN_VERSION`) |
| Arch | amd64 (x86_64) |
| Screen | 720x1280 portrait (`FLARIUM_ORIENTATION=landscape` gives 1280x720) |
| Desktop | KDE Plasma 6.3.6 from signed converted `.airp` packages, X11 session, KWin + plasmashell |
| Boot splash | Plymouth 24.004.60, Flarium theme: the wallpaper, the wordmark and a quiet pulse, started before the root is mounted |
| Package manager | Rust AirCake builds the rootfs from signed indexes; Python `aircake.py` is installed in the image |
| Preview | noVNC on port 3000, QEMU VNC on 127.0.0.1:5900 |

## Repository layout

```
build.sh                     base image: rootfs/ + kernel + BusyBox -> initramfs
detect-arch.sh               writes .build/target.env (BusyBox URL, QEMU settings)
sources.lock                 sha256 pins for pinned sources (BusyBox; legacy entries)
VERSION                      the release name and id: `flarium version` prints them
aircake.py                   the package manager, installed as /usr/local/bin/aircake
flarium                      host command: ./flarium doctor, ./flarium image,
                             ./flarium flash, ./flarium report; installed into the
                             image as /usr/local/bin/flarium
packages.conf                aircake package sources, installed as /etc/aircake.conf
rootfs/                      BusyBox image: /init, os-release, motd, flarium command
rootfs-kde/                  system scripts: initramfs /init, session launcher, X11
                             body, setup/mode/update tools, Plymouth theme and
                             splash settings; the KDE look, apps and config live
                             in OpenFiddles/Flairium-KDE
rootfs-disk/init             hardware boot: initramfs /init that finds the flarium
                             partition and switch_roots into it
scripts/kde-rootfs.sh        AirBase rootfs + Plasma 6, Plymouth and apps via Rust AirCake
packages/local/              converted .airp packages missing from the public signed indexes
scripts/kde-packages.sh      legacy Python AirCake helper for Flairium-KDE packages (skipped when already installed)
scripts/kde-boot.sh          builds the KDE initramfs, boots QEMU, starts noVNC
scripts/disk-image.sh        builds dist/flarium-disk.img: GPT, ext4, GRUB BIOS+UEFI
scripts/mkgpt.py             writes the GPT for that image (no root, no loop device)
scripts/check-image.py       reads a built image and says whether it can boot
scripts/smoke.py             boots a built image (UEFI or --bios) and proves Plasma starts
scripts/boot-installed.py    installs with flarium-install, boots the installed disk twice
scripts/boot-login.py        installs with flarium-install, proves the console login before Plasma
scripts/boot-waydroid.py     boots an installed Mobile disk and proves Waydroid runs Android
scripts/boot-secureboot.py   boots a signed image with Secure Boot enforced and
                             proves BAD SIGNATURE (wrong-key kernel) and NO BOOT
scripts/setup-disk-tools.sh  GRUB, FAT tools and OVMF into ./toolchain/disk
scripts/setup-host.sh        QEMU, noVNC and websockify into ./toolchain and ./.venv
scripts/fetch-debs.py        unpacks Ubuntu .deb files into a local prefix, no root
scripts/fetch-sources.sh     downloads and verifies the pinned BusyBox and EmberKen kernel
scripts/plymouth-theme.sh    installs the Flarium Plymouth theme into a rootfs and
                             renders its background from the wallpaper
scripts/boot.sh              headless self-test boot of the base image
scripts/preview.sh           boot the base image and publish it over noVNC
scripts/shot.py              save the QEMU screen as a PNG
scripts/xwd2png.py           convert an XWD dump to PNG
```

`base/`, `cache/`, `dist/`, `run/`, `toolchain/`, `third_party/` and `.venv/` are
build output and are not in this repository. The disk image is 3.7 GiB, so it
lives in `dist/` and is never committed.

## Host requirements

- Linux x86_64, bash, curl, python3 with `venv`, `dpkg-deb`
- About 6 GB of free disk (the Plasma rootfs is 3.2 GiB)
- `/dev/kvm` for speed. Without it QEMU uses TCG and boots slowly.

No root is needed. QEMU is unpacked into `./toolchain`, noVNC into
`./third_party/novnc`, and websockify into `./.venv`.

## flarium doctor

One command checks this host before a build or a boot:

```sh
./flarium doctor
```

It prints one line per check — `PASS`, `FAIL`, or `SKIP` for the two optional
QEMU checks — with a short fix under each `FAIL` line, then a summary such as
`9 checks passed, 1 failed`. It exits 0 when no required check fails and 1 when
any does. It uses only POSIX sh and makes no network calls.

| Check | What it looks for |
| --- | --- |
| qemu | `qemu-system-x86_64` on `PATH`, or `./toolchain/bin/qemu-system-x86_64` |
| python3 | `python3` on `PATH`, version 3.8 or newer |
| novnc | the `novnc` or `websockify` command on `PATH`, or `./.venv/bin/websockify` |
| disk | at least 4 GB free in this folder (`df -Pk .`); the disk image build needs about 8 GB |
| token | optional private-mirror tokens are named, never printed; both public package repos need none |
| rootfs | `base/kde-rootfs` exists; `FLARIUM_KDE_ROOTFS` checks a copy instead |
| dirs | every directory has group and other read and execute bits; `/root` and `/var/lib` service state stay private |
| busybox | `/bin/busybox` carries the setuid bit, so it is root in the image |
| su | `/bin/su` resolves inside the rootfs and is setuid |
| layout | the cached rootfs has `/etc` and `/usr/bin` |

The last group reads the cached KDE rootfs the image is built from, not the
host. A booted image runs Plasma as an ordinary user, so a 0700 directory or a
`su` without setuid breaks the session while the image build still looks fine.
The checks name the mode and path of the first failures and say how to fix the
cache: `scripts/kde-rootfs.sh base packages`.

The QEMU and websockify locations are the ones `scripts/setup-host.sh` uses, so
a host it has prepared passes without changing `PATH`.

**qemu, novnc and mirror tokens are optional.** qemu and novnc are needed only
for the QEMU/noVNC preview; both package repositories are public, so a token is
needed only for a private mirror. When they are missing, doctor prints `SKIP`
with a note and the command still exits 0. A machine with no qemu, no
websockify and no token therefore passes with `7 checks passed, 0 failed` and
three skipped lines. A `FAIL` on python3 or disk still exits 1.

`artifacts/flarium-doctor.log` is a real run of the command.

## flarium version

One command names the build it came from:

```sh
./flarium version
```

It prints five things: the Flarium name, the value in `VERSION`, the git commit
of this checkout, the date of that commit, and the folder the command ran from.
The release is read from `VERSION`, so this command, `./detect-arch.sh` and the
build name one version. If git is not installed, or the folder is not a git
repository, the commit line says so in one line and the release is still
printed.

## flarium smoke

`check-image` reads the file. `smoke` starts it:

```sh
./flarium smoke
```

It boots `dist/flarium-disk.img` in QEMU with the OVMF UEFI firmware, with no
window, and writes the guest console to `artifacts/flarium-smoke.log`. The check
passes only when the guest itself reports each step: Plymouth draws the splash,
the session starts Xorg on the guest's DRM device, `kwin_x11` and `plasmashell`
launch, the Full profile applies the Flarium wallpaper, colour scheme and Plasma
theme (`look: ...` lines from `flarium-desktop`), and the desktop takes typing. It also saves one screenshot of the guest
screen as `artifacts/flarium-smoke.png`, and asks that the picture holds a drawn
desktop and not a black screen. Exit code 0 means Plasma came up and a window
took the keys. On a timeout it exits 1 and prints the last 40 lines of the log.

The `audio` check runs on the same boot. QEMU gives the machine an emulated
Intel HDA sound device with a duplex codec and its null audio backend, so the
host needs no speaker while the guest sees a real HDA card. In the guest,
`flarium-audio` lists the card from `/proc/asound/cards` and `aplay -l`, shows
PipeWire, WirePlumber and `pipewire-pulse` running as the setup user `flarium`,
reports the PulseAudio compatibility server as PipeWire, and exits 0 from
`speaker-test -D default` and `paplay` of a short 440 Hz tone. The guest prints
the real output between `AUDIOBEGIN` and `AUDIOEND` on the serial console; the
run reads that block, requires the card, server owner and both exit codes, and
saves the same lines in `artifacts/flarium-smoke-audio.log`. The check is named
`audio` in the output of `flarium smoke`.

The typing step uses only the emulated PC hardware. The run moves the emulated
mouse to Plasma's launcher in the bottom left of the panel, clicks it, types
`konsole` in the launcher and clicks the "Run konsole" entry. In that window it
types `echo flarium keyboard ok > /tmp/flarium-keys.txt` and then
`cat /tmp/flarium-keys.txt > /dev/ttyS0` on the emulated keyboard. The keys are
QEMU monitor `sendkey` events, so the guest gets them from the PS/2 keyboard
through Xorg and libinput: nothing is put into a widget and nothing is written
into the guest from this side. The string that comes back is the one the window
wrote on the serial port, between the markers `KBBEGIN` and `KBDONE`, and the
run prints it.

In the Full profile the run then proves the real app windows on the glass.
The guest Rust helper `flarium-window-proof` opens each of the five Flair apps
through its real desktop entry on the Plasma session and reports the X server's
window rectangle on the serial port. The host takes a real QEMU screendump for
each app, saves it as
`artifacts/flarium-smoke-full-<medium>-<app>.png` (medium is `disk`, `bios` or
`iso`), and compares its pixels with the bare desktop: the screen must have
changed and the window area must have many distinct colours, with the measured
numbers written to `artifacts/flarium-smoke-full-<medium>-windows.log` and the
run output. Flair Store is asked to install a package that does not exist, and
the error screenshot
`artifacts/flarium-smoke-full-<medium>-flarium-store-error.png` must show the
red error banner and its text pixels while the window is still open. In the
Full profile a skipped Store window proof fails the run; the skip is kept only
for boots with no display (the installer and Minimal profiles).

`--bios` boots the same image the other way, the one an older PC or a machine
with CSM on uses:

```sh
./flarium smoke --bios
```

That run uses SeaBIOS on a plain i440fx PC machine, with an IDE disk and no OVMF
firmware at all. It follows the same steps and the same pass rule, writes the
console to `artifacts/flarium-smoke-bios.log`, and saves
`artifacts/flarium-smoke-bios.png`, so the two proofs sit next to each other.

Both boots write to the image as they run, so the drive is opened with
`snapshot=on`: the writes go to a temporary overlay and the image file is the
same afterwards. `--bios` can come before or after the image path.
`--timeout SECONDS` raises the 300 s limit.

### Installed disk: two real boots

The normal non-`--iso` smoke run also calls `scripts/boot-installed.py`. That
check runs `flarium-install` against a new disk image, using the root filesystem
from the built image and a known `choices.json`: desktop `minimal` (not the
default `full`), hostname `emberbox` and user `alyshia`. It then boots that
installed disk twice in QEMU with the same machine settings and no ISO attached.
The drive is writable this time, so state can persist.

The guest serial log must show its own session header with `hostname emberbox`
and the installed profile with the session that really ran. A fallback line for
the installed profile fails the run at once: for example
`profile: minimal (wanted tui), running plasma` or
`flarium-tui is not installed; falling back to Plasma` means the recorded
profile is not the session that booted. The log must also show the real session
body started: `session: minimal TUI desktop (flarium-tui), no X` for Minimal,
or `session: light profile, Xfce body` with `xfwm4` and `xfce4-panel` running
for Light.

The check then takes a real QEMU screendump of the installed disk's session and
judges the framebuffer pixels, the same way the app and Settings checks judge
windows. A Minimal run must draw the TUI dashboard with real character glyphs
and lit text pixels on the console; a Light run must draw the desktop and the
bottom Xfce panel bar (one dominant panel colour with the orange ember icon);
a Full or Mobile run must draw a non-blank desktop. A `tui` session with no
dashboard on screen, or a `light` run with no Xfce panel, fails plainly with
`NO SESSION:`.

The check sends shell commands over the guest's real serial console (the root
rescue shell that inittab starts on ttyS0), reads the hostname/profile/user
back from the guest, and on a Minimal disk proves
`/usr/local/bin/flarium-tui` exists on the installed disk with a real
`ls -l /usr/local/bin/flarium-tui` in the guest before the first shutdown. It
writes `/home/alyshia/flarium39-marker` in the guest, syncs, runs the guest's
own `poweroff` (flarium-power), and boots the same image a second time. The
second boot must show the same hostname, profile, real session and judged
screendump, and read the marker back from the guest. Nothing in the pass comes
from the host script, and nothing is painted into a screenshot.

Run it on its own with:

```sh
python3 scripts/boot-installed.py [IMAGE] [--source DIR] [--choices FILE] [--profile NAME] [--bios]
```

`--profile minimal` is the default; `--profile light`, `full` or `mobile` use
the same default hostname and user. For Minimal the logs are saved one per
boot as `artifacts/flarium-boot-installed-first.log` and
`artifacts/flarium-boot-installed-second.log`, the combined log is
`artifacts/flarium-boot-installed.log`, the installer output is
`artifacts/flarium-boot-installed-install.log`, and the real screendumps are
`artifacts/flarium-boot-installed-first.png` and
`artifacts/flarium-boot-installed-second.png`. A non-default profile gets its
own names, such as `artifacts/flarium-boot-installed-light-first.log` and
`artifacts/flarium-boot-installed-light-first.png`. Failures print one clear
line: `NO BOOT:` when the installed disk never reaches the session or the guest
serial shell, `WRONG PROFILE:` when the guest starts with another hostname or desktop
profile or the profile fell back to another session, `NO SESSION:` when the
session body did not start or did not draw its dashboard or panel on the real
screen, and `LOST STATE:` when the marker written in the first boot is gone in
the second. A broken target such as `bootloader: none` fails with `NO BOOT:`.

The full image ships the Minimal TUI body and tools (`desktop-tui`, `tmux`,
`micro`, `htop`, `mc`, `curl`, `git`) and the Light Xfce body, panel and tools
(`desktop-xfce`, `xfce4`, `xfce4-terminal`, `xfce4-whiskermenu-plugin`) in the
base rootfs, so a Minimal or Light install boots the desktop its
`DESKTOP_PROFILE` names without a network. If a profile's session files are
missing, `flarium-session` prints the real session in the header and a
`(wanted ..., running plasma)` fallback line, and `flarium-setup` records
`full` when its chosen profile cannot be installed.

The UEFI boot needs `qemu-system-x86_64` and the OVMF firmware, so run
`./scripts/setup-host.sh` and `./scripts/setup-disk-tools.sh` first. The BIOS
boot needs only QEMU and its own SeaBIOS. CI cannot run either: the job has no
image and no emulator.

### Each desktop profile

`--profile` boots one of the five desktops and passes only on that desktop's
own report from the guest:

```sh
./flarium smoke --profile full        # the default, Plasma
./flarium smoke --profile light       # Xfce
./flarium smoke --profile minimal     # the text desktop
./flarium smoke --profile mobile      # Plasma Mobile
./flarium smoke --profile landscape   # Plasma, landscape layout
```

The profile is not put into the image, and no kernel command line is passed
from QEMU. For every profile the run uses the real boot menu: it waits for the
serial menu, opens `Desktop profile for this boot`, checks that the profile's
entry name is shown, moves to it with the emulated keyboard and presses Enter.
It then answers the setup wizard's `Desktop profile` question with the same
profile, on the emulated keyboard, so the installed session matches the entry
that booted. The image, GRUB entries and default entry are the same for every
run.

| Profile | What the guest must report and the check must see |
| --- | --- |
| full | `session: x11 on Xorg`, `profile: full -> plasma session`, `kwin + plasmashell started`; a drawn screen; a konsole window that takes the typed keys |
| light | `session: x11 on Xorg`, `profile: light -> xfce session`, `session: light profile, Xfce body`, `Xfce session: DISPLAY=`; `xfwm4` and `xfce4-panel` running; a drawn Xfce desktop 1280x800 |
| minimal | `profile: minimal -> tui session`, `session: minimal TUI desktop (flarium-tui), no X`; the log says the minimal profile was chosen and no X server started; a drawn console text screen |
| mobile | `profile: mobile -> mobile session`, `session: mobile profile, Plasma Mobile (Wayland)`, `Plasma Mobile session: startplasmamobile (Wayland)`, `session: plasmashell running with the mobile shell (org.kde.plasma.mobileshell)`; a drawn mobile shell on a portrait 720x1280 framebuffer |
| landscape | `screen: 1280x720 (landscape)`, `session: x11 on Xorg`, `kwin + plasmashell started`; a drawn screen on a landscape 1280x800 framebuffer (the guest reports 1280x720); the typed keys |

The files are named per profile, so one run does not overwrite another, and
every desktop profile saves its own console log, screenshot and audio proof.
Full keeps the names the rest of this file and `flarium report` use:

| Run | Console log | Screenshot | Audio proof |
| --- | --- | --- | --- |
| `--profile full` | `artifacts/flarium-smoke.log` | `artifacts/flarium-smoke.png` | `artifacts/flarium-smoke-audio.log` |
| `--profile light` | `artifacts/flarium-smoke-light.log` | `artifacts/flarium-smoke-light.png` | `artifacts/flarium-smoke-light-audio.log` |
| `--profile minimal` | `artifacts/flarium-smoke-minimal.log` | `artifacts/flarium-smoke-minimal.png` | `artifacts/flarium-smoke-minimal-audio.log` |
| `--profile mobile` | `artifacts/flarium-smoke-mobile.log` | `artifacts/flarium-smoke-mobile.png` | `artifacts/flarium-smoke-mobile-audio.log` |
| `--profile landscape` | `artifacts/flarium-smoke-landscape.log` | `artifacts/flarium-smoke-landscape.png` | `artifacts/flarium-smoke-landscape-audio.log` |

The `audio` check runs for every desktop profile, including Minimal; the
`installer` ISO profile does not have a session or an audio server and has no
audio proof. The audio server is PipeWire, chosen because `pipewire` and
`wireplumber` already come in with Plasma: adding `pipewire-pulse`,
`pipewire-alsa` and `alsa-utils` gives KDE, PulseAudio clients and ALSA clients
one stack without a second daemon or a large extra footprint.

With `--bios` the name gets `-bios` before the extension, as it does today:
`artifacts/flarium-smoke-light-bios.log`.

An unknown name stops before any boot, with one line that lists the five:
`smoke: unknown profile 'gaming': use one of full, light, minimal, mobile,
landscape`.

## flarium report

One command writes one bug-report bundle from the machine it runs on:

```sh
./flarium report            # folder ./flarium-report-2026-12-11-343d3aa
./flarium report --tar      # one file, flarium-report-2026-12-11-343d3aa.tar.gz
./flarium report --serial   # also add the tail of this machine's boot log
./flarium report --serial /var/log/Xorg.0.log   # or the file you name
```

Run it inside the booted Flarium system, not on the build host: the bundle then
names the machine and the build that failed. The command is installed in the
image as `/usr/local/bin/flarium`, so the name is the same on both sides.

It writes a folder `flarium-report-<date>-<commit>` with these files, all read
when the command runs:

| File | Where the value comes from |
| --- | --- |
| `version.txt` | `flarium version`: name, version, commit, branch, date |
| `uname.txt` | `uname -a` |
| `os-release.txt` | `/etc/os-release` |
| `packages.txt` | the versions of `plasma-desktop`, `plasma-workspace`, `kwin` and `qt6-qtbase` from `/var/lib/aircake/db.json`, the AirCake package database (the old `/lib/apk/db/installed` is read only on pre-AirBase images); `qmake6 -query QT_VERSION` when that command exists |
| `dmesg.txt` | the boot messages of this boot, the kernel ring buffer: `/var/log/flarium-dmesg.log`, written by `flarium-session` at boot and readable by every user, or `dmesg` when that file is absent (the kernel may refuse `dmesg` to a user without CAP_SYSLOG) |
| `init.txt` | `systemctl --failed` when systemd is running, `rc-status` when OpenRC is, and "BusyBox init" for the Flarium image itself |
| `session-log.txt` | the last 200 lines of each Plasma or session log that exists under `/var/log` and `/root` |
| `setup.txt` | the setup log: `/var/log/flarium-setup.log` (the record of how this machine was set up or installed), or `/tmp/flarium-setup.log` when that was the fallback; when neither exists the file says so in one plain line |
| `system.txt` | which desktop this machine runs and what its last update did: the `desktop profile` from the `DESKTOP_PROFILE=` line in `/etc/flarium/setup.conf` (or a plain line when it is not set, or when the file does not exist), the `desktop session` that `flarium-session --profile-session` gives for it, the `desktop mode` from `flarium-mode --current`, the whole `flarium version` block, and the output of `flarium-update status`; each value carries a `read from:` line naming the file or command it came from, and a machine without the session helper or the updater gets one plain line saying so |
| `graphics.txt` | the display side of the machine: every connector under `/sys/class/drm` (`card0-DP-1`, `card0-HDMI-A-1`, ...) with its `status`, whether it is `enabled`, and the modes it offers; each card's driver name and version from `/sys/class/drm/card*/device/driver` and that module's `version`; the graphics lines of this boot's messages; and the VGA, 3D and Display controllers from `lspci`, which is used only when it is installed; a machine with no `/sys/class/drm` gets one line saying the kernel exposed no DRM device |
| `serial-tail.txt` | the last 200 lines of a serial log: the file from `--serial PATH`, or else the first readable one of `/var/log/flarium-session.log` (the log the image writes), `artifacts/flarium-smoke.log`, `artifacts/flarium-smoke-bios.log`, `/var/log/flarium-serial.log` and `/var/log/kde-serial.log`; the file read and its size are written in it |
| `disk.txt` | how full the root filesystem is: the `df -Pk /` line with the real size, used and free space, then the line `/usr/local/bin/flarium-spacecheck` prints, and its plain warning line when `/` is more than 90% full or has less than 500 MB free; when `df` is not installed the file says so in one line |
| `README.txt` | the header: date, host, build, the init it found, and the file list |

Nothing is made up. A value that cannot be read on that machine says so in
plain words, both in its own file and in the header. The Flarium image runs
BusyBox init: `/sbin/init` is a link to `/bin/busybox`, no service manager
runs, and `flarium-session` starts dbus and elogind. `init.txt` says "BusyBox
init" there, and holds `systemctl --failed` on a machine with systemd.
`serial-tail.txt` names the file it read and its byte and line count, and says
in one plain line when the machine has no serial log. The image keeps its boot
log in `/var/log/flarium-session.log`, so `--serial` with no path finds it.
`dmesg.txt` holds the ring buffer the image saved at boot
(`/var/log/flarium-dmesg.log`), so an ordinary user gets the real boot lines;
`dmesg` itself is still refused to that user and `kernel.dmesg_restrict` is not
widened for everyone.
`/etc/flarium-build`, written by `scripts/build-info.sh`, is where the guest
reads the commit and date from: it has no `VERSION` file and no git.

The command prints the absolute path it wrote and the total size in bytes. With
`--tar` it writes one `.tar.gz` instead of the folder, and prints that file.
Exit 0 means the bundle holds the version block and the `uname` output; 1 means
one of them is missing.

## flarium flash

`check-image` reads the image and `smoke` boots it. `flash` writes it to a USB
stick and then checks the copy:

```sh
./flarium flash /dev/sdb           # dist/flarium-disk.img -> /dev/sdb
./flarium flash other.img /dev/sdb # any image file
```

It refuses, and writes nothing, when:

- the device is not removable: `/sys/block/<dev>/removable` is `0`;
- the device or one of its partitions is mounted: it checks `/proc/mounts` for
  `/dev/<dev>` and `/dev/<dev><digits>`;
- the device is smaller than the image. Both sizes are printed.

Each refusal names the device, says nothing was written, and exits 1. `--force`
allows one thing only: a device that is not removable, such as a SATA disk.
When it is used, the run prints `WARN` and names the device.

When the checks pass, it prints the image, the device, both sizes and the exact
`dd` command, and then waits for `yes` on standard input. There is no option
that skips that prompt. It writes with
`dd if=<image> of=<device> bs=4M conv=fsync oflag=sync status=progress`, reads
the first `<image size>` bytes back from the device, and compares sha256 with
the image. Exit 0 means the hashes are equal. Exit 1 means they differ (both
are printed), the answer was not `yes`, or a check refused.

`./flarium flash --help` says the same in short form and warns that the target
is erased. Writing to a device needs rights on it, so on a normal account:

```sh
sudo ./flarium flash /dev/sdb
```

## Checks

Every push to `main` runs one GitLab CI job, `check`, from `.gitlab-ci.yml`. It
uses a Debian 12 slim image, pinned by date, and runs `bash scripts/ci-check.sh`.
The job is quick: it installs `shellcheck` and `python3` and then reads the files
in the checkout. It does not unpack the Plasma rootfs and does not download the
pinned kernel or BusyBox. Its installed-disk, login and Secure Boot boot steps
run real QEMU only when the host has the image, QEMU and the other tools they
need; on the CI image, and on any host without those, they print a clear `SKIP`
reason and exit 0.

What it checks:

- `shellcheck` on the host shell scripts: `flarium`, `build.sh`,
  `detect-arch.sh` and `scripts/*.sh`;
- `bash -n` on those same files, plus `sh -n flarium`, as the cheap syntax check;
- `python3 -m py_compile` on every Python file the tree ships, found by a glob
  rather than a hand-written list: `scripts/*.py`, `aircake.py`, and any other
  `*.py` whose first line asks for `python3`. A new tool or test is compiled on
  the next run without an edit to the check, and the step prints how many files
  it compiled;
- the test suites run: every `scripts/test-*.py`, one at a time. Each one prints
  its own summary and its exit code. A suite that fails prints the last 15 lines
  of its output, names itself, and fails the job. They are
  `scripts/test-aircake.py` (aircake: package index, download, hashes, install),
  `scripts/test-installer.py` (the install engine: dry run, file target, verify,
  refusals), `scripts/test-aird-installer.py` (`.aird` AirDrivers and the
  installer essentials) and `scripts/test-install-plan.py` (install plan
  generation, and that the planner has no execute path). They use the Python 3
  standard library only, so CI needs no extra package. The one suite CI does not
  run is `scripts/test-motion.py`, because it renders a video and needs Pillow
  and ffmpeg;
- `sources.lock` is parsed as data. Every line must be `<key> <sha256>` with 64
  lowercase hex characters. A bad line fails the job and prints its line number,
  the key and the value it found. Nothing is fetched here, so a wrong pin is
  reported, not downloaded. That the pin matches the real file is still checked
  by `scripts/fetch-sources.sh` when the source is fetched at build time;
- the installed disk check runs when `dist/flarium-disk.img` and QEMU are
  present: `scripts/boot-installed.py` installs with `flarium-install`, boots the
  installed disk twice with no ISO, fails on any profile fallback line, proves
  the real session body with a judged QEMU screendump (TUI dashboard or Xfce
  panel), proves `/usr/local/bin/flarium-tui` on a Minimal disk with `ls -l`,
  and checks hostname, profile and the guest marker after the second boot.
  GitLab's CI job has no image and no emulator, so it prints a clear `SKIP:`
  line there instead of faking a pass. On a host with both, a failure fails
  `ci-check.sh`.
- the login boot check, `scripts/boot-login.py`: it installs a Full (Plasma)
  disk with `flarium-install` using a known user password, boots the installed
  disk in QEMU, sends three wrong passwords and proves `LOGIN REFUSED` with the
  login line in the log and Plasma not started, then sends the right password
  and proves the session starts as that user (`id -un` in the guest log) and
  Plasma comes up. A second installed disk has the user password locked: the
  guest must print `no password set, starting the desktop` and still bring up
  the desktop. One real serial log per case is saved as
  `artifacts/flarium-boot-login-password.log` and
  `artifacts/flarium-boot-login-locked.log`, with screenshots
  `artifacts/flarium-boot-login-prompt.png` and
  `artifacts/flarium-boot-login-desktop.png`. Like the installed-disk check, it
  prints a clear `SKIP:` line on a host with no image or no QEMU.
- the Waydroid boot check, `scripts/boot-waydroid.py`: it boots an installed
  Mobile disk (or installs one with `flarium-install`), runs
  `flarium-waydroid check`/`install`/`init`/`start`, waits for Android's own
  `Android with user 0 is ready`, launches Android Settings, and proves the
  window through Android's `dumpsys window` and KWin's window list (class
  `waydroid.com.android.settings`, active). Logs are saved as
  `artifacts/flarium-waydroid.log`, `artifacts/flarium-waydroid-android.txt`
  and `artifacts/flarium-waydroid-kwin.txt`; `--cache DIR` serves cached
  official zips over a local HTTP mirror for offline init. Details and the
  known KWin-under-cage framebuffer limit are in `docs/waydroid.md`.
- the Secure Boot boot check, `scripts/boot-secureboot.py`: it makes a
  throwaway MOK keypair in a temp dir, builds a signed image with
  `scripts/disk-image.sh`, enrolls the MOK cert in OVMF's `db` and `MokList`
  (`SecureBootEnable ON`) and boots it in QEMU with `OVMF_CODE_4M.secboot.fd`.
  The signed boot passes only when the serial log shows the Flybuc GRUB menu,
  the guest's kernel `6.12.121-flarium-ember`, `SecureBoot enabled (efivars
  SecureBoot=1)` and `Shim: MokListRT efivar present`. Two more boots must be
  refused: the same image with the kernel signed by a different throwaway key
  must print `BAD SIGNATURE` (GRUB's `error: bad shim signature.`), and the
  unsigned image with enforcement on must print `NO BOOT` with OVMF's own
  refusal text (`Access Denied`, `No bootable option or device was found`).
  One real serial log per case is saved as
  `artifacts/flarium-secureboot-signed.log`,
  `artifacts/flarium-secureboot-bad-signature.log` and
  `artifacts/flarium-secureboot-unsigned.log`. With `--skip-if-missing`, which
  is how `scripts/ci-check.sh` calls it, a host without OVMF Secure Boot
  firmware, `sbsign`/`sbverify`, the distro shim, `virt-fw-vars`, `debugfs`,
  `mcopy` or a prepared rootfs prints a `SKIP` line naming what is missing and
  exits 0.

Any finding exits non-zero, so the job fails and the push is marked red. There
is no `allow_failure` and no `|| true` in the pipeline. The Secure Boot boot
step is skipped, not failed, on a host that cannot run it: the skip reason is
printed on the job log.

Run the same checks by hand:

```sh
bash scripts/ci-check.sh          # all eight checks, exactly what CI runs

shellcheck scripts/*.sh flarium build.sh detect-arch.sh
bash -n scripts/*.sh flarium
python3 -m py_compile aircake.py scripts/*.py
python3 scripts/test-aircake.py
python3 scripts/test-installer.py
python3 scripts/test-aird-installer.py
python3 scripts/test-install-plan.py
python3 scripts/boot-login.py
python3 scripts/boot-secureboot.py --skip-if-missing
```

The first group needs `shellcheck` on the host (`apt-get install shellcheck`,
`pacman -S shellcheck`, `brew install shellcheck`). The file pin check is a few
lines of Python inside `scripts/ci-check.sh`; run the script to use it.

The Secure Boot boot check runs real QEMU boots when the host has OVMF Secure
Boot firmware, `sbsign`/`sbverify`, the distro `shimx64.efi`/`mmx64.efi`,
`virt-fw-vars`, `mtools`, `debugfs` and a rootfs with EmberKen installed
(`scripts/setup-host.sh`, `scripts/setup-disk-tools.sh`, `sbsigntool`,
`shim-signed`, `python3-virt-firmware`, `mtools` and `e2fsprogs` supply them).
Without those it prints `SKIP` and exits 0 with `--skip-if-missing`; run it
without that flag to make missing prerequisites an error.

A built image is checked on its own, because CI has no image to read: run
`./flarium check-image [path]` on `dist/flarium-disk.img` before writing it to a
stick. It reads the file as data and prints one `PASS` or `FAIL` line per thing
that has to be right (GPT checksums, the three partitions, GRUB for BIOS and
UEFI, the EFI loader, the kernel and initramfs on the ext4 root, the label, the
initramfs marker, and the `flarium` command with its `report` subcommand). A red
`FAIL` names the value it found, and the command exits 1: that image will not
boot, so rebuild it with `./flarium image`.

### GitHub Actions builds the image

GitLab is the source of truth; GitHub (`OpenFiddles/FlairiumOS`) is a push
mirror. `.github/workflows/build-image.yml` runs on the mirror: every push to
`main` runs the checks above plus the AirCake test suite, then builds the
full disk image (Plasma rootfs, EmberKen kernel, GRUB
for BIOS + UEFI), verifies it with `./flarium check-image`, and uploads
a plain hybrid `flariumos-<version>-ember-<sha>.iso` (El Torito
BIOS+UEFI, GPT ESP + ext4 root; no decompression -- burn it, boot it as
a VM CD, or dd it to USB) and `SHA256SUMS` as a workflow artifact (kept 14
days). Start one by hand from the GitHub repo's **Actions** tab ("Build
FlariumOS image" → "Run workflow"). Pushing a tag like `v0.1.0` also
publishes the image, ISO and checksums as GitHub Release assets. The mirror lags GitLab
by a few minutes, so a fresh push appears on GitHub shortly after.

## Build and boot the base image

```sh
./scripts/setup-host.sh          # QEMU, noVNC, websockify
./detect-arch.sh                 # writes .build/target.env
./scripts/fetch-sources.sh       # BusyBox and the EmberKen kernel, checksums checked
./build.sh                       # writes dist/flarium-0.1-amd64-initrd.gz
./scripts/boot.sh                # headless boot, prints PASS or FAIL
./scripts/preview.sh             # boot again, noVNC on port 3000
```

## Build and boot the KDE edition

```sh
./scripts/setup-host.sh
./scripts/kde-rootfs.sh base       # AirBase (AirLibc/Rust, no Alpine) -> base/kde-rootfs
./scripts/kde-rootfs.sh packages   # Plasma 6, Plymouth, python3, Xvfb, x11vnc via Rust AirCake (takes a while)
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

`kde-boot.sh` copies `rootfs-kde/flarium-login`, `rootfs-kde/flarium-session`
and `rootfs-kde/flarium-x11` into the rootfs, installs the Flarium Plymouth
theme with `scripts/plymouth-theme.sh`, installs `rootfs-kde/plymouthd.conf` as
`/etc/plymouth/plymouthd.conf`, and starts the session on tty1. The KDE desktop
and mobile layers (`flarium-kde-desktop`, `flarium-kde-mobile`) are already
installed with the theme, motion and about packages by `scripts/kde-rootfs.sh`
through Rust AirCake; `kde-packages.sh` is only a legacy fallback when they are
absent. `flarium-x11` applies the Flarium colour scheme and
`/usr/local/bin/flarium-desktop` applies the wallpaper and Plasma theme.

To change the system scripts, edit `rootfs-kde/` and run `kde-boot.sh vnc` again.
The KDE desktop, look and apps are changed in `OpenFiddles/Flairium-KDE`.

## Boot on real hardware (USB stick)

`dist/flarium-disk.img` is one raw disk image for a normal x86_64 PC. It holds
GRUB for both firmware types, the kernel, the initramfs and the same Plasma
rootfs the KDE edition uses, inside a GPT disk with an ext4 root partition.
QEMU and VNC are not used on this path.

Requirements:

- x86_64 PC with 2 GB RAM or more
- a USB stick of 4 GB or more, or a SATA disk
- BIOS or UEFI firmware
- on the build host: `e2fsprogs` (`mke2fs`, `e2fsck`) and python3. GRUB and the
  FAT tools are unpacked into `./toolchain/disk` by
  `scripts/setup-disk-tools.sh`, which `flarium image` runs when they are missing.

Build it:

```sh
./scripts/kde-rootfs.sh base packages   # once: the Plasma rootfs, 3.2 GiB
./flarium image                         # -> dist/flarium-disk.img, about 4 min
./flarium check-image                   # reads it back: can it boot?
```

The image is a GPT disk with three partitions:

| # | Name | Size | What is in it |
| --- | --- | --- | --- |
| 1 | BIOS boot | 1 MiB | GRUB `core.img`, for a machine that boots in BIOS mode |
| 2 | EFI system | 64 MiB | FAT32, `/EFI/BOOT/BOOTX64.EFI`, for UEFI |
| 3 | flarium | rest | ext4, LABEL=flarium: rootfs, `/boot/vmlinuz-ember`, initramfs, `/boot/grub/grub.cfg` |

Both bootloaders are built with `grub-mkimage` (targets `i386-pc` and
`x86_64-efi`) and both read the same `grub.cfg`. That file finds the root by
label, so the stick can be `/dev/sda`, `/dev/sdb` or an NVMe disk without
changes. The initramfs is small: BusyBox, the ext4 driver and the disk drivers
(virtio, AHCI, SATA, USB storage, NVMe). The root filesystem is the real Plasma
rootfs; nothing is simulated.

Write it to a USB stick:

> **Warning:** the write covers the whole device. Every file on the stick is
> lost, and the wrong device name can destroy your system disk. Run `lsblk`
> first and check the size and the model. `/dev/sdX` below is the stick, not
> your disk.

```sh
lsblk                                   # find the stick, e.g. /dev/sdb
sudo ./flarium flash /dev/sdb           # writes, then reads back and compares
```

`flarium flash` refuses a fixed disk, a mounted device and a device that is too
small, prints the command and the sizes, and waits for `yes`. After the write it
reads the image back from the stick and compares sha256, so a write that went
wrong is reported. The command it runs is the same `dd` a hand-typed flash uses:

```sh
sudo dd if=dist/flarium-disk.img of=/dev/sdX bs=4M conv=fsync oflag=sync status=progress
sync
```

Boot it:

- **UEFI:** open the firmware boot menu (usually F12, F11 or Esc at power on)
  and pick the stick. The image uses the removable-media path
  `/EFI/BOOT/BOOTX64.EFI`, so no boot entry has to be added.
- **BIOS:** set the stick as the first boot device, or open the boot menu.

What you see on first boot:

1. The boot menu: the Flarium wallpaper with three entries, `Start FlariumOS`,
   `FlariumOS (landscape desktop)` and `FlariumOS safe mode`, and a five-second
   countdown. See [Boot selection screen](#boot-selection-screen).
2. The Plymouth splash: the Flarium wallpaper, the word `Flarium` in the ember
   colour and the line `Starting FlariumOS`, with the wordmark pulsing slowly.
3. The first-boot setup on the console: language, keyboard layout, time zone,
   host name, user name and password, root password. See
   [First boot: setup](#first-boot-setup).
4. The console login (`flarium-login`): type the user password you set in setup.
   Three wrong passwords print `LOGIN REFUSED` and return to the prompt without
   starting the desktop; the right password starts the session as that user. If
   you left the password empty, the console prints
   `no password set, starting the desktop` once and goes on to the desktop.
5. The Plasma desktop with the Flarium theme from the Flairium-KDE packages: the
   Flarium wallpaper, colour scheme, Plasma theme, ember look-and-feel, panel
   layout and `flarium-motion` KWin effect. The session applies the colour
   scheme and `/usr/local/bin/flarium-desktop` applies the wallpaper and Plasma
   theme, so the guest log shows `look:   ...` lines. The session asks for
   portrait; a panel that cannot rotate stays landscape. The second boot menu
   entry asks for landscape explicitly.
6. Nothing asks for a network. Booting needs no network at all.

On every later boot the setup is skipped and `flarium-login` asks for that user's
password before `flarium-session` starts the desktop (or prints `no password set,
starting the desktop` once when the password is locked).

The desktop runs on Xorg with the machine's own DRM device (`/dev/dri/card0`),
not on Xvfb, so it uses the real graphics driver.

The image also starts a login on the first serial port (ttyS0, 115200 baud), so
a machine with no working display can still be reached with a null-modem cable.
The first-boot wizard and the boot log already write to that port.

### What was and was not checked

No physical PC and no USB stick exist in this build environment, so **a boot on
bare metal was not done and is not claimed here.** What was checked instead, on
the real image file:

- the image builds with `./flarium image` (run on this checkout, not on a
  hand-made image);
- the image passes `./flarium check-image`: GPT checksums, all three partitions,
  both GRUB loaders, the EFI loader, the kernel and initramfs, the `flarium`
  label, the `quiet splash` boot line with `gfxpayload=keep`, Plymouth and its
  theme on the root, the themed boot menu (theme file, background PNG and the
  safe mode entry), the setup wizard and its inittab line, the `flarium`
  command with `report`, and the `/etc/flarium-disk` marker are read back from
  the file;
- `./flarium smoke` boots that same image with UEFI, types the answers to the
  first-boot setup on the guest console, and sees the guest reach Plymouth,
  Xorg, `kwin_x11` and `plasmashell` as the user it created, with a screenshot
  of the desktop saved;
- the same run proves the desktop takes typing: it clicks Plasma's launcher
  with the emulated mouse, opens a konsole window, types a known string on the
  emulated keyboard and reads it back out of the guest on the serial port.
  `artifacts/flarium-smoke.log` is that boot's console: `KBBEGIN`, then the
  typed `flarium keyboard ok`, then `KBDONE`. The guest answered
  `PASS  keyboard` and the run ended `7 checks passed, 0 failed`. This is what
  the desktop did not do before: nothing started udev in the image, so Xorg
  found no keyboard at all; the session now starts eudev before it starts
  Xorg;
- the boot menu was photographed from the guest framebuffer during that boot:
  the wallpaper, the title and the three entries, on the firmware's 800x600
  mode;
- the ext4 root passes `e2fsck -fn` and its label is `flarium`;
- the GPT is read back from the image: three partitions, correct types, valid
  header and entry checksums;
- both GRUB images build from the installed GRUB: `i386-pc` `core.img`
  (182 188 bytes, in the 1 MiB BIOS boot partition) and `x86_64-efi`
  `BOOTX64.EFI` (PE32+ x86-64, 843 776 bytes, on the FAT ESP), both reading the
  same `grub.cfg`;
- QEMU with OVMF (UEFI) boots this image file and the boot was watched frame by
  frame: the GRUB menu, the Plymouth splash, then the Plasma desktop, with
  `/dev/vda3` mounted as ext4 from the initramfs and Xorg on the real DRM
  device. See `artifacts/flarium-hardware-boot.png` (an earlier running desktop,
  scaled from 1280x800 to 320x200) and `artifacts/flarium-disk-build.log` (a
  real build);
- `./flarium smoke --bios` boots that same image file with SeaBIOS on a plain
  PC machine, with an IDE disk and no OVMF firmware: the guest reaches the same
  boot menu, the setup, Plymouth, Xorg on the DRM device and Plasma, and
  `artifacts/flarium-smoke-bios.png` is the desktop it paints.
  `artifacts/flarium-smoke-bios.log` is that boot's console. The BIOS boot
  paints its first frame later than the UEFI one, so the check keeps taking
  frames until the screen is drawn.
- no physical PC and no stick were used for the BIOS path either: the proof is
  a real SeaBIOS boot of the real image in QEMU, not a machine with a legacy
  BIOS.

If a real machine shows the GRUB menu but no desktop, the first places to look
are the kernel command line (the `landscape` entry) and the graphics driver:
`/var/log/flarium-session.log` inside the rootfs records the session. GRUB also
writes to the first serial port, so a null-modem cable shows the boot from the
menu onwards.

## Boot selection screen

The boot menu is a themed GRUB menu: the Flarium wallpaper as the background,
the title `FlariumOS`, three entries and a five-second countdown. It is drawn
by GRUB on both UEFI and legacy BIOS, from the same `/boot/grub/grub.cfg`.

| Entry | What it does |
| --- | --- |
| Start FlariumOS | normal boot |
| FlariumOS (landscape desktop) | the same, with `flarium.orientation=landscape` |
| FlariumOS safe mode | no desktop: a root shell on the console, with the logs and the devices printed |

The background is rendered from the wallpaper SVG at image build time by
`scripts/boot-theme.py`, so the menu and the desktop show the same picture. The
theme is `rootfs-disk/grub-theme/theme.txt`, installed as
`/boot/grub/themes/flarium/theme.txt` with `background.png` beside it.

Why a visible themed menu and not a hidden GRUB with Plymouth doing the work:
the recovery entry would then need a key held during a short window, which is
exactly what a user with a machine that does not boot cannot manage. Why not a
different loader: systemd-boot does not cover the legacy BIOS path, and every
other loader is a new dependency and a new failure mode. GRUB is already built
for both firmware types.

The menu cannot stop a boot. `grub.cfg` loads `gfxmenu` and sets the theme only
when the theme file is on the root and the font loaded; otherwise GRUB keeps its
plain text menu with the same entries. `flarium check-image` reads the theme,
the background and the safe mode entry back out of the image.

`docs/boot-and-setup.md` has the full trade-offs and the list of things that can
be changed (title, colours, positions, entry names, countdown).

## First boot: setup

A new stick boots into `flarium-setup`, a console wizard on tty1, before any
desktop starts. It asks for the things a normal PC needs and writes them:

| Question | Default | Written to |
| --- | --- | --- |
| Language | English | `/etc/locale.conf`, the user's `plasma-localerc` |
| Keyboard layout | `us` | `/etc/conf.d/keymaps`, `/etc/X11/xorg.conf.d/20-flarium-keyboard.conf`, the user's `kxkbrc` |
| Time zone | UTC | `/etc/localtime`, `/etc/timezone` |
| Host name | `flarium` | `/etc/hostname`, `/etc/hosts` |
| User name | `flarium` | `adduser`, groups `wheel audio video input tty dialout` |
| User password | empty = locked | `chpasswd` |
| Root password | empty = locked | `chpasswd` |
| Desktop profile | Full (Plasma) | `DESKTOP_PROFILE` in setup.conf; Light/Minimal install from aircake |

The profile is Full (KDE Plasma, the image default), Light (Xfce, same
apps and defaults), Minimal (text-only TUI desktop, no X) or Mobile (Plasma
Mobile). Full uses `flarium-kde-desktop`, Mobile uses `flarium-kde-mobile` (both
from GitHub `OpenFiddles/Flairium-KDE`); Light and Minimal are `desktop-xfce`
and `desktop-tui` in the Bitbucket `openfiddles/flairium-packages` source. Setup
downloads the chosen profile when it is missing and falls back to Plasma if it
cannot. See `docs/setup-profiles.md`.

Switch modes any time after setup with the **Desktop Mode** screen
(`flarium-mode`, app-menu launcher included): the Rust system setup
app, shipped as the `flarium-setup` .airp package (`.airp` is the
package file format, built with `airp init`/`airp make` — see
`docs/airp.md`). Fresh install / factory reset (no
`/etc/flarium/setup.conf`) runs that setup executable when installed,
with the shell wizard as fallback.

The record is `/etc/flarium/setup.conf`; no password is written into it. When it
says `DONE=1`, later boots go straight to `flarium-login` on tty1: it asks for
the setup user's password before `flarium-session` starts the desktop. Three
wrong passwords print `LOGIN REFUSED` and return to the prompt without starting
the desktop; the right password starts the session as the setup user, never as
root when a user account exists. When the setup answer left the password
locked, the console prints `no password set, starting the desktop` once and the
session starts as the user, so nobody is locked out of their machine. An image
whose setup was skipped and has no user account still starts the session as
root. `flarium-login --decide` prints its decision (`prompt`, `no-password` or
`root`) offline, and `flarium-login --verify USER` checks a password read on
stdin. To see the questions again, run `flarium-setup --force`;
`flarium.setup=skip` on the kernel command line skips them for one boot.

The desktop then runs as the user that was created. X stays root because it
opens the DRM device and the virtual terminal; `kwin_x11` and `plasmashell` run
as the setup user, and `/var/log/flarium-session.log` names that user and
records `id -un` from the user's own shell.

It is a console wizard, not a Plasma app, on purpose: a Plasma setup app needs a
compositor, a session bus and a working DRM device before a user exists, which
is the part most likely to fail on a 4 GB stick in an older PC. The console
wizard needs no Qt, no GPU and no network, and it also prints to the serial
port. `docs/boot-and-setup.md` has the full reasoning and the wording that can
be changed.

## Boot splash

The boot shows Plymouth, the same splash program Debian, Fedora and Ubuntu use,
with Flarium's own `flarium` theme: the Flarium wallpaper, the word `Flarium` in
the ember colour, the line `Starting FlariumOS` under it, and a slow pulse of
the wordmark. It is a real theme, not a stock one renamed: Plymouth's `script`
module draws it from files in this repository.

- `rootfs-kde/plymouth-themes/flarium/flarium.plymouth` is the theme key file
  (`ModuleName=script`) and `flarium.script` is what it draws.
- The background is a render of
  the `flarium-kde-theme` package's
  `share/wallpapers/Flarium/contents/images/flarium-wallpaper.svg`, made at
  image build time by `scripts/boot-theme.py`, the same render the GRUB menu
  uses. The script scales it to cover the screen, so the wallpaper's circle
  stays round in portrait and in landscape. No rendered picture is committed:
  the SVG is the source, as for the desktop and the menu.
- `scripts/plymouth-theme.sh <rootfs>` installs the theme as
  `/usr/share/plymouth/themes/flarium` and renders the background.
  `scripts/kde-boot.sh` and `scripts/disk-image.sh` both call it, so the QEMU
  boot and the USB image show the same splash.
- `rootfs-kde/plymouthd.conf` is installed as `/etc/plymouth/plymouthd.conf`
  and sets `Theme=flarium`, `ShowDelay=0` and `DeviceTimeout=8`.
- The packages are `plymouth`, `plymouth-drm` and `plymouth-themes`
  (24.004.60), converted to `.airp` and served from the signed OpenFiddles
  index. `scripts/kde-rootfs.sh packages` installs them with Rust AirCake; the
  stock themes stay in the rootfs as a fallback, and nothing points at them.
- The wordmark uses the system font through Plymouth's label plugin
  (`font-dejavu` and `font-noto` are in the image), so the theme adds no font
  file. If the font or the background is missing, the splash still fills the
  screen with the wallpaper's ink colour and the boot goes on.
- `rootfs-disk/init` starts `plymouthd` from the real root with
  `--mode=boot` once the Flarium partition is mounted, so the daemon runs with
  that root's own libraries and needs nothing copied into the initramfs. It
  needs `/proc`, `/sys` and `/dev` in the new root first, so those are moved
  there before it starts.
- GRUB passes `quiet splash` and `gfxpayload=keep` to the kernel, so the mode
  GRUB set is the mode Plymouth draws in and the kernel log stays hidden.
- While Plymouth is up, `rootfs-disk/init` and `rootfs-kde/flarium-session`
  write their progress lines to the serial port and to
  `/var/log/flarium-session.log` only: no Flarium text is painted over the
  splash.
- `flarium-login` releases Plymouth before it draws the console login, and
  `flarium-session` sends `plymouth update --status=Starting Plasma`, then
  `plymouth quit`, right before Xorg starts. Xorg needs the DRM device back, and
  the screen then goes from the login to the Plasma desktop.
- A machine with no DRM or framebuffer device, such as an old BIOS PC with no
  KMS driver, gets no splash: `plymouthd` fails to start, the initramfs says so
  on the serial port, and the boot continues quietly.

## Packages: aircake and the package repositories

Flairium's own packages come from the public GitHub repository
`OpenFiddles/Flairium-KDE`: `flarium-kde-desktop`, `flarium-kde-apps`,
`flarium-kde-theme`, `flarium-kde-motion`, `flarium-kde-about` and
`flarium-kde-mobile`. It has one folder per package under `packages/`, built
`.airp` files under `releases/`, and `index.json` at the root. It is the main
mirror (`index = github:OpenFiddles/Flairium-KDE@main` in `packages.conf`).

The converted Alpine app packages (`plasma-desktop`, `dolphin`, `firefox`, …)
and the Light/Minimal desktop packages stay in the public Bitbucket repository
`openfiddles/flairium-packages`. `aircake-sources.json` installs it as the
enabled `flairium-packages` source (`/etc/aircake/sources.json` in the image),
so AirCake sees both indexes. Both repos are open and free; no token is needed.

A package ships `package.json` metadata (format 2: version, arch, license,
versioned `requires`, conflicts, provides, scope) and a `files/` payload tree
mirroring its install root; aircake never runs package code, verifies the
package tree hash from the index before placing files, resolves dependencies,
and records file ownership in `/var/lib/aircake/db.json`. Every source
`index.json` must carry a detached `index.json.minisig` (minisign, Ed25519),
verified against trusted public keys under `/etc/aircake/trusted-keys/*.pub`
or a `trusted_key=` pin in `/etc/aircake.conf` / per source in `sources.json`;
a missing, bad or untrusted signature is refused and never falls back to an
unsigned index. AirCake installs the default `"scope": "local"` under
`/usr/local` and `"scope": "system"` under `/` (or `$AIRCAKE_ROOT` in a
scratch root), with the same ownership tracking and cleanup. System-scope
packages must have a pinned SHA-256 hash (from the index or the `.airp`
`package.json`); an unsigned system package is refused.

The desktop rootfs now installs Plasma, the apps, Plymouth, Xorg and the
supporting packages with Rust AirCake from the signed indexes, not from `apk`.
The missing packages (`grep`, `sed`, `gawk`, `procps-ng`, `ncurses`,
`alsa-utils`, `pipewire-pulse`, `xvfb`, `x11vnc`, `hwdata`, `udev-init-scripts`
and others) are converted `.airp` files under `packages/local/`; `kde-rootfs.sh`
signs them into a temporary local index on 127.0.0.1 and removes that local
source and key from the rootfs after the install.

A direct install of a converted app package goes through system scope:

```
$ aircake -y install xdg-user-dirs
[AirCake] Fetching xdg-user-dirs 0.18 from https://raw.githubusercontent.com/OpenFiddles/flairium-packages/main/releases/xdg-user-dirs-0.18.airp
[AirCake] Installed xdg-user-dirs 0.18 (...)
```

Its files land under `/usr/bin` and `/usr/share`; unsigned system packages are
refused.

In the guest:

```sh
aircake list                   # every package in enabled sources
aircake search hello           # filter
aircake install hello          # dependencies first, ownership recorded
aircake upgrade                # newer versions
aircake verify                 # re-hash installed files
aircake remove hello           # refused while something requires it
aircake change <url-or-spec>   # point the main mirror elsewhere
aircake source add <spec>      # extra mirror, disabled by default
aircake source enable <name>   # opt in, with a trust warning
aircake keys                   # show trusted index signing keys
```

The desktop rootfs is now built without apk: Rust AirCake installs the system
packages from the signed indexes, with converted `.airp` packages for what the
indexes do not carry. The phased plan, remaining runtime apk paths and decision
points are in [docs/replacing-apk.md](docs/replacing-apk.md). Flarium's own Rust apps
replace the bundled KDE apps the same way — Firefox excepted, it stays;
the replacement map, toolkit reasoning and migration plan are in
[docs/rust-apps.md](docs/rust-apps.md).

`aircake index --root <checkout>` rebuilds `index.json` (format 2, with
per-package tree hashes); in Flairium-KDE set
`AIRCAKE_INDEX=github:OpenFiddles/Flairium-KDE@main`. Add `--sign --key
<secret.key>` to write `index.json.minisig`; `aircake keygen` makes a throwaway
minisign Ed25519 pair. The full format, sources model and trust model are in
[docs/aircake.md](docs/aircake.md); tests are
`python3 scripts/test-aircake.py` (fixtures, no network). Tokens
(`AIRCAKE_BITBUCKET_TOKEN`, `AIRCAKE_TOKEN`) remain supported for private
mirrors, read from the environment only, never written to disk or a log.

## Status

Verified in the KDE guest:

- Base image boots and the self-test passes.
- KDE edition boots to Plasma 6, portrait 720x1280, noVNC on port 3000.
- The boot splash is the Flarium theme, not the stock `spinner` one: both
  build paths install it and point `plymouthd.conf` at it. The progress lines of
  the initramfs and the session appear on the serial port only while the splash
  is up. A boot with this theme was not watched yet (see below), so the frame by
  frame proof above is still the one of the earlier `spinner` boot.
- `aircake` list/search/install work against the public package repositories
  (`github:OpenFiddles/Flairium-KDE` plus the enabled Bitbucket converted-app
  source) with no token; v2 (metadata, ownership DB, sources) is covered by
  `scripts/test-aircake.py`. The full image installs the Flairium-KDE desktop,
  theme, motion, about and mobile packages at build time; `flarium-kde-apps` is
  reported as not installed because the converted-app index lacks `hwdata`
  (AirCake system-scope install is implemented, with the pinned-hash refusal
  of unsigned system packages).
- A full image built from `main` with the Flairium-KDE packages boots to the
  Plasma desktop with the Flarium theme. The build installed
  `flarium-kde-desktop 2.0.0`, `flarium-kde-mobile 2.0.0`,
  `flarium-kde-theme 2.0.0`, `flarium-kde-motion 1.1.0` and
  `flarium-kde-about 1.0.0` from `github:OpenFiddles/Flairium-KDE`; reading
  `/var/lib/aircake/db.json` from the image lists all five. `./flarium smoke`
  booted that image with UEFI and passed 13 checks, 0 failed, including the
  three new Flairium look markers; the guest log shows
  `look:   wallpaper /usr/local/share/wallpapers/Flarium/contents/images/flarium-wallpaper.svg`,
  `look:   colour scheme Flarium` and `look:   Plasma theme Flarium`. The
  build and boot proof is `artifacts/flarium-kde-packages.log`, the boot
  transcript is `artifacts/flarium-smoke.log` and the screenshot is
  `artifacts/flarium-kde-desktop.png`.
- The hardware disk image builds and boots in QEMU with UEFI to the Plasma
  desktop, and the `./flarium smoke` desktop checks pass. `./flarium smoke
  --bios` boots the same file with SeaBIOS and passes too. The separate
  installed-disk follow-up currently fails on its minimal-profile `setup.conf`
  check, unrelated to the Flairium-KDE packages. A boot on bare metal is not
  verified (see the section above).
- The `audio` check passes on real UEFI boots of the image for every desktop
  profile: Full, Light, Minimal, Mobile and Landscape, plus a BIOS Full boot.
  The guest sees `0 [Intel]: HDA-Intel - HDA Intel` with `Generic Analog`
  playback, PipeWire, WirePlumber and `pipewire-pulse` run as `flarium` (uid
  1000), and `speaker-test -D default` and `paplay` both exit 0. The transcripts
  are `artifacts/flarium-smoke-audio.log`,
  `artifacts/flarium-smoke-{light,minimal,mobile,landscape}-audio.log` and
  `artifacts/flarium-smoke-bios-audio.log`; the matching serial logs hold the
  same `AUDIOBEGIN`..`AUDIOEND` blocks.
- A person can type into the desktop in that boot: `./flarium smoke` clicks
  Plasma's launcher, opens a konsole window, types `flarium keyboard ok` with
  the QEMU monitor's `sendkey` (emulated PS/2 keys, through Xorg and libinput)
  and the guest prints that file back on the serial port. The transcript is
  `artifacts/flarium-smoke.log`.
- `./flarium check-image` reads the image back from disk and confirms every part
  of it; a copy with the GPT signature zeroed fails with exit 1.
- `./flarium report` runs inside the booted image, from the installed
  `/usr/local/bin/flarium`, and writes a bundle with real guest values. See the
  section above for what the files hold.
- `./flarium report` writes `graphics.txt` in a real UEFI boot of the disk
  image: `card0: driver bochs-drm, its module has no version file`,
  `card0-Virtual-1: status connected, enabled enabled, modes 1280x800 ...`, the
  ten `[drm]` and `bochs-drm` lines of that boot, and the plain line that
  `lspci` is not installed. The transcript is
  `artifacts/graphics-console.log`.
- `flarium-session` writes how full `/` is into the session log on every boot,
  from `df`, and warns there when it is nearly full. In a real UEFI boot of the
  disk image the log had `disk: / size 3.5 GB, used 3.0 GB, free 433.5 MB, 87%
  used` and `disk: WARNING: the filesystem at / is nearly full: 433.5 MB free of
  3.5 GB, 87% used`. `flarium report` in that boot wrote `disk.txt` with
  `/dev/vda3 3471528 3062576 392568 89% /` and the same check line. A real 20 MB
  filesystem filled to 95% printed
  `disk: WARNING: the filesystem at /tmp/fsx is nearly full: 1.0 MB free of 20.5
  MB, 95% used`. The transcripts are `artifacts/disk-console.log` and
  `artifacts/disk-nearly-full.log`.
- `./flarium report --serial` with no path finds the image's own boot log,
  `/var/log/flarium-session.log`, in a real UEFI boot, and `serial-tail.txt`
  names that file and its size.
- `./flarium report` run as the wizard's user writes real boot lines into
  `dmesg.txt`, from `/var/log/flarium-dmesg.log`; `dmesg` itself is still
  refused to that user.
- The cache carries a setuid `/bin/busybox` (mode 4755), so `/bin/su` works: a
  user made by the first-boot wizard logs in on the serial console, runs `su -`,
  and gets a root shell (`uid=0(root)`). The transcript is
  `artifacts/su-console.log`.

Not verified yet: a boot on bare metal, a full-image boot with the graphical
VNC scanout in the new Alpine-free build path, and the cage installer's `qml`
runner. The Alpine-free rootfs was built with `scripts/kde-rootfs.sh base
packages` (601 AirCake packages, 2.3 GB, `alpine: 0 files`) and booted in QEMU
with EmberKen `6.12.121-flarium-ember`; the session came up on Xvfb with
`kwin_x11` and `plasmashell` running (see the issue #54 notes). The full image
was built and booted earlier with Plymouth `theme flarium` and the Plasma
desktop with the Flarium theme (see the proof above), but no screenshot of the
splash frame itself was kept. The Alpine-free rootfs installs Plasma and the
KDE apps through Rust AirCake from the signed indexes; `packages/local/`
supplies 34 missing or normalized converted packages (including `hwdata`,
`libkf6breezeicons` and `libllvm20`). The `qml` runner for the cage installer
is not yet part of the `packages/local/` set — the old path extracted it from
an Alpine package, and `qt6-qtdeclarative-dev` (the package that carries it)
exceeds AirCake's safe-unpack limit (1329 files, 568 MB). The Breeze icon theme is now shipped locally as
context packages plus the `breeze-icons` meta package (issue #66), with the
empty directories kept by small markers so its symlinks resolve. The
LLVM/clang/QtWebEngine developer libraries are over the limit, so only the
runtime libraries the desktop links (`libKF6BreezeIcons.so.6`,
`libLLVM.so.20.1`) are packaged locally.
