# Replacing apk: AirCake becomes the system package manager

Long-term direction (Alyshia, 2026-12-11): **apk eventually goes away.**
AirCake — rewritten in Rust, like the rest of Flarium's own tooling — becomes
the one system package manager, and AirP stays the package creator. This
document is the phased plan for getting there without breaking updates,
security fixes, or the desktop on the way.

It is a plan, not a schedule. Each phase is useful on its own, each phase
leaves the system shippable, and no phase starts until the previous one is
boring and proven. If a later phase never happens, FlairiumOS still works.

## Where we actually are (Phase 0, today)

FlairiumOS's desktop rootfs is built on AirBase, with no Alpine minirootfs and
no `apk`:

- **AirBase owns the base system.** `scripts/kde-rootfs.sh base` calls
  `scripts/airbase-rootfs.sh`: EmberKen kernel, AirLibc and the Rust userland,
  with no `/etc/apk`, `/etc/alpine-release`, `/lib/apk` or BusyBox.
- **The Rust AirCake installs the desktop packages.** `scripts/kde-rootfs.sh
  packages` installs Plasma 6, Firefox/Kate/Gwenview/Ark/Okular, Plymouth,
  Xorg, Python 3 and the supporting packages from the signed OpenFiddles
  indexes (`github:OpenFiddles/Flairium-KDE` and
  `bitbucket:openfiddles/flairium-packages`). Packages missing from the public
  indexes are converted `.airp` files under `packages/local/`, signed into a
  temporary localhost index and removed from the rootfs source list after the
  install.
