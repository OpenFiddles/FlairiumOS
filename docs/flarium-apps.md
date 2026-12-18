# Flarium apps

FlairiumOS's own default apps: Rust backend (std-only, musl) + solid
Ember QML window via plasmawindowed — same window on Plasma and
Plasma Mobile, CLI for Minimal/tty. The Notes pattern, every time.
Firefox stays. Design: solid OpenFiddles (dark ink, ember orange), no
liquid glass. **Distinct look per app, same Ember family** (Alyshia,
2026-12-12): the 0.1.0 windows shared one list+detail template and
all looked the same; 0.2.0 each app has its own face — Store is a
shopfront (awning, hero shelf, cards), Settings is sidebar
categories, Shot is a camera viewfinder (mode dial, shutter,
filmstrip), Archive is a file cabinet (drawers, manila folder,
extract stamp), Notes is a paper notebook (ruled cream page, spiral
binding, index tabs).

| App | Replaces / fills | Status |
| --- | --- | --- |
| Flair Notes | Kate | 0.2.0 source in `apps/flarium-notes`; built during the image build and installed in the image |
| Flair Store | Discover (absent) | 0.2.0 source in `apps/flarium-store`; built during the image build and installed in the image |
| Flair Settings | System Settings (page by page) | 0.2.0 source in `apps/flarium-settings`; built during the image build and installed in the image |
| Flair Shot | Spectacle | 0.2.0 source in `apps/flarium-shot`; built during the image build and installed in the image |
| Flair Archive | Ark | 0.2.0 source in `apps/flarium-archive`; built during the image build and installed in the image |

All five binaries are installed at `/usr/local/bin/flarium-*`, so the
same apps are usable from Minimal/tty as CLI tools and from the desktop
menu on Plasma, Plasma Mobile, Light (Xfce) and the other profiles.

## Flair Notes 0.2.0

Paper notebook window: ruled cream page, spiral binding, index tabs.
The Rust backend owns the notes store under
`~/.local/share/flarium/notes` (`<id>.note` files). CLI: `list`,
`show <id|title>`, `new <title> [body]`, `save <id> <title> [body]`,
`delete <id>`, `search <text>`, `--window`.

## Flair Store 0.2.0

The AirCake frontend. AirP creates packages, AirCake manages them,
the Store is the friendly face — it never reimplements package
management. Reads AirCake's cached index
(`/var/lib/aircake/index-cache.json`) and installed db
(`/var/lib/aircake/db.json`); Install/Remove shell out to
`aircake -y install/remove`. CLI: `list`, `search <q>`, `installed`,
`install|remove <pkg>`, `update`. No cached index yet: the window
offers "Fetch index".

## Flair Settings 0.2.0

Sidebar categories window. Everyday pages, ours: Appearance
(Ember/Breeze Dark colour scheme), Desktop Mode (opens the profile
picker), Night Light (KWin Night Color toggle), Wallpaper (re-apply
Ember), Updates (`flarium-update check`), About, and an honest link
out to KDE System Settings for the other forty pages during
transition. CLI: `show`, `appearance ember|breeze`, `night on|off`,
`update`.

## Flair Shot 0.2.0

Camera viewfinder window: mode dial, shutter, filmstrip. Screenshots:
full screen, active window, region, 3s delayed, plus recent shots.
Capture engine is spectacle on X11 / grim on Wayland (already in the
image); Shot owns UX, naming
(`~/Pictures/Screenshots/shot-<epoch>.png`), and the recent list.
CLI: `full|window|region [out.png]`, `delayed [secs]`, `list`.

## Flair Archive 0.2.0

File cabinet window: drawers, manila folder, extract stamp.
zip / tar / tar.gz / tar.xz / 7z: list, extract, create. Engines
are unzip/zip, tar, 7z (already in the image). Extraction is
traversal-guarded: absolute or `..` entries are refused before
anything is unpacked, and archive contents are never executed.
Window scans `~/Downloads` (+ home, `~/Documents`).
CLI: `list <archive>`, `extract <archive> [dest]`,
`create <out.zip|out.tar.gz|out.7z> <paths...>`.

## Packaging and image build

Each app is its own MIT Rust project under `apps/flarium-*`
(`Cargo.toml`, `src/main.rs`, `qml/main.qml`, `.desktop` entry and
SVG icon). They use the Rust standard library only: no crates.io
dependencies and no C.

- `scripts/build-flarium-apps.sh` builds all five for
  `x86_64-unknown-linux-musl` into `cache/flarium-apps/bin/`.
- `scripts/install-flarium-apps.sh ROOTFS` installs the binaries in
  `/usr/local/bin`, QML windows in `/usr/local/share/flarium/` and
  `/usr/share/flarium/`, `.desktop` entries in
  `/usr/local/share/applications/` and `/usr/share/applications/`, and
  hicolor SVG icons in both `/usr/local/share/icons/` and
  `/usr/share/icons/`. It also installs `/usr/local/bin/flarium-apps-check`.
- `scripts/install-userland.sh`, which runs for every image variant in
  the disk-image/rootfs build, calls the app install step. A fresh
  clone therefore gets all five apps in the image, in Minimal/tty too.
- `rootfs-kde/flarium-spacecheck` and
  `rootfs-kde/flarium-installer-session` run
  `/usr/local/bin/flarium-apps-check` at boot. `scripts/smoke.py`
  requires the guest's own lines proving all five binaries are present
  and start with `--version` (the `apps` check).

The apps are not yet shipped as `.airp` packages in the image; the
image build installs them from source. Kate, Ark and Spectacle stay
installed until these earn default (rust-apps.md migration rule).
