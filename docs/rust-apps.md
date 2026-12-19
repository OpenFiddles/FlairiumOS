# Flarium's own Rust apps: replacing the bundled KDE apps

Direction (Alyshia, 2026-12-11): *"Develop apps on the system… Replace the
app, except Firefox, and make more rust apps, and more."*

Flarium ships its own apps, written in Rust, in place of the bundled KDE
applications — so the desktop people touch is Flarium's, with the Ember look,
on desktop and Mobile alike. **Firefox stays.** It is the browser, it is not
replaced, not forked, and not wrapped; every plan below leaves it exactly as
it is.

This is a plan, not a schedule. Each app is useful on its own, each ships
alongside the KDE app it will replace, and nothing is removed until its
replacement has earned the default (see "Migration" below). If we stop
halfway, FlairiumOS still works — it just has some Flarium apps and some KDE
apps, which is where we are today anyway.

## Where we actually are

The shipped app set is named in `scripts/kde-rootfs.sh`:

- `PACKAGES_PLASMA="plasma-desktop plasma-workspace kwin plasma-integration
  plasma-nm plasma-pa konsole dolphin systemsettings kdialog"`
- `PACKAGES_APPS="firefox kate gwenview ark okular spectacle xdg-user-dirs"`

Discover is deliberately absent (the panel pins Dolphin/Konsole/Settings/
Firefox instead of the stock Discover pin). Profiles change the shell around
the apps, not the apps: Full is Plasma, Light is Xfce, Minimal is a TUI
desktop, Mobile is Plasma Mobile (see [setup-profiles.md](setup-profiles.md)).

Flarium already writes Rust. Proven with the Rust toolchain used for the
rootfs (earlier in the Alpine chroot, now in the AirBase/AirCake build;
std-only, small stripped binaries, no crates.io needed):

- **flarium-setup** — a QML window (Plasma applet shown by `plasmawindowed`,
  the flarium-about pattern) with a Rust backend, plus a ratatui TUI for
  Minimal/tty.
- **AirP** — the package creator (`init`/`create`/`make`/`push`/…), its own
  Rust project, shipped as an `.airp` through AirCake.
- **flarium-notes** — the proof app for this document, being built now as its
  own Rust project: Rust backend CLI + QML window, packaged with AirP,
  installed by AirCake. It is the Kate replacement and the template every
  later app copies.
