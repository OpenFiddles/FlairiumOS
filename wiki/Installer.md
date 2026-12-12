# Installer

The FlairiumOS installer is a cage/seatd single-window wizard. It avoids the
dependency on a running desktop while installing a desktop.

## Session

```text
init -> seatd -> cage -> flarium-installer
```

If cage or QML is unavailable, the session may fall back to labwc or an existing
TTY wizard. A rescue shell remains available when the graphical installer cannot
start.

## Installation steps

1. Select language, keyboard, timezone, network, and package mirror.
2. Prepare the target disk and warn clearly that guided install erases it.
3. Copy the base system and EmberKen kernel.
4. Create a local account and choose password policy.
5. Choose a desktop: Mobile, Light, Full, or Minimal.
6. Choose runtimes and optional applications.
7. Write setup configuration, unmount targets, and reboot.

## Disk layout

The guided layout uses:

- 1 MiB BIOS boot partition
- 512 MiB FAT32 EFI system partition
- ext4 root partition

Real block-device writes require an explicit erase confirmation. Mounted disks
and system disks are refused.

## Payloads

Large packages use `.airp` payload files. Payloads can be:

- bundled on the installation medium
- split into chunks below FAT32 and GitHub asset limits
- downloaded as a fallback

Every payload and chunk is checked with SHA-256 before AirCake sees it. The
wizard labels choices as `ON MEDIUM` or `DOWNLOAD` so network requirements are
visible.

## Password handling

Passwords are passed to `chpasswd` on the target and are never written to setup
files or logs. An empty password means passwordless login, with the wizard
displaying a clear warning.

## Detailed documentation

- [Installer implementation](../docs/installer.md)
- [AirCake and AirP](../docs/aircake.md)
- [Runtimes](../docs/runtimes.md)
