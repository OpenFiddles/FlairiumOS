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
`delete <id>`, `trash`, `trash --empty [--older-than <days>] [--dry-run] [--json]`, `restore <id|title>`, `pin <id|title>`,
`unpin <id|title>`, `duplicate <id|title> [new title]`,
`merge <id|title> <id|title> [--title <new title>] [--json]`,
`rename <id|title> <new title>`, `export <id|title> [output-dir]`,
`import <file.md|.txt> [title]`,
`search <text>`, `replace <old> <new> [--write] [--json]`,
`stats [id|title] [--json]`, `goal <id|title> <target-words> [--json]`,
`outline <id|title> [--json]`, `tags [tag] [--json]`,
`links [id|title] [--json]`,
`--window [file]`, `open <file>`.
`replace` finds the exact text `<old>` across every live note and
previews the change without writing; `--write` rewrites the notes that
hold it, and `--json` gives each affected note's `id`, `title` and
number of `places` changed (plus totals `changed`, `places` and
`skippedTrash`). An empty `<old>` or `<old>` equal to `<new>` is
refused. Only the matched text changes: line endings, trailing
newlines and every other byte stay as they were, and a note with no
match is never rewritten. Trashed notes stay out and are counted as
skipped. Plain text says how many places and notes would change (or
did change) and how many trashed notes were skipped.
`outline` lists a long note's markdown headings (`#` to `######`)
indented by level with 1-based line numbers, so a section is easy to
jump to; headings inside fenced code blocks, a `#` with no space
after it, and empty headings are plain text, not sections, and a note
with no headings says so plainly. The window has an OUTLINE button
beside the editor that opens a scrollable outline panel for the text
in the editor, indented by level with each heading's line number and
the same plain line when there are no headings. The panel reads the
editor text each time it opens and uses the same heading rule as
`outline`, and it closes when the note selection moves so it never
shows another note's headings.
`stats` counts words/chars/lines per live note (trashed notes excluded)
with a reading-time estimate at 200 words a minute, rounded up; an
empty note reads in 0 seconds, never "under a minute". It also reports
checklist progress for markdown task lines (`- [ ]` / `- [x]`, `*`/`+`
bullets and nested indents count, `[X]` is done) as `checklist_done` /
`checklist_total` per note and in totals; markers inside fenced code
blocks, inline in a sentence, or malformed (`- []`, `- [ ]nospace`)
never count, and plain output only mentions a checklist when a note
has one. The window's note list shows the same word count, reading
time and checklist progress under each title. Under the editor, a live
count (words/chars/lines plus reading time, same rules) updates as you
type and adds "unsaved edits" while the editor text differs from the
saved note.
`tags [tag] [--json]` is a read-only #tag index over live notes:
a tag is `#word` starting a word and holding a letter, so headings
(`# Title`), issue numbers (`#123`), mid-word hashes (`C#`) and
tags inside fenced code blocks never count; names fold to lowercase
and a note counts once per tag. With no argument it lists every tag
most-used first with its notes; with a tag (the `#` is optional) it
lists just that tag's notes, and an unused tag says so plainly.
Nothing is stored — the index is read from the bodies each time, so
it cannot drift. Trashed notes stay out and `--json` counts them as
`skippedTrash`.
The window shows the same rows in its index column (top 8, with a
plain "+N more" line when there are more); tapping a tag filters the
note list to that tag, tapping it again clears, and each note's
subtitle lists its own tags. With no tags it says so and how to
start one.
`links [id|title] [--json]` is a read-only [[Title]] link index:
`[[Title]]` and `[[Title|label]]` in a body link that live note
(case-insensitive title match); links inside fenced code blocks
never count and repeats count once. With a note it lists that
note's outgoing links plus its "linked from" backlinks; with no
argument it lists every link in the notebook with a broken count.
A target with no live note is broken and named, a target shared by
several live notes is ambiguous with all matches named — neither
is guessed or hidden. Nothing is stored; trashed notes stay out
both ways and `--json` counts them as `skippedTrash`.
The window's LINKS panel shows the open note's outgoing links and
backlinks from the saved bodies (the same rows as `links --json`,
and it says SAVE then reopen to refresh); broken and ambiguous
targets are named, and tapping an ok target, an ambiguous match,
or a backlink opens that note.
`goal <id|title> <target-words> [--json]` reports word-goal progress
for one live note — words so far, target, remaining, floored percent
(never capped, so 150/100 reads 150%) and whether it is reached. It is
read-only: the target is given each time and nothing is stored. A
zero, negative or non-numeric target and extra words are refused
(exit 2); an unknown or trashed note exits 1. The window's editor
face has a word-goal control (target field and GOAL button) that
shows words so far, target, remaining, the floored percent and a
plain line when the goal is reached. It counts with the same word
counter as `goal` and `stats` and refuses a bad target with the same
words as the command. The target is entered each time and is not
stored, and the window says so.
Counts are local only — nothing leaves the machine. Delete is undoable: it moves the note
into `.trash/` inside the notes store (the window button says TRASH),
`trash` lists what is in there, and `restore` brings a note back —
with a fresh suffixed id if a live note already uses its old one, so
restoring never overwrites. Nothing empties the trash automatically.
`trash --empty` removes every trashed note and reports how many went;
`--older-than <days>` removes only trashed notes whose file mtime is at
least that many whole days old (fractional or non-numeric values are
refused with a non-zero exit and nothing is changed). `--dry-run` lists
what would go by id and title without removing anything. `--json`
prints a machine-readable result with `removed` (count), `kept`
(count), `bytes` (space freed) and the id and title of each removed
note. Emptying never touches live notes and never follows a symlink out
of `.trash`: only regular `*.note` files in `.trash` count. Pins for
removed notes are dropped from `.pinned`. A line is printed before
deletion; a file that cannot be removed is named, the rest still go,
and the exit code is non-zero. The window's trash view has an EMPTY
TRASH action that asks for confirmation first and uses the same code
path.
`pin` keeps a note at the top of the list (pinned group first,
newest-first inside each group; the window list marks it "pinned");
pins live in a `.pinned` sidecar in the notes store, pinning twice is a
no-op, and trashing a note drops its pin so a later restore never
resurrects one silently. `duplicate` copies a live note as a template:
same body, fresh id, original untouched, pin deliberately not copied;
without a title the copy is "<title> copy", then "copy 2", so titles
never collide. Trashed notes cannot be duplicated — restore first.
`merge` combines two live notes into one fresh note, each source a
`## <title>` section separated by `---` in the order given, so where
every line came from stays obvious; both originals are kept (trash
them yourself afterwards if you want) and neither pin is copied.
Without `--title` the merged note is "<a> + <b>", then "<a> + <b> 2",
so titles never collide; an explicit title another live note already
uses, merging a note with itself, and merging a trashed note are all
refused. `--json` reports the new `id`, `title` and source ids.
`rename` retitles a live note in place: only the title line changes,
the id (and therefore its pin) stays the same and the body is kept
byte for byte. Taking another live note's title is refused so title
lookup never turns ambiguous; renaming to its own title is a no-op.
Trashed notes cannot be renamed either — restore first. `export` writes
one live note out as a plain Markdown file (`# <title>` then the body)
named from the title slug in the output directory (default: current
directory), so it reads anywhere without FlairiumOS; an existing file
is never overwritten — the export takes a `-2`, `-3`, … suffix instead.
Trashed notes cannot be exported either — restore first. `export --all
[output-dir] [--json]` backs up the whole notebook at once: every live
note becomes its own `.md` file with the same format, slug naming and
`-2`/`-3` clash rules as the single export, and a note with an empty
slug still gets a real filename (never `.md`). The output folder is
created when missing; a path that exists but is not a directory is
refused by name. Trashed notes stay out and are counted as skipped. The
human output says how many notes were exported and how many trashed
notes were skipped; an empty notebook prints `exported 0 notes` and
exits 0. `--json` prints `exported` (count), `skippedTrash` (count),
`bytes` (total written) and a `notes` list with each note's `id`,
`title` and `path`. Each file is written to a temp name in the same
folder and renamed into place; a note that cannot be written is named,
the rest still go, and the exit code is non-zero. `import` is
export's other half: it brings a plain `.md`/`.markdown`/`.txt` file
back in as a fresh note — a leading `# <title>` heading becomes the
title, otherwise the filename stem does, and an explicit title
overrides both. The source file is never touched and an existing note
is never overwritten (a taken title gets ` 2`, ` 3`, …); symlinks,
directories, non-text extensions, empty or binary files, and files
over 2 MiB are refused by name with nothing created.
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
(`/var/lib/aircake/db.json`); Install and Remove run
`aircake -y install/remove`, and Fetch Index runs `aircake update`.

