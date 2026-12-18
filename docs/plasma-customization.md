# Customizing Plasma source for FlairiumOS

Status: **plan only. No fork yet.** Alyshia's direction (2026-12-12):
"we eventually need to customize plasma source code." Eventually is the
operative word — this document is the ladder we climb, rung by rung, so
that when we do touch Plasma's C++/QML source it is a small, deliberate
step with a build and delivery pipeline already proven, not a big-bang
fork we then have to maintain forever.

Design rule, non-negotiable (2026-12-12): **solid OpenFiddles. No liquid
glass.** Dark ink, ember orange, clean and flat. No translucency, no
blur-as-decoration, no glass panels. Every phase below is judged
against that look; a customization that needs glass to look right is
the wrong customization.

Where we are today: FlairiumOS ships Plasma 6.3.6 converted from Alpine 3.22's
packages into signed `.airp` packages, installed by Rust AirCake on the
Alpine-free AirBase rootfs (`plasma-desktop plasma-workspace kwin
plasma-integration plasma-nm plasma-pa`, see `scripts/kde-rootfs.sh`) with a
thin Flarium layer on top — wallpaper, colour scheme, panel pins, session
scripts
(`docs/flarium-look.md`). Full profile is Plasma on X11, Mobile profile
is Plasma Mobile on Wayland (`docs/setup-profiles.md`). Rust apps
replace KDE *applications* one by one (`docs/rust-apps.md`); this
document is about the *shell itself*, which that roadmap deliberately
left out of scope.

## The principle: customize at the highest layer that can do the job

Plasma is unusually customizable without forking, because KDE designed
it that way. In order of increasing cost and risk:

1. **Config and defaults** — `kdeglobals`, appletsrc, skel files,
   `plasma-apply-*`. Already doing this.
2. **Theme and shell packages** — a Plasma theme, a look-and-feel
   package, custom applets, a custom shell package. QML + SVG + JSON,
   installed as data files. No compilation, no fork.
3. **Our own applets/containments** replacing stock ones (clock,
   launcher, task manager) written as QML packages.
4. **Small patches** carried against Alpine's packaging (aports) or
   against pinned upstream tarballs — a handful of diffs, re-applied
   each release.
5. **A real fork** of one component (e.g. `plasma-mobile`), rebased on
   upstream each Plasma release.
6. **A forked shell** — our own `org.flarium.desktop` shell package
   with its own containments, still running on upstream KWin and
   plasma-workspace libraries.

Each rung must earn the next. If rung 2 gets us 90% of the Ember look,
we do not fork Breeze for the last 10% until that 10% is proven to
matter. The failure mode this avoids: forking four large C++ codebases
on day one, then spending every Plasma release (roughly every four
months, plus monthly point releases) rebasing instead of shipping.

## Phase 0 — what we already have (done)

