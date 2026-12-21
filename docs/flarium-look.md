# Flarium desktop look

The KDE edition and the disk image both get the Flarium look from the
`OpenFiddles/Flairium-KDE` packages and apply it at session start: the Ember
wallpaper, the `Flarium` colour scheme, the `Flarium` Plasma theme, the ember
look-and-feel and panel layout, the `flarium-motion` KWin effect and the
"About Flarium" entry. The desktop is still Plasma 6; the look files are AirCake
packages, not files built into this repository.

| Part | Package in OpenFiddles/Flairium-KDE | Where the image has it |
| --- | --- | --- |
| Wallpaper | `flarium-kde-theme`, `files/share/wallpapers/Flarium/contents/images/flarium-wallpaper.svg` | `/usr/local/share/wallpapers/Flarium/...` and `/usr/share/wallpapers/Flarium/...` |
| Colour scheme | `flarium-kde-theme`, `files/share/color-schemes/Flarium.colors` | `/usr/local/share/color-schemes/Flarium.colors` and `/usr/share/color-schemes/Flarium.colors` |
| Plasma theme | `flarium-kde-theme`, `files/share/plasma/desktoptheme/Flarium/` | `/usr/local/share/plasma/desktoptheme/Flarium/` |
| Look-and-feel, panel | `flarium-kde-theme`, `files/share/plasma/look-and-feel/org.flarium.ember.desktop/` and `layout-templates/` | `/usr/local/share/plasma/...` |
| Menu entry | `flarium-kde-about`, `files/share/applications/flarium-about.desktop` | `/usr/local/share/applications/flarium-about.desktop` and `/usr/share/applications/flarium-about.desktop` |
| About window | `flarium-kde-about`, `files/bin/flarium-about` and `flarium-about.qml` | `/usr/local/bin/flarium-about`, `/usr/local/share/flarium/flarium-about.qml` |
| Applies the look | `flarium-kde-theme`, `files/bin/flarium-desktop` | `/usr/local/bin/flarium-desktop` |
| Motion effect | `flarium-kde-motion`, `files/share/kwin/effects/flarium-motion/` | `/usr/local/share/kwin/effects/flarium-motion/` |
| Mobile shell | `flarium-kde-mobile`, `files/share/plasma/` | `/usr/local/share/plasma/` |
| Build block | `scripts/build-info.sh` | `/etc/flarium-build` |

The wallpaper is a flat vector drawing in the OpenFiddles colours
(Alyshia, 2026-12-12: the old orange was harsh) — deep-sky ink `#0f2b3d`
for the sky, baby sky blue `#a9ddf5` as the balancing colour, fiery orange
`#f2762e` softened and kept as an accent for the disc, soft peach `#ffb27a`
for the horizon line, cream `#fff7ed` for text. Contrast: baby sky on ink
10.0:1, cream on ink 13.8:1, fiery orange on ink 5.2:1, and text never
sits on the orange. It is sharp on 720x1280 and on 2560x1600, and it is a
real file in the Flairium-KDE repository, not a rendered copy. The colour
scheme uses the same palette.

## How the session applies it

1. `rootfs-kde/flarium-x11` runs `plasma-apply-colorscheme Flarium` inside the
   session bus, before KWin and plasmashell start. Plasma reads its palette from
   `kdeglobals` while it starts, and a scheme applied to a running shell leaves
   the panel light.
2. After plasmashell is up, `/usr/local/bin/flarium-desktop` applies the
   wallpaper with `plasma-apply-wallpaperimage`, the colour scheme with
   `plasma-apply-colorscheme` and the Plasma theme with
   `plasma-apply-desktoptheme`, then checks each setting in the config that owns
   it (`plasma-org.kde.plasma.desktop-appletsrc`, `kdeglobals`, `plasmarc`) and
   applies it again until it sticks: plasmashell writes its containment config
   while it starts, so one early call can be lost.
3. The wallpaper call talks to plasmashell, so it can lose that race. If it does
   not apply, the log says why and the wallpaper is tried once more after ten
   seconds, when the session has settled.

## What the log says when it does not apply

Every setting that is not on screen gets a line that starts `look:   ERROR` and
names the real reason: the file is not readable, the tool is not installed, or
the call failed with its exit code and the last line it printed. The wallpaper
line comes first, and a wallpaper that fails twice ends with
`ERROR wallpaper ...: still did not apply after the retry`. A run where it does
work prints `look:   wallpaper ..., after 1 call(s)` or
`look:   wallpaper applied on the retry`.

Check what is installed, in a running session or on a mounted image:

