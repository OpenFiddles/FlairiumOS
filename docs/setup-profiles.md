# Desktop profiles

First-boot setup (`flarium-setup`) asks for a desktop profile after the
password questions. Enter takes **Full desktop**. The choice is recorded as
`DESKTOP_PROFILE=full|lightweight|minimal` in `/etc/flarium/setup.conf`
(older records without it mean full) and applied by seeding config in the
new user's home. No profile uninstalls apps; profiles change config and
panel pins only, and every choice can be changed later in System Settings.

| | Full (default) | Lightweight | Minimal |
| --- | --- | --- | --- |
| Animations (`kwinrc [KDE] AnimationDurationFactor`) | 1 | 0 | 0 |
| Compositing (`kwinrc [Compositing] Enabled`) | on | on | off |
| File indexing (`baloofilerc Indexing-Enabled`) | on | off | off |
| Night light schedule | on | on | off |
| Panel pins | Dolphin, Konsole, Settings, Firefox | same | Dolphin, Konsole |
| Default apps | shipped set | shipped set | installed, unpinned |

Lightweight is the same full Plasma desktop with the expensive parts off,
for old or low-memory hardware. Minimal is bare Plasma: a per-user copy of
the panel layout template (`~/.local/share/plasma/layout-templates/…`)
pins only Dolphin and Konsole; the shipped apps remain installed and
launchable from the menu.

Re-run `flarium-setup --force` to choose again. The profile step can also
be exercised offline: `flarium-setup --apply-profile lightweight <home>`
writes exactly the config a profile seeds into a home directory.