**Catalogue on a fresh image.** `scripts/kde-rootfs.sh` no longer deletes
the index cache. After it removes the build-time local index and restores
`/etc/aircake/sources.json` (the signed public indexes `flairium-packages`
and `flairium-kde-desktop` sources), it runs `AIRCake_ROOT=... aircake
--refresh update` against those public indexes and ships the resulting
`/var/lib/aircake/index-cache.json`. Every index in that cache was checked
against `/etc/aircake/trusted-keys/openfiddles.pub` before it was written.
So a fresh image opens with the real public catalogue and the five local
Flair apps marked installed, not an empty five-card shop. Fetch Index
refreshes the same cache at runtime.

**Elevation.** The Store uses a Rust helper that asks for the password in
the window and runs doas (the setup user is in `wheel`; `doas-flarium.conf`
is `permit persist :wheel`, and `scripts/kde-rootfs.sh` restores the setuid
bit on `/usr/bin/doas` because the converted package installs it as 0755).
QML sends every action to the Rust backend
over a token-protected loopback HTTP bridge. The backend opens a pty,
runs `doas -- /usr/local/bin/flarium-store --privileged <action> ...`,
writes the password only when doas prints its prompt on the pty, and never
puts the password in argv, the environment or a log. The `--privileged`
branch refuses to run without root and accepts only `update`, `install`
and `remove` with a validated AirCake package name. There is no root
daemon, no full-time root shell and no `permit nopass` rule. When a person
runs the CLI (`flarium-store install <pkg>`), doas prompts on that
terminal; a password file via `FLARIUM_STORE_PASSWORD_FILE` is only for
boot proofs and scripted checks.

**Window.** The window stays open while an action runs. QML shows the
running state ("Working: installing hello..."), then the result or the
error text from aircake/doas inside the window, refreshes the installed
state from the new package list, and remains usable after a failure.
Nothing calls `Qt.quit()` for an action. The old `FLARIUM_ACTION` stdout
line protocol is gone; the loopback bridge also ignores the action
requests unless they carry the process's random token.

**Wishlist.** `flarium-store wishlist [list] [--json]` and
`flarium-store wishlist <add|remove> <package>` keep a save-for-later list
locally in the user state dir (`wishlist.json`, never uploaded, installs
nothing by itself). Listing joins each saved name against the cached index
and installed db, so a wish says plainly whether it is installed, not
installed, or not in the cached index yet; adding a name the index does
not know yet is allowed and says so. Duplicate adds are a quiet no-op,
invalid package names are refused, and an unreadable wishlist file errors
without being overwritten. The window shows the **Wishlist** tab beside
**Packages** and **History**, with the saved count in the side navigation.
The page lists every saved package by name with its index state and a
Remove button on each row, and shows one plain line plus a Browse button
when it is empty. The package details page has a **Save for later** button
that adds the package and says it is saved; it becomes **Remove from
wishlist** when the package is already saved. The window reads and writes
the same `wishlist.json` path as the CLI over the local bridge, with no
network call and no install from the page. An unreadable wishlist file is
never overwritten; the window shows the error line instead.
`FLARIUM_STORE_PAGE=wishlist` opens the window on this tab.

**History.** The **History** tab beside **Packages** lists Ember Receipts,
newest first: sequence number, time, action, package, from/to version and
reason. It runs `aircake receipt --json -n 0` and `aircake receipt --verify`
through `aircake_bin()` as the desktop user (no root, no doas). The chain
banner says the chain is intact when `--verify` passes, and marks the
history as untrusted with the broken receipt line when it fails. A fresh
image shows a clear empty state. A read failure shows the reason in the
window, never a silent empty list. `FLARIUM_STORE_PAGE=history` opens the
window on this tab (used by screenshot proofs).

**Boot proof.** `scripts/flarium-apps-check.sh` runs the new
`/usr/local/bin/flarium-store-check` as a non-root user in the boot smoke:
it proves doas refuses a wrong password, refreshes the index and shows the
cache exists, installs the real `hello` package (aircake installed gains
it and `/usr/local/bin/hello` is on disk), removes it (both are gone),
and — when `plasmawindowed` and a display are present — opens the real
window, asks it to install a package that does not exist, and checks that
the error text appears in a `FLARIUM_STORE_STATE` line from the window
while the process stays alive. On the live small installer image there is
no user account yet, so the check makes a temporary `wheel` user with a
random password and removes it and its home again in the same boot. The
release ISO's root is read-only on the medium, so `flarium-initrd` mounts
the live root as an overlay with a RAM upper layer; without that the live
session could not run the proof (or install anything) because every write
would fail. Writes in the live session stay in RAM and are gone on reboot.

