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
| Windows API | Windows apps | `windows-runtime` AirCake package (launcher/desktop entries) + Wine; `flarium-runtimes` still calls `apk add wine` and needs a converted AirCake Wine package on the Alpine-free rootfs | **Real.** Wine is a mature Windows API implementation; many apps/games run (often slower than native), some never will. Proton is a later, gaming-focused layer on top of Wine, not shipped yet. |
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
  The Windows path still `apk add`s `wine` (pending AirCake conversion); the
  rest AirCake-install their `*-runtime` package. Every step is non-fatal and
  logged.

## Package stubs

`android-runtime`, `windows-runtime` and `macos-runtime` are AirCake
packages (format 2, `.airp` via AirP) staged for the package repo.
Each ships a `flarium-<name>-runtime` status/launcher command that
tells the truth about what works today instead of pretending.
Windows' stub launches Wine; Android's checks `/dev/binder` and
reports the ART work remaining; macOS' reports the Darling study
state. Big payloads (Wine prefixes, ART image, Darling build) will
ship as external `.airp` artifacts with hash-verified index stubs,
per `docs/aircake.md`, not inside an index-only repository.
