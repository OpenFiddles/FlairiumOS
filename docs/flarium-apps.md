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
| Flair Notes | Kate | 0.2.0 `.airp` package in `packages/local`; installed by AirCake from the local index; default handler for text files |
| Flair Store | Discover (absent) | 0.2.0 `.airp` package in `packages/local`; installed by AirCake from the local index |
| Flair Settings | System Settings (page by page) | 0.2.0 `.airp` package in `packages/local`; installed by AirCake from the local index |
| Flair Shot | Spectacle | 0.2.0 `.airp` package in `packages/local`; installed by AirCake from the local index; takes screenshots, not the default handler for PNG (Gwenview views images) |
| Flair Archive | Ark | 0.2.0 `.airp` package in `packages/local`; installed by AirCake from the local index; default handler for archives |

All five binaries are installed at `/usr/local/bin/flarium-*`, so the
same apps are usable from Minimal/tty as CLI tools and from the desktop
menu on Plasma, Plasma Mobile, Light (Xfce) and the other profiles. They
are real AirCake packages (`flarium-notes`, `flarium-store`,
`flarium-settings`, `flarium-shot`, `flarium-archive`), so AirCake can
list, verify, upgrade and remove them and AirCake's `db.json` shows them
installed. Flair Store therefore shows its own siblings.

## Flair Notes 0.2.0

Paper notebook window: ruled cream page, spiral binding, index tabs.
The Rust backend owns the notes store under
`~/.local/share/flarium/notes` (`<id>.note` files). CLI: `list`,
`show <id|title>`, `new <title> [body]`, `save <id> <title> [body]`,
`delete <id>`, `search <text>`, `--window [file]`, `open <file>`.
`flarium-notes.desktop` runs `--window %f`, so opening a text file from the
file manager passes its path. The window shows the file contents; SAVE FILE
writes back to that original file, and SAVE TO NOTES stores a copy in the
notebook without changing the file. A file that cannot be read fails with an
error instead of opening an empty notebook.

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
Shot has no external screenshot tool and does not call spectacle, grim,
slurp or xwd.

- **X11** (Plasma on X11, Light/Xfce): Shot speaks the X11 wire protocol
  directly from Rust (std-only Unix socket to the local X server, with
  `~/.Xauthority` cookie auth when the server needs it). Full screen uses
  `GetImage` on the root window. Window reads `_NET_ACTIVE_WINDOW` from the
  root window (`GetProperty`), falls back to a pointer click pick, and
  captures that window's rectangle. Region is a pointer drag pick, or the
  `x,y,w,h` rectangle in `FLARIUM_SHOT_REGION` for scripts. Shot writes the
  PNG with its own encoder (8-bit RGB, zlib stored blocks).
- **Wayland** (Plasma Wayland, Plasma Mobile): Shot calls the
  `org.freedesktop.portal.Screenshot` Screenshot API over the session D-Bus.
  Full screen requests a non-interactive capture; window and region request
  an interactive capture so the portal chooses the window or area. The image already carries
  `xdg-desktop-portal`, but the public index's `xdg-desktop-portal-gtk`
  backend does not implement Screenshot. So the local package set carries
  `xdg-desktop-portal-kde` 6.3.6 (converted from Alpine v3.22), and the Full
  and Mobile profiles install it; the KDE portal provides the screenshot
  picker on Plasma Wayland and Plasma Mobile.

Shot owns UX, naming (`~/Pictures/Screenshots/shot-<epoch>.png`), and the
recent list.
CLI: `full|window|region [out.png]`, `delayed [secs]`, `list`.
On X11, `region` accepts `FLARIUM_SHOT_REGION=x,y,w,h` instead of drag
selection. Flair Shot is a screenshot tool, not an image viewer: it does not
claim `image/png`. PNG files open in Gwenview.

## Flair Archive 0.2.0

