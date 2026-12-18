# App runtimes in setup

FlairiumOS setup offers four app runtimes. They are choices, not
promises: each card in the setup window (and each question in the
tty wizard) says how mature that runtime actually is. The choice is
recorded as `RUNTIMES=` in `/etc/flarium/setup.conf` and
`/etc/flarium/runtimes.conf`, and can be changed later with
`flarium-runtimes install <name>...` / `flarium-runtimes status`.
Installing a runtime never blocks setup: a failure is reported and
the desktop still starts.

| Runtime | Card label | What installs | Maturity |
|---|---|---|---|
| AirPacket (native) | AirPacket `.airp` | AirCake + AirP, already in the image | **Native, always on.** Our own package format; cannot be toggled off. |
| Windows API | Windows apps | `windows-runtime` AirCake package (launcher/desktop entries, requires `wine`) + the AirCake `wine` package and its converted libraries | **Real.** Wine is a mature Windows API implementation; many apps/games run (often slower than native), some never will. Proton is a later, gaming-focused layer on top of Wine, not shipped yet. |
| Android ART | Android apps | `android-runtime` AirCake package | **Custom, in progress.** Our own near-native Android runtime on EmberKen (binder built into the kernel; ART/services in userspace — ART is not, and cannot sanely be, in the kernel). Waydroid is study material only, not the shipped answer. The package today is a stub that records intent and checks for EmberKen binder; APKs do not run yet. |
| macOS apps | macOS apps | `macos-runtime` AirCake package | **Study / partial.** Darling (open-source macOS compatibility layer) is the reference; it runs some CLI/simple GUI macOS apps on Linux and is far from complete. No Alpine package exists, so this is a stub + study notes until a Darling build is packaged. |

## How setup installs them

- Graphical setup (`flarium-setup-window`): toggle cards under the
  desktop-mode cards. Toggles ride along with a mode switch, or
  **Apply runtimes** installs just the toggled set. Work runs in
  Konsole so package-install output and the doas prompt are visible.
- First-boot tty wizard (`flarium-setup`): one y/n question per
  optional runtime (AirPacket is always on and not asked), then the
  same installer runs after the desktop profile. Offline/failure
  leaves the choice recorded so it can be retried later.
- `flarium-runtimes` is the one installer both paths call:
  `list`, `status`, `install <android|windows|macos|airpacket>...`.
  Every runtime AirCake-installs its package from the signed index: Windows
  installs `wine` and `windows-runtime` (whose `requires` also names `wine`),
  Android installs `android-runtime`, macOS installs `macos-runtime`. There
  is no `apk` call. Every step is non-fatal and logged.

## Package stubs

`android-runtime`, `windows-runtime` and `macos-runtime` are local AirCake
meta packages (format 2, `.airp` built with AirP, under `packages/local/`)
until they can be published in the signed public index. Android and macOS
ship a marker file and report their study/stub state; `windows-runtime`
requires `wine`, whose converted AirCake package installs the real Wine
binaries and its library providers. Big payloads (Wine prefixes, ART image,
Darling build) will ship as external `.airp` artifacts with hash-verified
index entries, per `docs/aircake.md`, not inside an index-only repository.
