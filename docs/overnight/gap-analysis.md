# FlairiumOS gap analysis — standing next to mainstream Linux, staying Ember

Overnight job, 2026-12-11. Written against repo main at `3d1df6b`
(aircake v2 landed) as read from README, VERSION, docs/boot-and-setup.md,
docs/flarium-look.md, packages.conf and .gitlab-ci.yml.

Current state in one line: Alpine 3.22.8 + Plasma 6.3.6 X11, kernel
6.12.119-lts, amd64 only, three images (base / KDE via virtio-9p+noVNC /
raw disk with GRUB BIOS+UEFI), Plymouth Ember splash, themed GRUB menu,
console first-boot wizard (`flarium-setup`), aircake v2 (format-2 metadata,
hash-verified staged unpack, dependency resolution, extra sources off by
default), CI that checks files only (no image build/boot), VERSION still
`ID=0.1`, no LICENSE seen in tree root.

The OpenFiddles promise is the filter for every item below: open and free,
code always public; a service may be paid, the code may not be closed.
Anything that requires closed blobs as a *requirement* (not an option the
user chooses) fails that filter.

Effort key: S = an evening, M = a weekend, L = a week+, XL = a release cycle.
Estimates are for one person + AI help, not a team.

## P0 — before calling anything 0.1.0

| # | Gap | Why mainstream users bounce without it | Effort |
|---|-----|----------------------------------------|--------|
| 1 | VERSION `ID=0.1` → `0.1.0`, one release name everywhere | Every tool (aircake, flarium version, About) keys off this; shipping "0.1" then "0.1.0" confuses upgrade checks forever | S |
| 2 | LICENSE file in repo + license notices in image | No LICENSE = legally all-rights-reserved; contradicts the open promise and blocks mirrors/distro inclusion | S |
| 3 | aircake trust: signed index (minisign) + per-package hashes verified against the signed index, not just self-consistent hashes | v2 verifies integrity of what it downloaded; it does not prove *who* published it. Root code execution from a public Bitbucket repo needs a signature chain. (aircake code itself is out of scope tonight — separate chat.) | M |
| 4 | CI that builds an image and boots it (smoke) | Current CI reads files only; GitLab minutes quota already failing. A boot smoke in CI (or a scheduled local runner) is the difference between "works on Alyshia's machine" and a distro | M–L |
| 5 | Bare-metal boot validation on 2–3 real machines, written down | Disk image boots in QEMU; bare metal is unverified. One laptop + one desktop + one old BIOS box, results in docs/hardware.md | M (needs hardware access) |
| 6 | Security update story: how Alpine CVEs reach an installed system, and how fast | Alpine point releases move fast; a frozen rootfs silently ages. Minimum: `flarium update` that runs apk upgrade + aircake upgrade, with a changelog line | M |
| 7 | Release infrastructure: tagged release, downloadable image + SHA256SUMS + signature, release notes | Today there is no artifact a stranger can download and verify | M |

## P1 — what "a real distro" means to a first-time user

