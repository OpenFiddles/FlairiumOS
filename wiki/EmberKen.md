# EmberKen

EmberKen is the independently maintained kernel project for FlairiumOS.

- **Project:** [OpenFiddles/EmberKen](https://github.com/OpenFiddles/EmberKen)
- **Base:** Linux 6.12.121
- **Release name:** `-flarium-ember`
- **Runtime name:** `6.12.121-flarium-ember`

The kernel repository starts from Alpine's `linux-lts` configuration and adds
small configuration fragments for identity, boot shape, desktop behavior,
zswap, MGLRU, and Waydroid-compatible dependencies.

## Pinning policy

FlairiumOS records the kernel release in `EMBERKEN_VERSION` and verifies its
SHA-256 checksum before use. Alpine's prebuilt kernel remains a fallback boot
entry until EmberKen is proven on real hardware.

## Updating

EmberKen tracks the upstream 6.12.y stable series. Each upstream import updates
the exact pinned version and base commit. EmberKen does not float on
"latest."

## Building

GitHub Actions builds EmberKen from its source tree. The workflow merges the
base Alpine configuration with EmberKen fragments and publishes kernel, modules,
configuration, and checksum artifacts.

Detailed kernel documentation is maintained in the EmberKen repository.
