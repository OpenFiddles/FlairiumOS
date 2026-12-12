# Kernel: EmberKen (separate project, only kernel)

The kernel is **not** in this repository. It lives in its own
project, **EmberKen** — EmberKen is just the kernel, FlairiumOS is
just the OS:

- GitLab (source of truth): <https://gitlab.com/openfiddles/EmberKen>
- GitHub (push mirror, where Actions builds + releases it):
  <https://github.com/OpenFiddles/EmberKen>

EmberKen is a pinned upstream LTS kernel built from Alpine's
`linux-lts` configuration plus Flarium config fragments
(`LOCALVERSION=-flarium-ember`), with the gem-E boot logo. The
rationale, customization menu, config fragments, version pin, and
build workflow all live there — see EmberKen's `README.md` and
`docs/custom-kernel.md`.

## The Alpine kernel is dropped

Alyshia, 2026-12-12: *"drop the alpine kernel once this gets
through."* So the image ships **EmberKen only**:

- `EMBERKEN_VERSION` pins the exact EmberKen release (version, tag,
  commit). Never float on "latest".
- `scripts/fetch-emberken.sh` downloads that release's
  `vmlinuz-*`, `modules-*.tar.gz`, `config-*` and `SHA256SUMS` from
  GitHub and verifies every asset (`sha256sum -c`; the checksum
  file's own hash is enforced too once
  `EMBERKEN_SHA256SUMS_SHA256` is filled in after the first release).
- `scripts/install-flarium-kernel.sh` installs it as
  `/boot/vmlinuz-ember` + `/lib/modules/<release>/`, writes
  `/etc/flarium-kernel`, and removes any Alpine `/boot/vmlinuz-lts`.
- `linux-lts` is not in the rootfs packages (`kmod` userspace stays
  for depmod/modprobe). `scripts/disk-image.sh` refuses to build
  without `/boot/vmlinuz-ember`, prunes any stale Alpine kernel /
  module tree from the staged image, and GRUB's default, profile
  submenu and safe mode all boot EmberKen. There is no fallback
  kernel entry.
- The image workflow fetches EmberKen **first**. If the pinned
  release does not exist yet (build still running or failed), the
  workflow fails loudly at that step. It never silently falls back
  to Alpine's kernel.

Safe mode is the recovery path now: same EmberKen kernel,
`flarium.safe=1`, root shell instead of Plasma.

## Bumping the kernel

1. Land the change in EmberKen; wait for its Actions build and
   Release (`ember-<version>-<sha7>` pre-release on main, full
   release on a `v*` tag).
2. Update `EMBERKEN_VERSION` here: version, release tag, commit,
   and `EMBERKEN_SHA256SUMS_SHA256` = sha256 of that release's
   `SHA256SUMS` file.
3. Push. The image workflow fetches, verifies and boots exactly
   that kernel; `flarium check-image` expects
   `/boot/vmlinuz-ember`.
