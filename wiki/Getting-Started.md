# Getting Started

## Host requirements

Builds run on a Linux x86_64 host. A normal build needs:

- `bash`
- `curl`
- `python3` 3.8 or newer
- `dpkg-deb`
- about 6 GB of free disk space
- `/dev/kvm` for faster QEMU builds, though TCG is supported

You do not need root for the build itself. QEMU and noVNC tools are prepared
inside the repository working tree.

## Check the host

```sh
./flarium doctor
```

The command reports required and optional checks. QEMU and noVNC are optional
unless you preview or smoke-test an image.

## Choose a build

```sh
./build --check             # verify pins and tools; build nothing
./build                     # default small build
./build --iso               # small hybrid ISO
./build --full --iso        # baked Plasma variant
```

The default build produces a small OS with the cage installer. The full variant
bakes the Plasma desktop and selected packages into the image.

## Flash an image

```sh
./flarium flash
```

You can also use `dd`, Rufus in DD mode, or Etcher. For a small image, use at
least 2 GB; use at least 8 GB for the full image.

The images are unsigned. Disable Secure Boot or use legacy BIOS boot.

## Preview and validate

```sh
./flarium smoke
./flarium version
```

`smoke` boots the disk image and verifies the Plymouth splash, Xorg, KWin,
Plasma, and keyboard input. `version` prints the release and source metadata.