In the **Full profile** boot the host `scripts/smoke.py` runs the Store proof
with `FLARIUM_STORE_REQUIRE_WINDOW=1` in the desktop user's konsole. If
`plasmawindowed` or the display is missing there, `flarium-store-check`
prints `apps: store window FAILED (...)` and the run fails; a skipped window
proof is not accepted in the Full profile. The skip (`apps: store window
skipped`, `apps: store proof 4/4 ok (window skipped)`) remains only for
boots that really have no display, such as the small installer and the
Minimal profile.

**Window stage and screenshots (Full profile).** After the Store proof, the
Full boot smoke runs the Rust helper `/usr/local/bin/flarium-window-proof`
(a std-only binary installed by `flarium-apps-defaults`). The helper reads
each app's real desktop entry under `/usr/local/share/applications` and
runs its `Exec=` line on the live Plasma session, finds the new X11 client
window through `_NET_CLIENT_LIST` and reports the X server's real rectangle
on the serial port as `apps: window <app> shown <w>x<h> at <x>,<y> ...`.
It does not paint anything and does not judge the picture.

While the helper holds each window open, the host takes a real QEMU
screendump, saves it as
`artifacts/flarium-smoke-full-<medium>-<app>.png` (medium is `disk`, `bios`
or `iso`), and judges the real framebuffer pixels against the bare desktop
captured before any app opened. The host logs the measured numbers in
`artifacts/flarium-smoke-full-<medium>-windows.log` and on the smoke output,
for example:

```
apps: window flarium-notes drawn 940 x 640 at 170,80, 412 distinct colours ok
  (framebuffer 1280x800; 612345 of 1024000 sampled pixels differ from the bare desktop; ...)
```

A screenshot fails if the screen did not change from the bare desktop or if
the window rectangle has fewer than 16 distinct colours. The helper also
checks after the capture that the window is still listed and the app process
is alive, then closes the app and verifies the window left
`_NET_CLIENT_LIST` before opening the next one.

For Flair Store the same stage proves the missing-package error on the
glass: the Store window is opened with the boot-proof automation asking to
install `no-such-package-flairium-63`, the idle window is captured as
`artifacts/flarium-smoke-full-<medium>-flarium-store.png`, then the error
state is captured as
`artifacts/flarium-smoke-full-<medium>-flarium-store-error.png`. The host
judges the error screenshot against the idle window: it requires changed
window pixels, red error-banner pixels (`#5a1f1f`) with a real banner
bounding box, and light error-text pixels (`#ffd6cf`) inside that banner.
The helper logs `apps: window flarium-store error-still-open ok` only after
the error screenshot hold, and the host requires that line too, so the
window must really stay open. A serial `FLARIUM_STORE_STATE` line alone is
not accepted as the glass proof.

CLI: `list`, `search <q>`, `installed`, `install|remove <pkg>`,
`update`, `history [--json]`, `--privileged <update|install|remove> [pkg]`.

## Flair Settings 0.2.0

Sidebar categories window. Everyday pages, ours: Appearance
(Ember/Breeze Dark colour scheme), Desktop Mode (opens the profile
picker), Night Light (KWin Night Color toggle), Wallpaper (re-apply
Ember), Updates (`flarium-update check`), About, and an honest link
out to KDE System Settings for the other forty pages during
transition. CLI: `show [--json]`, `appearance [ember|breeze] [--json]`,
`night [on|off] [--json]`,
`battery-saver [on|off] [--json]`, `motion [full|reduced] [--json]`,
`nudges [on|quiet] [--json]`,
`quiet-hours [off|HH:MM-HH:MM] [--json] [--at HH:MM]`, `text-size [100|125|150] [--json] [--dry-run]`,
`cursor-size [24|32|48] [--json] [--dry-run]`,
`clock [12|24] [--json] [--dry-run]`,
`charge-limit [80|100] [--json] [--dry-run]`,
`support-card [--json]`, `update`.

**Where the settings live.** The chosen appearance is stored in
`~/.config/flarium/settings.conf` as `APPEARANCE=ember` or
`APPEARANCE=breeze`. Night colour is stored in `~/.config/kwinrc` under
`[NightColor] Active=true|false` (turning it on also sets `Mode=3`, KWin's
constant mode, so the tint is active at any time of day). The actual
Plasma colour scheme name is in `~/.config/kdeglobals` (`[General]
ColorScheme=Flarium` for ember, `ColorScheme=BreezeDark` for breeze).
The image does not ship the `breeze` package, so the official
`BreezeDark.colors` scheme file (KDE plasma/breeze, LGPL-2.0-or-later)
is installed by the `flarium-settings` package at
`/usr/share/color-schemes/BreezeDark.colors` and
`/usr/local/share/color-schemes/BreezeDark.colors`.

**Boot keeps the saved look.** The Plasma session body
(`/usr/local/bin/flarium-x11`) reads `APPEARANCE` from
`~/.config/flarium/settings.conf` before Plasma starts, starts with the
matching scheme (`Flarium` or `BreezeDark`, default `Flarium` when the file
is absent), and after `flarium-desktop` applies the Flarium desktop look
puts the saved scheme back (logged as `look: colour scheme BreezeDark
restored from settings.conf`). `kwinrc` is KWin's own config, so the saved
`[NightColor]` values are read by KWin when the session starts.

**Honest results.** `flarium-settings appearance <value>` exits 0 only
when `plasma-apply-colorscheme <Flarium|BreezeDark>` ran with exit 0 and
`~/.config/kdeglobals` really names that scheme. Only then is
`settings.conf` written. A missing tool, a non-zero exit or a mismatch
prints `flarium-settings: appearance <value> FAILED: ...` and exits
non-zero; the saved appearance is left unchanged and no success line is
printed. `flarium-settings night on|off` writes `kwinrc` through KDE's
`kwriteconfig6 --notify`, which sends KConfig's D-Bus notification so
KWin's NightLight plugin (a `KConfigWatcher` client) reloads while running;
it also calls KWin's `reconfigure` D-Bus method, then checks KWin's own
`org.kde.KWin.NightLight` D-Bus properties (`enabled`, `running`, `mode`,
`currentTemperature`, `targetTemperature`). In a running KWin session the command exits 0 only
when KWin reports the requested state (`on`: enabled=true, running=true,
mode=3; `off`: enabled=false, running=false); otherwise it puts the old
`kwinrc` values back, prints a FAILED line and exits non-zero. In a
session with no KWin (Minimal/tty) it writes `kwinrc` and says plainly
that KWin is not running and the change takes effect at the next KWin
start. The environment variable `FLARIUM_SETTINGS_APPLY_TOOL` overrides
the apply tool name; the boot proof uses it only to exercise the real
missing-tool error path.

**Appearance and night read-back.** `flarium-settings appearance`
and `flarium-settings night` with no argument report the recorded
state (`--json` for scripts), like every other toggle — before this
they errored, so scripts had to parse `show` or guess. Appearance
shows the recorded choice beside the scheme `kdeglobals` actually
names and says plainly when they do not match yet; night shows the
recorded `Active` state and `Mode`. Junk stored values read
`unknown` / `not recorded` and are never echoed.

