# Building

## Build entry points

| Command | Purpose |
| --- | --- |
| `./build --check` | verify pins and host tools without building |
| `./build` | build the default disk image |
| `./build --iso` | build a small hybrid ISO |
| `./build --full --iso` | build the baked Plasma ISO |
| `./build --rebuild-rootfs` | rebuild the cached KDE rootfs |
| `./build --payloads DIR` | add payloads to an image |

## Build stages

1. Fetch and verify pinned sources and EmberKen.
2. Build or reuse the requested root filesystem.
3. Build payloads or include an external payload directory.
4. Create the GRUB-based disk image or ISO.
5. Read back and verify the image.
6. Write compressed artifacts and `SHA256SUMS`.

## Repository layout

- `build.sh` - base image construction
- `build` - top-level build wrapper
- `sources.lock` - source hashes and pinned downloads
- `EMBERKEN_VERSION` - pinned EmberKen release
- `rootfs/` - small BusyBox/root filesystem
- `rootfs-kde/` - KDE, cage installer, and desktop assets
- `rootfs-disk/` - disk initramfs and GRUB assets
- `scripts/` - build, boot, test, and asset scripts
- `docs/` - detailed subsystem documentation
- `artifacts/` - proof logs and screenshots

Build output normally lives in `base/`, `cache/`, `dist/`, `run/`,
`toolchain/`, `third_party/`, and `.venv/`; these directories are not source.

## CI

GitHub Actions runs the build steps for pushes and publishes tagged releases.
The CI artifact should match the local build for the same pinned sources.
