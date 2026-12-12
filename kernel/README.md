# Flarium custom kernel

Built by GitHub Actions (`.github/workflows/build-kernel.yml`), never
in the sandbox. Full rationale: [`docs/custom-kernel.md`](../docs/custom-kernel.md).

- `VERSION` — pinned upstream version (matches Alpine `linux-lts`),
  localversion suffix, tarball hash.
- `config.d/*.config` — config fragments merged over Alpine's
  `linux-lts` config, in filename order. One topic per file; comment
  *why*, not just *what*. This is the whole customization surface —
  we carry no source patches unless a fragment can't express it.

The image always keeps Alpine's prebuilt kernel as a second GRUB
entry. The custom kernel is opt-in until it has earned default.
