# .airp packages: AirP creates, AirCake manages

Two separate tools, two separate jobs:

- **AirP** (`airp`) is the package *creator*, its own separate Rust
  project (`~/workspace/AirP`, ships as the `airp` aircake package):
  `airp init` / `airp create` scaffold a package, `airp make` builds
  it into a `.airp` file, `airp push` publishes it to the package
  repo (source + release + rebuilt index + git push), and
  `airp update` / `airp doctor` / `airp redo` / `airp info` /
  `airp verify` / `airp help` cover the rest of the creator side.
- **AirCake** (`aircake`) is the package *manager*: it installs,
  removes, and upgrades packages on the system.

AirP makes packages; AirCake manages them. Neither does the other's
job.

`.airp` is the FlairiumOS package file format: one file per package,
built with `airp make`, installed with `aircake install ./thing.airp`.
New packages are made this way — `airp init` scaffolds one, `airp make`
builds it. The older unpacked folders in the package repo
(`packages/<name>/package.json` + `files/`, fetched as a repo zip by
aircake) keep working; they are the same package, unbuilt.

## Format

A `.airp` file is a zip archive named `<name>-<version>.airp`:

```
flarium-setup-0.1.0.airp
├── package.json                  format-2 metadata (docs/aircake.md)
├── files/                        payload, mirrors the install root
│   ├── bin/flarium-setup         -> /usr/local/bin/flarium-setup
│   └── share/applications/…      -> /usr/local/share/applications/…
└── <icon>.svg                    optional, named by "icon" in package.json
```

- `package.json` sits at the archive root (no wrapping folder) and
  carries the same format-2 metadata aircake already reads: `format`,
  `name`, `version`, `release`, `arch`, `license`, `maintainer`,
  `homepage`, `description`, `icon`, `requires`, `conflicts`,
  `provides`.
- `files/` is the payload tree. Package code is never executed at
  install time — there are no install scripts, same rule as folder
  packages.
- `airp make` stamps one extra field into the archived
  `package.json`: `"sha256"`, the payload tree hash — SHA-256 over
  sorted regular payload relpath + NUL + file bytes, the same algorithm
  aircake uses for its index tree hash, computed over `files/` only
  (the metadata cannot hash itself). Symlinks are validated and stored as
  first-class zip entries (Unix mode `S_IFLNK`, target as content), but
  they are not part of the hash, matching AirCake. `aircake install` and
  `airp verify` refuse a package whose payload does not match it.
- Archives are deterministic: sorted entries, fixed 1980 timestamps,
  deflate. Same folder in, same `.airp` out.
- Unsafe archives are refused exactly as fetched packages are:
  absolute/`..` paths, device and fifo entries, symlink targets that are
  absolute or escape the payload tree, duplicates, and the size/file-count
  caps in aircake's safe unpack.

## The AirP tool (package creator)

`airp` is a Rust binary from the flarium-setup project. It only
creates and inspects packages — installing them is AirCake's job,
separately.
(`~/workspace/flarium-setup`, `src/bin/airp.rs`):

```
airp init [name]     scaffold a package folder (package.json + files/ + README)
airp make [dir]      build <name>-<version>.airp, print size + sha256
airp info <file>     metadata and contents of a .airp
airp verify <file>   structure + payload hash checks
```

Install a built package with aircake, no index or network needed
(dependencies in `requires`, if any, still resolve from the index):

```
aircake install ./flarium-setup-0.1.0.airp
```

## The setup app is a .airp

The system setup screen is a Rust app (separate project,
`~/workspace/flarium-setup`) and ships as the `flarium-setup` .airp
package: payload `files/bin/flarium-setup` plus the Desktop Mode
launcher. It is the executable the OS runs on a fresh install /
factory reset (when `/etc/flarium/setup.conf` is missing) and for
desktop-mode switching afterwards. In the image it installs as
`/usr/local/bin/flarium-setup-gui` (the name `flarium-setup` is the
first-boot shell wizard's there); the wizard prefers it when present
and falls back to its own console questions, and the `flarium-mode`
shell launcher execs it when present. Factory reset is deleting
`/etc/flarium/setup.conf` and rebooting. See
`docs/setup-profiles.md`.

The package source lives in the public package repositories: Flairium's own
KDE desktop/app packages in GitHub `OpenFiddles/Flairium-KDE` (with built
`.airp` files under `releases/`), and `flarium-setup` plus the converted
converted packages in Bitbucket `openfiddles/flairium-packages`
(`packages/flarium-setup/`). Index entries pointing straight at hosted `.airp`
artifacts (`url` + file `sha256`, see `docs/aircake.md`) place the package
bytes outside the index repo.

## Direction: Rust tooling

FlairiumOS tooling is going Rust — it made everything better. The
setup app and `airp` are Rust. aircake itself is still Python
(`aircake.py`); rewriting it in Rust is the stated future direction,
not done yet. New tools should be Rust.
