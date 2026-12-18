# Waydroid: Android apps on FlairiumOS

Waydroid runs a full Android system (LineageOS-based) in an LXC
container **on the host kernel** — no emulation, near-native speed,
Android apps as ordinary windows with their own desktop entries.
It is the Android-apps story for both **Mobile** (natural fit) and
**Full** (desktop windows).

## Status: real boot proven on Mobile (QEMU, 2026-12-16)

A real QEMU KVM boot of an installed 12 GiB **Mobile** disk
(`.build/waydroid-mobile.img`, installed from `dist/flarium-disk.img`
with the Mobile profile, EmberKen `6.12.121-flarium-ember`, Plasma
Mobile: cage + nested `kwin_wayland`) ran the whole stack with
`python3 scripts/boot-waydroid.py --disk .build/waydroid-mobile.img`:

- `flarium-waydroid check` read the real kernel config from
  `/boot/config-6.12.121-flarium-ember` (all six checked options `=y`),
  reported binderfs available on a fresh boot, the Wayland session
  (`wayland-1`), `waydroid 1.5.2`, and the initialized Android image.
- Binderfs mounted and gave `/dev/binder`, `/dev/hwbinder`,
  `/dev/vndbinder`; the container daemon owned `id.waydro.Container`.
- `flarium-waydroid start` returned with the session running.
  `waydroid status` said `Session: RUNNING`, `Container: RUNNING`,
  `Vendor type: MAINLINE`, `IP address: 192.168.240.112`,
  `Session user: flarium(1000)`, `Wayland display: wayland-1`.
- Android booted: the session log said `Android with user 0 is ready`,
  `waydroid shell getprop sys.boot_completed` printed `1`.
- `flarium-waydroid app launch com.android.settings` launched Android
  Settings. Android's window manager reported
  `mCurrentFocus=Window{... com.android.settings/com.android.settings.Settings}`
  and
  `mFocusedApp=ActivityRecord{... com.android.settings/.Settings}`;
  `waydroid.active_apps` was `com.android.settings`.
- KWin's own window list reported the Android app window mapped on the
  FlairiumOS desktop and active:

  ```
  KWINWIN caption=Settings class=waydroid.com.android.settings geometry=0,32 720x1212 minimized=false hidden=false type=0
  KWINACTIVE Settings class=waydroid.com.android.settings
  ```

  The real serial log and window lists are saved as
  `artifacts/flarium-waydroid.log`,
  `artifacts/flarium-waydroid-android.txt` and
  `artifacts/flarium-waydroid-kwin.txt`.

**Known limit of the visual proof:** KWin 6.3.6 nested under cage stops
sending new frames to the host after an Android window opens (KDE bug
504750: nested Wayland compositor stops redrawing under wlroots;
reproduced here with Waydroid and with Kate, and `org.kde.KWin.reconfigure`
did not unblock it). The QEMU framebuffer therefore stays on the
previous Plasma frame even though KWin has the mapped, active Waydroid
window. The boot check proves the window through KWin's scripting API
and Android's `dumpsys window`, not through a framebuffer screenshot.
Seeing the Android pixels on the Mobile screen still needs that KWin
bug fixed (or a KWin/GPU session that does not nest under wlroots).

## Boot check: `scripts/boot-waydroid.py`

A real QEMU boot that proves Waydroid starts and an Android app window
appears, or prints the exact first missing piece with the guest's real
output:

```sh
# Reuse an installed Mobile disk that already has Waydroid + the image:
python3 scripts/boot-waydroid.py --disk /path/to/mobile.img

# Or install a fresh Mobile disk from the built image, then install and
# initialize Waydroid inside the guest. --cache avoids SourceForge:
python3 scripts/boot-waydroid.py dist/flarium-disk.img \
    --cache .build/waydroid-cache
```

The check boots the disk with UEFI/OVMF (or `--bios`), logs in on the
console (root on the serial getty, `flarium` on tty1 with the emulated
keyboard), turns off the 5-minute auto screen locker for this test boot,
and reads the Plasma Mobile Wayland environment from `plasmashell`.
It then runs `flarium-waydroid check`; if `waydroid` or the Android
image is missing on the disk it runs `flarium-waydroid install` and
`flarium-waydroid init` first. With `--cache DIR` (a directory holding
the official `system.zip` and `vendor.zip`, or `lineage-*.zip`) it
serves them through a local HTTP mirror on the host and passes the
channel URLs with `FLARIUM_WAYDROID_SYSTEM_URL` /
`FLARIUM_WAYDROID_VENDOR_URL`, so the guest does not download from
SourceForge.

