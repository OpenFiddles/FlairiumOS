# Flarium apps

FlairiumOS's own default apps: Rust backend (std-only, musl) + solid
Ember QML window via plasmawindowed — same window on Plasma and
Plasma Mobile, CLI for Minimal/tty. The Notes pattern, every time.
Firefox stays. Design: solid Ember (dark ink, ember orange), no
liquid glass.

| App | Replaces / fills | Status |
| --- | --- | --- |
| Flarium Notes | Kate | 0.1.0 published, AirCake-installed |
| Flarium Store | Discover (absent) | 0.1.0 built + staged |
| Flarium Settings | System Settings (page by page) | 0.1.0 built + staged |
| Flarium Shot | Spectacle | 0.1.0 built + staged |
| Flarium Archive | Ark | 0.1.0 built + staged |

## Flarium Store 0.1.0

The AirCake frontend. AirP creates packages, AirCake manages them,
the Store is the friendly face — it never reimplements package
management. Reads AirCake's cached index
(`/var/lib/aircake/index-cache.json`) and installed db
(`db.json`); Install/Remove shell out to `aircake -y install/remove`.
CLI: `list`, `search <q>`, `installed`, `install|remove <pkg>`,
`update`. No cached index yet: the window offers "Fetch index".

## Flarium Settings 0.1.0

Everyday pages, ours: Appearance (Ember/Breeze Dark colour scheme),
Desktop Mode (opens the profile picker), Night Light (KWin Night
Color toggle), Wallpaper (re-apply Ember), Updates
(`flarium-update check`), About, and an honest link out to KDE
System Settings for the other forty pages during transition.
CLI: `show`, `appearance ember|breeze`, `night on|off`.

## Flarium Shot 0.1.0

Screenshots: full screen, active window, region, 3s delayed, plus
recent shots. Capture engine is spectacle on X11 / grim on Wayland
(already in the image); Shot owns UX, naming
(`~/Pictures/Screenshots/shot-<epoch>.png`), and the recent list.
CLI: `full|window|region [out.png]`, `delayed [secs]`, `list`.

## Flarium Archive 0.1.0

zip / tar / tar.gz / tar.xz / 7z: list, extract, create. Engines
are unzip/zip, tar, 7z (already in the image). Extraction is
traversal-guarded: absolute or `..` entries are refused before
anything is unpacked, and archive contents are never executed.
Window scans `~/Downloads` (+ home, `~/Documents`).
CLI: `list <archive>`, `extract <archive> [dest]`,
`create <out.zip|out.tar.gz|out.7z> <paths...>`.

## Packaging

Each app is its own MIT Rust project (`~/workspace/flarium-*`),
packaged with AirP (`airp make` / `airp verify`), installed with
AirCake. Payload: backend + `-window` launcher in `files/bin/`,
QML in `files/share/flarium/`, `.desktop` in
`files/share/applications/`. ~200 KB per `.airp`, x86_64 for now
(aarch64 when the image goes there).

Staged publish bundle (2026-12-12):
`~/workspace/staging/flarium-apps-2026-12-12/` — copy `packages/*`
and `releases/*.airp` into flairium-packages, regenerate the index
(14 → 18 packages), push, verify with `aircake update && aircake
install …` in the chroot.

Verified 2026-12-12 in the chroot: cargo tests pass (6), all four
`.airp` verify, AirCake local install + `aircake verify` ok, Store
lists real index/installed state, Archive create/list/extract
round-trip + traversal guard refuses `../evil.txt`, all four
windows screenshot-verified rendering real data. Not yet:
click-through of every action button, Mobile-width pass, Kate/Ark/
Spectacle stay installed until these earn default (rust-apps.md
migration rule).
