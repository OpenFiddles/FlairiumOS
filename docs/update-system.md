# FlairiumOS updates

`flarium-update` is the system updater. Every FlairiumOS package (system
packages, Plasma/Xfce apps, profiles, `flarium-setup`, AirP, …) comes from
the signed AirCake indexes, so there is one layer and one tool:

| Layer | Source | Tool underneath |
| --- | --- | --- |
| All packages (Plasma/Xfce, apps, tools, FlairiumOS layer) | signed OpenFiddles AirCake indexes + local `.airp` packages | `aircake update` + `aircake -y upgrade` |

Issue #55 removed the old Alpine rootfs `apk` layer from `flarium-update`:
no `apk update`, no `apk upgrade`, no `/etc/apk/world` backup, and
`flarium-update-notify` parses only the AirCake section (`APK=0` stays in the
state file for compatibility). The transcripts later in this file were
recorded on the earlier Alpine rootfs and are kept as history. Proof for the
AirCake-only updater is in `artifacts/` from the issue #55 QEMU run.

AirP creates packages, AirCake manages them, `flarium-update` keeps the
whole system current. (The repo-root `./flarium` command is the
build-host tool; it is not installed on the system. A future on-system
`flarium` dispatcher can grow `flarium update` as an alias.)

## Commands

```
flarium-update                 check, then offer to apply (terminal)
flarium-update check           report available updates, change nothing
flarium-update apply [--yes] [--dry-run]
flarium-update status          last update time and result
flarium-update rollback [<timestamp>] [--yes] [--dry-run] [--json]
flarium-update rollback-info   list config backups, explain restore
flarium-update rollback-info --config <timestamp> [--yes]
```

The **Software Update** desktop entry opens the same thing in a
terminal. A setup-screen hook (KWin QML / TUI) is planned; it will call
`flarium-update check` / `apply` rather than reimplementing them.

`check` reports the OS version (from `/etc/flarium-build`, written at
image build time from `VERSION`), the desktop profile, and which AirCake
packages are outdated (including profile/setup packages). It prints one
section, `FlairiumOS packages (AirCake):`. Offline or no permission is a
clear report, not a crash: the check is skipped with a note. The state file
still carries `APK=0` beside `AIRCAKE=<n>` for older readers.

## Update notifications (issue #43)

FlairiumOS has no cron, OpenRC or systemd, so the logged-in session starts
the update check itself. `flarium-update-notify` is a small std-only Rust
program (`rootfs-kde/flarium-update-notify.rs`, built the same way as
`flarium-install.rs`) installed at `/usr/local/bin/flarium-update-notify`.