- AirCake is now Rust and builds the desktop rootfs from signed indexes
  ([replacing-apk.md](replacing-apk.md)); the runtime `aircake.py` copy is still
  installed in the image. `flarium-update` is shell and now updates through
  AirCake only (issue #55 removed its apk paths).

So the pattern is not hypothetical. This document generalises it.

## Inventory: what ships today

| App | Package list | Role today | Verdict |
| --- | --- | --- | --- |
| Firefox | `PACKAGES_APPS` | Browser | **Keep. Explicitly not replaced.** |
| Dolphin | `PACKAGES_PLASMA` | File manager | Replace → Flarium Files |
| Konsole | `PACKAGES_PLASMA` | Terminal | Replace → Flarium Terminal (last, hardest) |
| System Settings | `PACKAGES_PLASMA` | Settings | Replace page by page → Flarium Settings |
| kdialog | `PACKAGES_PLASMA` | Script dialogs | Replace our calls → built-in Flarium dialogs |
| Kate | `PACKAGES_APPS` | Text editor / notes | Replace → Flarium Notes (proof app, in flight) |
| Gwenview | `PACKAGES_APPS` | Image viewer | Replace → Flarium Photos |
| Ark | `PACKAGES_APPS` | Archive manager | Replace → Flarium Archive |
| Okular | `PACKAGES_APPS` | PDF / document viewer | Replace → Flarium Docs |
| Spectacle | `PACKAGES_APPS` | Screenshots | Replace → Flarium Shot |
| Discover | — (absent) | App store | Fill the gap → Flarium Store (AirCake GUI) |
| xdg-user-dirs | `PACKAGES_APPS` | User folders | Keep (plumbing, not an app) |

Plasma itself — `plasma-desktop`, `plasma-workspace`, `kwin`,
`plasma-integration`, `plasma-nm`, `plasma-pa` — is the shell, not an app,
and is out of scope here. This document replaces applications, not Plasma.

## The replacement map

Each replacement is a Flarium app with a plain name, an Ember look, a Rust
backend, and a QML window (toolkit reasoning below). "Rust approach" is what
the backend owns; the QML side is presentation and input.

### Kate → Flarium Notes *(proof app, in flight)*

Notes first, editor second: a notes list plus a plain-text/Markdown editor
that opens any text file Kate would. Backend owns the notes store, file
read/write, search, autosave, and a CLI (`list`, `show`, `new`, …) so the
same logic is testable headless and usable from Minimal. QML owns the list,
the editor surface, and touch-friendly navigation. Deliberately not a Kate
clone: no LSP, no plugins, no split-view IDE ambitions in v1. If people need
an IDE they can `aircake install` one later; Notes is for writing things down
and editing config files without fear.

### Spectacle → Flarium Shot

Small and bounded, which is why it goes early. Backend does capture: on
Wayland via the xdg-desktop-portal Screenshot API over D-Bus, on X11
directly over the X11 wire protocol from Rust (no external tool). Modes: full screen,
window, region; delay timer; save to `~/Pictures/Screenshots` with a sane
name; copy to clipboard. QML is the picker overlay and a small
preview/annotate step (crop, arrow, blur — only if cheap). PrintScreen key
binding switches over with the default (see Migration).

### Ark → Flarium Archive

Backend owns listing, extracting, and creating archives by driving tools
already in the base system (`tar`, and `bsdtar`/`unzip`/`zip` if we add them
as declared dependencies) rather than reimplementing formats in std-only
Rust — std has no zip/tar. Formats for v1: `.tar`, `.tar.gz`, `.tar.xz`,
`.zip`; `.7z`/`.rar` only if a tool we ship reads them. Safety is the real
work: refuse absolute paths and `../` escapes on extract (the same staged,
hash-checked discipline AirCake already applies to `.airp` unpacking), never
overwrite without asking. QML is the file list, extract/create dialogs, and
progress. Double-clicking an archive in Files opens Archive; "Compress…"
in Files calls it too.

### Discover → Flarium Store *(fills an existing gap)*

Discover is not installed, so today there is no graphical way to browse
packages at all — the Store is not a replacement so much as the missing
piece, and it makes AirCake visible. Backend is a thin, honest layer over
AirCake: it needs machine-readable output from AirCake (`aircake --json` for
`list`/`search`/`info`/`installed`/`outdated`), which is a small AirCake
change worth doing for its own sake. Install/remove/upgrade run through
`doas` with the password prompt shown, never silently. QML is browse,
search, app pages (icon, description, version, size), installed list, and
updates. The Store shows AirCake packages only; it does not pretend to be an
apk frontend (see [replacing-apk.md](replacing-apk.md) for that road).

### Gwenview → Flarium Photos

Qt already decodes the image formats, so QML's `Image` element does the
heavy lifting for display; the backend owns the library side: scanning
`~/Pictures`, thumbnails (generated once, cached), EXIF basics (date,
dimensions, camera), albums as folders, delete-to-trash, set-as-wallpaper.
V1 is view, browse, zoom, slideshow, rotate, crop-if-cheap. No RAW pipeline,
no face recognition, no cloud sync. On Mobile the same app is the gallery:
big touch targets, swipe between photos, share sheet later.

### Dolphin → Flarium Files *(the flagship)*

The app people judge the desktop by, so it gets the most care and the
longest alongside-period. Backend owns the filesystem operations as a
testable CLI/library: list (with metadata), copy/move/rename/delete,
trash (freedesktop trash spec, so Dolphin and Files agree during the
transition), search by name, open-with resolution via mimeapps, and
progress + cancellation for big copies. QML owns icon/list views, sidebar
(places, drives), breadcrumbs, previews, drag-and-drop, and the context
menu (Open in Terminal, Compress with Archive, Properties). V1 scope is
**local files only**: no KIO protocols (`smb://`, `sftp://`, …), no split
view, no embedded terminal. Network shares and removable-media polish come
after the local core is boring. Files is also where the other Flarium apps
meet: it opens Notes, Photos, Docs, Archive, and Firefox by mime type.

### Okular → Flarium Docs

PDF rendering is the hard part and Rust std does not do it. The pragmatic
route is Qt's PDF module (`QtPdf` / `PdfDocument` in QML, if a
`qt6-qtpdf` `.airp` package is available in the rootfs — verify before
committing) for
rendering, with the Rust backend owning the library (recent documents,
bookmarks, reading position), text search/selection plumbing, and other
formats only as they prove cheap (plain text and Markdown open in Notes,
images in Photos; Docs is PDF-first). Annotations and form-filling are
explicitly later; Okular stays installed until Docs covers reading,
searching, zooming, and printing. If `qt6-qtpdf` is not available, the
fallback is rendering pages with a shipped tool (`pdftoppm` from poppler)
in the backend — slower, but honest, and it keeps the QML side identical.

