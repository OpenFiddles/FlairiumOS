# FlariumOS installer + first-boot flow — screen-by-screen spec

Overnight run 2, 2026-12-12. Companion to `flarium-install-plan.py` (the
dry-run planner + safety guards) and the existing
`docs/overnight/setup-screen.md` / `docs/boot-and-setup.md`. This spec is
the contract between the liquid-glass UI, the planner, and a future
privileged installer helper. **Nothing here executes yet** — the planner
emits the plan; the helper (not built) would run it after confirmation.

## Ground rules (apply to every screen)

1. **Offline-first.** Install and first-boot setup complete with no
   network, no account, no email. Network only ever *adds* (updates,
   app picks, timezone suggestion); it never gates. Every network step
   has a visible "Skip for now".
2. **Plan before touch.** The UI collects choices → planner validates →
   user sees the exact plan (partitions, warnings, commands in plain
   words) → only then does the helper run anything. A refused plan
   (planner `PlanError`) is shown as a friendly explanation, never a
   stack trace, and nothing has been touched at that point.
3. **Secrets never in argv/plan/log.** Passphrases/passwords go from the
   UI to `cryptsetup`/`chpasswd` via stdin/fd only. The plan carries
   `passphrase_set: true`, never the value (planner refuses values).
4. **Two layers, one record.** Graphical flow layers over the existing
   console wizard (`flarium-setup` on tty1); both write the same
   `/etc/flarium/setup.conf`. GUI failure → console wizard, automatically,
   with the reason logged. The console path is never removed.
5. **Atomic per screen.** Each screen's writes land together or not at
   all; power loss resumes at the last completed screen. No half-created
   user, ever.
6. **Accessibility from screen 1:** large text, high contrast, screen
   reader toggle, full keyboard navigation, works 720×1280 portrait and
   1280×720 landscape. Strings externalised for translation from day one.
7. **No UI slop:** liquid-glass surfaces (translucent layered cards, soft
   highlight edge, Ember accent `#e8622c` on ink `#140d0b`), one primary
   action per screen, progress dots, Back everywhere except after the
   point of no return (which is labelled as such before it).

## Part A — Installer (live session → disk)

Entry: live session boots to desktop with "Install FlariumOS" (and
"Try FlariumOS" = just use the live desktop; nothing written anywhere).

