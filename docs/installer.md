# Installer: cage single-window wizard + large payloads

Alyshia's direction (2026-12-12): KDE Plasma is not the base image.
The small default desktop required for setup is **cage** — first boot
or live CD opens a single setup window, nothing else, no background,
no panel. Desktop and runtimes are installed by the wizard, and large
setup **downloads everything** (Alyshia, 2026-12-12): the default small
plain ISO is cage installer + EmberKen only, no Plasma/Firefox baked;
setup installs the chosen desktop+apps and payloads/runtimes during install.
Network required. `--full` is the secondary baked variant. The small rootfs is
AirBase (AirLibc/Rust, no Alpine), and the desktop packages come from signed
AirCake indexes. Profile scripts, updates, Waydroid and Wine use AirCake only
(issue #55); there is no `apk` call. The installer's package source field is
an AirCake index spec, default `github:OpenFiddles/Flairium-KDE@main`, written
to `/etc/aircake.conf` (`index = ...`) and `MIRROR=` in `/etc/flarium/setup.conf`,
not to `/etc/apk/repositories`.

Status: **engine installs the bootloader and boots installed disks** — real QEMU UEFI (OVMF) and BIOS/CSM (SeaBIOS) installs from the release ISO boot their target disks with the CD detached. `flarium-install` writes Flybuc/GRUB into the MBR and BIOS boot partition and writes `/EFI/BOOT/BOOTX64.EFI` + `/EFI/FLYBUC/FLYBUC.EFI` onto the FAT32 ESP, plus a UEFI NVRAM entry when efivarfs is available; the target `/boot/grub/grub.cfg` boots the installed `/boot/vmlinuz-ember` and `/boot/flarium-initramfs.gz` with `LABEL=flarium`.
Issue #39 adds `scripts/boot-installed.py`: it installs with `flarium-install` from the built image's rootfs using a known `choices.json` (`minimal`, `emberbox`, `alyshia`) or `--profile`, boots the installed disk twice with no ISO, proves the guest's hostname and profile from its serial log, fails on any profile fallback line, proves the real session body started, takes and judges a real QEMU screendump of the installed session (the TUI dashboard for Minimal, the desktop plus bottom Xfce panel for Light), proves `/usr/local/bin/flarium-tui` on a Minimal disk with a real `ls -l` in the guest serial shell (ttyS0 root rescue shell from inittab), writes a guest marker, shuts down cleanly, and proves the marker survives the second boot. Its logs for the default Minimal run are `artifacts/flarium-boot-installed-first.log`, `artifacts/flarium-boot-installed-second.log` and the combined `artifacts/flarium-boot-installed.log`, with real screendumps `artifacts/flarium-boot-installed-first.png` and `artifacts/flarium-boot-installed-second.png`; a non-default profile gets its own `artifacts/flarium-boot-installed-<profile>-*` names. Failures print `NO BOOT:`, `WRONG PROFILE:`, `NO SESSION:` or `LOST STATE:`. The fallback rule is strict: a line such as `profile: minimal (wanted tui), running plasma` or `flarium-tui is not installed; falling back to Plasma` fails the run, because the recorded profile is not the session that booted. The full base image ships `flarium-tui` and the TUI tools, and the Xfce body, panel and tools, so Minimal and Light installs boot honestly with no network; if a profile's session files are missing they fall back to a truthful header and `flarium-setup` records `full`. It runs from the normal `smoke` run and from `ci-check.sh` when an image and QEMU are present (CI skips it with a clear line).
Issue #41 adds the console login the installer password is for: `flarium-login` runs before `flarium-session` and asks for the setup user's password before Plasma starts. `scripts/boot-login.py` boots installed disks with a known password and with a locked password, proves `LOGIN REFUSED` for wrong passwords and `NO PASSWORD` still starts the desktop, and saves logs and screenshots in `artifacts/`.
`flarium-install` (Rust `rootfs-kde/flarium-install.rs`, no crates,
`rustc --edition=2021 -O`; Python twin kept as fallback) does real
partition/format/copy/user/config: GPT (1 MiB BIOS + 512 MiB ESP +
ext4 root), staging copy, user/root/hostname/locale/keyboard/timezone/
mirror/network config, payload queue, GRUB cfg. Proven 2026-12-12 on a
2 GiB file target in the chroot (Rust, ESP FAT32) and host (Python),
verified by re-reading GPT + ext4 (`debugfs`): setup.conf, passwd,
payload queue correct. `scripts/test-installer.py` covers dry-run,
install, verify, refusals. Real block-device execution is gated
(`--confirm ERASE:<dev>`, mounted/system disks refuse) and lands with
the small-base boot test; manual partitioning is recorded, guided
executes. Wizard QML renders for real (chroot qmlscene screenshot),
8 sidebar steps with the Debian-installer basics. Small-base package
list: `scripts/small-base-packages.txt`; session entry:
`flarium-installer-session` (seatd -> cage -> wizard, labwc/TUI
fallbacks).

## The window

```
init -> seatd -> cage -- flarium-installer --window
```

Cage (converted `.airp` package from the signed OpenFiddles index; ~50–150 MB
with wlroots/mesa/seatd/fonts) shows one maximized app and nothing else — solid ink behind it, no
switching away. Fallbacks, in order: labwc single-window, then the
existing tty wizard (`flarium-setup`) on tty1, rescue shell on tty2.
The wizard must never be the thing that stops an install.

Solid Ember, sidebar steps (distinct from the desktop apps' looks,
same Ember family). `rootfs-kde/flarium-installer.qml` is the wizard;
`rootfs-kde/flarium-installer` is the launcher
(`--data` prints steps/desktops/runtimes as JSON, `--check` reports
cage/seatd/QML/payloads presence).

## Steps (Alyshia's order, Debian-installer basics included)

0. **Language** — locale, keyboard layout, timezone/clock (UTC hwclock,
   network time). **Network** — wired DHCP, wifi (password straight to
   wpa_supplicant 0600, never in choices/setup files), package mirror.
1. **Prepare to install** — disk prep. List disks, mark the installer
   medium unselectable, run checks (EmberKen present, space, power),
   and say plainly that whole-disk install erases the target
   (512 MB Ember boot partition + one system partition).
   Alongside/dual-boot is later; the screen must not imply it exists.
2. **Copy to disk** — base system only: EmberKen + AirBase (AirLibc/Rust, no
   Alpine) + cage + AirCake/AirP + network. Progress per stage; payloads on the
   medium are verified (below) during the copy, not unpacked.
   The target stays mounted for the remaining steps.
3. **Make it yours** — user initiation. **Autek account: later**
   (shown, disabled, never required to install). Local account is the
   default: username, display name, password — **empty password =
   no password**, with the plain warning that anyone with the machine
   can then sign in. Passwords are never written to a file
   (`chpasswd` on the target, same rule as `docs/boot-and-setup.md`).
   The password set here is what `flarium-login` asks for on the console
   before the installed desktop starts: the right password starts the
   session as that user (never as root when a user account exists), and
   three wrong passwords print `LOGIN REFUSED` and return to the prompt
   without starting the desktop. With the password left empty (locked),
   the console prints `no password set, starting the desktop` once and
   still starts the desktop as that user, so nobody is locked out.
   `flarium-install` writes only the password hash to the target's
   `/etc/shadow`; no password goes into `setup.conf` or a choices file.
4. **Choose your desktop** — Mobile (Plasma Mobile, ~1.0–1.6 GB
   closure), Light (Xfce, ~300–600 MB), Full (Plasma, ~1.2–1.8 GB),
   Minimal (TUI, ~0). Sizes are estimates until AirCake-closure
   measurement replaces them. Default preselect: Mobile on
   touch/small screens, Light on desktop hardware. Installed onto
   the target from payload if bundled, else downloaded; switchable
   later in Setup. Mobile-only is not small — it still pulls KWin +
   plasma-workspace + Qt6; Xfce is the real saving.
5. **Runtimes** — AirPacket `.airp` (native, locked on), Android ART
   (bundled `android-runtime` payload, default on, installs offline,
   registers the `.apk` handler), Windows API (Wine/Proton, real but
   can be slow), macOS apps (Darling study, partial). Honest maturity
   per `docs/runtimes.md`; a runtime failure never blocks finishing.

Finish: write `/etc/flarium/setup.conf` on the target (desktop,
runtimes, username/display name — no passwords), unmount, reboot
into the chosen desktop.

## Large packages: payloads on the medium

Big `.airp` files (android-runtime ~0.8–1.5 GB installed est.,
desktops, windows-runtime) do not belong unpacked in the base image
and do not fit the Bitbucket index repo (1 GB total). They ride on
the installer medium:

```
payloads/
  payloads.json                       manifest, format 1
  android-runtime-0.1.0.airp
  desktop-mobile-1.3.0.airp.part000   chunked when large
  desktop-mobile-1.3.0.airp.part001
```

- **Manifest** (`payloads.json`): per payload `name`, `version`,
  `kind` (`desktop`/`runtime`/`app`), `file`, `size`, `sha256`, and
  optional `chunks[]` (each `file`/`size`/`sha256`) and `url`
  (external-artifact fallback, same hash rule as `docs/aircake.md`).
- **Chunking**: default 1900 MiB — under FAT32's 4 GiB file cap and
  GitHub Releases' 2 GiB asset cap. Chunks reassemble to a temp
  `.airp`; every chunk and the whole file are SHA-256 verified
  before AirCake sees it. Nothing installs unverified.
- **Build side**: `scripts/make-payloads.py OUT_DIR *.airp
  [--kind NAME=KIND] [--url NAME=URL] [--chunk-mib N]` copies/chunks
  and writes the manifest. Image builds include a payloads directory
  when `FLARIUM_PAYLOADS_DIR` points at one (copied to
  `/usr/share/flarium/payloads`); a live medium can instead mount its
  own at `/run/flarium-medium/payloads`.
- **Install side**: `flarium-payloads list|verify|path|install
  [--dir DIR] [--root TARGET]` — search order `--dir`,
  `$FLARIUM_PAYLOADS_DIR`, `/run/flarium-medium/payloads`,
  `/usr/share/flarium/payloads`, `./payloads`. `install` verifies,
  then `aircake -y install` (with `AIRCAKE_ROOT=TARGET` during
  install). The wizard badges each desktop/runtime **ON MEDIUM** vs
  **DOWNLOAD** from this manifest, so the user sees before choosing
  whether a choice needs network.
- **Variants**: `small` image = base + cage + setup, payloads by
  download (<1 GB target); `full` image = base + ART/desktop payloads
  on the medium (multi-GB, honest). Same wizard either way.
- **ART honesty**: bundling the payload is not running APKs. Until a
  bundled hello.apk installs and launches on a real boot, the Android
  card says the runtime is bundled/in progress
  (`docs/android-native.md`, `docs/runtimes.md`).

## What is not done

- Small-base rootfs build itself (package list exists:
  `scripts/small-base-packages.txt`) and its AirCake-closure measurement.
- Manual partition editor; block-device execution in the Rust engine
  (`rootfs-kde/flarium-install.rs`; Python is the live installer).
  Bootloader binaries are staged into the live root by
  `scripts/disk-image.sh` from the same GRUB build the disk image uses.
- Wizard Finish -> engine invocation wiring in the cage session
  (choices JSON contract is done and tested).
- Autek sign-in (later, by design), alongside-install, encryption.
- Boot test of cage wizard on real hardware / QEMU with DRM.

## Windows-style essentials (Alyshia, 2026-12-12 night)

Approved plan: hardware check + accessibility on screen one,
language/keyboard, friendly license, install type (keep-my-files /
alongside / clean), partitioning (EFI + system + recovery,
BitLocker warning, encryption ask + recovery key, boot-order ask),
verified copy, drivers/firmware, restart into installed system,
user, desktop profiles, app checklist (no bundles), runtimes, full
privacy toggles, update check, import from Windows, welcome tour.
Her six decisions: encryption ask, boot-order ask, full privacy
set, pick-your-own apps, Ember glow startup.

Logic: `scripts/flarium-installer-essentials.py` (hardware check,
BitLocker signature detection, partition plans, encryption/boot
asks, privacy/accessibility config written to target, Windows
import detection, drivers step). Dry-run plans + file-target config
are tested (`scripts/test-aird-installer.py`, 14 tests); real disk
partitioning and boot remain untested on hardware.

Drivers: selectable `.aird` AirDrivers matched to detected
hardware — see `docs/aird.md`. Sidebar gains a Drivers step:
Prepare / Copy / Drivers / User / Desktop / Runtimes.
Prototype: `prototype/installer.html` (solid Ember, click-through
tested, screenshots in `prototype/shots/`).