**Battery-saver profile.** `flarium-settings battery-saver on|off`
(no argument shows the state, `--json` for scripts) is one toggle for
little hardware: turning it on sets `MOTION=reduced` and
`UPDATE_NUDGES=quiet` in `settings.conf` after remembering the owner's
own choices (`BATTERY_SAVER_PREV_MOTION` / `BATTERY_SAVER_PREV_NUDGES`);
turning it off puts those exact choices back. Turning it on twice never
overwrites the remembered choices, and hostile stored values fall back
to defaults instead of being echoed. Night colour is deliberately left
alone — a tint is comfort, not a battery saving. The state also appears
in `show`, the support card, and the window's data/action bridge
(`batterySaver` / action `battery-saver`); the Settings window Battery
page has SAVER ON / SAVER OFF buttons that show the recorded state and
send the same action. `flarium-update-notify watch` now reads
`UPDATE_NUDGES` before showing a nudge: `quiet` shows nothing and exits 0,
so battery-saver really silences update notifications.

**Motion and nudges, directly.** `flarium-settings motion
[full|reduced] [--json]` and `flarium-settings nudges [on|quiet]
[--json]` (alias `update-nudges`) give the owner direct control of the
two choices battery-saver bundles — before this they only changed as a
side effect of that toggle. Setting one while battery-saver is on also
updates the remembered choice (`BATTERY_SAVER_PREV_*`), so turning
battery-saver off later restores the owner's latest word, never a stale
one. Bad values exit 2 and change nothing. The window bridge accepts
`motion` / `nudges` actions, and the Settings window Battery page has
Full / Reduced and On / Quiet controls wired to them, highlighting the
recorded value the same way as the charge limit. The page says plainly
that motion is recorded only: the shell does not read `MOTION=reduced`
yet. `UPDATE_NUDGES` is no longer recorded only — `flarium-update-notify
watch` reads it: `quiet` shows no update nudge and exits 0, while `on`,
a missing key or a junk value keeps the default nudge on.

**Quiet hours.** `flarium-settings quiet-hours [off|HH:MM-HH:MM]
[--json] [--at HH:MM]` records a nudges-off window as `QUIET_HOURS` in
`settings.conf` (`22:00-07:00` wraps midnight; start inclusive, end
exclusive; a zero-length window is refused). `--at HH:MM` answers
whether that local time falls inside, so scripts — and later the shell —
can ask without the tool guessing a timezone. `flarium-update-notify
watch` reads `QUIET_HOURS`: inside the window it shows nothing, logs the
window, and stays alive until the window ends; it then shows the one
nudge if updates are still available. A quiet window delays the nudge;
it never drops it forever. A missing file, a missing key or a junk value
means nudges on and no quiet window, and junk is never echoed. The
`flarium-settings quiet-hours` output still keeps its old "recorded only"
wording; the watcher now honours the window. Junk stored values read
`unknown` / `null` and are never echoed; bad values exit 2 and change
nothing. The window also
appears in `show` / `show --json` (`quietHours`). The Settings window
Battery page shows it beside update nudges (`quietHours` in the bridge
data, junk reads `unknown` and is never echoed) with Off /
22:00-07:00 / 23:00-08:00 presets wired to the same setter; a custom
window stays CLI-only, and the page says the watcher delays rather
than drops the nudge.

**Text size step.** `flarium-settings text-size [100|125|150] [--json]
[--dry-run]` (a trailing `%` is accepted) records `TEXT_SIZE` in
`settings.conf` and applies the step for real: it scales the point size
of `font`, `smallFont`, `toolbarFont`, `menuFont`, `activeFont` and
`fixed` under `[General]` in `~/.config/kdeglobals`, keeping each family
and the rest of the KDE field list exactly as it was. The original sizes
are saved once in `settings.conf` as `TEXT_SIZE_BASE`, so `100` puts the
original numbers back. When `kwriteconfig6` or `kwriteconfig5` exists it
is used (the way `night` uses it); otherwise the ini file is written
directly. Every entry is read back after the write; if any did not land,
the command names that entry, prints FAILED and exits non-zero, and does
not record the step as applied. No argument shows the step (`100%
(default)` when unrecorded), `--json` prints `{"text_size":125}`;
`text-size 125 --json` prints the applied result (`text_size`, `applied`,
`dry_run`, `file`, `written`, `restart_needed`, `message`), and
`--dry-run` says which file and keys it would change without writing
anything. In-between or junk values exit 2 and change nothing; a junk
stored value reads `unknown` / `null` and is never written or echoed.
The step also appears in `show`, `show --json` (`textSize`), the support
card, and the window bridge accepts a `text-size` action and reports the
applied result. The Settings window Accessibility page has 100% / 125% /
150% buttons showing the current step (or `unknown`) and the restart
Plasma honesty. Honest limit: a running Plasma session may keep the old
fonts until it restarts — saved and applied to the settings files;
restart Plasma to see it everywhere.

**Cursor size step.** `flarium-settings cursor-size [24|32|48] [--json]
[--dry-run]` (a trailing `px` is accepted) records `CURSOR_SIZE` in
`settings.conf` and writes `cursorSize` under `[Mouse]` in
`~/.config/kcminputrc`, using `kwriteconfig6`/`kwriteconfig5` when
present and writing the ini file directly otherwise, then reads it back
and fails loudly with the entry named if it did not land. `24px` is the
default: when no step was ever applied the command says so and writes
nothing. No argument shows the step (`24px (default)` when unrecorded),
`--json` prints `{"cursor_size":32}`; `cursor-size 32 --json` prints the
applied result (`cursor_size`, `applied`, `dry_run`, `file`, `written`,
`restart_needed`, `message`), and `--dry-run` says which file and key it
would change without writing anything. In-between or junk values exit 2
and change nothing, and a junk stored value reads `unknown` / `null` and
is never written or echoed. The step also appears in `show`, `show
--json` (`cursorSize`), the support card, and the window bridge accepts a
`cursor-size` action and reports the applied result; the Accessibility
page has 24px / 32px / 48px buttons beside the text-size ones, plus the
same full/reduced motion control as the Battery page (recorded only,
the shell does not read it yet). Honest limit: a
running Plasma session may keep the old pointer until it restarts —
saved and applied to the settings files; restart Plasma to see it
everywhere.

