# .aird — AirDrivers

Alyshia's addition (2026-12-12): selectable driver packages in the
installer Drivers step, matched to detected hardware.

## What an .aird is

The driver kind of AirPacket. Same container as `.airp` (zip with
`package.json` format 2 + a `files/` payload tree mirroring the
install root), with `"kind": "driver"` and a `hardware` match block:

```json
{
  "format": 2, "kind": "driver",
  "name": "driver-wifi-intel", "version": "1.0.0", "release": 1,
  "arch": ["x86_64", "aarch64"], "license": "MIT",
  "description": "AirDriver: Intel WiFi (iwlwifi)",
  "hardware": {
    "category": "wifi",
    "vendors": ["8086"],
    "ids": ["8086:51f1"],
    "classes": ["0280"],
    "modalias": ["pci:v00008086d*sv*sd*bc02sc80*"]
  },
  "file_hashes": {"etc/modprobe.d/flarium-iwlwifi.conf": "<sha256>"}
}
```

- Match rules (any hit matches): exact `vendor:device` ids, vendor
  ids, PCI class prefixes, modalias globs.
- `file_hashes` is recorded at build time; install verifies every
  payload file's SHA-256 and refuses tampered packages. Nothing
  installs unverified (same rule as payloads, `docs/installer.md`).
- Payload is config/firmware selection. Kernel modules live in
  EmberKen; firmware blobs come from the converted Linux firmware
  packages (from Alpine `linux-firmware-*` sources, their licenses), never
  redistributed inside an .aird
  unless the license clearly allows it.

## AirP / AirCake relation

AirP is the package creator, AirCake is the package manager — that
split does not change. `.aird` is the driver package *kind*:
AirP builds it, AirCake lists/installs/removes it like any package
(index entries carry `kind` + `hardware`), and the installer adds
hardware matching + selection on top.

## Tool: scripts/flarium-aird.py

Stdlib-only, universal Python.

```sh
flarium-aird.py detect [--sysfs DIR]          # PCI/USB from sysfs, JSON
flarium-aird.py list --packages DIR           # available + matched/recommended
flarium-aird.py match --packages DIR          # only hardware matches
flarium-aird.py build SRC_DIR OUT.aird        # build + record hashes
flarium-aird.py install --root TARGET *.aird  # verified install to target
```

Detection reads `/sys/bus/{pci,usb}/devices` (vendor/device/class/
modalias), degrading gracefully where sysfs is absent (chroot,
file target). Install is path-safe and records the selection in
`<target>/etc/flarium/drivers.json`.

## Installer Drivers step

Detected hardware is matched against available .aird packages
(on-medium payloads + the enabled package sources). Matched drivers are
pre-selected as recommended; the user can select/deselect each one.
Unmatched drivers stay listed but unselected. Selected drivers
install into the target during the drivers/firmware step, before
first login, so WiFi/graphics/audio work immediately.

Shipped drivers (flairium-packages): `driver-wifi-intel`,
`driver-wifi-realtek`, `driver-graphics-mesa`, `driver-audio-sof`.

## Honest limits

Matching/install logic is tested (scripts/test-aird-installer.py)
and detection verified against this sandbox's real sysfs. Whether a
given driver makes real hardware work is untested until bare-metal
boot; no such claim is made.