| # | Screen | Asks | Writes (when confirmed) |
|---|---|---|---|
| A1 | Welcome | Language (applies immediately), accessibility shortcuts | Nothing yet — choices held in installer state; language pre-fills first-boot |
| A2 | Try or install | "Try it" (exit to live desktop) / "Install" | Nothing |
| A3 | Disk | Which disk (model, size, what's on it — detected OSes named in plain words). Disks <16 GiB shown greyed with reason | Nothing; planner input `disk_device/model/size_gib` |
| A4 | How to install | Erase everything / Install alongside *\<detected OS\>* (slider for GiB given to FlariumOS, both sides ≥16 GiB enforced live) / Manual partitioning | Nothing; planner input `mode`, `alongside_size_gib`, `manual_partitions`. Erase shows the data-loss warning here *and* again at A8 |
| A5 | Encryption | On/off toggle (default off, recommended on laptops), passphrase + confirm, strength hint, "forgotten passphrase = data gone, no reset" in plain words | Nothing yet; planner input `encryption`, `passphrase_set`. Passphrase held in memory only |
| A6 | Who & where | Name, username (auto-suggested, validated live), password, hostname (auto `flarium-<word>`, editable), timezone, keyboard (test box), desktop profile Full/Light/Minimal/Mobile with one-line honest descriptions | Nothing yet; planner inputs. Profile → `DESKTOP_PROFILE` + aircake package (`desktop-xfce`/`desktop-tui`/`desktop-mobile`; Full is in-image Plasma) |
| A7 | Privacy | Three toggles, private by default: anonymous usage stats (off), location services (off), automatic security updates (on). Each says exactly what leaves the machine (for the first two: nothing, unless turned on) | Queued for `/etc/flarium/privacy.conf` + `/etc/flarium/update.conf` (see Part B) |
| A8 | Review — **point of no return** | The planner's human summary, verbatim warnings, partition diagram before/after. "Install" button names the disk: "Erase *\<model\>* and install" / "Install alongside *\<OS\>*" | On confirm: plan JSON saved to the live session log; helper starts |
| A9 | Installing | Progress by phase (partition → format → copy → configure → bootloader), honest phase names, log expandable, no fake percentages. Liquid-glass card over the Ember wallpaper; tips carousel optional and skippable | **The plan executes** (see below) |
| A10 | Done | "Restart now" / "Keep trying it live". If alongside: "You'll pick FlariumOS or *\<OS\>* at startup" | Nothing further |

### What execution writes (the plan, phase by phase)

From `flarium-install-plan.py` — GPT, 512 MiB FAT32 ESP at `/boot/efi`,
ext4 root (inside LUKS2 if encrypted; ext4-over-btrfs rationale in the
planner docstring), 2–4 GiB swapfile on root (no hibernation in v1):

- **Partition/format:** `sgdisk` (erase: `--zap-all` then ESP `EF00` +
  root `8300`; alongside: new partition(s) in freed space only, existing
  ESP reused by default and never formatted; manual: verified as-is,
  only `format=true` partitions formatted). `mkfs.fat -F 32`,
  `cryptsetup luksFormat --type luks2` + `open`, `mkfs.ext4`.
- **Copy:** live rootfs → target via `rsync -aHAX` (offline; this is why
  install needs no network), swapfile created `chmod 600` + `mkswap`.
- **Configure:** `/etc/fstab` **by UUID** (real UUIDs read via `blkid`
  after mkfs; plan holds placeholders), `/etc/crypttab` if encrypted,
  `/etc/hostname` + `/etc/hosts`, `/etc/localtime` symlink +
  `/etc/timezone`, `/etc/locale.conf`, user via `adduser` + groups
  `wheel audio video input tty`, password via `chpasswd` stdin, root
  locked (`passwd -l root`), `/etc/flarium/setup.conf` pre-filled with
  `DESKTOP_PROFILE`, hostname, username, timezone, language, keyboard
  and `DONE=0` so first-boot only asks what install didn't.
- **Initramfs:** `mkinitfs` — with `-F "base keymap kms cryptsetup"`
  when encrypted, or the disk cannot be unlocked at boot (Plymouth asks
  the passphrase). This is the easiest step to forget and the worst to
  miss; the planner makes it structural.
- **Bootloader registration:** `grub-install --target=x86_64-efi
  --bootloader-id=FlariumOS` (creates `EFI/FlariumOS/grubx64.efi` on the
  ESP, beside any existing bootloader — never overwriting another OS's),
  `efibootmgr --create --label "FlariumOS"` (existing UEFI entries kept;
  FlariumOS set first only in erase mode, left as-is alongside — the
  user picks, or GRUB's os-prober menu does), `grub-mkconfig` for the
  themed menu. BIOS/legacy path is the existing disk-image GRUB, out of
  scope for this planner (preflight refuses non-UEFI for this flow).
- **Profile:** `aircake install --yes <profile-package>` in the chroot
  (Full needs none). Failure here is non-fatal: fall back to Plasma,
  record it, tell the user on first boot — never fail the whole install
  over a desktop profile.

### Failure & rollback (installer)

- **Before A8 confirm:** nothing written; quit any time, disk untouched.
- **Journal:** helper appends each completed phase + the plan JSON to
  `/var/log/flarium-install.log` (copied to target on success). Every
  failure message names the phase, what was already done, and the log.
- **Partition/format failure:** stop immediately; do not retry blindly.
  Erase mode: disk is already wiped — say so plainly, offer retry from
  A3. Alongside: existing partitions were never moved/renumbered, so
  the other OS still boots; only the new FlariumOS partition may exist
  empty — offer to remove just it.
- **Shrink failure (alongside):** the risky step, so it is gated:
  filesystem checked clean first (dirty NTFS = refuse, tell the user to
  boot the other OS and shut down properly), shrink is verified before
  any new partition is created. Never shrink a mounted filesystem.
- **Copy/configure failure:** target root exists but incomplete; retry
  resumes at copy (rsync is idempotent) without re-partitioning.
- **Bootloader failure:** system is installed but may not boot — the
  worst outcome, so it is verified: after `grub-install`/`efibootmgr`,
  re-read `efibootmgr -v` and confirm the "FlariumOS" entry points at
  the right ESP/loader before declaring success. On failure, offer
  "install bootloader again" from the live session (repair path), and
  note the fallback `EFI/BOOT/BOOTX64.EFI` copy as a last resort.
- **Power loss mid-install:** journal + phase markers mean the live
  session can offer "resume" (copy/configure phases) or an honest
  "start over" (partition/format phases). Never guess state — re-read
  the partition table and compare with the plan.

## Part B — First-boot setup (installed system, first start)

Runs before first login as the `flarium-setup` user in a minimal
session; console wizard is the automatic fallback. Screens pre-filled
from `setup.conf` (installer answers) are skipped or shown as
confirm-and-continue, so an installed system asks only what's left.
Every screen skippable except account creation *if* no user exists yet
(pure-image installs); skipped = sane default, listed on the summary.

| # | Screen | Asks | Writes exactly |
|---|---|---|---|
| B1 | Welcome | Language, accessibility (large text / high contrast / screen reader) | `/etc/locale.conf` (`LANG=…`), `~/.config/plasma-localerc`; accessibility → `~/.config/kdeglobals` + Orca autostart flag in setup.conf |
| B2 | Keyboard | Layout + "type here to test" (applies live) | `/etc/conf.d/keymaps`, `~/.config/kxkbrc` (+ KWin xkb under Wayland; X11 interim also `/etc/X11/xorg.conf.d/20-flarium-keyboard.conf`) |
| B3 | Network | Wi-Fi list (NetworkManager), Ethernet auto-detected, Skip always visible | NM connection in `/etc/NetworkManager/system-connections/` (0600). Nothing if skipped |
| B4 | Your account | Name, username, password + strength hint, avatar colour/initial. Root stays locked (documented policy; console wizard can still set it) | `adduser`, groups `wheel audio video input tty`, `chpasswd` (stdin only), avatar → AccountsService/`~/.face` |
| B5 | Time & place | Timezone (map/list, network-suggested if connected), clock format | `/etc/localtime` symlink → `/usr/share/zoneinfo/<tz>`, `/etc/timezone`, clock format → `~/.config/plasma-localerc`/panel config |
| B6 | Desktop profile | Full (Plasma) / Light (Xfce) / Minimal (TUI) / Mobile (Plasma Mobile) — only if not chosen at install | `DESKTOP_PROFILE` in `/etc/flarium/setup.conf`; `apk` deps + `aircake install desktop-xfce/desktop-tui/desktop-mobile`; failure → Plasma fallback, recorded, never a dead boot |
| B7 | Privacy | Same three toggles as A7, private defaults, plain words | `/etc/flarium/privacy.conf` (`TELEMETRY=off`, `LOCATION=off`); location on → Geoclue config enabled, off → service masked; `/etc/flarium/update.conf` (`AUTO_SECURITY=on/off`) consumed by `flarium-update`. **No telemetry code runs while off — the toggle gates a service that is not started, not a flag checked after sending** |
| B8 | App picks | Optional starter picks (browser already in Full; e.g. creative/dev/school bundles via aircake) — Skip is the big button | Queued `aircake install` list in setup.conf (`APP_PICKS=`), run after first login with progress in Welcome Center; offline → queued until network, never blocks setup |
| B9 | Tour / done | 3-card tour (aircake apps, Ember look, getting help incl. `flarium report`), summary of every choice + how to change it, "Start using FlariumOS" | `DONE=1` in `/etc/flarium/setup.conf` (atomic rename), then desktop with Welcome Center open |

Hostname: auto-generated `flarium-<word>` with an edit link on B4
(mainstream users don't know what a hostname is); writes
`/etc/hostname` + `/etc/hosts`. Console wizard keeps asking explicitly.

### Failure & rollback (first-boot)

- Writes atomic per screen (temp file + rename); resume at last
  completed screen after power loss. `DONE=1` only at B9.
- Account creation is all-or-nothing: user + groups + password succeed
  together or the partial user is removed and B4 repeats.
- Profile/app failures degrade to Plasma / queued picks with a visible
  note — setup itself never fails because an optional thing did.
- Re-runnable: `flarium-setup --force`; skippable once:
  `flarium.setup=skip`; console forced: `flarium.setup=console`.

## Decisions still Alyshia's

1. Encryption default: off-with-recommendation (above) or on-by-default
   on laptops?
2. Alongside boot order: leave firmware order untouched (above) or put
   FlariumOS first with the other OS in the GRUB menu?
3. Privacy toggles: the three above, or add/remove any?
4. App-pick bundles at B8: which, if any, for Ember?