**Clock format.** `flarium-settings clock [12|24] [--json] [--dry-run]`
writes `TimeFormat` under `[General]` in `~/.config/kdeglobals`:
`%H:%M` for 24-hour and `%I:%M %p` for 12-hour. Every other key and
section in the file is kept intact. It uses `kwriteconfig6`/`kwriteconfig5`
when present and writes the ini file directly otherwise, then reads the
value back and fails loudly with the entry named if it did not land.
No argument shows the current value (`24-hour (default)` when no
`TimeFormat` is set, `unknown` when it is some other format), `--json`
prints `{"clock":12}`; `clock 12 --json` prints the applied result
(`clock`, `applied`, `dry_run`, `file`, `written`, `restart_needed`,
`message`), and `--dry-run` says which file and key it would change
without writing anything. Junk values exit 2 and change nothing. The
value also appears in `show`, `show --json` (`clock`), and the window
bridge accepts a `clock` action. Honest limit: a running Plasma session
may keep the old clock format until it restarts — restart Plasma to see
it everywhere.

**Charge limit.** `flarium-settings charge-limit [80|100] [--json]
[--dry-run]` (a trailing `%` is accepted) records `CHARGE_LIMIT` in
`settings.conf` for battery longevity. It counts as applied only when a
battery exposes `charge_control_end_threshold` under
`/sys/class/power_supply` and the written value reads back; hardware
without that knob (desktops, many laptops) gets saved-only honesty —
`applied: false` and a message saying nothing was applied, never a fake
success. No argument shows the recorded limit (`100% (default)` when
unrecorded, `unknown` for a junk stored value, never echoed) beside the
hardware threshold or `not exposed`; `--json` prints
`{"charge_limit":80,"hardware":[80],"supported":true}`, and setting with
`--json` prints the applied result. Junk values exit 2 and change
nothing; `--dry-run` writes nothing. The value also appears in `show`,
`show --json` (`chargeLimit`), the support card, and the window bridge
accepts a `charge-limit` action, and the Settings window has a
Battery page with 80% Longevity / 100% Full buttons showing the
current limit (or `unknown`) and the saved-only honesty. Honest limit: some firmware resets the
sysfs threshold on reboot, so the saved preference is the owner's
standing word until it is re-applied.

**USB power.** `flarium-settings usb-power [--json]` is read-only: it
lists each USB device under `/sys/bus/usb/devices` (interfaces are not
devices) and says in plain words whether the kernel may sleep it when
idle (`power/control` = `auto`, with its idle delay; a negative delay
means allowed but effectively never) or keeps it always on (`on`),
plus its current runtime status when the kernel reports one. A device
with no readable power control reads `unknown`, never a guess, and
junk values are never echoed. `--json` prints the same rows with
`may_sleep` true/false/null and may-sleep/always-on/unknown counts.
Extra words exit 2; an unreadable USB tree exits 1 saying it cannot
tell. The Settings window has a read-only USB Power page showing the
same rows (first 12 devices, hidden count named) with a Refresh
button; there is no toggle, because this page reports the kernel's
permission and changes nothing. EmberKen compiles autosuspend in (this kernel has no
`USB_AUTOSUSPEND` switch, only the 2-second default delay), so this
per-device read is the live truth. Honest limit: it reports the
kernel's permission, not a promise a given device sleeps or wakes
cleanly — that is hardware proof, still owed.

**Maker ports.** `flarium-settings ports [--json]` is read-only: it
lists `/dev/ttyACM*` (CDC-ACM boards) and `/dev/ttyUSB*` (USB-serial
bridge dongles/boards) in numeric order, in plain words, with each
entry's permission bits spelled out (owner/group/everyone-else can
read/write). EmberKen builds CDC-ACM and the common bridges in, so a
plugged-in board should appear with no extra driver hunt; none found
says exactly that. It never opens a port — opening one can reset a
board — and an entry that is not a character device is named not
usable, never dressed up as a port. `--json` prints the same rows
with `count`, `usable`, and `opened: false`. Extra words exit 2; an
unreadable device directory exits 1. The Settings window has a
read-only Maker Ports page showing the same rows (first 12 ports,
hidden count named) with a Refresh button and no open/connect
control. Honest limit: permission bits
are not a promise your user is in the right group, and no board was
talked to — that proof is still owed on real hardware.

**Watchdog.** `flarium-settings watchdog [--json]` is read-only: it
lists `/dev/watchdog` and `/dev/watchdogN` and pairs each with the
kernel's sysfs report (`/sys/class/watchdog/watchdogN`): identity,
timeout in seconds, `active`/`inactive` state, and nowayout (once
started it cannot be stopped, vs owner-disarmable) — in plain words,
junk sysfs values reading unknown/null, never echoed. EmberKen
builds the common x86 watchdogs in, so a machine that offers one
should show it here; none found says plainly that nothing can reset
a hung machine. It never opens the device — opening a watchdog
starts its reset countdown — and an entry that is not a character
device is named not usable. `--json` prints the same rows with
`count`, `usable`, and `opened: false`. Extra words exit 2; an
unreadable device directory exits 1. Honest limit: presence is not
protection — a watchdog only helps if something pets it while the
system is healthy, and no real watchdog was armed or petted here;
that proof is still owed on real hardware.

**TPM.** `flarium-settings tpm [--json]` is read-only: it lists
`/dev/tpmN` and `/dev/tpmrmN` (the resource-manager door to the same
chip) and pairs each with the kernel's sysfs version report
(`/sys/class/tpm/tpmN/tpm_version_major`): TPM 2.0 vs TPM 1.2-era in
plain words, junk sysfs values reading unknown/null, never echoed.
EmberKen builds the common TPM drivers in, so a machine that offers
one should show it here; none found says plainly that disk
encryption would rely on a passphrase alone. It never opens the
device and sends no TPM commands, and an entry that is not a
character device is named not usable. `--json` prints the same rows
with `count`, `usable`, and `opened: false`. Extra words exit 2; an
unreadable device directory exits 1. Honest limit: presence is not
readiness — the chip may be disabled in firmware, unowned, or
unusable for sealing a key, a passphrase/recovery path must always
be left for the owner, and no real TPM was talked to here; that
proof is still owed on real hardware.

**Whole-desktop read-back.** `flarium-settings show --json` prints one
JSON object with every setting plain `show` reports, each on its own
key: `appearance`, `colorScheme`, `night`, `batterySaver`, `motion`,
`nudges`, `textSize`, `cursorSize`, `clock`, `chargeLimit`, `profile`, and when KWin runs, `kwinNight` with `enabled`,
`running`, `mode` and `currentTemperature`. Both outputs come from the
same read, so they cannot disagree; plain `show` keeps its existing text
lines and adds the `clock` line. A setting that cannot be read (including a missing
config file) is `null`, never an empty string or a made-up default,
and `show --json` still exits 0. Extra words after `show` are refused
with exit 2.

