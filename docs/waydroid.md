# Waydroid: Android apps on FlairiumOS

Waydroid runs a full Android system (LineageOS-based) in an LXC
container **on the host kernel** — no emulation, near-native speed,
Android apps as ordinary windows with their own desktop entries.
It is the Android-apps story for both **Mobile** (natural fit) and
**Full** (desktop windows).

Honest status: **wired, not yet boot-proven.** Everything below is
verified at the config/package/script level. Actually running Android
needs a real EmberKen boot with a Wayland session and a GPU/DRM
device; the build chroot has no binder device, no DRM and no container
privileges, so it can never run Waydroid, and neither can the
Xvfb/QEMU preview path. First real boot is the test.

## Requirements, checked

### Kernel (EmberKen) ✅ ready

Verified in `base-alpine-lts.config` + `config.d/` fragments
(nothing in the trim fragment touches these; binder is explicitly
kept for Waydroid):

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

### Packages (Alpine 3.22 community) ✅ available

Verified against the live v3.22 community APKINDEX (x86_64):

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
Long-term this becomes an AirCake package once system-scope install
lands (see `docs/replacing-apk.md`); until then apk is the vehicle,
like every other system component.

### Session ⚠️ the real constraint

Waydroid talks Wayland only. Per profile:

- **Mobile** — always Wayland (kwin_wayland + mobileshell). ✅
  Android apps sit next to native ones; this is the headline combo.
- **Full** — default path is X11/Xvfb, which **cannot** host
  Waydroid. Use the Wayland path (`FLARIUM_SESSION=wayland`,
  needs a real GPU/DRM device). Making Wayland the Full default on
  real hardware is the enabling change; tracked with the Plasma
  customization plan (`docs/plasma-customization.md`).
- **Light (Xfce/X11) / Minimal (TUI)** — no. A nested compositor
  (cage/weston) could host it later; not wired, not promised.

## Using it

`flarium-waydroid` (shipped in the image, plus an
"Android Apps (Waydroid)" menu entry that runs the check):

```sh
flarium-waydroid check     # readiness report, changes nothing
flarium-waydroid install   # apk add waydroid + nftables rules (root via doas)
flarium-waydroid init      # download Android image, VANILLA (open) default
flarium-waydroid init --gapps   # ...or with Google services (proprietary)
flarium-waydroid start     # container (root) + session (user)
flarium-waydroid ui        # full Android UI
flarium-waydroid app install ~/Downloads/some.apk
flarium-waydroid app list
flarium-waydroid app launch <package>
flarium-waydroid stop
```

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

## First-boot test checklist (real hardware / DRM VM)

1. Boot EmberKen image, Mobile profile (or Full + Wayland).
2. `flarium-waydroid check` → all green, binder device present.
3. `install` → `init` → `start` → `ui`: Android home appears.
4. Install an F-Droid APK, launch it from the FlairiumOS drawer.
5. Networking inside Android (waydroid0 NAT), clipboard, audio,
   rotation on Mobile, suspend/resume with container running.
6. Record results here; only then consider autostart/profile toggle
   and the ARM-translation question.

## Risks / open questions

- GPU: Intel/AMD Mesa is the happy path; NVIDIA proprietary is
  software-rendering territory. Unknown until tested on her hardware.
- `waydroid container start` as a hand-started daemon (no service
  manager) needs a crash/restart story — likely a tiny supervisor in
  `flarium-session` or a future Rust `flarium-services`.
- Android image updates are Waydroid's OTA, outside
  `flarium-update`; the update doc should eventually mention it.
- SafetyNet/Play Integrity apps will refuse; that's inherent to
  Waydroid everywhere, not a FlairiumOS bug.
