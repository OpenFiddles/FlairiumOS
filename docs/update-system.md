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
`aircake outdated`, and changes nothing (no backup, no state file).

## Rollback, honestly

`rollback-info --config <timestamp>` restores `/etc/flarium/` and the
AirCake database from a backup (snapshotting the current state first,
so the restore is itself undoable). That covers "the update broke my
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
