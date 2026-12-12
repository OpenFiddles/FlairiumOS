# Custom kernel: EmberKen (separate project)

The custom kernel is **not** in this repository. It lives in its own
project, **EmberKen** — EmberKen is just the kernel, FlairiumOS is
just the OS:

- GitLab (source of truth): <https://gitlab.com/openfiddles/EmberKen>
- GitHub (push mirror, where Actions builds it):
  <https://github.com/OpenFiddles/EmberKen>

EmberKen is a pinned upstream LTS kernel built with Alpine's
`linux-lts` configuration plus Flarium config fragments
(`LOCALVERSION=-flarium-ember`). The rationale, customization menu,
config fragments, version pin, and build workflow all live there —
see EmberKen's `README.md` and `docs/custom-kernel.md`.

This repo ships Alpine's **prebuilt** `linux-lts` kernel in the image
(`.github/workflows/build-image.yml`), and that prebuilt kernel stays
as a fallback GRUB entry permanently. When EmberKen has proven itself
on real hardware, FlairiumOS will consume its published artifact
(vmlinuz + modules) as an additional boot entry — the kernel source
and config still won't move in here.
