# Desktop profiles

First-boot setup (`flarium-setup`) asks for a desktop profile after the
password questions. Enter takes **Full**. The choice is recorded as
`DESKTOP_PROFILE=full|light|minimal|mobile` in `/etc/flarium/setup.conf` (older
records without it, and the old `lightweight` value, are understood:
missing means full, `lightweight` means light) and `flarium-session`
starts the matching session at every boot.

The four profiles are four different desktops, not trims of one:

| | Full (default) | Light | Minimal | Mobile |
| --- | --- | --- | --- | --- |
| Desktop | KDE Plasma 6 | Xfce 4.20 | text only, `flarium-tui` | Plasma Mobile 6.3 (phone shell) |
| In the base image | yes — Plasma is the image default | yes — Xfce body, panel and tools | yes — `flarium-tui` and TUI tools | no |
| Default apps | Firefox, Kate, Gwenview, Ark, Okular, Spectacle, Dolphin, Konsole, Settings | same apps, Thunar + Xfce Terminal added | tmux, micro, htop, mc, curl, git | Plasma Mobile shell + maliit keyboard (via `plasma-mobile`) |
| Panel / launchers | Dolphin, Konsole, Settings, Firefox pins | Flarium-branded bottom panel: Whisker "Flarium" menu, terminal, files, Firefox, settings | TUI menu + tmux workspace | phone home screen + app drawer |
| Night light, indexing | on | Plasma defaults seeded, unused by Xfce | n/a | Plasma Mobile defaults |
| X server | yes | yes | **no** | **no** — Wayland (`kwin_wayland`, needs a DRM device) |

Full holds Plasma, which is already huge by itself, so the full image ships
Plasma and the Flairium-KDE layers. The desktop packages are:

- `flarium-kde-desktop` — Full/Plasma layer in GitHub `OpenFiddles/Flairium-KDE`;
  pulls `flarium-kde-theme`, `flarium-kde-motion` and `flarium-kde-about`.
- `flarium-kde-mobile` — Plasma Mobile layer, launcher and shell overrides, in
  the same GitHub repo.
- `flarium-kde-apps` — meta package for the converted KDE app packages in
  Bitbucket `openfiddles/flairium-packages`. The Alpine-free full rootfs now
  installs Plasma and the apps with Rust AirCake from the signed indexes;
  `packages/local/` carries the missing converted packages such as `hwdata`.
  `flarium-kde-apps` itself is not yet installed by `scripts/kde-rootfs.sh`.
- `desktop-xfce` — `files/bin/flarium-xfce`, the Xfce session body, in the
  Bitbucket `openfiddles/flairium-packages` source.
- `desktop-tui` — `files/bin/flarium-tui`, the TUI dashboard/menu, in the same
  Bitbucket source.

Choosing Mobile at setup therefore needs the network once for the
Plasma Mobile package. Light and Minimal do not need a network to boot their
desktop: the full base image now ships the Light Xfce body, panel and tools
(`desktop-xfce`, `xfce4`, `xfce4-terminal`, `xfce4-whiskermenu-plugin`) and the
Minimal TUI body and tools (`desktop-tui`, `tmux`, `micro`, `htop`, `mc`,
`curl`, `git`), installed by `scripts/kde-rootfs.sh` (`PACKAGES_LIGHT` and
`PACKAGES_TUI`). `flarium-setup` and `flarium-mode` still run AirCake for the
profile package list, which finds the shipped packages already installed and
only needs the network for anything missing:
Full `desktop-plasma-flair flarium-kde-desktop`
(the local `desktop-plasma-flair` replaces public `desktop-plasma` so kate, ark
and spectacle are not installed; the Flair apps are included),
Light `xfce4 xfce4-terminal xfce4-whiskermenu-plugin firefox gwenview okular
xdg-user-dirs desktop-xfce`, Minimal `tmux micro htop mc curl git desktop-tui`,
and Mobile `plasma-mobile firefox flarium-kde-mobile xdg-desktop-portal-kde`,
each plus the five Flair apps and `flarium-apps-defaults`. Full installs
`xdg-desktop-portal-kde` through `desktop-plasma-flair`; the local package
provides the Screenshot portal backend Flair Shot uses on Wayland. The missing
packages come from `packages/local/` or the public Bitbucket index (signed into
the local index at rootfs build); converted packages declare their library
provider packages in `requires`. There is no `apk` call and no Alpine mirror.