**Support card.** `flarium-settings support-card [--json]` prints a
paste-safe "about this machine" card for help questions: OS, Settings
version, arch, kernel release, desktop profile, appearance, night
colour, text size, cursor size, a fixed note that the size steps apply
to the settings files and need a Plasma restart to show everywhere, and
the recorded build name/id/commit/date. Only allow-listed,
sanitised values appear — never a username, hostname, home path,
address, serial or free-form config value; anything unsafe or missing
reads `unknown` / `not recorded`, never a guess.

**Window.** The window sends actions to the Rust backend over a
token-protected loopback HTTP bridge and stays open while an action
runs. It shows the running state ("Working: ..."), then the result or
the error text in a status banner inside the window, and refreshes the
values it displays from the backend's reply. A failed action leaves the
window open and usable; it does not call `Qt.quit()`. The old
`FLARIUM_ACTION` stdout line protocol is gone.

**Boot proof (Full profile, disk image).** `scripts/smoke.py` runs the
Settings proof as the normal desktop user in konsole on the real Plasma
session, against a writable per-run copy of the Full disk image, so the
guest can really restart and keep its files. The Rust helper
`/usr/local/bin/flarium-window-proof --settings-change|--settings-check|--settings-fail`
opens the real Settings window through its desktop entry; its
autotest hook calls the same `runAction()` path a button click uses. The
proof does all of this and logs the measured numbers in
`artifacts/flarium-smoke-full-disk-settings.log`:

1. Sets appearance to `breeze`, reads `settings.conf` and `kdeglobals`
   back, and judges the real QEMU screendump: the orange highlight of the
   selected button moves from the EMBER (left) half to the BREEZE DARK
   (right) half of the window, with changed window pixels.
2. Turns night colour on and reads `kwinrc Active=true` plus KWin's
   NightLight D-Bus values `enabled=true running=true mode=3`.
3. Runs the real `flarium-settings appearance breeze` CLI with
   `FLARIUM_SETTINGS_APPLY_TOOL=no-such-plasma-apply-colorscheme` and
   requires a non-zero exit and the plain missing-tool error text.
4. Opens the real Settings window with the apply tool missing: requires
   `settings.conf` unchanged, the red error banner (`#5a1f1f` with
   `#ffd6cf` text) measured on the glass, the window still open, and a
   follow-up action succeeding in the same window.
5. Reboots the guest (`sync; doas reboot` as the desktop user) and proves
   on the glass that the Settings window still selects BREEZE DARK and
   that the files still say `breeze`/`BreezeDark`; proves `kwinrc
   Active=true` and KWin still reports `enabled=true running=true mode=3`.
6. Sets appearance back to `ember` and night colour off, judges the
   highlight moving back to EMBER and the files/KWin reporting
   `Flarium`/off, then reboots a second time and proves both survived
   again (`settings.conf=ember`, `kdeglobals=Flarium`, `kwinrc
   Active=false`, KWin `enabled=false running=false`).