- Flarium wallpaper + colour scheme applied at session start
  (`flarium-kde-theme` package's `flarium-desktop`, `docs/flarium-look.md`).
- Panel pins (Dolphin/Konsole/Settings/Firefox), skel defaults,
  night-light, mimeapps.
- Cursive FlairiumOS wordmark + EmberKen gem-E flame in GRUB/Plymouth.
- Setup window as our own QML (`flarium-setup.qml`) — proof we can
  ship QML that looks like us without touching Plasma source.
- Mobile profile boots Plasma Mobile, but fresh installs showed a
  blank bright-ember screen (no wallpaper/theme seeded, no home
  icons) — the exact class of bug Phase 1 fixes permanently.

## Phase 1 — QML theme and shell packages, no fork

Everything in this phase is data files AirCake can deliver today. No
compiler, no upstream divergence, works on Alpine's stock packages.

### 1a. `flarium-theme` — a real Plasma theme

A Plasma desktop theme package
(`/usr/share/plasma/desktoptheme/Flarium/`) with our own SVG frame
graphics: solid ink panels, ember accents, flat corners or one
consistent small radius, no translucency. This replaces the current
"stock Breeze shapes + Flarium colours" hybrid, which is why the
panel still reads as Breeze wearing orange. Ships with:

- `colors` file matching `Flarium.colors`
- panel/background/tooltip/dialog SVGs (solid fills)
- `metadata.json` so it appears in System Settings → Appearance

### 1b. `flarium-look` — look-and-feel package

A look-and-feel package (`/usr/share/plasma/look-and-feel/org.flarium.ember/`)
that bundles theme + colour scheme + wallpaper + cursor + splash +
lock screen + **default panel layout** (the `contents/layouts/`
desktop script). This is the important one: applying one package
gives a fresh user the whole Ember desktop — panel position, pins,
clock, launcher — instead of our session scripts racing plasmashell
at first boot. It also fixes Mobile seeding if the mobile shell
package (1d) ships the equivalent defaults.

Look-and-feel packages are how KDE itself ships "Breeze" vs "Breeze
Dark" vs distro looks; using the mechanism is not a workaround, it is
the intended path.

### 1c. Our own applets where stock ones fight the look

QML applets in `/usr/share/plasma/plasmoids/org.flarium.*`:

- **Launcher** — Ember button (gem-E flame), menu in our layout.
  Replacing Kickoff's *appearance* via theme only goes so far; a
  small custom launcher is a contained QML project.
- **Clock** — already prototyped (`rootfs-kde/flarium-clock`); promote
  to a proper applet.
- **Task manager / pager** only if theming stock ones is not enough.

Applets are per-profile: Full gets the desktop set, Mobile keeps
Plasma Mobile's.

### 1d. Mobile shell defaults package

Extend `desktop-mobile` (AirCake package) so first boot is Ember by
construction: wallpaper, theme, colour scheme, seeded home icons
(Notes, Firefox, Files, Settings, AirCake/Store when it exists),
`org.kde.breeze.mobile` replaced by our defaults where Plasma Mobile
allows config-level override. No source changes; this closes the
blank-screen bug at the packaging layer.

### 1e. Breeze tweaks without forking Breeze

Breeze is three things: a widget style (C++), a Plasma theme (SVG),
and an icon theme (SVG). We only need the middle one replaced (1a)
and icons *augmented*: an icon theme that inherits Breeze
(`Inherits=breeze`) and overrides just the icons we care about
(launcher, our apps, folders in ember). Inheriting means upstream
icon updates flow in for free and our package stays tiny. Forking
the full Breeze icon set (thousands of SVGs) is explicitly not
planned.

Exit criteria for Phase 1: fresh Full and Mobile boots look like
FlairiumOS with zero session-script race hacks, delivered as AirCake
packages (`flarium-theme`, `flarium-look`, `desktop-mobile` update),
screenshot-verified in the chroot.

## Phase 2 — small patches, carried properly

Some things config and QML cannot reach. Examples we already know or
can predict:

- `plasma-workspace`: session startup order/defaults, `startplasma`
  behaviour, splash (`ksplash`) branding beyond what look-and-feel
  covers, lock screen (`kscreenlocker`) defaults, `kglobalaccel`
  default shortcuts, shutdown/logout dialog text and layout.
- `kshell`/shell loading: which shell package loads per profile
  (desktop vs mobile vs a future TV shell) — today `flarium-session`
  scripts around this; a tiny patch or a proper `kshell` config may
  replace the scripting.
- `plasma-desktop`: containment defaults that layout scripts cannot
  express, applet config defaults.
- `kwin`: default window decoration buttons/behaviour, effects
  defaults (animations off in Light/Minimal is config today; making
  Ember the *default* decoration is a patch or a decoration package
  — prefer a decoration package first, it is QML/C++ plugin, not a
  fork).

### How patches are carried: aports-style, not a fork

Two options, in preference order:

**Option A — patch Alpine's aports.** Alpine builds Plasma from
`aports` (community repo) with its own patch stack. We keep a small
overlay: for each patched component, a directory with the upstream
version pin, our `*.patch` files, and a build script that fetches
Alpine's aport, applies our patches on top, and builds with
`abuild`. Pros: Alpine already solved musl/Qt/toolchain issues;
security updates arrive as aport bumps we rebase patches onto; our
diff stays visible and small. Cons: tied to Alpine's version cadence
(Plasma 6.3.6 on 3.22) and their build choices.

**Option B — patch pinned upstream tarballs.** Same patch stack, but
built from KDE's release tarballs with our own build recipe. Pros:
we can move faster than Alpine (e.g. a newer Plasma point release),
no aport archaeology. Cons: we own the full build recipe — deps,
musl fixes Alpine already carries, install layout. Only worth it if
Alpine's version is the blocker.

Either way the rule is: **patches are few, small, and upstreamable in
spirit.** Every patch gets a header saying why it exists and what
upstream change would let us drop it. If a patch grows past a few
hundred lines, that is the signal it wants to be Phase 3 (a fork of
that one component) or an upstream contribution, not a bigger patch.

Where patches live: `plasma-patches/` in this repo (or a sibling
`openfiddles/plasma-patches` repo once it outgrows a folder), one
directory per component, version-pinned. Not in the image build
scripts as sed one-liners.

## Phase 3 — fork exactly one component at a time

When a component needs sustained, structural change — not a patch —
we fork *that component only*, in its own OpenFiddles repo, mirroring
how EmberKen is kernel-only and FlairiumOS is its own project.

Likely order, by payoff per maintenance cost:

| Component | Why fork | Size/risk |
| --- | --- | --- |
| `plasma-mobile` | Mobile is a headline profile; home screen, app drawer, quick settings are the product. Upstream is smaller and moves slower than desktop Plasma. | Medium. QML-heavy, which suits us. |
| `plasma-desktop` | Containments, panel, applets host. Only if custom applets + theme hit a wall. | Large C++/QML. High rebase cost. |
| `plasma-workspace` | Session, lock screen, splash, krunner. Patch-first (Phase 2); fork only if patches pile up. | Large, many small programs. |
| `kwin` | Compositor. Effects, decoration, window rules, future TV/camera profiles. Highest risk: a broken KWin is a black screen. | Very large C++. Fork last, if ever. |
| `breeze` | Widget style + icons. Theme/inherit covers us (1a/1e); fork only for a custom widget style. | Icons huge, style medium. Low priority. |

Fork rules, learned from EmberKen:

- **GitLab is home, GitHub mirrors** for Actions builds, same as
  EmberKen/FlairiumOS. Protected main, changes via MR.
- **Track upstream as a remote**, rebase/merge on each Plasma point
  release; never let the fork drift more than one minor version
  behind. A fork two versions behind is a rewrite waiting to happen.
- **Keep our commits on top and labelled** (`flarium:` prefix), so
  the diff against upstream is always one `git log upstream..main`
  away and auditable.
- **Upstream what we can.** Bug fixes and generic improvements go to
  KDE; every accepted patch is maintenance we never pay again. This
  also fits the OpenFiddles promise: code stays public.
- **License stays upstream's** (mostly GPL-2.0+/LGPL for Plasma
  components). Our additions follow the component's license; no
  relicensing games.