- **Runtime apk calls are converted (issue #55).** `flarium-setup` and
  `flarium-mode` install full profiles as AirCake package lists;
  `flarium-update` refreshes and upgrades with `aircake update` +
  `aircake upgrade` only (no apk check, backup world file or upgrade step);
  `flarium-waydroid` installs `waydroid waydroid-nftables` with AirCake;
  `flarium-runtimes` installs `wine` + `windows-runtime` with AirCake;
  `flarium` reads package versions from `/var/lib/aircake/db.json`; and
  `flarium-install` (Python and Rust), `flarium-installer` and
  `flarium-installer.qml` default to the signed AirCake index
  `github:OpenFiddles/Flairium-KDE@main` and write `/etc/aircake.conf`
  (`index = ...`), not `/etc/apk/repositories`. No Alpine mirror default and
  no `apk` call remain in those paths.
- **Packages missing from the public signed indexes are local `.airp` files.**
  Issue #55 converted the Light, Minimal, Waydroid and Wine dependency sets
  with `apk2airp` and built meta packages with AirP (`xfce4`,
  `adwaita-fonts`, `windows-runtime`, `android-runtime`, `macos-runtime`).
  The Breeze icon theme (issue #66) is a real meta package, `breeze-icons`,
  requiring twelve `breeze-icons-<context>` packages (apps, places, mimetypes,
  actions, categories, devices, status, emblems, preferences, animations,
  applets, emotes) plus `libkf6breezeicons`; each context package stays under
  AirCake's 10,000-entry limit, and symlinks are stored as first-class archive
  entries. `breeze-dark` is dropped because Flarium inherits `breeze` and the
  KDE layer keeps its own Plasma look. They live under `packages/local/` (the 136 Issue #55 `.airp` files are in
  the public `local-packages-v1` GitHub Release asset, fetched by
  `scripts/fetch-local-packages.sh`), are signed into the temporary localhost
  index during `scripts/kde-rootfs.sh` and by
  `/usr/local/bin/flarium-aircake-local` at runtime, and the converted
  packages declare their shared-library provider packages in `requires` so
  AirCake resolves them. Publishing them in the public signed
  indexes still needs the OpenFiddles index signing key. The Breeze icon
  theme is shipped as the context packages and meta package described above,
  not as a stub; `llvm19-libs` (644 MB) exceeds the 512 MB limit
  and is not needed by any profile (only by the unused `clang19-libs`).
  See [packages/local/README.md](../packages/local/README.md).
- **Runtime library providers are explicit.** The converted index packages
  record their shared libraries in `provides` (`so:*`) but not as package
  requirements, so `scripts/kde-runtime-libs.txt` lists the provider packages
  for the desktop ELF NEEDED set (Qt6, KF6, Plasma, X/XCB, GStreamer, ...).
  Two packages omitted or over the safe-unpack limit on the public indexes
  are built as local `.airp` files: `libkf6breezeicons` and `libllvm20` (the
  LLVM 20 runtime that Mesa Gallium links against). `qt6-qt5compat` and four
  index packages with underscore versions are normalized in `packages/local/`
  without changing their payloads. The `qml` runner from
  `qt6-qtdeclarative-dev` is still unconverted (1329 files, 568 MB, over the
  safe-unpack limit).
- **AirCake owns the Flarium layer.** Format-2 metadata, `files/` payloads
  mirroring `/usr/local` for `scope: local` and `/` for `scope: system`
  (system scope requires a pinned SHA-256 and refuses unsigned packages),
  first-class symlinks (installed, verified and removed with kind and target
  recorded), versioned `requires`, `conflicts`, `provides`, arch checks,
  dependency resolution with cycle detection, staged hash-verified unpack, an
  ownership DB (`/var/lib/aircake/db.json`) that refuses to clobber unowned
  files or links, journal rollback, `upgrade`/`verify`/`outdated`/`autoremove`,
  main-mirror
  `change`, extra sources disabled by default, local `.airp` installs, and
  signed indexes (minisign): every source index is verified against trusted
  keys under `/etc/aircake/trusted-keys/` or a per-source `trusted_key=` pin
  before it is used, and `aircake index --sign` writes `index.json.minisig`.
  AirP creates packages
  (`init`/`create`/`make`/`push`/…); AirCake manages them. See
  [aircake.md](aircake.md) and [airp.md](airp.md).
- **AirCake never runs package code.** That is a deliberate trust decision,
  and it is also the single biggest gap versus apk (below).

What apk does for us that is easy to forget, measured in the current
rootfs: `/lib/apk/db/scripts.tar` holds ~70 maintainer-script entries and
`/lib/apk/db/triggers` watches 17 path patterns. Those scripts and triggers
create users/groups, regenerate the CA bundle, rebuild the font cache,
refresh dbus/udev data, run `ldconfig`-equivalents, regenerate the
initramfs (`mkinitfs`) when the kernel changes, fix setuid bits, and more.
Any replacement has to do all of that, or consciously decide not to.

## The phases

### Phase 1 — AirCake in Rust, closing the feature gaps

Rewrite AirCake in Rust (the standing "everything Rust" direction) with
byte-compatible behaviour first: same format-2 metadata, same DB, same
commands, the existing Python test suite ported as the acceptance test.
Then close the gaps that block system packages, in this order:

1. **System paths.** System scope now works: `files/` mirrors `/` for
   `scope: system` packages and `/usr/local` for the default scope, with
   ownership records per absolute path and the same refusal to clobber
   unowned files or links. Symlinks are first-class: archive and `files/`
   symlinks install as real links inside the install root (escaping targets
   are refused), the DB records them separately with kind and target,
   `verify` checks them, and `remove` deletes only the link. Alpine relies on
   them heavily (busybox applets, library sonames). Still missing from this
   gap: recording and restoring uid/gid and setuid/setgid/sticky bits.
2. **Maintainer scripts policy.** apk packages run pre/post install/upgrade/
   deinstall scripts as root. AirCake's answer cannot be "run arbitrary
   code" (that throws away the trust model) and cannot be "never" (system
   packages need users created, caches rebuilt). The middle path:
   **declarative hooks** in metadata — `users`, `groups`, `services`,
   `triggers` (paths to watch), and a small set of named, AirCake-implemented
   actions (`ldconfig`, `font-cache`, `ca-certificates`, `initramfs`,
   `icon-cache`, `desktop-database`, …) — plus, only if a real package
   proves it necessary, signed scripts for first-party system packages.
   Decision point for Alyshia (below).
3. **Triggers.** Path-watch triggers like apk's: when files under
   `/usr/share/fonts`, `/usr/share/ca-certificates`, `/lib/modules/*`, …
   change in a transaction, run the matching named action once at the end.
4. **Config files (conffiles).** `/etc` files a package ships must survive
   upgrades: record the shipped hash; if the admin edited the file, keep
   the edit and drop the new version beside it (`.airp-new`), never
   silently overwrite. apk's protected-paths behaviour is the reference.
5. **Virtual provides, versioned.** `provides` exists but is unversioned;
   Alpine uses versioned provides (`so:libfoo.so.1`, `cmd:…`, `pc:…`)
   everywhere. AirCake needs versioned provides and the resolver to match.
   (Versioned `requires` already exists.)
6. **DB locking and transactions.** One writer at a time (lock file with
   stale-lock recovery), and a transaction journal that survives power
   loss mid-install: either the whole transaction lands or it rolls back
   on next run. The current journal covers a single install failing, not
   the machine dying.
7. **Signatures.** Signed index and per-package hashes in the index for
   *every* package, not just when the index builder remembered. No system
   package installs unsigned, ever. The signed-index half is done in Python
   AirCake (issue #47): every source's `index.json` is verified against its
   `index.json.minisig` (minisign, Ed25519) before use, and a missing, bad or
   untrusted signature is refused with the source named and no unsigned
   fallback. Trusted public keys live in `/etc/aircake/trusted-keys/*.pub` or
   are pinned with `trusted_key=` in `/etc/aircake.conf` or per source in
   `sources.json`; `aircake index --sign` writes the signature and `aircake
   keys` lists trusted keys. The pinned-hash half is also enforced: a
   system-scope package with no `sha256` in the index or `.airp`
   `package.json` is refused. Remaining here: enforce hashes for every
   package, not only system scope, and move both into the Rust AirCake.
8. **Users/groups.** Declarative creation with fixed uid/gid ranges,
   recorded in the DB, never reused after removal.

Exit criteria: Rust AirCake passes the ported suite plus new tests for
each gap; it can install a hand-made system-scope package into a scratch
root and remove it leaving zero trace.

### Phase 2 — AirCake manages the Flarium system layer

Before touching Alpine's packages, eat our own cooking: everything that is
*ours* becomes an AirCake package.

- The Flarium desktop layer moved out of `rootfs-kde/` into the
  `OpenFiddles/Flairium-KDE` packages (`flarium-kde-desktop`, `-theme`,
  `-motion`, `-about`, `-mobile`, and the `-apps` meta package) and is
  installed by AirCake during the image build. The remaining system scripts
  (session, setup, mode switcher, update tool, Plymouth theme) are still
  copied from `rootfs-kde/` and move to AirP packages in this phase.
- `flarium-update` then has two clean layers: AirCake for everything
  Flarium (already true) and apk only for the Alpine base.
- Desktop profiles stop shelling out to apk for their Flarium half
  (already true) and declare their Alpine dependencies in metadata
  (`system_requires`, informational until Phase 3) so the dependency is
  visible in one place.
- The image build records an AirCake lockfile (exact versions + hashes)
  next to `sources.lock`, so an image is reproducible and auditable.

Exit criteria: a fresh image contains zero hand-copied Flarium files;
`aircake verify` covers the whole Flarium layer; removing a Flarium
package in a test rootfs removes exactly its files.

### Phase 3 — Mirror Alpine packages as `.airp`

Now the base system, without forking Alpine's work: convert Alpine's
binary packages into AirCake packages and serve them from our own repo.

- **Converter (`apk2airp`, an AirP subcommand or sibling tool).** An `.apk`
  is a signed tar.gz with `.PKGINFO` metadata, data files, and optional
  scripts. The converter maps metadata (name, version+release, arch,
  license, depends → `requires`, provides → versioned provides, replaces/
  conflicts), turns the data tree into a `files/` payload at system scope,
  and — the hard part — **classifies the scripts**: most Alpine scripts do
  one of the named declarative actions (user creation, cache rebuild,
  trigger registration) and convert cleanly; the rest are flagged for a
  human to review, rewrite as hooks, or carry as signed first-party
  scripts under the Phase 1 policy. No silent script dropping: a package
  whose script we cannot represent does not convert until someone looks.
- **Own repository infrastructure.** Index generation with signatures,
  mirrors (the `change`/`source` machinery already supports pointing
  elsewhere), a CDN or at least a second host so one Bitbucket outage
  cannot brick updates, and retention of old versions for rollback.
- **Sync, don't fork.** A scheduled job tracks Alpine 3.22 (later: each
  supported release), converts new/changed packages, runs the converter's
  checks plus a boot smoke test, and publishes. Security updates flow
  Alpine → converter → our index with a target lag measured in hours, and
  an alert when the lag grows. This is the phase where we take on an SLA
  we currently get for free from Alpine.
- **Reproducibility.** Conversion is deterministic (same `.apk` in, same
  `.airp` out, hash recorded), so anyone can audit that our package is
  Alpine's package and nothing else — that is the OpenFiddles promise
  applied to the base system.

Exit criteria: the full package set of a shipped image exists as `.airp`
in our repo; a test rootfs built by AirCake from those packages (apk not
invoked) boots to the desktop in QEMU and passes the smoke test.

### Phase 4 — AirCake replaces apk in the image

- **Bootstrap.** The image build now starts from the AirBase rootfs built
  from scratch and runs the Rust AirCake on the host to install packages
  into it; no minirootfs is unpacked. The runtime copy in the image is still
  `aircake.py`. First boot needs no apk to install the package manager.
  Recovery: a static AirCake + minimal package set on the install media /
  initramfs so a broken system can reinstall its own packages.
- **Kernel, firmware, bootloader.** `linux-lts`, firmware blobs, GRUB/
  systemd-boot/shim, and the initramfs become system packages with hooks:
  kernel install triggers initramfs regeneration and bootloader entry
  update, keeping the previous kernel bootable. This is the scariest
  part; it gets its own test matrix (QEMU BIOS+UEFI, bare metal) before
  it ships.
- **Rollback.** With every file owned and hashed, AirCake can offer real
  rollback: keep the previous version of each package in a local cache,
  `aircake rollback` restores the last transaction (config files
  excepted, per conffile rules). Atomic A/B system partitions are a
  possible later step, not a Phase 4 requirement.
- **apk removal.** Once an image builds, boots, updates and rolls back
  with AirCake alone, apk and `/lib/apk` come out of the image. Alpine
  remains the upstream we mirror (Phase 3), credited as such.

Exit criteria: shipped image has no apk; update from release N to N+1
works on real hardware; a deliberately broken update rolls back.

### Phase 5 — Our own base (only if it earns it)

The endgame, and deliberately last: stop mirroring and build the base
ourselves. Options, in increasing effort: fork Alpine's aports for the
~900 packages we ship; adopt a source-based build (abuild-style recipes
feeding AirP); or a from-source toolchain (musl, busybox, LLVM/GCC) with
our own kernel config — the custom kernel Alyshia parked earlier
("we have a prebuilt already; we build later") belongs here. aarch64
(mobile/Pi) multiplies every cost in this phase. This phase is a
multi-year commitment to security maintenance; it happens only if
FlairiumOS has the people to carry it, and Phases 1–4 are valuable
without it.

## Risks, honestly

- **Security updates are the whole game.** Today Alpine's team patches
  the base and `apk upgrade` delivers it. From Phase 3 on, any delay or
  breakage in our converter/mirror is a delay in security fixes on user
  machines. Mitigations: automated sync, lag alerting, signed index,
  keeping the apk path working until Phase 4 exit criteria are met, and
  never shipping a phase we cannot staff.
- **Scale.** ~900 packages, ~70 script entries, 17 trigger paths in the
  current rootfs. The converter handles the bulk, but the long tail of
  weird scripts is human work, and it recurs every Alpine release.
- **Maintainer scripts are load-bearing.** Users/groups, caches,
  initramfs, setuid bits, service enablement. A declarative-hooks system
  that misses one breaks boot in ways that only show on real hardware.
- **Trust.** Moving from Alpine's signed repos to our signed index makes
  OpenFiddles the root of trust for the whole OS. Key custody (offline
  signing key, rotation plan) matters more than any code in this plan.
- **Updates must never brick.** Transactions, rollback, previous-kernel
  boot entry, and a recovery path are prerequisites, not polish.
- **Bus factor.** This is a small project. Every phase must leave the
  system in a state one person can maintain.

## Decision points for Alyshia

1. **Script policy:** declarative hooks only (safer, some packages need
   rewrites), or signed first-party scripts allowed (faster conversion,
   more trust placed in our signing key)?
2. **Mirror scope:** convert only the packages we ship (~900), or the
   whole Alpine main+community (tens of thousands — a real distro repo)?
3. **Hosting:** where do the signed index and packages live long-term
   (Bitbucket today; CDN/mirrors cost money or favours)?
4. **Channels:** stable only, or stable + dev via `aircake change`
   (machinery exists)?
5. **Phase 5 appetite:** is owning the base a goal, or is "Alpine,
   mirrored and managed by AirCake" the destination?

## Rough effort (one focused developer, calendar time)

| Phase | Effort | Notes |
|---|---|---|
| 1. Rust AirCake + gaps | weeks | rewrite is the small part; hooks/triggers/conffiles are the work |
| 2. Flarium layer as packages | days–weeks | mostly packaging what exists |
| 3. Converter + mirror | weeks–months | converter days; script long-tail and infra are the tail |
| 4. apk out of the image | weeks | kernel/bootloader/rollback testing dominates |
| 5. Own base | years | a distro, with a distro's obligations |

## What NOT to do

- **Don't fork apk.** Replacing it is the goal; maintaining a fork of it
  is the worst of both worlds.
- **Don't break updates to get there.** Every phase keeps `flarium-update`
  working on shipped images; no flag-day migrations.
- **Don't run unsigned code or packages** to make conversion easier.
- **Don't silently drop maintainer scripts** in conversion.
- **Don't start Phase 3+ before the signed index exists.**
- **Don't promise dates.** Phases ship when their exit criteria pass.

## Concrete next step (small, soon)

Two pieces can start before the Rust rewrite finishes:

1. **`apk2airp` converter prototype spec + spike:** convert one boring
   package (e.g. `tzdata`, no scripts) and one hard one (e.g.
   `ca-certificates`, triggers + scripts) into `.airp` files, install
   both into a scratch root with a system-scope prototype, and write down
   every metadata field that does not map. That report sizes Phase 3
   honestly.
2. **System-scope design note for AirCake:** payload layout, symlink and
   ownership recording, conffile rules, hook vocabulary — reviewed
   against the 70 script entries and 17 trigger paths in the current
   rootfs, so the vocabulary is grounded in what Alpine actually does,
   not guessed.

Either one is a few days of work and de-risks everything after it.

## Update 2026-12-12: apk2airp exists, starter set published

Step 1 above is done. **`apk2airp` 0.1.0** (Rust, MIT, its own project
like AirP; published as the `apk2airp` package) converts Alpine `.apk`
→ `.airp`: `.PKGINFO` mapping (version/release split, arch, license,
maintainer, plain deps → `requires`, `so:`/`cmd:`/`pc:` virtual deps →
`system_requires`, versioned provides recorded), payload mirroring `/`
with `"scope": "system"`, hardlinks/in-package symlinks materialized
as copies, external symlinks and setuid modes recorded + warned,
conffiles parsed from `protected_paths.d` (`-` = generated, not
protected) plus `/etc` files, and maintainer scripts **classified
into declarative hooks** (`user`/`group`, `ca-certificates`,
`font-cache`, `ldconfig`, …) with hash + status recorded — never run,
never silently dropped: an unclassifiable script refuses conversion
unless `--allow-scripts` records it unexecuted for review. Conversion
is deterministic. CLI: `convert`, `fetch <name>` (Alpine index →
download → convert), `info`.

Proven on real Alpine v3.22 packages: `tzdata` (603 files, hardlinks),
`ca-certificates` (trigger + post-deinstall classify cleanly to
`ca-certificates` hooks), KF6 core `kcoreaddons`/`kconfig`/`karchive`/
`solid` (soname symlinks materialized), and `busybox` correctly
**refused** (its `--install -s` script is not declarative yet).
Converted packages install with today's aircake into a scratch root: system
scope lands under `/` (with `/usr/local` kept for the default scope). AirCake
reads `scope` and refuses `scope: system` packages that lack a pinned
`sha256` as unsigned. `flarium-kde-apps` stays uninstalled while the Bitbucket
converted-app index lacks `hwdata`.

**Starter set published** to Bitbucket `flairium-packages` (index now
14 packages): `apk2airp`, `tzdata`, `ca-certificates`, `kcoreaddons`,
`kconfig`, `karchive`, `solid` — verified `aircake install` from
Bitbucket with no token. **Storage rule:** Bitbucket Free caps the
workspace at 1 GB, so the index repo stays tiny; big converted
packages publish as external `.airp` artifacts (GitHub Releases /
GitLab Package Registry) with stub `package.json` `url`+`sha256`+
`size` entries (see `docs/aircake.md`). Overflow hosting still needs
an upload credential (GitHub repo + release token, or GitLab PAT) —
the starter set is small enough to live in-repo meanwhile.

What the spike sized: metadata mapping is the easy 90%. The real
Phase 1/3 work is system-scope uid/gid and mode bits, versioned provides
resolving `system_requires`, hooks actually executing, and the script long
tail (busybox-class packages).

## Update 2026-12-17: signed index lands (issue #47); system-scope install (issue #46)

AirCake now verifies a real minisign Ed25519 signature over every source
index before it trusts it. `index.json.minisig` must sit beside
`index.json`; a missing signature, a bad signature, or a signature from an
untrusted key is refused with an error naming the source and the reason,
with no fallback to the unsigned index. Trusted public keys go under
`/etc/aircake/trusted-keys/*.pub` (the default keyring), or pin one key with
`trusted_key = /etc/aircake/trusted-keys/<name>.pub` in `/etc/aircake.conf`
for the main mirror, or `aircake source add <spec> --trusted-key <file.pub>`
for an extra source. `aircake keys` lists the trusted keys. In a packages
checkout, `aircake index --root . --sign --key <secret.key>` writes
`index.json.minisig`; `aircake keygen --secret <key> --public <pub>` makes a
throwaway test pair (never commit a real signing key; custody and hosting are
still a separate decision). The test in `scripts/test-aircake.py` makes
throwaway keys in a temp dir, signs a hand-made index, proves the good index
is accepted, and proves a tampered index, a missing signature and a
signature from another key are refused.

AirCake also installs and removes `scope: system` packages under `/` (or
`$AIRCAKE_ROOT` in a scratch root), with the same ownership DB, hashes,
modes, no-clobber refusal and directory pruning as the default scope. The
`sha256` pin is required for system scope: folder and URL index entries use
the index hash, local `.airp` files use the payload hash in `package.json`,
and a system package with no pinned hash is refused as unsigned. A real test
in `scripts/test-aircake.py` installs a hand-made system-scope `.airp` into a
scratch root, checks its files under `/usr/bin` and `/usr/share`, verifies
ownership, removes it leaving the root clean, and checks that an unsigned
system package is still refused.

## Update 2026-12-17: symlinks land (issue #48)

Issue #48 is done on the Python AirCake side, on top of #46 system scope and
#47 signed indexes. Symbolic links in `.airp` archives and `files/` payloads
are first-class: installed as real symlinks and never followed when writing,
refused when their target escapes the install root (relative `..` past the
root or an absolute target outside it), recorded in the DB separately from
regular files with kind `symlink` and target, checked by `aircake verify`,
and removed as a link without touching the target. The no-clobber rule covers
both files and links; devices, fifos and hardlinks remain refused. System
scope still requires a pinned SHA-256, and signed-index verification is
unchanged.
