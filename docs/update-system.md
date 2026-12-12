# FlairiumOS updates

`flarium-update` is the system updater. It drives the two places
FlairiumOS software comes from, in one command:

| Layer | Source | Tool underneath |
| --- | --- | --- |
| Alpine base (kernel, Plasma/Xfce, apps) | Alpine repositories | `apk upgrade` |
| FlairiumOS packages (desktop profiles, `flarium-setup`, AirP, …) | public Bitbucket package repo | `aircake update` + `aircake upgrade` |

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
flarium-update rollback-info   list config backups, explain restore
flarium-update rollback-info --config <timestamp> [--yes]
```

The **Software Update** desktop entry opens the same thing in a
terminal. A setup-screen hook (KWin QML / TUI) is planned; it will call
`flarium-update check` / `apply` rather than reimplementing them.

`check` reports the OS version (from `/etc/flarium-build`, written at
image build time from `VERSION`), the desktop profile, how many Alpine
packages can be upgraded, and which AirCake packages are outdated
(including profile/setup packages). Offline is a clear report, not a
crash: each layer is skipped with a note.

## What apply does, in order

1. Refuses to run without root (`doas flarium-update apply`), and
   refuses to run twice at once (lock directory).
2. Snapshots `/etc/flarium/`, the AirCake database
   (`/var/lib/aircake/db.json`), the apk world file, and
   `/etc/flarium-build` to `/var/lib/flarium/backups/<timestamp>/`.
   The newest 5 backups are kept.
3. `apk upgrade` for the Alpine base.
4. `aircake update` (refresh the package index) and `aircake -y upgrade`.
5. Logs everything to `/var/log/flarium-update.log` and records
   `LAST_RUN` / `RESULT` in `/var/lib/flarium/update-state`
   (`flarium-update status` reads it).
6. **Never reboots.** If the kernel or Plasma changed, it says so and
   leaves the reboot to you.

`--dry-run` prints the plan, runs `apk upgrade --simulate` and
`aircake outdated`, and changes nothing (no backup, no state file). It
takes the lock and writes its log line, so it needs write access to
`/var/lib/flarium` and `/var/log`; on this image that means root. Without
it, the dry run names the path it could not write and exits 1.

## Rollback, honestly

`rollback-info --config <timestamp>` restores `/etc/flarium/` and the
AirCake database from a backup (snapshotting the current state first,
so the restore is itself undoable). That covers "the update broke your
desktop profile / package records".

Rolling back the Alpine packages themselves is **not** promised in v1:
apk has no transaction rollback, and pretending otherwise would be
worse than saying so. The backed-up apk world file records what was
installed, which is the starting point for manual recovery.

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
  names that path (`/var/cache/apk` and `/lib/apk/db` for apk,
  `/var/lib/aircake` for AirCake), and shows the tool's own error line. The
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

## Future phases

- **Signed index** for AirCake packages (minisign), verified before
  upgrade — the trust step that makes unattended updates safe.
- **Update notifications**: periodic `check` (cron/OpenRC service) with
  a Plasma notification when updates exist; setup-screen hook.
- **Atomic / image-based updates** (OSTree-style or A/B rootfs) once
  the installer and bare-metal boot are proven — that is what makes
  real rollback possible, replacing the config-only restore above.
- **Release channels** (`stable` / `dev`) as named mirrors, and
  versioned OS releases bumping `VERSION` with release notes that
  `flarium-update check` can show before applying.