It mounts binderfs and starts the root container daemon (the root half
of `flarium-waydroid start`), then runs `flarium-waydroid start` as
`flarium` and requires `waydroid status` to show Session and Container
RUNNING for user `flarium(1000)` on `wayland-1`. It waits for Android's
`Android with user 0 is ready`, checks `sys.boot_completed=1`, launches
`com.android.settings`, checks Android's focused window, and loads a
KWin script that writes the compositor's window list to the guest log.
The window check requires `class=waydroid.com.android.settings`,
`minimized=false`, `hidden=false`, and the window active.

Exit status is 0 only when every check passes. A failure names the first
missing piece (boot, login, shell, install, init, check, binder,
container, start, status, android, app, focus, or window) and prints the
guest's real output for it. The disk is booted with `snapshot=on`, so
the check does not change the image file.

## What the real boot exposed and fixed

`rootfs-kde/flarium-waydroid` was wired at the config/package level, but
the first real boot found real gaps:

- **No binder device on a fresh boot.** `/dev` is fresh at boot, so
  `/dev/binder` only exists after binderfs is mounted. `check` now
  reports binderfs support as available without changing anything, and
  `init`/`start` mount binderfs and create `/dev/binder`,
  `/dev/hwbinder`, `/dev/vndbinder`.
- **Kernel options showed `?`.** EmberKen has no `/proc/config.gz`; the
  check now reads `/boot/config-$(uname -r)` as well.
- **Partial image looked initialized.** `waydroid.cfg` alone was treated
  as done even when `system.img`/`vendor.img` were missing. `check`,
  `init` and `start` now require both images; `init` retries an
  incomplete earlier init.
- **`start` blocked in the foreground.** `waydroid session start` never
  returns, so the follow-up `ui`/`app` commands could not run. `start`
  now detaches the session, waits for `Session: RUNNING`, and returns.
- **Container detection.** `waydroid status` hides the Container line
  until the session runs, so `start` now checks the system D-Bus name
  `id.waydro.Container` to see if the container daemon is already up.
- **Offline mirror for init.** `init` honours
  `FLARIUM_WAYDROID_SYSTEM_URL` and `FLARIUM_WAYDROID_VENDOR_URL` and
  passes them to `waydroid init -c`/`-v` (used by the boot check's
  `--cache`).

## Requirements, checked

### Kernel (EmberKen) ✅ ready

Verified in `base-alpine-lts.config` + `config.d/` fragments
(nothing in the trim fragment touches these; binder is explicitly
kept for Waydroid), and read back from the real guest in the boot check:

| Option | Value | Why |
|---|---|---|
| `CONFIG_ANDROID_BINDER_IPC` | `=y` | Android IPC, the hard requirement |
| `CONFIG_ANDROID_BINDERFS` | `=y` | per-container binder devices |
| `CONFIG_ANDROID_BINDER_DEVICES` | `"binder,hwbinder,vndbinder"` | the three devices Android expects |
| `CONFIG_MEMFD_CREATE` | `=y` | replaces ashmem (removed upstream — **never require ashmem**) |
| `CONFIG_PSI` | `=y`, on by default via fragment | Android low-memory killer signals |
| `CONFIG_USER_NS` / `CONFIG_NET_NS` | `=y` | LXC container namespaces |
| `CONFIG_OVERLAY_FS` | `=y` via `10-desktop.config` | container rootfs layering |
| `CONFIG_BRIDGE`/`VETH`/`TUN` | `=m` | container networking (waydroid0 NAT) |
| `CONFIG_INPUT_UINPUT`/`UHID` | `=m` | virtual input for Android |

Binder is **built in**, not a module, so there is no
`modprobe binder_linux` dance and no DKMS-style patching — the thing
that makes Waydroid painful on other distros simply doesn't apply.

### Packages (formerly Alpine 3.22 community packages)

The Alpine v3.22 community packages (x86_64) these are converted from:

- `waydroid 1.5.2-r0` — deps: `lxc iptables dnsmasq gbinder-python
  py3-dbus py3-gobject3 py3-pyclip kmod python3`
- `waydroid-nftables 1.5.2-r0` — NAT rules for the container network
- `waydroid-openrc` — **not used**: FlairiumOS has no OpenRC/systemd,
  `flarium-waydroid` starts the container itself.
- aarch64 builds exist too, so the future ARM/Mobile-device image
  gets the same path.