The live release ISO boots with a read-only root and a RAM overlay, so
settings written in an ISO boot cannot survive a restart. The Full ISO
smoke still proves the Settings window draws, and says in its output that
the restart proof runs in the Full disk boot (`flarium smoke --profile
full`).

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
CLI: `full|window|region [out.png]`, `delayed [secs] [out.png]`,
`timer <secs> [out.png]`, `list`,
`discard <file> [--json]`,
`redact <in.png> <x,y,w,h> [out.png]`. `list` prints the shots still in
the folder and says so in its last line; a discarded shot no longer
appears.
`discard <file> [--json]` moves a bad shot to the freedesktop trash
under `$XDG_DATA_HOME/Trash` (default `~/.local/share/Trash`): the
file goes to `files/` and a matching `info/<name>.trashinfo` carries
`Path` and `DeletionDate`. It never deletes permanently, never
empties the trash, and has no flag to bypass the trash. Only `.png`
files directly inside the shot folder (`FLARIUM_SHOT_DIR` if set) are
accepted; anything else is refused by name with a non-zero exit and a
plain reason. A name already in the trash gets a free name instead of
being overwritten. One line says where the shot went, and `--json`
prints the source, trashed path and trash info path. If the move or
the info write fails, the original stays in place and no half state
is left behind. The camera face has a DISCARD button beside REDACT
and SHEET: it arms once (the button reads CONFIRM DISCARD, BACK or
picking another shot cancels), then uses the same backend discard path
as the CLI. The status banner says where the shot went or the refusal
in plain words, and the filmstrip drops the discarded shot and keeps
the rest of the selection. Redact pixelates a rectangle
(12px block averages — averaged blocks cannot be un-blurred back into
text) into a new `-redacted.png` and never touches the original; it
refuses to overwrite it. It decodes 8-bit gray/gray+alpha/RGB/RGBA
non-interlaced PNGs itself (std-only inflate + all scanline filters),
so portal screenshots redact too; palette/interlaced/16-bit PNGs are
refused by name, not guessed at. The window has a REDACT stage: pick a
shot from the filmstrip, drag one or more boxes on the fit-to-window
preview, remove boxes with REMOVE, and press PIXELATE. It applies every
box in one pass and writes `-redacted.png` beside the original; the
original is never touched. The window shows the output path or the
backend's refusal in its status banner. Palette, interlaced and 16-bit
PNGs are refused by name.
`annotate <in.png> <x1,y1,x2,y2> [out.png]` draws one arrow (softened
fiery `#f2762e` over a cream halo, brush scaled to the shot) into a new
`-annotated.png`, original untouched, overwrite refused; endpoints must
be inside the image and distinct, refused by name otherwise. The window
does not offer annotate yet — CLI first, same as redact started.
`crop <in.png> <x,y,w,h> [out.png]` trims a shot to the good part into a
new `-cropped.png`, original untouched, overwrite refused; a region
hanging off the edge is clamped and said so, a region missing the image
entirely is refused by name. The window does not offer crop yet — CLI
first, same as annotate.
`crop-ratio <in.png> <W:H|thumbnail|square|portrait|story> [out.png]
[--anchor center|left|right|top|bottom]` keeps the largest rectangle
of that shape that fits the shot (thumbnail 16:9, square 1:1, portrait
4:5, story 9:16) into a new `-<W>x<H>.png`, centered unless an anchor
keeps one edge; never stretched, original untouched, overwrite and
bad ratios/anchors refused by name. The window does not offer
crop-ratio yet — CLI first, same as crop.
`sheet <in.png> <in.png>... [--cols <n>] [--cell <px>] [--out <out.png>]`
lays 2-64 shots into one contact sheet for picking a thumbnail: each
shot fitted (never stretched, never upscaled) into a square cell
(default 320px, `--cols` defaults to a near-square grid) on baby sky
`#a9ddf5`, cells split by a softened fiery `#f2762e` gap, into a new
`-sheet.png` beside the first shot. No text is burned in; the command
prints the numbered filename map with each shot's real size instead.
Originals untouched, overwrite and bad `--cols`/`--cell` refused by
name. The camera face has a SHEET button beside REDACT: it builds a
sheet from the shots the filmstrip shows through the same sheet code
(fewer than two shots is refused with a plain line) and opens a sheet
stage. The stage shows the finished sheet scaled to fit the window with
the numbered filename map in a scrollable list under it, plus controls
for columns (1 to the shot count) and cell size (16-1024 px) that refuse
out-of-range or non-whole choices with the same words as the command,
and a BUILD SHEET button to rebuild. The sheet goes where the CLI puts
it, `-sheet.png` beside the first shot, and never overwrites an
original. BACK returns to the camera face and keeps the filmstrip
selection where it was.
`clean <in.png> [out.png] [--json]` strips metadata chunks (text,
EXIF, time, and other non-rendering ancillary chunks) into a new
`-clean.png` before sharing, so paths/software/timestamps hidden in
the file do not travel with the picture. Only chunks needed to render
the same picture are kept, pixels are byte-for-byte the same image
data, removed contents are never echoed (kinds and counts only), the
original is untouched, and overwrite, corrupt checksums, trailing
data, and unknown critical chunks are refused. The window offers the
same clean as a CLEAN button beside the filmstrip: it cleans the
selected shot into `-clean.png` through the same code, only for shots
in the shots directory or opened with the window, and the status line
names the removed chunk kinds and counts, never their contents. Each
filmstrip card also shows the count before you tap: "N metadata chunks
· CLEAN strips", "already clean", or "metadata unknown" for a file the
header walk cannot vouch for. The hint walks chunk headers only
(bodies skipped, contents never read); CLEAN itself still verifies
checksums before writing anything.
`frame <in.png> [pad] [out.png]` pads a shot with a solid baby-sky
`#a9ddf5` border for sharing into a new `-framed.png`, original
untouched, overwrite refused; pad defaults to a twentieth of the
smaller side (8–64 px) and must be 1–256 px when given. Nothing is
drawn over the shot itself. The window does not offer frame yet — CLI
first, same as crop.
`grid <in.png> [out.png]` burns rule-of-thirds composition lines
(softened fiery `#f2762e` over a cream halo, thickness scaled to the
shot) into a new `-grid.png` so balance can be checked before sharing;
original untouched, overwrite refused, and a shot under 9px on a side
is refused by name because thirds would mean nothing there. The window
does not offer grid yet — CLI first, same as frame.
`rotate <in.png> <90|180|270> [out.png]` turns a sideways shot upright
into a new `-rotated<degrees>.png`, original untouched, overwrite
refused; quarter turns clockwise only (aliases `right`, `upside-down`,
`left`), so nothing is ever resampled or blurred, and a 0/360 turn is
refused by name instead of writing a pointless copy. The window does
not offer rotate yet — CLI first, same as grid.
`flip <in.png> <horizontal|vertical> [out.png]` mirrors a selfie or
backwards-text shot into a new `-flippedh.png`/`-flippedv.png`,
original untouched, overwrite refused; aliases `h`/`mirror` and `v`,
no resampling, size never changes, bad axes refused by name. The
window does not offer flip yet — CLI first, same as rotate.
`resize <in.png> <width|WxH> [out.png] [--allow-larger] [--json]`
makes a smaller copy for a web page or a chat into a new
`-<width>.png` or `-<width>x<height>.png`, original untouched,
overwrite refused. `<width>` keeps the shot's shape; `<width>x<height>`
gives exactly that size. A plain box filter averages the source pixels
that fall in each new pixel. When the target shape does not fit the
source, it crops (never stretches) and says which edges were cropped.
A width or height of 0, an input that does not parse, and making the
image larger without `--allow-larger` are refused by name; `--json`
prints the input, output, old size and new size. The window does not
offer resize yet — CLI first, same as flip.
`compare <before.png> <after.png> [out.png]` pastes both shots
pixel-for-pixel either side of a 4px softened fiery (`#f2762e`)
divider into a new `-compare.png`, top-aligned with baby sky blue
(`#a9ddf5`) padding under the shorter shot, so an edit's effect is
provable at a glance; originals untouched, overwrite of either
refused. At identical sizes it also counts changed pixels and their
share; different sizes say so plainly instead of inventing a count.
The window does not offer compare yet — CLI first, same as resize.
The Shot timer (`delayed [secs]`, alias `timer <secs>`) counts down
visibly on stderr — one line per second, then "capturing now" — so
the scene can be set up before the shutter fires; stdout stays the
output path. Lengths are whole seconds 0–60; longer, fractional or
negative lengths are refused by name instead of hanging silently.
`FLARIUM_SHOT_COUNTDOWN=0` silences the lines for scripts without
changing the wait. The window's DELAY mode offers 0/3/5/10s preset
chips (3s preselected, the old behaviour) and counts down the same
way; the chosen preset rides to the backend as `delay`, and a
fractional, negative, non-numeric or over-60 value refuses the
capture by name instead of silently defaulting. No `delay` at all
still means the classic 3s.
On X11, `region` accepts `FLARIUM_SHOT_REGION=x,y,w,h` instead of drag
selection. Flair Shot is a screenshot tool, not an image viewer: it does not
claim `image/png`. PNG files open in Gwenview.

## Flair Archive 0.2.0

