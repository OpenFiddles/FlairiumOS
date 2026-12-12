# Architecture

FlairiumOS separates the operating system build, the kernel, the package
manager, the installer, and optional payloads.

```text
EmberKen source/release
        |
        v
FlairiumOS build --> small or full rootfs --> disk/ISO artifact
                         |                         |
                         v                         v
                      AirCake                 cage installer
                         |                         |
                         +--> payloads --> chosen desktop/runtimes
```

## Kernel

EmberKen is an independently maintained Linux 6.12 kernel project. FlairiumOS
pins an EmberKen release and checksum. Alpine's prebuilt `linux-lts` kernel is
kept as a fallback entry until EmberKen earns default status on real hardware.

## Userspace

The base image is Alpine Linux. It contains BusyBox, networking, the installer,
and the tools needed to boot. The fuller variants add Plasma or Xfce and the
selected applications and runtimes.

## Boot

GRUB/Flybuc provides BIOS and UEFI boot entries. Plymouth draws the boot splash.
The hardware initramfs finds the FlairiumOS partition and switches to the root
filesystem.

## Package management

AirCake is FlairiumOS's Python-based package manager. The main package index is
served from a Bitbucket repository, while large desktop and runtime payloads
may be carried on the medium or downloaded during setup.

## Installer

The default installer is a cage/seatd single-window QML wizard. It writes a GPT
disk layout, installs the base system and bootloader configuration, creates the
local account, queues payloads, and finishes first-boot setup.

## Desktop variants

- **Mobile** - Plasma Mobile
- **Full** - Plasma 6
- **Light** - Xfce
- **Minimal** - text environment
