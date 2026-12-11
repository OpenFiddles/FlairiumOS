# Flarium desktop look

The KDE edition and the disk image both carry one wallpaper, one colour scheme
and an "About Flarium" entry, and a fresh boot shows all three. Everything else
on the desktop is the stock Plasma 6 one: no Flarium panel layout, no desktop
script, and the default panel with only the wallpaper and the colours changed.

| Part | File in this repository | Where the image has it |
| --- | --- | --- |
| Wallpaper | `rootfs-kde/wallpapers/Flarium/contents/images/flarium-wallpaper.svg` | `/usr/share/wallpapers/Flarium/...` |
| Colour scheme | `rootfs-kde/color-schemes/Flarium.colors` | `/usr/share/color-schemes/Flarium.colors` |
| Menu entry | `rootfs-kde/flarium-about.desktop` | `/usr/share/applications/flarium-about.desktop` |
| About window | `rootfs-kde/flarium-about`, `rootfs-kde/flarium-about.qml` | `/usr/local/bin/flarium-about`, `/usr/share/flarium/flarium-about.qml` |
| Applies the look | `rootfs-kde/flarium-desktop` | `/usr/local/bin/flarium-desktop` |
| Build block | `scripts/build-info.sh` | `/etc/flarium-build` |

The wallpaper is a flat vector drawing in the project colours — ink `#140d0b`
for the sky, `#24140f` and `#3a1c12` for the ground, ember `#e8622c` for the disc
and `#ffa15c` for the horizon line — so it is sharp on 720x1280 and on
2560x1600, and it is a real file in this repository, not a rendered copy. The
colour scheme uses the same four colours.

## How the session applies it

1. `rootfs-kde/flarium-x11` runs `plasma-apply-colorscheme Flarium` inside the
   session bus, before KWin and plasmashell start. Plasma reads its palette from
   `kdeglobals` while it starts, and a scheme applied to a running shell leaves
   the panel light.
2. After plasmashell is up, `/usr/local/bin/flarium-desktop` applies the
   wallpaper with `plasma-apply-wallpaperimage`, then checks both settings in the
   config that owns them (`plasma-org.kde.plasma.desktop-appletsrc` and
   `kdeglobals`) and applies them again until they stick: plasmashell writes its
   containment config while it starts, so one early call can be lost.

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