File cabinet window: drawers, manila folder, extract stamp.
zip / tar / tar.gz / tar.xz / 7z: list, extract, create, add, remove. Flair Archive
drives external engines and its AirCake package declares them in
`requires`: `unzip`, `zip` and `7zip` come from the public index; `tar`,
`gzip` and `xz` are local `.airp` packages under `packages/local`. AirCake
installs them with the app, so a fresh image has them. Extraction is
traversal-guarded: absolute or `..` entries are refused before
anything is unpacked, and archive contents are never executed.
Window scans `~/Downloads` (+ home, `~/Documents`).
CLI: `list <archive>`, `peek <archive> [--json]` (read-only: entries,
sizes, unpacked total + expansion ratio, unsafe entries named,
zip-bomb-style expansion warned before anything is extracted),
`find <archive> <text...> [--json]` (read-only, case-insensitive
entry-name search without extracting; exit 1 when nothing matches,
unsafe matches flagged),
`largest <archive> [n] [--json]` (read-only: the biggest entries first,
largest on top, sizes from the archive's own index in plain KB/MB, with
the total recorded size and the entry count; `n` defaults to 10 and a
bad count or extra word exits 2; equal sizes sort by name; a stored zero
is shown as zero and ranked, while an entry with no recorded size (for
example a tar device node, whose listing shows `major,minor` instead of
a byte size) goes in its own list below and is left out of the ranking
and recorded total; `--json` prints the same rows with exact byte sizes,
totals `entries`, `recorded`, `shown`, `unknown_sizes`, `total_bytes`
and `unrecorded`, with no rounded size string; an unreadable or
unsupported archive exits 1 and says why; it never writes, extracts or
changes the archive; honest limit: it reports the index as recorded and
never checks the recorded size against the bytes, so a wrong index reads
wrong here too -- `peek` and `checksums` are the byte-level checks;
the window shows the same ranking in the opened-archive panel -- top 5
read-only rows from the index, honest remainder and unrecorded count,
never ranked -- and its LARGEST button runs this same report),
`checksums <archive> [--json]` (read-only checksum card: SHA-256 of the
archive itself plus every file entry, streamed through the engine so
nothing is extracted; folders, links and other non-files are named but
not hashed, zip/7z duplicate names are named but not hashed separately
while tar duplicates hash per occurrence, unsafe entries are flagged,
and a streamed byte count that disagrees with the recorded size fails
the card instead of printing an untrustworthy hash),
`verify <archive> <card> [--json]` (the receiver half: checks an
archive against a saved text checksum card read-only, nothing
extracted; archive-itself, changed, missing, extra and
hashed-ness-flipped entries are each named, mismatch exits 1, a
malformed card exits 2 naming the line, a `--json` card is refused
with the plain-card fix, and a plain sha256sum-style list verifies
entries only and says so),
`diff <old-archive> <new-archive> [--json]` (read-only old-vs-new
compare: added `+`, removed `-` and changed `~` entries by real
SHA-256, nothing extracted; same-size edits are caught by hash,
folders/links and zip/7z duplicate names compare by kind/size and
the summary says how many compared that way, tar duplicates compare
per occurrence, identical exits 0 and any difference exits 1),
`duplicates <archive> [--json]` (read-only twin hunt inside one archive:
identical content under different names grouped by real SHA-256, with
unpacked wasted bytes if one copy of each were kept -- the packed file
may already compress twins away, so waste is unpacked, said plainly;
empty files group at zero waste, folders/links and zip/7z duplicate
names are counted as not hashed and never guessed into a group, and
finding twins is a report that exits 0, nothing extracted or removed;
the window never hashes on open -- the opened panel says duplicates
are not checked yet and only the DUPLICATES button runs the same
report, top 5 groups),
`split <archive> --size <bytes|KB|MB|GB> [--out <dir>] [--json]` (split
for a small USB stick: numbered `.part001` pieces plus a
`.split.json` rejoin card carrying per-part and whole-archive SHA-256;
the original is only read and existing parts or cards are never
overwritten),
`join <card.split.json> [--out <path>] [--json]` (the other half: every
part is size- and hash-checked and the joined bytes must match the
card before the output appears by rename; a corrupt or missing part
joins nothing, plain file names only, existing outputs never
overwritten),
`extract <archive> [dest]`,
`extract <archive> --only <entry> [dest]` (extracts just that entry with its
directory path kept; a dest with no trailing slash that is not an existing
directory writes a single file to that exact path; a missing entry exits 1
with close-name suggestions; unsafe entries and symlink destinations are
refused by the same check as a full extract),
`create <out.zip|out.tar.gz|out.7z> <paths...>`,
`add <archive> <paths...> [--replace]` (adds files or folders to an existing
zip, tar, tar.gz, tar.xz or 7z archive; entry names come from the base name,
and a folder keeps its contents under that name; the archive is replaced with
one rename only after the new copy is written and checked, so a failure leaves
the original unchanged; a missing input exits 1 with its path; a name that
already exists is refused and named unless `--replace` is given),
`remove <archive> <entry...> [--allow-empty] [--json]` (removes named entries
from an existing zip, tar, tar.gz, tar.xz or 7z archive; the archive is copied
to a temp file in the same folder, entries are removed there, the copy is
listed to prove they are gone and everything else is still present, and only
then is it swapped in with one rename; the original is never written in place,
so any failure leaves it unchanged; every missing entry is named and the run is
refused before anything is touched; emptying the archive is refused unless
`--allow-empty` is given; a named folder takes its contents with it; `--json`
prints the removed entries and the remaining count),
`rename <archive> <entry> <new-name> [--json]` (renames one entry in an
existing zip, tar, tar.gz, tar.xz or 7z archive, folder contents carrying
along; everything is checked before anything is touched -- a missing entry
gets close-name suggestions, and a collision, same name, rename into itself
or into a file, unsafe name, duplicate entry, or link/other entry is refused
and named; the archive is unpacked to a temp tree, renamed there, rebuilt to
a temp file in the same folder, listed to prove the new name is present, the
old name is gone and everything else survived, and only then swapped in with
one rename, so any failure leaves the original unchanged; `--json` prints
the from/to names),
`--window [archive]`, `open <archive>`.
`flarium-archive.desktop` runs `--window %f`, so double-clicking an archive
passes its path. The window shows that archive's entries and its EXTRACT
button extracts the whole archive, or only the selected entry when one is
selected (the result line names it). An archive that cannot be read fails
with an error instead of opening the empty cabinet.

## Launcher guard

`python3 scripts/flarium-launcher-check.py` (CI runs its tests via
`scripts/test-launcher.py`) keeps each app's menu entry honest: required
keys present with no duplicates, `Exec` runs exactly
`/usr/local/bin/<app> --window` with no shell syntax or home paths, a
clicked file (`%f`) is passed exactly when MimeTypes are claimed, no app
claims `image/png` (Gwenview views images), the named icon exists beside
the entry as a parseable SVG with a viewBox, the Cargo package name
matches, and Name/GenericName/Icon/Exec stay distinct across apps. It
launches nothing — the boot smoke proves the windows really open.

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
  `/usr/local/bin/flarium-apps-check`, `/usr/local/bin/flarium-store-check`
  and the Rust `/usr/local/bin/flarium-window-proof` window-proof helper).
  The GitHub image workflow runs this script before `kde-rootfs.sh`, so the
  image always carries the apps built from the current `apps/` sources.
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
  runs `flarium-store-check` as a non-root user to prove doas password
  elevation, the index refresh, install and remove of the real `hello`
  package, and (when a display and `plasmawindowed` are present) the
  in-window error path. In the Full boot smoke the host also runs the
  window stage described above: each app window is captured with a real
  QEMU screendump and judged on its pixels, and the Flair Store error
  banner is measured on the glass. It also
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

## Distinct faces, one family

Each Flair app keeps a distinct look within the Ember family -- never
one shared template with the labels swapped. Two guards hold that line
in CI: the palette check proves the family colours agree, and
`scripts/flarium-distinct-check.py` proves the faces did not collapse
into copies (no identical QML, no pair sharing over 35% of normalised
QML lines, no identical layout/control structure, no shared static
labels; shared palette colours are expected and allowed). It proves
source-level distinctness only -- it renders nothing, so how a window
looks on glass is still the boot smoke's job.