## Phase 4 — our own shell package (the endgame, if earned)

The deepest customization that is still not "fork all of Plasma": a
custom shell package, `org.flarium.desktop` (and later
`org.flarium.tv`, `org.flarium.camera` — same profile thinking as
EmberKen), with our own containments and layout, running on upstream
`plasma-workspace` libraries and KWin. This is how Plasma Mobile
itself relates to desktop Plasma: shared libraries, different shell.

This is where a genuinely FlairiumOS-shaped desktop lives — panel,
launcher, overview, notifications styled as one solid-Ember system —
while KWin, the session, and the libraries stay upstream and keep
receiving fixes. It is also the natural home for Rust-backed shell
pieces (our applets calling Rust backends, same pattern as Notes and
setup) instead of growing C++.

Phase 4 is gated on Phase 1–3 proving we actually need it. If theme +
applets + a mobile fork gets us the product, we stop there and spend
the effort on apps and AirCake instead.

## Building: GitHub Actions, like everything else

Alyshia's rule: GitHub Actions does the building. Plasma components
are C++/Qt6/CMake — heavier than the kernel in dependency terms, but
the pattern is the same as EmberKen:

- One workflow per component repo (or one workflow with a matrix in
  `plasma-patches`), triggered on push/tags/manual, **never
  cancel-in-progress** for the long builds (lesson from EmberKen:
  cancelled runs never save cache).
- **ccache** with a stable restore key + run-unique save key, sized
  for Qt/C++ (the 10 GB/repo Actions cache limit is shared — budget
  it; kernel and Plasma in separate repos keeps pools separate).
- Build environment: Alpine container (musl, matching the target) —
  building Plasma for musl on a glibc runner and shipping it into an
  Alpine rootfs is asking for subtle breakage. `abuild` in an Alpine
  container for Option A; CMake + `DESTDIR` staging for Option B.
- Artifacts: built package files + checksums, uploaded as Actions
  artifacts and attached to a GitHub Release on tags, exactly like
  EmberKen releases. The image workflow then consumes a pinned
  release, never a floating "latest".
- Version pinning file per component (like `EMBERKEN_VERSION`):
  upstream version, our patch/fork commit, expected sha256. The
  image build fails loud if the pin does not match — no silent
  fallback to stock Plasma once we have switched a component over,
  same no-fallback rule as dropping the Alpine kernel.

Build-time expectation, honestly: a single Plasma component is
minutes-to-tens-of-minutes on Actions with a warm ccache; cold builds
are the expensive ones, which is why cache discipline matters more
than raw speed. We do not build Plasma in the sandbox (1.5 CPU cap);
the chroot is for testing built packages, not compiling Qt.