```sh
/usr/local/bin/flarium-desktop --status
/usr/local/bin/flarium-about --text
```

## About Flarium

The entry is in the Application menu, and KRunner finds it as "About Flarium".
It runs `/usr/local/bin/flarium-about`, which reads `/etc/flarium-build` — the
block `scripts/build-info.sh` writes at build time from `VERSION` and git — and
shows it in a Plasma applet window shown by `plasmawindowed`. No line of the
block is typed into any file in this repository. `--text` prints the same block
without a window, for a machine with no display.

## Palette sweep (2026-12-12)

Alyshia: "change any other colors." The OpenFiddles palette now runs
everywhere, not just Flybuc/wallpaper: Rust apps (Store/Settings/Shot/
Archive/Notes 0.2.1, distinct faces kept), Mobile shell + lock screen,
setup + cage installer QML, setup TUI, Plymouth, GRUB/Flybuc, AirP icon
template, and these docs. Roles: baby sky `#a9ddf5` = selection, focus,
borders, indicators; fiery orange `#f2762e` = accent only (disc, CTA,
stamp, shutter), ink text if text must sit on it; deep-sky ink `#0f2b3d`
background, surfaces `#14364e`/`#1d4a66`, borders `#2a5a7a`, soft peach
`#ffb27a` headings, cream `#fff7ed` text, muted sky `#b9d2e0` secondary
text. Old harsh `#e8622c`, `#ffa15c` and brown `#241a16` are gone from
the tree (historical mentions only). Semantic green/red (success/error)
stay, deliberately.

## Full + Mobile branding (2026-12-12)

Alyshia: "Fix that too" (Plasma Full + Mobile still looked stock).
The desktoptheme `colors` file had missed the palette sweep and still
carried the old harsh orange — it now matches `Flarium.colors`
(baby sky `#a9ddf5` selection, fiery `#f2762e` accent, ink `#0f2b3d`).
Full gets a real look-and-feel `org.flarium.ember.desktop` (scheme,
Flarium Plasma theme, Ember wallpaper, breeze-dark icons) beside the
Mobile `org.flarium.ember.mobile`; both ship in the `flarium-kde-theme` and
`flarium-kde-mobile` packages. The panel
layout's Kickoff button uses the `flarium-ember` icon, skel
`kdeglobals`/`plasmarc` seed the scheme+theme before first session,
and `flarium-desktop` now also applies the Plasma theme
(`plasma-apply-desktoptheme Flarium`) with the same settle/log rules.

## Light (Xfce) branding

Light is branded too, not stock Xfce (Alyshia, 2026-12-12: "It isn't
branded rn... Fix it"). `rootfs-kde/xfce/` carries a Flarium GTK theme
(baby sky selection, fiery accent only, ink surfaces), a Flarium
xfwm4 window theme (ink title bar, sky rule, fiery close hover; pixmaps
generated by `scripts/xfce-theme-assets.py`), a Flarium icon theme
(ember start button over Breeze), the Flarium wallpaper (PNG render for
xfdesktop), and xfconf seeds for theme/icons/wallpaper/panel/terminal.
The panel is one bottom ink bar: Whisker menu labelled "Flarium" with
the ember icon (stock applications menu if Whisker is absent),
terminal/files/Firefox/settings launchers, tasklist, tray, clock.
Setup AirCake-installs `xfce4-whiskermenu-plugin` with the rest of Light.

`flarium-xfce-seed` applies the seeds once per home
(`~/.config/flarium/xfce-seeded-v1` marker; user changes stick after),
`--force` reseeds, `--check` verifies, and `--live` re-asserts the
wallpaper over xfconf once the session bus is up, because xfdesktop
4.20 keys it by an opaque monitor identifier a seeded file can miss.
The desktop-xfce package carries the same theme/seeds for machines
that switch to Light after install, and its session body seeds +
live-applies before `xfce4-session`. Verified in the chroot:
`flairium-xfce-branded.png` (real Xvfb shot, components hand-started;
`xfce4-session` itself still not proven in the sandbox).

## Palette guard

`python3 scripts/flarium-palette-check.py` (CI runs its tests via
`scripts/test-palette.py`) keeps the palette honest in the Rust apps' QML:
every hex colour must be a known palette/semantic colour with a role, the
retired harsh `#e8622c`/`#ffa15c`/brown `#241a16` fail on sight, and the
documented text pairs must keep WCAG contrast >= 4.5:1 (fiery accent on ink
>= 3:1, accent only — never body text). New colours are added to the checker
deliberately, with a role, not sprinkled in. It guards colour drift only;
distinct app faces and layout are still human judgement.