- **Root check.** After login, `flarium-session` starts
  `flarium-update-notify daemon` as root, after the network and clock are
  up. It runs `flarium-update check` immediately (and again every 6 hours)
  and writes `/run/flarium/update-notify.state`, mode 0644:
  `STATUS=ok|error`, `APK=<n>`, `AIRCAKE=<n>`, `REASON=...`,
  `CHECKED_AT=...`. Running the check as root is what lets it refresh the
  AirCake index; a normal user still cannot (issue #25). A second
  daemon exits at once through the pidfile `/run/flarium/update-notify.pid`.
- **Desktop watcher.** Inside the Plasma session (`flarium-x11`, in the
  desktop user's D-Bus session), `flarium-update-notify watch` reads that
  result file. Only `STATUS=ok` with at least one AirCake update
  shows a Plasma notification: "`N` AirCake update(s) are available. Click to
  open Software Update." It
  is shown once per login session. Clicking the notification invokes the
  default action (`Open Software Update`) and opens the **Software Update**
  desktop entry (`kioclient exec
  /usr/share/applications/flarium-update.desktop`, with a `konsole -e
  /usr/local/bin/flarium-update` fallback).
- **Quiet cases.** Zero updates, an offline/failed check, or a result file
  that does not exist yet shows nothing at all. Failures are written to the
  session log, never popped up. The watcher logs one line saying what it
  decided (`updates available: aircake=N`, `no updates (aircake=0); nothing
  shown`, or `check failed (...) ... staying quiet`).

The daemon's log is `/var/log/flarium-update-notify.log`; the watcher logs
into the normal session log. The daemon can be run by hand with
`flarium-update-notify check`. Offline tests are in
`scripts/test-update-notify.py`.

## What apply does, in order

1. Refuses to run without root (`doas flarium-update apply`), and
   refuses to run twice at once (lock directory).
2. Snapshots `/etc/flarium/`, the AirCake database
   (`/var/lib/aircake/db.json`), and `/etc/flarium-build` to
   `/var/lib/flarium/backups/<timestamp>/`. The newest 5 backups are kept.
3. `aircake update` (refresh the signed package index), then writes a
   per-apply manifest at `/var/lib/flarium/updates/<timestamp>.json`
   before the upgrade: the time, the receipt `seq` at start, the packages
   from `aircake outdated --json` (`name`, `from`, `to`), the config backup
   path and the final result (`ok` or the failure reason). The newest 10
   manifests are kept.
4. `aircake -y upgrade`.
5. Logs everything to `/var/log/flarium-update.log` and records
   `LAST_RUN` / `RESULT` in `/var/lib/flarium/update-state`
   (`flarium-update status` reads it). A failed upgrade records
   `aircake-failed`.
6. **Never reboots.** If the kernel or Plasma changed, it says so and
   leaves the reboot to you.

`--dry-run` prints the plan, runs `aircake outdated`, and changes nothing
(no backup, no state file). It
takes the lock and writes its log line, so it needs write access to
`/var/lib/flarium` and `/var/log`; on this image that means root. Without
it, the dry run names the path it could not write and exits 1.

## Rollback, honestly

`rollback-info --config <timestamp>` restores `/etc/flarium/` and the
AirCake database from a backup (snapshotting the current state first,
so the restore is itself undoable). That covers "the update broke my
desktop profile / package records".

`rollback` is the whole-update path: it undoes a whole `apply` from its
manifest and the AirCake receipts, downgrading the package files too. See
"Undoing a whole update" below. `rollback-info` stays the config-and-database
restore for when that is all you need.

## Undoing a whole update

Every real `flarium-update apply` writes a manifest at
`/var/lib/flarium/updates/<timestamp>.json` before it upgrades anything. It
holds the time, the receipt `seq` at the start, the packages that
`aircake outdated --json` listed (`name`, `from`, `to`), the config backup
path, and the final result. The newest 10 manifests are kept. The manifest
stays after a rollback so the same update is never applied twice by accident.

`flarium-update rollback [<timestamp>] [--yes] [--dry-run] [--json]` undoes
the newest apply that has not already been rolled back, or the named one:

1. Reads the manifest and the AirCake receipts after its start `seq`. Each
   package that really moved gets its earliest `from` and latest `to`, so
   two upgrades in one apply still go back to what was there before it.
2. Checks every old version against the current index and the verified index
   history, and checks the artifact is still available. If any version is
   gone, it refuses the whole rollback, names each package and the versions
   the index can offer, and changes nothing.
3. Snapshots the current `/etc/flarium` and AirCake database to a new backup
   first, so the rollback is itself undoable.
4. Runs `aircake install <pkg> --version <from> --no-hold` for each package,
   deepest dependents first (`aircake rdepends`). AirCake writes one normal
   `downgrade` receipt per package.
5. Restores `/etc/flarium` and the AirCake database from the apply's backup,
   appends the rollback to `/var/log/flarium-update.log`, records
   `LAST_RUN` / `RESULT=rolled-back` in `/var/lib/flarium/update-state`, and
   marks the manifest rolled back.

`--dry-run` prints the plan (each package, its `from` and `to`, and whether
that version comes from the current index or the index history) and changes
nothing. `--json` prints the same plan or result for a tool to read.

**A reboot is needed when the kernel or Plasma moved.** `rollback` says so
plainly, and it never reboots for you. It also never installs a version the
manifest and receipts do not name, and never reports success for a step that
did not run. Offline tests are in `scripts/test-update-rollback.py`.

## Channels

The AirCake mirror is the channel: `aircake change <url>` points the
main index at another mirror (e.g. a future `dev` channel), and extra
sources stay disabled until explicitly enabled. `flarium-update`
follows whatever AirCake is configured with; it does not pick its own.

## Proven in a real boot, and what is not

On 2026-12-12 `flarium-update` ran inside a real QEMU UEFI boot of
`dist/flarium-disk.img` built from commit `f49c318`. Two boots were used:
apply needs root, and the image has no `doas` and its busybox `su` is not
setuid, so the session user cannot become root. The full transcript excerpts
are in `artifacts/update-proof.txt`.

1. **status, fresh image, as the setup user (uid 1000), exit 0.** No state
   file, no log. It printed `FlairiumOS 0.1 (Ember)`,
   `desktop profile: full`, `last update: never (no
   /var/lib/flarium/update-state yet)`, `config backups kept: 0 (in
   /var/lib/flarium/backups)` and `log: /var/log/flarium-update.log`.
2. **check, as the setup user, exit 0.** It printed the real build commit
   `f49c318` and the profile, then
   `could not reach the Alpine repositories (offline?) -- skipped` and
   `could not check (offline?) -- Error: Run as root (or doas/sudo) to modify
   FlairiumOS system directories.` The network was up in that boot
   (`network: eth0 address 10.0.2.15/24 gateway 10.0.2.2 dns 10.0.2.3`).
   The word "offline?" is the tool's own report of a failed index refresh; a
   normal user cannot refresh either index.
3. **apply, as root in a second boot, exit 0, against the real
   repositories.** It fetched
   `https://dl-cdn.alpinelinux.org/alpine/v3.22/main/x86_64/APKINDEX.tar.gz`
   and the community index, upgraded 7 packages (apk-tools, busybox,
   libcrypto3, libssl3, ssl_client, zlib, libapk2), refreshed the AirCake
   index (7 packages from 1 source) and upgraded, and ended
   `=== done: ok ===`. It did not reboot.
4. **The log and the state file, where this document says.**
   `/var/log/flarium-update.log` is 1218 bytes and holds the same apply
   output. `/var/lib/flarium/update-state` is 70 bytes:
   `LAST_RUN=2026-12-12 06:42:48`, `RESULT=ok`,
   `VERSION=FlairiumOS 0.1 (Ember)`. The config backup is
   `/var/lib/flarium/backups/20261212-064248`, 24.0K. `status` then read
   `last update: 2026-12-12 06:42:48`, `result: ok` and
   `config backups kept: 1`, and `rollback-info` listed that backup.

Two wrong messages were seen in that boot. Issue #25 fixes both:

- `check` as a normal user reported "could not reach ... (offline?)" when the
  real cause was that it could not refresh the indexes without root.
- `apply --dry-run` as a normal user failed with
  `mkdir: can't create directory '/var/lib/flarium': Permission denied` and
  then said `another update is already running (lock:
  /var/lib/flarium/update.lock)`, though the lock was never taken.

How they are fixed:

- `check` tells a permission problem from a network problem. When a tool
  fails because this user cannot write the place it needs, `check` says so,
  names that path (`/var/lib/aircake`), and shows the tool's own error line. The
  `(offline?)` wording now belongs only to a real failure to reach the
  repositories.
- `apply` takes the lock before every step that can fail on permissions, and
  it says "another update is already running" only when the lock directory
  really exists. A permission problem on `/var/lib/flarium`, on the log
  directory or on the lock itself names that path, shows the real `mkdir`
  error and exits 1.

Proven fixed in two real UEFI boots of the image built with this
`rootfs-kde/flarium-update` (`/etc/flarium-build` names `d4c836c`, the
commit the build ran on), one as the normal user `flarium` and one as
root. As `flarium`,
`check` printed `not checked: this user cannot write the apk indexes and
database.`, `the places it needs: /var/cache/apk and /lib/apk/db (both are
root's)` and, for AirCake, `/var/lib/aircake`; `offline?` did not appear.
`apply --dry-run` printed `flarium-update: this user cannot write
/var/lib/flarium`, the real `mkdir: can't create directory
'/var/lib/flarium': Permission denied` and exited 1, and no lock directory
existed afterwards. As root both commands printed what they print today and
exited 0. The transcripts are in `artifacts/update-proof-25.txt`.

Not proven: a successful apply from the desktop without a root login, the
apply failure path with an unreachable repository (both answered in the boot
that ran apply), and a boot on a physical PC and a USB stick. There is none
here.

### Notification proof (issue #43)

On 2026-12-16 three real QEMU UEFI boots ran installed full-profile disks
made from two images built from the working tree on top of commit
`5cd588b` (so `/etc/flarium-build` names `5cd588b`; the notification binary
and session scripts inside the built image are byte-for-byte the committed
`rootfs-kde/flarium-update-notify`, `flarium-session` and `flarium-x11`).
Each boot logged in as `flarium` and waited for Plasma.

1. **Updates available** (`artifacts/flarium-update-notify-updates.log`).
   The rootfs had the stock Alpine packages, while the real Alpine v3.22
   repositories had 8 newer ones. The session log shows
   `update: background update check started (result
   /run/flarium/update-notify.state)` and
   `update-notify: updates available: apk=8 aircake=0 (from
   /run/flarium/update-notify.state)`. A Plasma popup appeared in the
   bottom-right (screenshot `artifacts/flarium-update-notify-updates.png`)
   titled "FlairiumOS updates available" with the body "8 apk updates and 0
   AirCake updates are available. Click to open Software Update." A real
   mouse click at the popup body (QMP absolute pointer on an emulated USB
   tablet, not a DBus call) produced
   `update-notify: notification action 'default' received` and
   `update-notify: opened Software Update: kioclient exec
   /usr/share/applications/flarium-update.desktop`. The next screenshot,
   `artifacts/flarium-update-notify-software-update.png`, shows the Konsole
   window titled `flarium-update — Konsole` with the updater running.
   `updates.log` has exactly one `updates available` line.
2. **Up to date** (`artifacts/flarium-update-notify-uptodate.log`). This
   image was built after upgrading the rootfs, and the boot's real check
   found `apk=0 aircake=0`. The watcher logged `update-notify: no updates
   (apk=0 aircake=0); nothing shown`; there is no notification in
   `artifacts/flarium-update-notify-uptodate.png`.
3. **Offline / failed check** (`artifacts/flarium-update-notify-offline.log`).
   The same disk booted with no NIC (`-nic none`). The root check reported the
   Alpine repositories unreachable; the watcher logged `update-notify: check
   failed (apk: could not reach the Alpine repositories (offline?) --
   skipped); staying quiet`. No notification appeared (screenshot
   `artifacts/flarium-update-notify-offline.png`) and no error popup was
   shown.

Offline host tests (`scripts/test-update-notify.py`, 9 checks passing) cover
both counts including AirCake > 0, the permission failure (issue #25), a
nonzero updater exit, zero updates staying quiet, error staying quiet, the
default action opening Software Update, and the daemon pidfile.
`scripts/ci-check.sh` passed on this tree (log saved at
`artifacts/flarium-update-notify-ci-check.log`).

Not proven in a real boot: a notification with a nonzero AirCake count
(both boot images had 0 AirCake updates; the parser and message are covered
by the offline test), the second periodic check 6 hours later (the daemon
started and wrote its result file; the repeat loop was not waited through),
the Light profile (it has no Plasma notification watcher; the desktop
profile uses `flarium-x11` and the TUI profile has no desktop
notifications), and physical hardware.

## Future phases

- **Signed index** for AirCake packages (minisign) is now implemented in
  AirCake (issue #47): every source index is verified against trusted keys
  under `/etc/aircake/trusted-keys/` or a `trusted_key=` pin before use.
  Still needed for unattended updates: custody of the production signing key
  and publishing signed indexes from both package repositories.
- **Setup-screen update hook**: the setup screen can later show available
  updates by reading the same `/run/flarium/update-notify.state` that the
  periodic check and Plasma notification use.
- **Atomic / image-based updates** (OSTree-style or A/B rootfs) once
  the installer and bare-metal boot are proven — that is what makes
  real rollback possible, replacing the config-only restore above.
- **Release channels** (`stable` / `dev`) as named mirrors, and
  versioned OS releases bumping `VERSION` with release notes that
  `flarium-update check` can show before applying.
