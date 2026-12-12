# Boot and Setup

## Boot menu

Flybuc uses a regular themed GRUB menu. The menu supports BIOS and UEFI and
provides:

| Entry | Effect |
| --- | --- |
| Start FlairiumOS | normal boot |
| Landscape | forces a 1280x720 desktop |
| Safe mode | stops before the desktop and opens a root shell |

If the graphical theme or font cannot load, GRUB falls back to a plain text
menu with the same entries.

## Plymouth

Plymouth shows the Flarium wallpaper and wordmark before the root filesystem is
mounted. It starts before the desktop and is shared across supported firmware
paths.

## Kernel command lines

Common options include:

- `flarium.root=auto` - automatically find the root filesystem
- `flarium.orientation=landscape` - force landscape
- `flarium.safe=1` - enter safe mode
- `flarium.setup=skip` - skip setup for one boot

## First-boot setup

`flarium-setup` runs on tty1 before the desktop. It collects:

- language
- keyboard layout
- timezone
- hostname
- local username
- optional user password
- optional root password

It writes `/etc/flarium/setup.conf`, but never passwords. Once
`DONE=1` is present, later boots continue directly to the desktop.

## Safe mode

Safe mode starts an interactive root shell and prints system information such
as kernel, DRM devices, root mount, and log locations. It does not attempt
automatic repair.
