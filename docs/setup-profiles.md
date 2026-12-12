# Desktop profiles

First-boot setup (`flarium-setup`) asks for a desktop profile after the
password questions. Enter takes **Full**. The choice is recorded as
`DESKTOP_PROFILE=full|light|minimal` in `/etc/flarium/setup.conf` (older
records without it, and the old `lightweight` value, are understood:
missing means full, `lightweight` means light) and `flarium-session`
starts the matching session at every boot.

The three profiles are three different desktops, not trims of one:

| | Full (default) | Light | Minimal |
| --- | --- | --- | --- |
| Desktop | KDE Plasma 6 | Xfce 4.20 | text only, `flarium-tui` |
| In the base image | yes — Plasma is the image default | no | no |
| Default apps | Firefox, Kate, Gwenview, Ark, Okular, Spectacle, Dolphin, Konsole, Settings | same apps, Thunar + Xfce Terminal added | tmux, micro, htop, mc, curl, git |
| Panel / launchers | Dolphin, Konsole, Settings, Firefox pins | Xfce panel: terminal, files, browser, settings | TUI menu + tmux workspace |
| Night light, indexing | on | Plasma defaults seeded, unused by Xfce | n/a |
| X server | yes | yes | **no** |

Full holds Plasma, which is already huge by itself, so the base image
ships Plasma only. Light and Minimal live in the public aircake package
repo — Bitbucket `openfiddles/flairium-packages`, under `packages/`:

- `packages/desktop-xfce` — `files/bin/flarium-xfce`, the Xfce session body
- `packages/desktop-tui` — `files/bin/flarium-tui`, the TUI dashboard/menu

Choosing Light or Minimal at setup therefore needs the network once:
setup `apk add`s that profile's Alpine system packages (`xfce4
xfce4-terminal`, or `tmux micro htop mc curl git` — aircake packages are
files, so system dependencies are apk's job, stated in each package's
description), then `aircake install desktop-xfce` / `desktop-tui` for the
session payload. If anything fails — offline first boot included — setup
says so plainly and falls back to Full/Plasma, recording `full` in
`setup.conf`. A profile must never leave a machine without a desktop.
The same fallback exists at boot: if the recorded profile's session
files are missing, `flarium-session` logs it and starts Plasma.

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
  bare tty. `flarium-mode` is a shell launcher/fallback: it execs the
  Rust binary (`/usr/local/bin/flarium-setup-gui`) when installed,
  else shows its own terminal menu (kdialog dialog when a display is
  there). `FLARIUM_MODE_SHELL=1` forces the fallback.
- CLI: `flarium-mode full|light|minimal [--yes] [--restart]`,
  `flarium-mode --current`, `flarium-mode --dry-run`.
- Switching needs root for apk/aircake/setup.conf. The setup user is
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
`/etc/flarium/setup.conf` (install the profile first:
`apk add xfce4 xfce4-terminal && aircake install desktop-xfce`, or the
TUI equivalents), or re-run `flarium-setup --force`. Nothing is
uninstalled by switching; Plasma stays in the image either way.

Offline checks: `flarium-setup --apply-profile light <home>` writes the
config a profile seeds, and `flarium-session --profile-session <profile>`
prints the session body a profile maps to (`plasma`/`xfce`/`tui`).