| # | Gap | Notes / Ember-unique angle | Effort |
|---|-----|----------------------------|--------|
| 8 | **Installer** (graphical, Calamares-style or own) | Today: write raw image to USB, that *is* the system. Mainstream = live session → install to disk, dual-boot aware, LUKS option. Calamares on Alpine is possible but heavy; a small own installer (partition → copy rootfs → GRUB → setup wizard) fits Ember better and reuses flarium-setup. Biggest single gap. | XL |
| 9 | **Wayland session** | See wayland-plan.md. Plasma 6.8 removed X11 sessions; staying on X11 freezes Flairium on old Plasma. Headline item for 0.2.0. | L |
| 10 | Hardware support: `linux-firmware`, microcode, NetworkManager autostart, Bluetooth, printers (CUPS), sound check (PipeWire) | A distro that boots to a desktop with no Wi-Fi firmware is a demo. Firmware is redistributable-but-not-free: ship as a clearly-labelled optional package so the promise stays clean. | M |
| 11 | App ecosystem: Flatpak + Discover (verify PackageKit APK backend first), plus a starter app set (Firefox, Kate, Gwenview, Ark, Okular, Konsole already there) | aircake is the identity, but one package (`hello`) is not an ecosystem. Flatpak gives instant breadth; aircake stays the Ember-native path. | M |
| 12 | Updates UX: update notifier, `aircake upgrade` + lockfile, rollback story (snapshot before upgrade) | Users forgive missing apps; they don't forgive a broken upgrade with no way back. | M–L |
| 13 | Networking polish: captive-portal handling, VPN (WireGuard GUI), firewall default (nftables, deny-inbound) | Plasma's nm-applet covers most; defaults are the work. | S–M |
| 14 | Accessibility: Orca screen reader in live session, magnifier, high-contrast + large-text defaults reachable from setup screen, keyboard-only install path | Mainstream distros ship this; also just right. Setup screen must ask, not bury it. | M |
| 15 | Localization: locale/keyboard/timezone in setup (console wizard already asks), translations of Ember's own strings, RTL check | Console wizard covers the plumbing; graphical setup + translated strings are the gap. | M |
| 16 | Docs for users: install guide, "first hour" tour, troubleshooting, how to report a bug (`flarium report` exists — link it everywhere) | `flarium report` is genuinely good; nobody knows it exists. | M |
| 17 | One Look-and-Feel package: GRUB → Plymouth → SDDM/login → splash → lock screen → desktop, same Ember identity | Pieces exist (GRUB theme, Plymouth, wallpaper, color scheme); login/lock are missing links in the chain. | M |
| 18 | User accounts done right: sudo/wheel policy documented, root locked by default, guest session decision | Console wizard creates user + optional passwords; policy needs writing down and testing. | S |

## P2 — unique, not just caught-up

| # | Idea | Why it's Ember and not a clone | Effort |
|---|------|--------------------------------|--------|
| 19 | Welcome Center / Welcome hub app: tour, app picks, "what's new in Ember", one-click report | The friendly front door mainstream distros have, in Ember voice | M |
| 20 | aircake as a *curated* store: signed, reviewed, tiny catalog that always works, vs. giant repos that half-work | "Every app in here was tested on Ember" is a feature Fedora/Ubuntu can't claim | L (ongoing) |
| 21 | Reproducible builds + published build logs | Open promise made verifiable; ChatGPT's release docs already started this | M |
| 22 | aarch64 / Raspberry Pi image | Alpine is strong on ARM; cheap hardware fits free-software mission | L |
| 23 | Service manager decision: stay BusyBox init vs OpenRC vs dinit, written down with reasons | Currently implicit; every future service depends on it | S (decision) / M (migration) |
| 24 | Immutable-ish option: read-only root + overlay, updates as image swaps | Where Fedora Silverblue / openSUSE Aeon are going; Alpine's small size makes it feasible | XL |
| 25 | Public package repo + build service for aircake contributors | Turns users into contributors; needs the P0 signing first | L |

## What NOT to copy

- **Snap-style forced updates / closed store backends** — violates the promise.
- **Telemetry by default** — if ever, opt-in, local-first, code public.
- **A different desktop** — Plasma is the identity anchor; depth over breadth.
- **Chasing every architecture** — amd64 solid first, then aarch64.

## Suggested order

0.1.0 RC: P0 items 1, 2, 6 (minimum), 7 + ChatGPT's three release docs.
0.2.0 headline: Wayland (9) + login/lock branding (17) + firmware/NM (10).
0.3.0 headline: installer (8) + Flatpak/Discover (11) + Welcome Center (19).
Ongoing: aircake trust/catalog (3, 20, 25), docs (16), hardware matrix (5).

## Run 2 update (2026-12-12): liquid glass + installer + Plymouth

New direction from Alyshia (liquid-glass design, full installer that
"gets settled on your disk", Plymouth pretty startup, animation, no UI
slop, test everything) moves item 8 (installer) from 0.3.0 sketch to a
designed, prototyped, plan-tested state on this branch:
`installer-flow.md`, `animation-language.md`, `plymouth.md`,
`test-report.md`, 20-screen prototype, plan-only
`scripts/flarium-install-plan.py` (22 tests), `flarium-glass` Plymouth
theme (previewed, not boot-tested). Still missing before any of it ships:
real disk helper behind the planner, QEMU/bare-metal Plymouth boot test,
SDDM/Plasma splash matching the handoff spec, Wayland session (item 9).