## Delivery: AirCake, external artifacts

Custom Plasma pieces are packages like everything else
(`docs/aircake.md`, `docs/replacing-apk.md`):

- Phase 1 theme/look/applet packages are small QML/SVG — they live in
  GitHub `OpenFiddles/Flairium-KDE` as `.airp` packages (`flarium-kde-*`).
- Compiled components (Phase 2+) are big. They ship as external
  `.airp` artifacts: index stub on Bitbucket with `url` + required
  `sha256`, file hosted on GitHub Releases (2 GiB/file, no total
  cap) — the mechanism already built and tested for exactly this.
  Bitbucket's 1 GB workspace cap is never spent on compiled Plasma.
- **System scope is supported.** Plasma components install to
  `/usr/share/plasma/...`, `/usr/lib/qt6/plugins/...` etc., not
  `/usr/local`. AirCake system-scope install now lands `scope: system`
  packages under `/` (issue #46; pinned SHA-256 required, unsigned
  packages refused). Phase 1 packages can start in the current scope
  and move.
- **Replace, don't coexist.** A patched `plasma-desktop` replaces the
  converted package of the same name (versioned provides/conflicts in
  AirCake metadata), so there is exactly one plasmashell on the
  system. Two shells fighting over the session is a support nightmare
  we design out now.
- Updates ride `flarium-update` + AirCake upgrade, with the same
  backup-first behaviour; a broken shell update must be roll-backable
  to the previous package version, because the shell *is* the UI you
  would use to fix it. Minimal/TUI profile is the recovery path —
  keep it working and shell-independent.

## Risks and how we carry them

| Risk | Mitigation |
| --- | --- |
| Rebase treadmill: Plasma releases every ~4 months, point releases monthly | Fork late, fork one component, keep patches small and labelled, upstream fixes. Budget rebase time per release before forking, not after. |
| Alpine version lag (6.3.6 while upstream moves on) | Phase 1/2 ride Alpine; Option B tarballs only when lag actually blocks a feature. |
| musl/Qt build breakage we now own | Build in Alpine containers; prefer aports (Option A) so Alpine's fixes are inherited. |
| Black screen on boot from a broken shell/KWin | Pin exact releases in the image, fail-loud fetch, TUI recovery profile, never auto-update the shell without a rollback package present. Boot-test in QEMU via Actions before a release is pinned. |
| Cache eviction / cold builds (10 GB/repo, 7-day expiry) | Separate repos per heavy component, ccache discipline, no cancel-in-progress. |
| Scope creep: "customize Plasma" becomes "rewrite Plasma" | The ladder. Each phase has exit criteria; Rust apps and AirCake remain the main effort until a phase proves itself. |
| Design drift back to glass/translucency because stock Plasma themes lean that way | Solid Ember rule at the top of this doc; screenshot review against it for every phase. |
| License obligations (GPL/LGPL) | Keep upstream licenses, publish source (we do anyway — OpenFiddles promise), ship corresponding source for compiled packages via the public repos. |

## Phased roadmap

1. **Phase 1 (next, no fork):** `flarium-theme` + `flarium-look`
   look-and-feel package + launcher/clock applets + Mobile defaults
   baked into `desktop-mobile`. AirCake-delivered, screenshot-verified.
   Removes first-boot race hacks.
2. **Phase 2 (when Phase 1 hits a wall):** `plasma-patches/` with
   aports-based builds in Actions for the first component that needs
   it (likely `plasma-workspace` session/splash/lock defaults).
   Uses AirCake system-scope install (now supported).
3. **Phase 3 (only with evidence):** fork `plasma-mobile` first if
   Mobile needs structural work; other components only as their
   patch stacks prove too big. GitLab home, GitHub mirror + Actions,
   upstream tracked, one minor version max drift.
4. **Phase 4 (endgame, if earned):** `org.flarium.desktop` shell
   package (+ TV/camera siblings later) on upstream libraries/KWin,
   Rust-backed applets, solid OpenFiddles throughout.

Explicitly not planned: forking KWin early, forking the Breeze icon
set, building Plasma in the sandbox, liquid glass in any phase, or
diverging from upstream APIs that our QML/Rust apps depend on.

## Decisions for Alyshia (when we start Phase 1)

- Panel position/layout for the Ember look-and-feel default
  (bottom panel like now, or something more ours)?
- Launcher: custom Ember launcher applet in Phase 1, or theme Kickoff
  first and replace later?
- Mobile home screen: seeded icons only, or a custom home containment
  as the first `plasma-mobile` patch/fork candidate?