Setup's rule is that `DESKTOP_PROFILE` records the desktop the machine will
really boot. `install_profile` checks the real session body after AirCake:
`flarium-tui` for Minimal, `flarium-xfce` plus `xfce4-session`, `xfwm4` and
`xfce4-panel` for Light, `flarium-mobile` plus `startplasmamobile` for Mobile,
and `plasmashell` for Full. If that check fails (offline with a missing body,
or an install error), setup reports the error and records `full`, so the
recorded profile matches the Plasma session that starts. A profile must never
leave a machine without a desktop.

The same rule holds at every boot. `flarium-session` chooses the real session
before it prints the header. When the wanted body is missing (or Mobile has no
package or DRM device), the header names the real session, for example
`profile minimal (plasma)`, and two lines say `profile: minimal (wanted tui),
running plasma` and `flarium-tui is not installed; falling back to Plasma`.
The old wording `profile: minimal (tui)` and `profile: minimal -> tui session`
is printed only when the TUI really runs. `scripts/boot-installed.py` fails on
any fallback line for the installed profile, proves the real session body and
judges a real QEMU screendump (TUI dashboard glyphs or the bottom Xfce panel),
and on Minimal proves `/usr/local/bin/flarium-tui` on the disk with `ls -l`.
The installed-disk check now proves the TUI dashboard is drawn, not just a
header line.

Minimal's TUI is a dashboard (host, kernel, memory, disk, network,
aircake package count) and a menu: files (`mc`), editor (`micro`),
monitor (`htop`), `aircake list`, a tmux workspace with menu + files +
monitor side by side, a shell, and exit. Missing optional apps are named
and skipped, never fatal. `flarium-tui --check` prints the dashboard and
exits, for smoke tests.

## Switching later

Use the **Desktop Mode** screen — the Rust system setup app
(separate project, `~/workspace/flarium-setup`; ships as the
`flarium-setup` .airp package, see `docs/airp.md`). It shows the
current mode, the installed profile packages and the setup summary,
and switches with the same rules as first boot: install what the new
mode needs, then record `DESKTOP_PROFILE`, failure keeps the old mode.
It offers to restart the session now (clean logout; inittab respawns
the session in the new mode) or apply at next boot.

- Launcher: **Desktop Mode** in the app menu
  (`flarium-mode.desktop`), or run `flarium-mode` in any terminal —
  Konsole, Xfce Terminal, the Minimal TUI (menu entry there too) or a
  bare tty. On a graphical Plasma session the setup screen is the KDE
  Plasma / KWin window (`flarium-setup-window` + `flarium-setup.qml`,
  a Plasma applet shown by plasmawindowed, the flarium-about pattern)
  with a card per mode; clicking one runs the Rust backend in Konsole
  so install output and the doas prompt are visible. In a terminal /
  Minimal, `flarium-mode` execs the Rust TUI
  (`/usr/local/bin/flarium-setup-gui`) when installed, else shows its
  own terminal menu (kdialog dialog when a display is there).
  `FLARIUM_MODE_TUI=1` forces the TUI on Plasma, `FLARIUM_MODE_SHELL=1`
  forces the shell fallback.
- CLI: `flarium-mode full|light|minimal|mobile [--yes] [--restart]`,
  `flarium-mode --current`, `flarium-mode --dry-run`.
- Switching needs root for package installs/aircake/setup.conf. The setup user is
  in `wheel` and doas ships configured for wheel
  (`/etc/doas.d/flarium.conf`, `permit persist :wheel`), so the screen
  elevates through doas and asks for your own password — root may be
  locked.
- The setup screen also shows the setup summary (user, language,
  timezone) and can re-run first-boot setup.

Fresh install / factory reset: when `/etc/flarium/setup.conf` is
missing, the first-boot wizard prefers the Rust setup screen when it
is installed (it records the desktop-mode choice, then the wizard
asks language/user/password questions with that profile as default),
and falls back to its own console questions without it.
`FLARIUM_SETUP_SHELL=1` forces the shell wizard. Factory reset is
deleting `/etc/flarium/setup.conf` and rebooting.