Not baked into the base image (Android image alone is several
hundred MB, and most installs may never want it): installed on
demand, same pattern as the Light/Minimal/Mobile profile packages.
`flarium-waydroid install` installs `waydroid waydroid-nftables` with
AirCake from the signed indexes (`aircake --refresh update`, then
`aircake -y install waydroid waydroid-nftables`); there is no `apk` call.
The converted Waydroid packages and their library providers are under
`packages/local/` and declare each other in `requires` (see
`docs/replacing-apk.md`).

### Session ⚠️ the real constraint

Waydroid talks Wayland only. Per profile:

- **Mobile** — always Wayland (kwin_wayland + mobileshell). ✅
  Android apps sit next to native ones; this is the headline combo.
  Boot-proven in QEMU as above; the KWin nested-redraw bug still hides
  the pixels from the framebuffer on this path.
- **Full** — default path is X11/Xvfb, which **cannot** host
  Waydroid. Use the Wayland path (`FLARIUM_SESSION=wayland`,
  needs a real GPU/DRM device). Making Wayland the Full default on
  real hardware is the enabling change; tracked with the Plasma
  customization plan (`docs/plasma-customization.md`). Not run by this
  boot check.
- **Light (Xfce/X11) / Minimal (TUI)** — no. A nested compositor
  (cage/weston) could host it later; not wired, not promised.

## Using it

`flarium-waydroid` (shipped in the image, plus an
"Android Apps (Waydroid)" menu entry that runs the check):

```sh
flarium-waydroid check     # readiness report, changes nothing
flarium-waydroid install   # AirCake-install waydroid + nftables rules from the signed index (root via doas)
flarium-waydroid init      # download Android image, VANILLA (open) default
flarium-waydroid init --gapps   # ...or with Google services (proprietary)
flarium-waydroid start     # container (root) + session (user); returns when running
flarium-waydroid ui        # full Android UI
flarium-waydroid app install ~/Downloads/some.apk
flarium-waydroid app list
flarium-waydroid app launch <package>
flarium-waydroid stop
```

`start` needs root for the container daemon, so a normal user is asked
for their password by doas; the boot check runs the root container half
over the serial root shell and tests `start` as `flarium`. `check` and
`start` mount binderfs automatically when it is not mounted yet.

App integration is Waydroid's own: installed Android apps get
`.desktop` entries in `~/.local/share/applications`, so they show up
in Kickoff / the Mobile drawer next to native apps, with icons.
Shared storage lands in `~/.local/share/waydroid/data/media/0`
(Android's `/sdcard`). Clipboard sharing needs the session running;
file drag-and-drop is not a thing, use the shared folder.

Defaults chosen on purpose:

- **VANILLA image by default** (OpenFiddles promise: open and free).
  GAPPS is one explicit flag away, never silent.
- **No ARM translation layer shipped.** On x86_64, x86 Android apps
  run native; ARM-only apps (many games) won't install/run until a
  translation layer (libndk/libhoudini-style) is packaged — that's
  proprietary-adjacent territory and a separate decision for Alyshia.
  On aarch64 hardware this mostly disappears.
- **No autostart.** Android is a big resident system; it starts when
  asked. A setup/profile toggle ("Android apps: on") can come once
  the boot test passes.

## Still to test on real hardware

The QEMU boot check proves startup, Android boot and the mapped Android
Settings window. Still unchecked:

1. Seeing the Android pixels on the Mobile display (blocked by the
   KWin-under-cage redraw bug 504750 on this image).
2. Installing an F-Droid APK and launching it from the FlairiumOS
   drawer.
3. Android networking to the internet through `waydroid0` NAT
   (the container got `192.168.240.112`, but no Android web request was
   tested), clipboard, audio, rotation on Mobile, suspend/resume with
   the container running.
4. Full profile with `FLARIUM_SESSION=wayland` on DRM hardware.

Only after those should autostart/profile toggle and the ARM-translation
question be decided.

## Risks / open questions

- KWin 6.3.6 nested under cage stops presenting after an Android window
  maps (KDE bug 504750). The window exists and is active in KWin, but
  the framebuffer can stay stale. Needs a KWin update/fix or a different
  Mobile compositor arrangement.
- GPU: Intel/AMD Mesa is the happy path; NVIDIA proprietary is
  software-rendering territory. Unknown until tested on her hardware.
- `waydroid container start` as a hand-started daemon (no service
  manager) needs a crash/restart story — likely a tiny supervisor in
  `flarium-session` or a future Rust `flarium-services`.
- Android image updates are Waydroid's OTA, outside
  `flarium-update`; the update doc should eventually mention it.
- SafetyNet/Play Integrity apps will refuse; that's inherent to
  Waydroid everywhere, not a FlairiumOS bug.
