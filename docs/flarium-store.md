# Flair Store

Flair Store is the desktop front end for AirCake. Click a package card to open
its details view, and read AirCake's install plan before anything is written.

## Commands

```
flarium-store list
flarium-store search <text>
flarium-store installed
flarium-store info <package> [--json]
flarium-store plan <package> [--json]
flarium-store install <package>
flarium-store remove <package>
flarium-store update
flarium-store history [--json]
flarium-store new [--json] [--peek]
flarium-store space [--json] [--top <n>]
flarium-store freshness [--json]
flarium-store --privileged <update|install|remove> [package]
flarium-store --version
```

`flarium-store info <package>` prints one package's details for people.
`--json` prints the same data for the window. `flarium-store plan <package>
--json` prints AirCake's `aircake install <package> --dry-run --json` plan
unchanged. Details and the plan are read-only.

## Package details

Clicking a package card opens a panel with one plain-words line for each field:
name, version, description, license, installed state, installed size, download
size, the packages it pulls in, the installed packages that need it, conflicts
with installed packages, the source it came from, and the recorded files. Every
field comes from AirCake's existing commands (`info`, `size`, `files`,
`rdepends`, `tree`, `conflicts`). If AirCake cannot answer a field, the Store
says so in plain words and never invents a number or a license.

`Esc` and the **Back** control return to the package list. The same INSTALL /
REMOVE button works from the details view.

Before an install is confirmed, the Store shows the plan from `aircake install
--dry-run --json`: the packages that would be added, total download and
unpacked size, free space, and whether AirCake would refuse it (space, conflict,
arch or hold). A refusal shows AirCake's line with only **CLOSE**, so nothing
is installed. Nothing is written until the owner confirms and enters the
password; every write still goes through `--privileged`.

Details and the plan are read-only and run as the desktop user without root.

## Works offline badge

Package cards carry one honest badge from the package's recorded
permissions: **Works offline** when permissions are recorded and none of
them is network, **Needs network** when a network permission is recorded,
and no badge at all when no usable permissions are recorded — the Store
never guesses "offline". The same verdict rides along as `offline`
(`true` / `false` / `null`) in the window's package data and as a
`works-offline` / `needs-network` / empty last column in `list`, `search`
and `installed`. Both permission shapes are read: a list
(`"permissions": ["files", "network"]`) and a map
(`"permissions": {"network": true}`); malformed records count as unknown.

## Size on the card

Package cards show the size before install, not just in details/plan:
**12 MB download, 45 MB installed**, from the sizes AirCake recorded in the
index (`download_bytes`, falling back to the payload `size`, and
`unpacked_bytes`). Only the halves that were recorded are shown; a package
with no recorded size shows no size line at all, and a negative, fractional
or junk value counts as not recorded — never rounded into a believable
number. The same label is the last column of `list`, `search` and
`installed`, and the window's package data carries `downloadSize` /
`installedSize` as a byte count or `null`.

## New since last visit

`flarium-store new` answers "what showed up since I was last here?" from a
local snapshot of the index (package name to version) kept in the user's
state directory (`$XDG_STATE_HOME/flarium-store/seen-index.json`, never
uploaded). The first visit records the snapshot and flags nothing, so a
fresh install is not flooded with "new" badges. Later visits name packages
that appeared (`new`), changed version (`changed 1.0 -> 1.1` — direction
is not claimed, versions are not ordered here), or left the index (`gone`),
then mark the visit seen. `--peek` reports without marking seen, `--json`
prints the same verdict for the window, an unreadable snapshot starts
fresh instead of flooding, and with no cached index the command says so
and touches no snapshot. The window card ribbon is not wired yet; this is
the honest engine underneath it.

## Space diet

`flarium-store space` answers "what is eating my disk?" with the biggest
installed packages first, ranked only by the installed (unpacked) size
AirCake recorded in `db.json`, with each package's share of the total
recorded size. `--top <n>` limits the list (default 10) and counts the
rest. Download size is never substituted for installed size: a package
with no recorded installed size is named as unrecorded and not ranked,
so the list never guesses. `--json` prints the same verdict for the
window (`totalRecordedBytes`, `ranked`, `unrecorded`). Read-only — it
removes nothing; removing stays the owner's explicit `remove`. With no
installed-package record it says so and exits 1. The Store window has a
Space page that reads the same report from the local bridge, shows the
recorded total and the free space from AirCake's dry-run plan, and lets
you show the top 5, 10 or 20 rows. Unrecorded packages are listed
separately as unrecorded and are not ranked.

## Update-check honesty card

`flarium-store freshness` answers "when did I last check for updates?"
from the local cached index only: **never checked** when there is no
cached index yet, **unreadable** (exit 1) when a cache is present but
cannot be parsed, otherwise how long ago it was checked, how many
packages it holds, and an age band (`fresh` up to a day, `aging` up to
a week, `stale` after that; a timestamp in the future is `unknown`,
never a negative age). `--json` prints the same verdict for the window
(`state`, `freshness`, `checkedAtEpoch`, `ageSeconds`, `packageCount`,
`upToDate`). It never contacts the network, so `upToDate` is always
`null`: a fresh cache does not prove packages are up to date, only a
real `flarium-store update` can tell. Read-only — it writes nothing.
The Store window shows the same report as a card on the Packages page (headline + detail straight from the local bridge `/freshness` view, refreshed after Fetch Index), with a dot for the age band and a LOCAL CACHE ONLY label; it never upgrades a fresh cache into an up-to-date claim.