By hand it still works too: edit `DESKTOP_PROFILE` in
`/etc/flarium/setup.conf` (or use `flarium-mode <profile>`, which AirCake-installs
the profile's package list first; `aircake -y install desktop-xfce` alone is
not enough because the Xfce tools are separate packages), or re-run
`flarium-setup --force`.
Nothing is uninstalled by switching; Plasma stays in the image either way.

Offline checks: `flarium-setup --apply-profile light <home>` writes the
config a profile seeds, and `flarium-session --profile-session <profile>`
prints the session body a profile maps to (`plasma`/`xfce`/`tui`/`mobile`).

Mobile notes: Plasma Mobile is Wayland-only (`startplasmamobile` →
`startplasma-wayland` with the `org.kde.plasma.mobileshell` shell) and
needs a real DRM device (`/dev/dri/card0`). In QEMU/Xvfb previews, or
if the package is missing, `flarium-session` logs it and falls back to
Plasma — a recorded Mobile profile never leaves a black screen.
The Mobile package list names `plasma-mobile` (not `plasma-mobile-meta`)
on purpose: the meta package drags in telephony/sensor/tinydm pieces a first
profile switch does not need. It installs through the same AirCake list as the
other profiles (`plasma-mobile firefox flarium-kde-mobile
xdg-desktop-portal-kde`).

Mobile first boot is seeded, never blank: choosing Mobile (and, as a
backstop, every `flarium-mobile` start) runs the once-only Ember
seed — `ColorScheme=Flarium`, the Ember wallpaper on every
mobileshell containment, Folio home page + favourites with the
default apps that are actually installed, and no second Plasma
Mobile wizard over Flairium setup. Marker:
`~/.config/flarium-mobile-seeded-v4`; later user changes stick.
Check with `flarium-mobile --check`, seed by hand with
`flarium-mobile --seed-only`. The `flarium-kde-mobile` package from
`OpenFiddles/Flairium-KDE` carries `flarium-mobile`, the ember icons and
the QML overrides; the full image installs it at build time.

Mobile shell is Ember, not stock-transparent (2026-12-12, "I need a
status bar and etc."): the `flarium-kde-mobile` package ships QML overrides
installed to `/usr/local/share/plasma/` (searched before `/usr/share`,
so they shadow Alpine's stock Plasma Mobile without forking it) —
status bar containment (solid ink bar, ember underline, stock
clock/signal/bluetooth/wifi/volume/battery/tray indicators; seed sets
`statusBarScaleFactor=1.5`, date + battery % on), navigation/task
bar (solid ink, ember top line, `flarium-ember` home button), the
`Flarium` Plasma theme and `org.flarium.ember.mobile` look-and-feel
(quick-settings tiles, action/app drawer and lock screen inherit the
solid OpenFiddles colours; lock wallpaper seeded too). Quick-settings
tiles themselves are stock Plasma Mobile, recoloured by the scheme.

Android/iOS-close polish (2026-12-12): Folio home/drawer override
(solid rounded-square icon backplates, favourites dock pill, solid
ink app drawer with search pill + grid, ember page dots), mobileshell
lock-screen override (big clock/date, solid notification cards,
swipe-up pill, PIN pad, no wallpaper blur), iOS-style home pill in
the nav bar (tap/swipe-up = Home, swipe-up-pause or long-press =
Recents, haptics), and a `mobiletaskswitcher` KWin-effect override
(solid ink recents cards/shade, ember home icon). Seed v4 writes
Folio `Pages`/`Favourites` at containment root (where Folio
reads/writes them; proven in chroot) plus a `[General]` copy, and
enables task-switcher previews + vibrations. Honest gap: in the
nested Xvfb chroot test the dock pill + home pill render and seeded
Pages survive a shell run, but home icon delegates still do not
visibly render (stock Folio behaves the same in that harness);
real-device/first-boot check still needed. Quick-settings shade and
drawer swipe are likewise not click/swipe-tested in chroot.

Setup window: solid OpenFiddles cards (no liquid glass), hover/focus
states, current-mode pill, click or keys `1`–`4`, `R` re-runs
first-boot setup, `Esc` cancels, and a choice is taken once.
