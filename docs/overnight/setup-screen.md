# FlairiumOS setup screen — first-boot experience design

Overnight job, 2026-12-11. A clickable prototype is in
`prototype/setup-screen.html` (single file, no network, Ember palette from
docs/flarium-look.md: ink `#140d0b`, ground `#24140f`/`#3a1c12`, ember
`#e8622c`, horizon `#ffa15c`).

## Where we are

`flarium-setup` already exists: a console wizard on tty1 asking language,
keyboard, timezone, hostname, username, user password, root password,
writing `/etc/flarium/setup.conf` with `DONE=1`, skippable via
`flarium.setup=skip`, re-runnable with `--force`. Its rationale is sound:
no compositor/GPU/network needed, works when Plasma can't start, prints to
serial. **The graphical setup must not replace that safety net — it layers
on top of it.**

## Design: two layers, one record

1. **Layer 0 (exists):** console wizard = recovery/minimal path. Always
   available (`flarium.setup=console`), never removed.
2. **Layer 1 (new):** graphical Ember Setup, a Plasma/QML app (same tech as
   `flarium-about`) running in a minimal Wayland/X11 session as a dedicated
   `flarium-setup` user, before first login. It writes the *same*
   `/etc/flarium/setup.conf` keys, so both layers agree and `--force`,
   skip flags, and tests keep working.
3. If the graphical session fails to start (no DRM, GPU trouble), init
   falls back to the console wizard automatically and logs why — same
   "never stop a boot" rule as the GRUB theme fallback.

## Flow (7 screens, progress dots, Back everywhere except account creation)

1. **Welcome** — Ember disc/wallpaper, "Welcome to FlariumOS Ember",
   language picker first (everything after is in your language),
   accessibility shortcuts visible here, not buried: large text,
   high contrast, screen reader toggle.
2. **Keyboard** — layout list + a "type here to test" box; layout applies
   live so the test box proves it.
3. **Network** — Wi-Fi list (NetworkManager), Ethernet auto-detected,
   "Skip for now" always available; setup never *requires* network.
4. **Your account** — name, username (auto-suggested), password with
   strength hint, optional avatar color; root stays locked by default
   (documented policy, console wizard can still set it).
5. **Time & place** — timezone map/list, auto-suggest from network if
   connected, clock format choice.
6. **Privacy, in plain words** — three toggles, all defaulting to the
   private choice: send anonymous usage stats (off), location services
   (off), automatic updates (on, security only). Each toggle says exactly
   what leaves the machine. This screen *is* the OpenFiddles promise made
   visible.
7. **Tour / done** — 3-card mini tour (aircake apps, Ember look, getting
   help incl. `flarium report`), then "Start using FlariumOS" → desktop
   with Welcome Center open.

Hostname: auto-generated (`flarium-<word>`) with an edit link on the
account screen — mainstream users don't know what a hostname is; the
console wizard keeps asking explicitly.

## Rules

- Every screen skippable except account creation; skipped = sane default,
  listed on a final summary the user can revisit in Settings/Welcome.
- No account creation with any online service. No email required. Ever.
- Keyboard-only navigable, screen-reader labelled, works at 720x1280
  portrait (Flairium's signature screen) and 1280x720 landscape.
- Writes are atomic per screen; power loss mid-setup resumes at the last
  completed screen, never a half-created user.
- Strings externalised for translation from day one (gap analysis #15).

## Implementation sketch

- QML app `flarium-setup-gui` beside `flarium-about.qml` patterns;
  backend is a small privileged helper (polkit-style or a setuid-narrow
  helper like existing session scripts) that performs adduser/chpasswd/
  locale writes — GUI itself runs unprivileged.
- Reuse console wizard's write targets: `/etc/locale.conf`,
  `plasma-localerc`, keymaps + `kxkbrc` (+ KWin xkb under Wayland),
  `/etc/localtime`, `/etc/hostname`, groups `wheel audio video input tty`.
- Session: minimal compositor session (`kwin_wayland --no-lockscreen`
  style) or X11 interim, matching whichever session is default.
- Effort: prototype (done tonight, HTML) → QML app M, helper + fallback
  wiring M, translations/accessibility pass M.

## Decisions needed from Alyshia

1. Graphical setup in 0.2.0 with Wayland, or wait for installer (0.3.0)
   and merge setup into it?
2. Privacy screen toggles: the three above, or add/remove any?
3. Avatar: color/initial only, or photo picker too?

## Run 2 update (2026-12-12)

Superseded by the full liquid-glass flow: `installer-flow.md` (installer
A1–A10 + first-boot B1–B9, exact system writes per screen) and the
20-screen `prototype/setup-screen.html` (49 logic tests, real-Firefox
screenshots in `prototype/shots/`). This file remains the original
first-boot-only design record.