File cabinet window: drawers, manila folder, extract stamp.
zip / tar / tar.gz / tar.xz / 7z: list, extract, create. Flair Archive
drives external engines and its AirCake package declares them in
`requires`: `unzip`, `zip` and `7zip` come from the public index; `tar`,
`gzip` and `xz` are local `.airp` packages under `packages/local`. AirCake
installs them with the app, so a fresh image has them. Extraction is
traversal-guarded: absolute or `..` entries are refused before
anything is unpacked, and archive contents are never executed.
Window scans `~/Downloads` (+ home, `~/Documents`).
CLI: `list <archive>`, `extract <archive> [dest]`,
`create <out.zip|out.tar.gz|out.7z> <paths...>`, `--window [archive]`,
`open <archive>`.
`flarium-archive.desktop` runs `--window %f`, so double-clicking an archive
passes its path. The window shows that archive's entries and its EXTRACT
button extracts it. An archive that cannot be read fails with an error instead
of opening the empty cabinet.

## Packaging and image build

Each app is its own MIT Rust project under `apps/flarium-*`
(`Cargo.toml`, `src/main.rs`, `qml/main.qml`, `.desktop` entry and
SVG icon). They use the Rust standard library only: no crates.io
dependencies and no C.

- `scripts/build-flarium-apps.sh` builds all five for
  `x86_64-unknown-linux-musl` into `cache/flarium-apps/bin/`.
- `scripts/package-flarium-apps.sh` packages each app as a real `.airp`
  with AirP (`flarium-notes-0.2.0.airp`, ...): `package.json`, binary,
  QML window, `.desktop` entry and SVG icon in `files/`, plus the icon at
  the archive root. It writes the `.airp` files to `packages/local/files/`,
  their local-index metadata to `packages/local/meta/<name>/package.json`,
  updates `packages/local/checksums.txt`, and builds
  `flarium-apps-defaults` (the system and skel `mimeapps.list` plus
  `/usr/local/bin/flarium-apps-check`). The GitHub image workflow runs this
  script before `kde-rootfs.sh`, so the image always carries the apps built
  from the current `apps/` sources.
- `scripts/kde-rootfs.sh` copies `packages/local/files/*.airp` and
  `packages/local/meta/` into a temporary signed local index and installs
  the five apps plus `flarium-apps-defaults` with AirCake during the
  image build, for the full and small installer rootfs. A fresh clone
  needs no Rust build for the apps: the `.airp` files are committed. The
  local packages also travel in the image at
  `/usr/share/flarium/aircake-local/`, so setup and Desktop Mode can
  install the same packages from the local index on the running machine.
  The installed binaries are also in `/usr/local/bin`, so Minimal/tty
  keeps the CLI path.
- `flarium-apps-defaults` sets `/etc/xdg/mimeapps.list` and
  `/etc/skel/.config/mimeapps.list`: text files open in Flair Notes and
  archive files open in Flair Archive, and both `.desktop` entries pass the
  clicked path with `%f`. `image/png` stays with Gwenview (org.kde.gwenview.desktop),
  as do the other images. Firefox, Okular and Dolphin keep their types.
- Kate, Ark and Spectacle are no longer in `PACKAGES_APPS` for Full and
  no longer installed by the Light, Full, Minimal or Mobile profiles.
  The image build asserts they are absent. Gwenview and Okular stay
  installed because Flair has not replaced them yet.
- `rootfs-kde/flarium-spacecheck` and
  `rootfs-kde/flarium-installer-session` run
  `/usr/local/bin/flarium-apps-check` at boot. It proves each binary
  starts with `--version`, that `aircake installed` and the AirCake db
  list all five as installed packages from the local index, that the MIME
  defaults are set, and that kate, ark and spectacle are absent. It also
  builds real `.zip`, `.tar.gz` and `.7z` files with known contents, runs
  `flarium-archive list`, `extract` and `create` on them, and checks that
  the extracted files match the inputs. It opens a real text file and a real
  `.zip` through the exact `Exec` lines of the Notes and Archive desktop
  entries with a clean `HOME`, and checks that each app read the file and
  wrote its contents or entry names into the QML window data (the installer
  boot has no compositor, so the rendered window is not visible there).
  `rootfs-kde/flarium-installer-session` prints a failing check as a `FATAL`
  line on the serial port, so the boot smoke fails when these checks do not
  pass.
