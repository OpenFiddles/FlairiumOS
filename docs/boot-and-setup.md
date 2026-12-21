# Boot selection and first boot

Two screens come before the desktop: the boot menu, and the first-boot setup.
This file says what they are, why they are built that way, and what can be
changed without touching the rest.

## Boot selection screen: a themed GRUB menu

**What it is now.** GRUB draws a graphical menu over the Flarium wallpaper, with
three entries and a five-second countdown:

| Entry | Kernel command line | What it does |
| --- | --- | --- |
| Start FlariumOS | `flarium.root=auto quiet splash` | normal boot |
| FlariumOS (landscape desktop) | the same, plus `flarium.orientation=landscape` | a panel that must stay landscape |
| FlariumOS safe mode | the same, plus `flarium.safe=1` | no desktop: a root shell on the console |

The background is a render of the wallpaper SVG, made at image build time by
`scripts/boot-theme.py`. The script reads the rects and the circle out of the
SVG and paints them, so the menu follows the wallpaper when it changes instead
of carrying a second copy of the picture. The theme is
`rootfs-disk/grub-theme/theme.txt`; the image installs it as
`/boot/grub/themes/flarium/`.

**The three options that were on the table.**

1. *Themed GRUB menu* (chosen). The choice is visible, needs no key press at the
   right moment, and works on both firmware types because both GRUB images read
   the same `grub.cfg` and carry the same `gfxmenu` and `png` modules. Cost: the
   menu is drawn by GRUB, so its text uses the console font and its layout is
   the theme file, not a full toolkit.
2. *Hidden GRUB with Plymouth doing the visible work.* Prettier in theory, but
   the recovery entry then needs a held key during a two-second window. A user
   who needs safe mode is usually the user whose machine does not boot, and
   "hold Shift at the right moment" is a support call. It also puts two
   different pictures (Plymouth, then the desktop) where one menu would do.
3. *A different loader* (systemd-boot, rEFInd, a custom EFI application). Each
   one is a new dependency, a new build step and a new failure mode, and
   systemd-boot does not cover the legacy BIOS path at all. GRUB is already
   built for both firmware types by `scripts/disk-image.sh`.

**Fallbacks, so the menu can never stop a boot.** `grub.cfg` loads `gfxmenu`
and sets the theme only when the theme file is on the root and the font loaded.
If either is missing, GRUB keeps its plain text menu with the same three
entries. If the firmware has no usable video mode, the same thing happens. The
serial console is set up before the menu, so a machine with no display still
shows the entries on a serial cable.

**What can be changed without touching code.** In `theme.txt`: the title text,
the colours (`item_color`, `selected_item_color`, `title-color`), the position
and size of the list (`left`, `top`, `width`, `height`), and the hint line. In
`scripts/disk-image.sh`: the entry names, the countdown (`set timeout=5`), and
which entry is the default (`set default=0`).

## First boot: a console setup wizard

**What it was.** Nothing. The image booted straight into Plasma as `root`, with
the host name `flarium`, no user account, no root password, and UTC. There was
no setup screen of any kind.

**What it is now.** `flarium-setup` runs on tty1 before the session. It asks
seven things and writes them, then hands over to `flarium-login`, which starts
Plasma after the password check:

| Question | Default | Where it goes |
| --- | --- | --- |
| Language | English | `/etc/locale.conf`, `~/.config/plasma-localerc` |
| Keyboard layout | `us` | `/etc/conf.d/keymaps`, `/etc/X11/xorg.conf.d/20-flarium-keyboard.conf`, `~/.config/kxkbrc` |
| Time zone | UTC | `/etc/localtime`, `/etc/timezone` |
| Host name | `flarium` | `/etc/hostname`, `/etc/hosts` |
| User name | `flarium` | `adduser`, groups `wheel audio video input tty` |
| User password | empty = locked | `chpasswd`; never written to a file |
| Root password | empty = locked | `chpasswd`; never written to a file |

The record is `/etc/flarium/setup.conf` (no passwords in it). When it says
`DONE=1`, later boots go straight to `flarium-login`, which asks for the setup
user's password before the desktop starts. Three wrong passwords print
`LOGIN REFUSED` and return to the prompt without starting the desktop; a locked
password prints `no password set, starting the desktop` once and still starts
the session, so nobody is locked out. `flarium-setup --force` shows the
questions again, and `flarium.setup=skip` on the kernel command line skips them
for one boot.

The desktop then runs as the user that was created: X stays root, because it
opens the DRM device and the virtual terminal, and `kwin_x11` and `plasmashell`
run as the setup user. The session log says which user it started and records
`id -un` from the user's shell.

**Setup recap card.** `scripts/flarium-setup-recap.py` reads
`/etc/flarium/setup.conf` (both the `KEY=VALUE` wizard shape and the JSON
shape `flarium-installer-essentials` writes) and prints a plain-words
"here's what you chose" card: desktop, language/keyboard/time zone,
reduced motion, runtimes and privacy toggles with honest maturity labels,
accessibility picks, picked apps, and warnings (experimental glass on,
empty-password warning shown, setup unfinished). It is paste-safe by
construction — only an allow-list of choice keys is shown, account/machine
names are reported as recorded-or-not and never by value, unknown keys are
counted but never echoed, and a missing file says "no choices recorded
yet" instead of guessing. `--json` gives the same recap machine-readably;
`scripts/test-setup-recap.py` covers both shapes and the leak checks (CI
picks it up by name). Not yet wired into the wizard's final screen or
Welcome Center — that hookup is the next slice; the card itself is proven
in tests only, untested on a booted image.

**Why a console wizard and not a Plasma app.** A Plasma setup app needs a
compositor, a session bus and a working DRM device *before* a user exists. On a
4 GB USB stick in an older PC that is exactly the part most likely to fail, and
when it fails there is no way to finish the setup. The console wizard needs no
Qt, no GPU, no network and no running desktop: it is text on tty1, it also
prints to the serial port, and it works on the same kernel that just booted.
The cost is that it looks like a console, not like Plasma.

**What can be changed without touching code.** The wording and the defaults are
in `rootfs-kde/flarium-setup`: the `ask` lines, the language and time zone
lists, and the default values. The order of the questions is the order of the
`out`/`ask` calls in that file.

## Safe mode

`flarium.safe=1` makes `flarium-session` stop before the desktop and leave a
root shell on the console. It prints the host name, the kernel, the DRM devices,
the root mount and where the logs are, then runs `sh -i`. Nothing is repaired
automatically. This is the entry to use when the desktop does not start.
