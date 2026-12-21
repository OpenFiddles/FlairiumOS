# aircake: packages, metadata, sources

`aircake` is FlairiumOS's package manager. Packages come from public
repositories: the main mirror is the GitHub repo `OpenFiddles/Flairium-KDE`
(Flairium's KDE desktop, apps, theme, motion, about and mobile packages), with
the Bitbucket repo `openfiddles/flairium-packages` enabled as a source for
converted Alpine app packages and the Light/Minimal desktop packages. Each
repository has one folder per package under `packages/` and an `index.json` at
the root listing them all. OpenFiddles' promise is open and free: the code,
including every package, stays public, so no token is needed to install.

```sh
aircake update                 # refresh the index cache (24h TTL)
aircake list                   # every package in enabled sources
aircake search hello           # filter
aircake info hello             # metadata + installed state
aircake install hello          # dependencies resolved and installed first
aircake install hello --dry-run [--json] # show the plan; write nothing
aircake install <pkg> --version <VERSION> [--no-hold] [--dry-run] [--json]
aircake installed              # what is on this system
aircake upgrade [hello] --dry-run [--json] # show the upgrade plan; write nothing
aircake verify [pkg] [--json]  # re-hash files, check modes, owners, symlink targets
aircake repair [pkg ...] [--dry-run] [--json] # put back damaged files; not an upgrade
aircake remove hello --dry-run [--json] # show what would go; write nothing
aircake remove hello           # refused while something requires it
aircake outdated               # installed vs index versions
aircake autoremove [--dry-run] # orphaned dependencies
aircake why hello [--json]     # why is this package installed?
aircake doctor [--json]        # read-only health check
aircake snapshot [--json]      # picture of installed packages
aircake snapshot --check FILE  # compare a saved snapshot to now
aircake hold [hello]           # pin against upgrades / list holds
aircake tree [hello]           # what a package pulls in
aircake files hello            # every path a package owns
aircake rdepends hello [--json] # who needs it (removal preview)
aircake twins [--json]         # paths claimed by more than one package
aircake history hello [--json] # one package's story from Ember Receipts
aircake licenses [--json]      # license census (open-and-free receipt)
aircake owns /usr/local/bin/x  # which package owns this path?
aircake find libQt6 [--missing] [--limit N] [--json] # search installed paths
aircake mark hello --explicit  # you meant to keep it (autoremove-safe)
aircake mark hello --dependency # hand it back to autoremove
aircake export [--json]        # Travel Kit: explicit apps to rebuild
aircake import kit.json [--json] # Travel Kit rebuild plan (read-only)
aircake provides [mail-reader] # who answers to a virtual name?
aircake conflicts [hello]    # installed packages that cannot coexist
aircake cycles [hello]       # requirement loops, named as a path
aircake leaves [--json]      # packages nothing else needs
aircake age [--days N] [--json] # how long since each package last changed
aircake stats [--json]        # one-glance census (counts only, paste-safe)
aircake origins [--json]      # where each installed package came from
aircake arches [--json]       # architecture census (any/native/foreign/unknown)
aircake rescue-card [--json]  # plain-text recovery card (paste-safe)
aircake keys                   # show trusted index signing keys
aircake completion bash|zsh|fish
```

The merged index is cached at `/var/lib/aircake/index-cache.json` for 24
hours; `--refresh` ignores the cache, and offline a stale cache is used with
a warning. `-y/--yes` is accepted on install/remove/upgrade/autoremove.
Unknown package names suggest close matches. Running `aircake` with no
arguments prints a summary instead of an error.

## Package metadata: `package.json` (format 2)

```json
{
  "format": 2,
  "name": "hello",
  "version": "1.0.0",
  "release": 1,
  "arch": ["any"],
  "license": "MIT",
  "maintainer": "OpenFiddles",
  "homepage": "https://github.com/OpenFiddles",
  "description": "Hello World — a friendly test app for FlairiumOS",
  "icon": "hello.svg",
  "requires": { "libfoo": ">=1.2,<2" },
  "conflicts": [],
  "provides": []
}
```

- `name`: lowercase letters, digits, `.`, `_`, `+`, `-`; must match the folder.
- `version` + `release`: `release` bumps for a rebuild of the same version.
- `arch`: machine names (`x86_64`, `aarch64`, …) or `["any"]`.
- `requires`: name → version range (`>=`, `<=`, `>`, `<`, `==`, `!=`, comma
  clauses). A legacy list of names is still accepted and means "any version".
- `conflicts` / `provides`: names this package cannot coexist with, and
  virtual names it satisfies for other packages' `requires`.
- `scope`: `local` (default) installs under `/usr/local`; `system` installs
  a `files/` tree mirroring `/` (`usr/bin/...`, `usr/share/...`, `etc/...`,
  `usr/lib/...`).

## Payload layout

A package ships a `files/` tree that mirrors its install root. The default
`"scope": "local"` installs under `/usr/local`:

```
packages/hello/
  package.json
  files/
    bin/hello                                  -> /usr/local/bin/hello
    share/applications/hello.desktop           -> /usr/local/share/applications/
    share/icons/hicolor/scalable/apps/hello.svg
```

Converted packages carry `"scope": "system"` and a `files/` tree that
mirrors `/` instead:

```
packages/xdg-user-dirs/
  package.json
  files/
    usr/bin/xdg-user-dir                       -> /usr/bin/xdg-user-dir
    usr/share/applications/xdg-user-dirs.desktop -> /usr/share/applications/
```

AirCake installs and removes `scope: system` packages under `/` (or under
`$AIRCAKE_ROOT` in a scratch root) with the same ownership database, hashes,
modes, no-clobber rules and directory pruning as the default scope. A system-scope package must carry a pinned SHA-256 hash: the index entry's
`sha256` for folder and URL packages, or `sha256` in `package.json` for a local
`.airp`. A system-scope package without a pinned hash is refused as unsigned.
Every index is also verified as a signed index (minisign, see below) before
its entries are trusted. System-scope packages must ship a `files/` tree; the
legacy flat layout is for the default scope only.

A `files/` tree may contain symbolic links. Archive symlinks and payload
symlinks are installed as real symlinks, never followed when writing files.
A link target must stay inside the package's install root: a relative `..`
cannot go past that root, and an absolute target must be inside it (`/` for
`system`, `/usr/local` for `local`). Devices, fifos and hardlinks are still
refused.

`flarium-kde-apps` is a meta package for the converted system-scope app
packages. The current Bitbucket converted-app index lacks `hwdata`, so
resolving `flarium-kde-apps` stops there first (`Error: Package 'hwdata' not
found in any enabled source. Did you mean: hwdata-usb, hwdata-pnp,
hwdata-pci?`). A direct `aircake -y install xdg-user-dirs` now installs its
files under `/usr/bin` and `/usr/share`.

aircake places files and links itself and records ownership of every one of
them in `/var/lib/aircake/db.json`. Regular files are kept in `files` (path,
SHA-256, mode); symlinks are recorded separately in `links` with path, kind
`symlink` and target. Each package record also carries its `scope`, owning
package, and whether it was installed explicitly or as a dependency. Two
packages can never own the same path, remove deletes only owned files and
links, and upgrade deletes paths the new version no longer ships. Removing a
link deletes the link itself and never touches its target.

**aircake never runs package code.** The old `aircake.sh` install script is
gone: a package that ships only a script is refused with an error telling the
maintainer to ship a `files/` tree. The legacy layout still installs — a
binary named like the package, `*.desktop` launchers (their `Exec=` is
rewritten to the installed binary) and an icon at the package root — so the
original `hello` keeps working while it migrates:

```
packages/hello/            becomes   packages/hello/
  package.json                         package.json   (format 2 fields added)
  aircake.sh          (deleted)        files/bin/hello
  hello                                files/share/applications/hello.desktop
  hello.desktop                        files/share/icons/hicolor/scalable/apps/hello.svg
  hello.svg
```

## Unpacking and trust

Install is staged and verified before anything touches the system:

1. Each enabled source's `index.json` is fetched with its `index.json.minisig`
   and the minisign signature is verified against a trusted public key before
   any entry is read (see "Signed index" below). A missing signature, a bad
   signature, or a signature from an untrusted key is refused with an error
   naming the source and the reason. There is no fallback to an unsigned
   index. Only verified indexes are cached.
2. The index entry names a source repository and ref; aircake resolves the
   ref to a pinned commit and downloads that commit's archive.
3. The archive is extracted into a staging directory. Absolute paths, `..`
   components, hardlinks, devices and fifos are rejected; symlinks are
   extracted as symlinks and never followed when writing. Link targets are
   checked to stay inside the package's install root. The package is capped
   at 512 MiB / 10000 files.
4. If the index entry carries `sha256` — a tree hash over the package folder
   (sorted relative path + NUL + file bytes), computed by `aircake index` —
   the extracted tree must match it before any file is placed. System-scope
   folder packages must carry that hash and are refused without it. A local
   or URL `.airp` verifies its payload against the hash in `package.json`
   when present (URL entries also verify the file hash pinned in the index);
   a system-scope `.airp` without a pinned hash is refused as unsigned.
5. Dependencies are resolved in order (cycles, conflicts, version ranges and
   architecture are checked), file and link ownership is checked against the
   database, then files and symlinks are placed under `/` (`scope: system`) or
   `/usr/local` (default)
   with a journal so a failure rolls back cleanly.

The trust model: a signed index checked against trusted Ed25519 keys, a
public repository anyone can audit, a pinned commit, and per-package hashes
in the index. System-scope packages never install without that pinned hash.
Whoever controls a source repository cannot change its packages unless they
also have its trusted signing key; extra sources stay off by default (below)
and each source can pin its own key.

## Signed index (minisign)

Every source index must have a detached `index.json.minisig` beside it. The
signature uses the minisign file format with an Ed25519 key: a 42-byte public
key (`Ed` + 8-byte key ID + 32-byte public key), a 4-line signature file with
an `ED` prehashed signature over BLAKE2b-512 of `index.json`, and a signed
trusted comment. This works for forge specs (`github:`, `bitbucket:`,
`gitlab:`) and plain `https://.../index.json` URLs; the `.minisig` is fetched
from the same host beside the index.

Trusted public keys come from two clear places:

- **Default keyring:** every `*.pub` file under `/etc/aircake/trusted-keys/`
  (and `/etc/aircake/*.pub`). These keys are trusted for any source that does
  not pin its own key.
- **Pinned keys:** `trusted_key = /etc/aircake/trusted-keys/openfiddles.pub`
  in `/etc/aircake.conf` applies to the main mirror. Repeat `trusted_key`
  lines (or separate paths with commas) to trust more than one key. For an
  extra source, add `--trusted-key <file.pub>` when adding it, which stores
  `"trusted_key"` in `/etc/aircake/sources.json`:

```sh
aircake source add https://example.org/index.json --name example \
  --trusted-key /etc/aircake/trusted-keys/example.pub
aircake keys        # list default keys and every source's pinned key
```

A pin replaces the default keyring for that source, so one key can be pinned
per source. If no key is configured, or the key file is missing or malformed,
the source is refused. Refusal messages name the source and spec and say
whether the signature is missing, malformed, bad, or from an untrusted key.
The index cache stores only verified indexes and is keyed by the trusted key
IDs; a stale verified cache is used only for network errors, never to hide a
bad or missing signature.

### Making and signing keys

Do not commit signing keys to this repository. Key custody (offline storage,
rotation) and hosting the signed indexes are a separate decision. For a
throwaway or test key pair:

```sh
aircake keygen --secret ~/keys/flairium-index.key \
  --public ~/keys/flairium-index.pub
```

`aircake keygen` writes an unencrypted minisign Ed25519 secret key (mode 0600)
and public key; `minisign -G -W` makes the same format. Passphrase-protected
minisign secret keys are refused by `aircake index --sign` with a clear error.
Put the public key in `/etc/aircake/trusted-keys/` (or pin it with
`trusted_key=`), then sign the index in a packages checkout:

```sh
aircake index --root . --sign --key ~/keys/flairium-index.key
# or: AIRCAKE_SIGNING_KEY=~/keys/flairium-index.key aircake index --root . --sign
```

That writes `index.json` and `index.json.minisig`; commit both. The
`--trusted-comment` option overrides the default timestamp/file comment.

## External .airp artifacts (`url` entries)

Like apt/apk/pacman, the index does not have to hold the packages. An
index entry may point at a hosted `.airp` file instead of a folder in
the index repo:

```json
"plasma-desktop": {
  "format": 2, "name": "plasma-desktop", "version": "6.3.6",
  "arch": ["x86_64"], "license": "GPL-2.0", "requires": {},
  "url": "https://github.com/OpenFiddles/flairium-packages/releases/download/plasma-desktop-6.3.6/plasma-desktop-6.3.6.airp",
  "sha256": "<sha256 of the .airp file itself>",
  "size": 12345678
}
```

Rules:

- `url` must be `https://…/*.airp` (plain http only for localhost
  mirrors). `sha256` is **required** and is the hash of the `.airp`
  *file* — for folder entries `sha256` stays the tree hash. `size`
  (bytes) is optional and checked when present.
- `aircake install <name>` downloads the file, verifies size + file
  hash **before unpacking**, then runs the exact same safe-unpack,
  payload-hash and ownership path as a local `.airp`. A mismatch is
  refused and nothing is placed.
- The index is the trust anchor, the host is just a bucket. Flairium-KDE keeps
  each built `.airp` in its repository under `releases/` and points the index
  entry at it with `url` + `sha256` + `size`. Converted packages (apk2airp)
  publish the `.airp` to a **GitHub Releases** asset (2 GiB/file, no total cap)
  or any https mirror, add a stub `packages/<name>/package.json` with
  `url`/`sha256`/`size` to the Bitbucket index repo `openfiddles/flairium-packages`
  (free tier 1 GB), and rebuild the index — the package bytes never bloat the
  Bitbucket index repo.

## Sources and mirrors

The **main mirror** is `index=` in `/etc/aircake.conf` (shipped from
`packages.conf`), defaulting to `github:OpenFiddles/Flairium-KDE@main`. The
image also ships `/etc/aircake/sources.json` (from `aircake-sources.json`) with
`bitbucket:openfiddles/flairium-packages@main` enabled as the
`flairium-packages` source for converted app packages. During the image build
`scripts/kde-rootfs.sh` additionally serves `packages/local/` as a temporary
signed localhost index for packages missing from the public indexes, then
removes that source and key from the rootfs. The Issue #55 `.airp` files are
fetched from the public `local-packages-v1` GitHub Release asset by
`scripts/fetch-local-packages.sh` (checksums in `packages/local/checksums.txt`);
the image keeps that local package set and installs
`/usr/local/bin/flarium-aircake-local`, which creates the same temporary
signed localhost index when a profile or runtime is installed later. Change
the main mirror with:

```sh
aircake change github:OpenFiddles/Flairium-KDE@main
aircake change https://example.org/flairium/index.json
```

**Verified index history.** `aircake update` saves each verified merged index
under `/var/lib/aircake/index-history/<UTC timestamp>.json` (mode 0644) with a
`<timestamp>.sha256` sidecar. AirCake keeps the newest 10 snapshots and removes
the rest. A saved copy is used only when its bytes still match its sidecar.
`aircake update` is the only command that adds a history file, and an index
that failed its signature check is never saved. The history is what lets
`aircake install <pkg> --version <ver>` find an older version after the index
has moved on. Ten snapshots mean roughly ten copies of the index JSON on disk,
so the folder grows with the index size but is capped at ten files.

**Extra sources** are other mirrors or third-party repositories. They are
**disabled by default**: adding one changes nothing until it is enabled, and
enabling prints a trust warning.

```sh
aircake source add https://example.org/index.json --name example
aircake source add https://example.org/index.json --name example \
  --trusted-key /etc/aircake/trusted-keys/example.pub
aircake source list
aircake source enable example     # now its packages appear in list/search
aircake source disable example
aircake source remove example
```

A source spec is a forge spec (`bitbucket:owner/repo@ref`,
`github:owner/repo@ref`, `gitlab:owner/repo@ref`) or a plain
`https://.../index.json` URL; for a URL index, each package's `source` field
says where its archive is fetched from. Enabled sources merge into one index:
the main mirror wins name clashes, and every installed package remembers which
source it came from, so upgrades do not silently switch sources.

Tokens are optional and only for private mirrors: aircake reads
`AIRCAKE_BITBUCKET_TOKEN` (Atlassian API token, `read:repository:bitbucket`
scope, optionally with `AIRCAKE_BITBUCKET_USER` for basic auth) and
`AIRCAKE_TOKEN` for GitHub/GitLab from the environment only. Tokens are never
written to disk, the repository, or a log.

## Building the index

In a checkout of either packages repository (Flairium-KDE in the main mirror):

```sh
AIRCAKE_INDEX=github:OpenFiddles/Flairium-KDE@main aircake index --root .
aircake index --root .    # writes index.json (format 2, with tree hashes)
aircake index --root . --sign --key ~/keys/flairium-index.key
# writes index.json and index.json.minisig (minisign, Ed25519)
```

A `packages/<name>/package.json` stub carrying `url` + `sha256`
(+ `size`) emits an external-artifact entry (above) instead of a
`source`/`path` folder entry. `airp push` rebuilds the index the same
way. `aircake keys` shows the trusted keys AirCake will use.

## Ember Receipts

Every committed install, upgrade, repair and remove appends one line to
`/var/lib/aircake/receipts.jsonl`: sequence number, time, action, package,
from/to versions, reason, the previous receipt's hash, and this receipt's
SHA-256 over all of that. Editing or deleting an old line breaks every hash
after it, so the history cannot be quietly rewritten.

```sh
aircake receipt            # last 10 receipts
aircake receipt -n 0       # all of them
aircake receipt --json     # machine-readable (the Store can show these)
aircake receipt --verify   # prove the whole chain is intact
```

A version install that moves a package to an older version writes a receipt
with action `downgrade` and both the from and to versions, so `aircake history`
and `aircake receipt --verify` cover it like any other change.

Receipts are a record, not a rollback mechanism by themselves: they name what
changed and when. To actually go back, use `aircake install <pkg> --version`
(see "Going back a version"). A receipt write failure never fails a committed install/remove — it
warns instead — and AirCake refuses to extend a chain that no longer
verifies.

**Flair Store History view.** The Store's **History** tab shows the same
receipts, newest first: sequence number, time, action, package, from/to
version and reason. It runs `aircake receipt --json -n 0` and
`aircake receipt --verify` through `aircake_bin()` as the desktop user,
never through doas; `record_receipt` sets `receipts.jsonl` to 0644 so the
non-root window can read it. A fresh image shows a clear empty state. When
the chain verifies, the tab says the chain is intact. When a line is edited
or deleted, the tab marks the history as untrusted and shows the broken
receipt line from `--verify`. If the file cannot be read, the window shows
the reason (for example `Permission denied`) instead of an empty list.
`flarium-store history [--json]` prints the same view from the CLI and
exits non-zero for an untrusted chain or a read error.

## Why is this here?

`aircake why <package>` explains an installed package in plain words: you
installed it yourself (explicit), or it came in as a dependency — with the
chain back to the explicit package that needs it (`app -> lib -> helper`),
following virtual names a package `provides`. A dependency nothing requires
anymore is called out as an autoremove candidate. `--json` gives the same
explanation machine-readable for the Store. It is read-only.

## Doctor

`aircake doctor` is a read-only health check: database loads, Ember
Receipts chain verifies, every recorded file/link is present, every
requirement is installed or provided, orphaned dependencies, and leftover
transaction journal / writer lock. Orphans and leftovers are warnings;
a broken chain, missing files and unsatisfied requirements are errors and
make it exit nonzero. `--json` is machine-readable for the Store. Doctor
only reports — it never fixes, deletes or removes anything; a human (or
`aircake autoremove --dry-run`) decides what happens next.

## Snapshot

`aircake snapshot` is a reproducible picture of what is installed:
package name, version and reason only — no file paths or machine details —
plus the Ember Receipt head hash tying it to the install history.
`aircake snapshot --json > mine.json` saves one (share it, keep it with a
backup, compare two machines); `aircake snapshot --check mine.json` lists
what was added (`+`), removed (`-`) or changed version (`~`) since, and
exits nonzero when anything differs. It is read-only: comparing never
installs or removes anything to make the system match.

## Going back a version

`aircake install <pkg> --version <VERSION>` installs exactly that version
through the normal install path (same unpack, trust, conflict, free-space and
rollback-journal checks as a normal install). AirCake looks for the version in
the current index first, then in the verified index history, newest file
first. It never silently installs a different version: if a package named is
not at that version anywhere, the whole command is refused, each missing
package is named with the versions it can offer instead, and nothing changes.
If the version is in the history but its `.airp` artifact is gone from the
source, that package is refused with the reason and the system is left as it
was.

A downgraded package keeps its `reason` (explicit or dependency) and its hold
state. By default AirCake then holds the package with the reason
`downgraded to <version>`, so `aircake outdated` shows it as `(held)` and
`aircake upgrade` skips it instead of quietly undoing the downgrade. Pass
`--no-hold` to skip that automatic hold. The receipt records action
`downgrade` with the from and to versions.

`--dry-run` and `--json` show the plan in the same shape as the install plan:
package, from version, to version, download and unpacked bytes, free space,
and which index history file the version came from. It ends with
`[AirCake] Dry run: nothing installed.`

This only works while a verified index history still names the version and
its artifact is still reachable. The history keeps the newest 10 verified
snapshots; after that an older version falls out and cannot be installed with
`--version`.

## Holds

`aircake hold hello --reason "new one breaks my theme"` pins an installed
package: `aircake upgrade` skips it (even when named) and `aircake outdated`
marks it `(held)`, until `aircake hold hello --release`. `aircake hold` with
no package lists current holds with their reasons (`--json` for the Store).
A hold is the owner's word — nothing upgrades past it silently.

## Dependency tree

`aircake tree <package>` shows what a package pulls in — its requirements,
recursively — the flip side of `aircake why`. Virtual names resolve through
`provides` (`libfoo (provides foo-api)`), a requirement nothing installed
satisfies is marked `(missing — not installed)` instead of being dropped,
dependency cycles are cut and labelled, and held packages say `(held)`.
`aircake tree` with no package roots the tree at everything installed
explicitly; `--depth N` stops after N levels (`…` marks more below) and
`--json` gives the same tree machine-readable for the Store. It is read-only.

## Files

`aircake files <package>` lists every path that package owns — regular
files and symlinks (shown as `path -> target`), sorted, each marked
`(missing)` when it is not on disk right now. A virtual name resolves
through `provides`, and `--json` gives the same list machine-readable
for the Store. It is read-only and does not hash anything; proving the
contents are unchanged is `aircake verify`'s job.

## find

`aircake find <text>` searches the ownership database for installed files and
links whose path matches `<text>` case-insensitively. A plain text query is a
substring match, so `aircake find curl` lists every curl path; a glob with
`*`, `?` or `[` matches the whole path, so `aircake find '*libQt6*'` works.
Each plain line shows the path, package name and version, kind (`file` or
`link`) and whether the path is present on disk right now (`present` or
`missing`). `--missing` keeps only paths gone from disk. `--limit N` caps the
plain lines (default 200) and prints how many more matches were hidden;
`--json` is never capped.

`--json` prints `{"query", "count", "matches": [{"path", "kind",
"package", "version", "present"}]}`, where `present` is a boolean. The
report is read-only: nothing is hashed (`aircake verify` owns hashes) and
nothing on disk or in the DB is changed. A query with no match, or an empty
ownership database, prints a clear error and exits non-zero.

## Size

`aircake size` shows how much disk space installed packages take right now.
With no package it lists every installed package, biggest first, with its
total bytes and file count, then a grand total. Owned paths that are missing
from disk are counted separately and do not add to the total. `aircake size
<package>` shows one package: total bytes, file count and its largest five
files. A virtual name resolves through `provides`, and `--json` gives the
same report machine-readable for the Store. It is read-only and does not hash
anything: sizes come from the filesystem as they are now, while proving the
contents are unchanged is `aircake verify`'s job.

## Free-space check

`aircake install` checks free disk space before it writes any file for a
package. It estimates the room needed from the archive/file metadata plus the
unpacked payload, compares that with the free space at the target root
(`AIRCAKE_ROOT` is honoured like everywhere else), and refuses with a clear
message naming the package, how many bytes it needs and how many bytes are
free. Each dependency is checked the same way before it is written. The check
only reads; it never deletes or moves anything. `AIRCAKE_FREE_SPACE_BYTES`
forces the free-space figure, so tests can trigger the refusal with a small
limit without filling a disk.

## Mark

`aircake mark <package> --explicit|--dependency` changes why a package
counts as installed. Marking explicit is the owner's word that they meant
to keep it, so `autoremove` leaves it alone even if it first arrived as a
dependency; marking dependency hands it back, and if nothing installed
requires it the command says plainly that autoremove would now offer it.
Virtual names resolve through `provides`; `--json` prints old/new reason,
required-by and orphan status. Marking what it already is changes nothing.

## Travel Kit export

`aircake export` lists only the packages marked explicit — the apps you
meant to keep — as install-ready names (held packages say `(held)`), so a
fresh FlairiumOS can be rebuilt with `aircake install <names>`. Dependencies
are deliberately left out; AirCake pulls them back in. `--json` saves the
same kit as `aircake-travel-kit-1` (name, version, held, hold reason).
No file paths, source URLs or machine details are included, and packages
whose reason is unknown are counted and flagged, never silently included
or dropped. It is read-only.

`aircake import <kit>` is the other half: it reads a Travel Kit back
(the `--json` file, or a plain name list with `#` comments) and prints a
read-only rebuild plan against this install — already here (explicit,
dependency, or unknown-reason), missing, version differences, and hold
differences — with the exact `aircake install …` / `aircake mark …
--explicit` commands that would close each gap. It installs, marks and
holds nothing itself; virtual names resolve through `provides`, duplicate
and unsafe names are refused or de-duplicated plainly, and `--json`
prints the same plan for Flair Store.

## Virtual names

`aircake provides` is the read-only map of virtual names: packages may
`provides` an alias (say `mail-reader`) that other packages require, and
the census lists every alias with its provider(s). An alias with more
than one provider is flagged ambiguous — AirCake resolves to the first,
so removing it would hand the name to the next — and an alias that is
also a real installed package is flagged as shadowing it (the real
package wins). `aircake provides <name>` answers for one name: real
package, virtual provider(s), or an honest error when nothing installed
answers to it. `--json` prints the same data for Flair Store.

`aircake conflicts` is the read-only clash census: install-time
resolution refuses a declared conflict, but a database can still hold
one (older AirCake, a restored backup, a virtual name whose provider
changed). It names every declared conflict and flags the ones actually
present — the named package installed, or an installed package
providing that virtual name — plus whether both sides declare it. A
package conflicting only with itself is flagged as sloppy metadata,
not a neighbour clash. `aircake conflicts <name>` narrows to one
package (virtual names work); `--json` prints the same data for Flair
Store. It removes nothing.

`aircake cycles` is the read-only loop census: install-time resolution
refuses a dependency cycle, but a database can still hold one (older
AirCake, a restored backup, a virtual name whose provider changed).
Requirements resolve as AirCake resolves them — a real package wins,
else the first provider of the virtual name — and each loop is named
as one concrete path (`alpha -> beta -> alpha`), with the virtual name
shown where an edge goes through one. A package requiring only itself
is flagged as sloppy metadata, not a neighbour loop; requirements
nothing answers to are `aircake doctor`'s job. `aircake cycles <name>`
narrows to loops involving one package (virtual names work); `--json`
prints the same data for Flair Store. It removes nothing.

`aircake leaves` is the read-only leaf census: installed packages
nothing else needs, resolved as AirCake resolves requirements (a
real package wins, else the first provider of a virtual name;
requiring only itself does not count). Leaves split into chosen
roots — installed explicitly, the owner's picks that `aircake
export` packs — and orphans, dependency-marked packages needed by
nobody, which is exactly what `aircake autoremove` would sweep.
Held packages are marked `(held)`, never hidden; `--json` prints
the same data for Flair Store. It removes nothing.

`aircake age` is the read-only last-change census: how long since
each installed package last changed, oldest first, from its newest
Ember Receipt with an install/upgrade/repair action. A package with
no such receipt is reported as age unknown — it predates Ember
Receipts or arrived another way — never guessed; a future-dated
receipt is flagged as clock skew instead of trusted. `--days N`
keeps only packages at least N days old, plus the unknowns (their
age cannot be proven younger); held packages are marked, never
hidden; `--json` prints the same data for Flair Store. Age is not
outdatedness — a package can be old and current — so it upgrades
nothing; `aircake outdated` shows what could update.

## Verify

`aircake verify [pkg]` re-hashes every recorded file of installed packages
(SHA-256) and checks mode, uid/gid, symlink presence and target. With no
package it checks everything installed; with a name it checks only that
package. It prints one line per package — `name: ok` or `name: problem;
problem` — and exits non-zero when any package fails.

`aircake verify --json` (and `aircake verify <pkg> --json`) prints one JSON
document for Flair Store: `checked` and `failed` counts and `packages`, each
with `name`, `ok` and `problems` as a list of `{"check", "path"}` objects.
`check` is one of `hash`, `mode`, `uid/gid`, `symlink` or `missing`. The
non-zero exit stays on failure, so a script can read the damaged packages and
their problems from the JSON instead of one error line.

Verify is read-only: it never repairs, installs or removes anything, writes no
receipt and never touches the package database.

## Repair

`aircake repair [pkg ...]` checks installed packages with the same checks as
`aircake verify` (SHA-256, mode, uid/gid, symlink presence and target) and
puts back only the packages that really failed. With no package named it
checks every installed package; with names it checks only those. Files come
from the version recorded in the package DB, and are put back in place
without removing the package first, so installed dependents do not block it.

A repaired package keeps its reason (explicit or dependency) and its hold
state. Repair is not an upgrade: it never changes a version unless the owner
asks with `--version`. It never deletes a file another package also owns
(see `aircake twins`), and never writes through a symlinked parent. If the
recorded version is not in any enabled source, or no source can be reached,
AirCake names the package and the reason, repairs nothing, and leaves the
system as it was. Each repaired package gets one Ember Receipt with action
`repair` (with its version and reason), so `aircake history` and `aircake
receipt --verify` cover it. `--dry-run` shows the plan and changes nothing;
`--json` prints the same plan as JSON and needs `--dry-run`.

## Dry run

`--dry-run` shows a plan before AirCake changes anything. It works on
`install`, `remove`, `upgrade` and `repair`; `autoremove --dry-run` keeps its
own behaviour. A dry run is read-only: it writes no file under the root, does
not change the package DB, writes no receipt and takes no writer lock.

- `aircake install <pkg> --dry-run` lists every package that would be
  installed, direct and pulled in, with its version and reason (explicit or
  dependency). It shows the download bytes when the index or file gives them,
  the estimated unpacked bytes, the free space at the target root, and the
  same fit verdict the real install gives: space refusal, conflicts, arch and
  held packages. It ends with `[AirCake] Dry run: nothing installed.`
- `aircake remove <pkg> --dry-run` lists what would be removed, the
  dependents that would be left broken, the orphaned dependencies
  `autoremove` would then offer, and the bytes that would be freed.
- `aircake upgrade [pkg] --dry-run` lists every old -> new version pair. Held
  packages are skipped with the same wording the real upgrade prints, and
  packages not in any enabled source are named. It shows download and
  unpacked totals and the fit verdict.
- `aircake repair [pkg ...] --dry-run` lists only the packages that failed
  verification, what is wrong with each, and the refusal when the recorded
  version is not in any enabled source or no source can be reached. It ends
  with `[AirCake] Dry run: nothing repaired.`
- `--json` on all of them prints the same plan data as JSON, so Flair Store
  can show a plan before it acts. It needs `--dry-run`.

When a size cannot be estimated (for example an archive cannot be read), the
plan says `unknown` and never invents a number. Sizes and free space come from
the real index, the real package archive and the real filesystem.

## Testing

`AIRCAKE_ROOT` prefixes every absolute system path (`/var/lib/aircake`,
`/usr/local`, `/usr/bin`, `/etc/aircake…`), so the test suite runs
unprivileged with fixture packages and no network. The tests make throwaway
minisign keys in temp dirs, really sign the fixture indexes, and check that a
good index is accepted while tampered, missing and wrong-key signatures are
refused. They also include a real hand-made system-scope `.airp`
install/remove test in its own scratch root:

```sh
python3 scripts/test-aircake.py
```