### System Settings → Flarium Settings *(page by page)*

System Settings is not one app, it is forty. We do not rewrite forty pages;
we build Flarium Settings with the pages Flarium users actually touch —
Appearance (Ember theme, wallpaper, accent), Display, Sound, Network,
Users, Desktop profile/mode (folding in flarium-setup's mode screen),
About (folding in flarium-about), Updates (folding in flarium-update) — and
link out to System Settings for everything else during the transition.
Backend reads/writes the same config files Plasma reads (`~/.config`,
`/etc/flarium/setup.conf`), so both settings apps stay consistent while
they coexist. `systemsettings` leaves `PACKAGES_PLASMA` only when the
link-outs are gone, which may be never for exotic hardware pages — and
that is acceptable if the pages people open weekly are Flarium's.

### kdialog → built-in Flarium dialogs

Our own scripts call `kdialog` for prompts. Those calls move to a small
`flarium-dialog` helper (QML window, Rust or shell launcher, exit code +
stdout contract like kdialog's: yes/no, input, password, file picker,
message). Only *our* callers migrate; `kdialog` stays installed while any
shipped script or third-party app might call it, and leaves last, quietly,
when nothing does.

### Konsole → Flarium Terminal *(last, hardest)*

A terminal is a VT emulator plus a PTY plus input-method, selection,
scrollback, and colour fidelity — the deepest single app on this list, and
the one where a half-done replacement hurts most because it is also our
debugging tool. Backend owns the PTY and the VT state machine; that state
machine is the whole project. Std-only Rust means writing it ourselves;
the alternative is vendoring a proven crate (e.g. a `vte`-style parser)
under the vendoring rules below, which is probably the right call here and
nowhere else. QML renders the cell grid — which needs care to stay fast and
crisp — or the window is the one place we reconsider the toolkit (below).
Tabs, profiles, split panes, and search are parity items, not v1. Konsole
stays the default, pinned and unapologetic, until Terminal survives daily
use by us. Nobody's workflow breaks for this app.

### Firefox → Firefox

Kept. Pinned. Default browser in mimeapps. The Store does not offer a
"Flarium Browser", Files opens links in Firefox, and no roadmap item
depends on replacing it. If a future Flarium web view is ever needed inside
an app (help pages, Store descriptions), that is an embedded view, not a
browser replacement.

### And more: apps with no KDE predecessor

"Make more rust apps, and more" also means new apps, not only replacements.
Candidates, roughly by value: **Welcome** (first-run tour + hub linking
Store, Settings, help — the front door), **Clock** (alarms/timer/stopwatch,
a Mobile staple), **Calculator**, **Tasks** (simple to-dos, syncs with
nothing, proudly), **Music** (local files, Qt Multimedia decode, backend
library), **Care** (updates, backup, storage health — flarium-update with a
face), and small games as toolkit playgrounds. Each follows the same
pattern; none blocks a replacement.

## Toolkit: QML window + Rust backend, and why

The proven shape is flarium-setup's: a **QML window** for presentation and a
**Rust backend** (CLI subcommands, JSON in/out) for logic. The alternatives
were considered against how we actually build: AirBase/AirCake rootfs, Rust
toolchain, musl-compatible target, offline-friendly, Qt 6.8 / Plasma 6.3.6
already in the image, X11
session today with Wayland (Mobile already, desktop eventually), touch on
Mobile.

| Option | Build in chroot | Size | Plasma/Mobile fit | Wayland/X11 | Touch | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| **QML + Rust backend** | Backend std-only Rust (proven); QML is interpreted, no compile | Backend ~1 MB; Qt already paid for | Native: same Qt/Kirigami-style look as Plasma + Plasma Mobile | Qt handles both; KWin is home turf | Qt Quick touch + responsive layouts | **Primary** |
| egui (eframe) | Crates.io deps (winit, glow/wgpu) to vendor; GL stack | Several MB, own renderer + fonts | Foreign look; no Plasma theme, no Kirigami | winit on both, but X11/Wayland quirks are ours to fix | Workable, not native-feeling | Niche (below) |
| iced | Heavy dep tree (wgpu); long compiles in chroot | Largest of the list | Foreign look, Elm-style widgets | Same winit caveats | Workable | Not now |
| Slint | Dep + DSL compiler; check licence terms for our distribution | Small, fast | Custom look, not Plasma | Good on both | Good | Revisit if QML IPC bites |
| gtk-rs (GTK 4) | Bindings + GTK dev libs; long builds | GTK stack on top of Qt image | Looks like GNOME on a Plasma desktop; poor Mobile story | GTK on both | Good | No |

Reasons QML + backend wins here, specifically:

- **It is already proven on this system.** flarium-setup's window and
  flarium-about run today via `plasmawindowed`; flarium-notes is being built
  the same way. No new toolchain risk.
- **The expensive part is already installed.** Qt 6, QML, image formats,
  PDF (verify), multimedia, and Plasma's theme come with the desktop. A
  Flarium app adds a ~1 MB Rust binary and some QML files, not a second
  GUI stack. On a 3.2 GiB rootfs that matters.
- **One app, desktop + Mobile.** Plasma Mobile is QML/Kirigami; responsive
  QML (sidebar on desktop, bottom bar / stack on a narrow screen, ≥44 px
  touch targets) serves both from one codebase. No other option gives us
  Mobile for free.
- **The backend stays honest Rust.** Logic is a CLI with JSON output:
  unit-testable headless, scriptable, reusable from Minimal/TUI, and the
  QML can be iterated without recompiling. Std-only keeps builds offline
  and reproducible in the chroot.
- **Wayland future is Qt's problem, already solved.** KWin Wayland +
  Qt Quick is the native path; X11 works today through the same code.

Known costs, stated plainly:

- **IPC is the weak seam.** Today's pattern is one-shot: launcher
  substitutes data into the QML, the window writes a choice file, the
  launcher runs the backend. That is enough for setup/about, thin for
  Notes, and not enough for Files/Terminal streaming. The `flarium-ui`
  work below must settle a real channel — candidates: backend as a small
  local daemon speaking JSON over a Unix socket with a QML-side bridge,
  Plasma's executable DataEngine for command/response, or (heaviest)
  cxx-qt bindings. Prototype it in Notes, decide before Files. This is the
  single biggest technical risk in the plan.
- **QML is not Rust.** UI code is a second language, dynamically typed,
  with weaker tooling. Keeping *all* logic in the backend and QML as a
  thin view is the discipline that makes this acceptable.
- **`plasmawindowed` is a launcher, not an app framework.** Window
  identity, taskbar grouping, single-instance, and file-open arguments
  (`flarium-notes file.txt` from Files) need the launcher + `.desktop`
  plumbing in `flarium-ui` to feel like real apps.

Where the others still fit:

- **egui** for self-contained, canvas-y things where native look does not
  matter and one static binary is the point: small games, a Minimal-profile
  graphical tool, visualisers. Not for core apps.
- **iced** — nothing on the current list needs it; revisit only if a future
  app wants a fully-Rust retained UI and can pay the build/size cost.
- **TUI (ratatui, as in flarium-setup)** remains the Minimal-profile answer:
  every backend CLI should be usable from a tty, and flagship apps
  (Notes, Files, Store) may grow TUI front-ends later. The backend-first
  design is what makes that cheap.

Vendoring rule, applying to every app: std-only by default. A crate is
allowed when it replaces real risk (Terminal's VT parser is the standing
example), and then it is vendored into the app repo with its licence, pinned
in `Cargo.lock`, and builds offline in the chroot — no crates.io fetch at
image-build time.

## Priority order

Ordered by value ÷ (effort + risk), with gap-filling and learning first:

1. **Flarium Notes** — proof app, already in flight. Settles the template:
   backend CLI + JSON, QML window, `.airp` packaging, mimeapps switch.
2. **`flarium-dialog` + `flarium-ui` foundations** — small, unblocks every
   later app, removes our kdialog calls.
3. **Flarium Shot** — tiny, bounded, visible every day; exercises capture
   on X11 and Wayland early, while it is still cheap to learn.
4. **Flarium Archive** — bounded, safety-critical in a useful way, and
   Files will want it. Needs `aircake --json`-style discipline in reverse:
   clean CLI, clean errors.
5. **Flarium Store** — fills the Discover gap, showcases AirCake, and is
   the app that makes "more apps" real for users. Needs `aircake --json`.
6. **Flarium Photos** — moderate; mostly library + QML. First real
   Mobile-gallery test of responsive design.
7. **Flarium Files** — the flagship; starts only after the IPC question is
   settled by Notes/Store/Photos experience. Long alongside-period.
8. **Flarium Docs** — after Photos (same library pattern); gated on
   verifying `qt6-qtpdf` or the poppler fallback.
9. **Flarium Settings** — incremental pages, can start any time after
   `flarium-ui`; finishes whenever the link-outs run out. Appearance +
   About + Updates pages first (they fold in existing Flarium pieces).
10. **Flarium Terminal** — last. Konsole is good, Terminal is hard, and
    nothing else depends on it.
11. **New apps** (Welcome first) — interleaved whenever a replacement is
    blocked; Welcome ideally lands before any default switches, so new
    users meet Flarium apps on purpose.

## Shared foundation: `flarium-ui`

Every app copying the last app's QML helpers is how this rots. One shared
piece, versioned and packaged like everything else:

- **Ember theme**: colours, typography, spacing, corner radii, icon set —
  one source the Plymouth splash, setup window, and every app draw from
  (see [flarium-look.md](flarium-look.md)).
- **QML components**: app window shell, sidebar/bottom-bar navigation,
  list/grid delegates, empty states, dialogs (the `flarium-dialog` set),
  toasts, progress, search field — responsive by default, touch targets
  sized for Mobile, keyboard navigation for desktop.
- **Backend contract**: the IPC/JSON convention (request/response shapes,
  error format, progress events, cancellation), a small Rust helper crate
  (`flarium-ui` crate) for argument parsing, JSON emit/parse, config and
  XDG paths, logging — std-only, vendored into each app or shipped as a
  shared `.airp` dependency via AirCake `requires`.
- **Settings + i18n plumbing**: per-app config under `~/.config/flarium/`,
  one translation format and string-extraction habit from day one, even
  while everything ships in English. Retrofitting i18n is misery; carrying
  the plumbing is cheap.
- **App plumbing**: `.desktop` file template, icon sizes, mimeapps
  registration, single-instance/file-open forwarding, About dialog.

`flarium-ui` is extracted from flarium-notes once Notes works — not designed
in the abstract first. The second app (Shot) is its first real test.

## Packaging: one project per app, AirP + AirCake

Following AirP, flarium-setup, and flarium-notes: **each app is its own
project/repo** (own `Cargo.toml`, MIT licence, README, tests), built for the
AirBase rootfs, and shipped as an `.airp` created by **AirP** and installed
by **AirCake** from the public package repository. AirP creates packages,
AirCake manages them — that split does not blur for apps either
(see [airp.md](airp.md), [aircake.md](aircake.md)).

- Package names: `flarium-notes`, `flarium-files`, `flarium-terminal`,
  `flarium-photos`, `flarium-archive`, `flarium-docs`, `flarium-shot`,
  `flarium-settings`, `flarium-store`, `flarium-ui` (shared payload).
- Payload mirrors `/usr/local`: binary in `bin/`, QML + assets in
  `share/flarium/<app>/`, `.desktop` in `share/applications/`, icons in
  `share/icons/`. Format-2 metadata declares `requires` (e.g.
  `flarium-ui`), `provides` where an app satisfies a role, and conflicts
  only where truly exclusive.
- The image build preinstalls the default set by running AirCake against
  the repository (or a local `.airp` directory) during rootfs assembly, so
  "bundled" and "installed later" are the same packages, verified the same
  way. Removing a KDE app from `PACKAGES_APPS`/`PACKAGES_PLASMA` and adding
  its Flarium replacement to the preinstall set is one reviewed change.
- Updates ride the existing road: new `.airp` in the repository →
  `aircake upgrade` / `flarium-update` → Store shows it. No app ships its
  own updater.

## Desktop + Mobile: same app

Mobile is a profile, not a fork. Each app is one QML codebase with
responsive layout: wide window → sidebar + content; narrow/portrait →
stack navigation + bottom bar; hover affordances always have a touch
equivalent; text fields, pickers, and dialogs are touch-sized. Backends are
identical binaries. An app is not "done" until it has been run at phone
width (the Mobile profile in the chroot/VNC stream is the test bench) and
at desktop width, with keyboard-only and touch-only passes. Light (Xfce)
runs the same apps — Qt apps under Xfce are fine, they just bring the Ember
theme with them; Minimal uses the backend CLIs/TUIs.

## Migration: alongside, then default, then removal

No big-bang switch. Per app, three stages:

1. **Alongside.** Flarium app is packaged, in the Store, and preinstalled
   next to the KDE app. KDE app stays default and pinned. We use the
   Flarium app daily; bugs get filed against parity checklists below.
2. **Default.** When the parity checklist passes: switch the defaults —
   `mimeapps.list` in `/etc/skel` (and existing users via a one-time
   migration note, never silently rewriting a user's choices), panel pins,
   key bindings (PrintScreen → Shot), "Open Terminal Here" → Terminal,
   Settings entry points. KDE app remains installed as the fallback, one
   right-click → Open With away.
3. **Removal.** After a release cycle as default with no rollback: remove
   the KDE package from `PACKAGES_APPS` (or `PACKAGES_PLASMA` for Dolphin/
   Konsole/System Settings/kdialog — checking Plasma package dependencies
   first, since some may be pulled back in as dependencies and need
   explicit handling). Image gets smaller; the Store can still offer the
   KDE app via apk while apk exists, for anyone who wants it back.

Rollback at any stage is reverting the default switch — which is why stage 2
and stage 3 are never the same change. Firefox is untouched by all of this:
it is default browser before, during, and after.

## Parity checklists (brief)

An app takes the default only when its list passes. "Passes" means tested
in the chroot/VNC stream and, for Files/Terminal/Settings, on a booted
image — not just "the code exists".

- **Notes** (vs Kate): open/edit/save any text file incl. from Files;
  autosave + crash recovery; search in file and across notes; syntax
  highlighting for common types; word wrap, line numbers, find/replace;
  opens big files without hanging; Mobile layout usable.
- **Shot** (vs Spectacle): full/window/region capture on X11 *and*
  Wayland; delay; save + clipboard; PrintScreen binding; works on Mobile.
- **Archive** (vs Ark): list/extract/create tar, tar.gz, tar.xz, zip;
  path-escape refusal tested; overwrite prompts; progress + cancel;
  Files integration (open archive, Compress…).
- **Store** (vs Discover-absent): browse/search/info/installed/updates
  from AirCake JSON; install/remove/upgrade with doas prompt; error
  surfacing (offline, bad signature/hash, conflicts); no silent failures.
- **Photos** (vs Gwenview): browse folders, thumbnails cached, zoom/pan,
  slideshow, rotate, delete-to-trash, set wallpaper; common formats
  (JPEG/PNG/WebP/GIF); Mobile swipe gallery.
- **Files** (vs Dolphin): local browse icon/list, sort, search by name;
  copy/move/rename/delete/trash with progress + cancel + undo-where-cheap;
  open-with by mime type; sidebar places + removable drives; drag-and-drop
  in/out; properties; keyboard navigation; no data-loss bugs open.
- **Docs** (vs Okular): PDF open/render/zoom/search/select-text/print;
  bookmarks + reading position; large PDFs scroll smoothly; Mobile
  reading layout.
- **Settings** (vs System Settings): Appearance, Display, Sound, Network,
  Users, Mode, About, Updates pages work and write real config; remaining
  pages link out cleanly; no page that half-applies a change.
- **Dialogs** (vs kdialog): every in-tree caller migrated; exit-code/stdout
  contract tested; password prompt never echoes or logs.
- **Terminal** (vs Konsole): correct VT behaviour under vim/htop/tmux/
  ssh; 256-colour + truecolour; scrollback + search; copy/paste; tabs;
  resize reflow; input method; survives a week as our own daily terminal.

## Risks

- **IPC seam** (above): if the QML↔backend channel is clumsy, every app
  inherits the clumsiness. Mitigation: settle it in Notes/`flarium-ui`
  before Files; keep backends CLI-first so the channel can change without
  rewriting logic.
- **Scope creep toward KDE parity.** Dolphin/Kate/Okular have decades of
  features; chasing all of them stalls everything. Mitigation: parity
  checklists are the contract — "good Flarium app", not "clone". The KDE
  app stays available via the Store/apk for power users.
- **Plasma dependency gravity.** Removing `dolphin`/`konsole`/
  `systemsettings` from `PACKAGES_PLASMA` may not remove them if Plasma
  packages depend on them, and some Plasma features assume them (e.g.
  "Open Terminal Here"). Mitigation: check the apk dependency graph at
  removal time; treat stage 3 as optional per app — default-switching is
  the win, removal is the bonus.
- **X11 → Wayland transition** lands in the middle of this work (Plasma's
  X11 session is going away upstream). Mitigation: QML/Qt is the native
  Wayland path; Shot and Terminal are the only apps with real
  display-server surface, and both are sequenced with that in mind.
- **One maintainer, many apps.** Ten apps is a lot of surface. Mitigation:
  `flarium-ui` shared code, backend-first design, small v1s, and the
  alongside-stage means an unfinished app never blocks a release.
- **Mobile neglect.** Desktop-first habits produce phone-hostile apps.
  Mitigation: phone-width + touch pass is in every parity checklist, and
  Photos/Notes are Mobile-first proving grounds.
- **Trust/packaging.** More `.airp` packages means the repository and
  AirCake verification matter more, not less. Mitigation: existing
  hash-verified staged install, `aircake verify`, and the signing work in
  [replacing-apk.md](replacing-apk.md) — apps do not get a weaker path
  because they are ours.

## Status update (2026-12-12)

Notes 0.1.0 published. Store, Settings, Shot, and Archive 0.1.0 are
built (Rust + Ember QML, Notes pattern), `.airp`-packaged, verified,
AirCake-installed and screenshot-verified in the chroot; publish
bundle staged. Details: [flarium-apps.md](flarium-apps.md).
