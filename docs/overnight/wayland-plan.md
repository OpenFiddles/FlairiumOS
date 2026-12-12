# FlairiumOS Wayland plan — from X11 Plasma to a Wayland session

Overnight job, 2026-12-11. Current state (from README/docs at main
`3d1df6b`): Plasma 6.3.6, X11 session, Xorg runs as root (opens DRM + VT),
`kwin_x11` + `plasmashell` run as the setup user, preview is Xvfb + x11vnc /
QEMU VNC + noVNC on port 3000, smoke test drives PS/2 keyboard/mouse through
Xorg/libinput and screenshots the guest.

Why move: Plasma 6.8 (Oct 2026) removed X11 sessions entirely. Staying on
X11 pins Flairium to Plasma ≤6.7 forever — no security fixes, no new
features, and Alpine will eventually drop the X11 session packages. Wayland
is the 0.2.0 headline; freeze X11 for the 0.1.0 RC.

## Target architecture

- **Compositor:** `kwin_wayland` (Plasma's own; no new compositor to learn).
- **Session start:** `plasma-wayland` session via `startplasma-wayland`,
  launched from SDDM (Wayland greeter where possible) or, interim, directly
  from `flarium-session` on tty1 exactly like the X11 path does today.
- **X11 compat:** XWayland (rootless) for legacy apps; `QT_QPA_PLATFORM`
  left default (wayland), `GDK_BACKEND` default, Electron/Chromium get
  `--ozone-platform-hint=auto` via environment.
- **Input:** libinput directly under KWin (already the stack under Xorg);
  keyboard layout from setup wizard feeds `kxkbrc` / KWin xkb config
  instead of `/etc/X11/xorg.conf.d/20-flarium-keyboard.conf`.
- **Portals:** `xdg-desktop-portal-kde` for screen sharing, file picker,
  screenshots — required for Flatpak apps to behave.
- **No root display server:** kwin_wayland runs as the user, DRM via
  seatd/logind-style seat management. Alpine has no systemd: use `seatd`
  (small, Alpine-packaged) or elogind. Decision needed (see Waiting).

## Concrete steps

1. **Package set (S):** in `scripts/kde-rootfs.sh` package list add
   `plasma-wayland` session bits, `kwin` Wayland binary (same package on
   Alpine), `xwayland`, `xdg-desktop-portal-kde`, `seatd`, `libinput`,
   `mesa-dri-gallium`/`mesa-vulkan-*` as needed; keep Xorg packages during
   transition so both sessions exist.
2. **Session launcher (M):** new `rootfs-kde/flarium-wayland` beside
   `flarium-x11`; kernel cmdline / setup choice `flarium.session=wayland|x11`,
   default stays x11 until smoke passes on Wayland. Apply color scheme
   before plasmashell exactly as `flarium-x11` does today (that ordering
   lesson carries over).
3. **Seat management (M):** run `seatd` from init, user in `seat`/`video`/
   `input` groups (setup wizard already adds video/input). This replaces
   "Xorg as root" — a real security improvement to call out in release notes.
4. **SDDM (M):** add SDDM with Ember theme for graphical login + session
   picker (Wayland/X11 during transition). SDDM greeter itself can run on
   Wayland (`DisplayServer=wayland` with kwin_wayland greeter compositor);
   if that's flaky on Alpine, X11 greeter + Wayland session is the interim.
5. **Preview tooling (M):** Xvfb+x11vnc dies with X11. Replacements:
   - QEMU path: already fine — QEMU VNC shows the DRM scanout, noVNC unchanged.
   - Headless/chroot path: `kwin_wayland --virtual` + `wayvnc` (wlroots
     protocol; KWin support via `kpipewire`/krfb) or PipeWire + krfb virtual
     monitor. Prototype `krfb` virtual display first; fall back to
     QEMU-only preview if krfb is unstable in chroot.
6. **Smoke test (M):** `scripts/smoke.py` typing proof must move from
   Xorg/PS2 assumptions to evdev/libinput under KWin — QEMU `sendkey` still
   injects at PS/2/USB-HID level, so the guest path changes but the host
   side mostly doesn't. Screenshot: QEMU screendump still works (scanout),
   no XWD conversion needed. Assertions change: log lines for
   `kwin_wayland`, `plasmashell`, portal, seatd.
7. **Setup wizard outputs (S):** keyboard layout writes KWin/xkb config;
   drop X11 conf write (keep during transition). Language/timezone/user
   unchanged.
8. **Flip default (S):** once smoke + bare-metal pass on Wayland, default
   session = Wayland, X11 becomes the fallback entry; remove X11 entirely
   only when Alpine/Plasma forces it or one release later.

## What breaks / risks

| Risk | Impact | Mitigation |
|------|--------|------------|
| Screen sharing/recording apps | Need portal + PipeWire; Zoom/OBS X11 paths break | Ship portal-kde + PipeWire/WirePlumber from day one; test OBS |
| Global shortcuts, xdotool, wmctrl, X11 automation | Don't work under Wayland by design | Document; KWin scripting is the replacement |
| Clipboard managers, redshift-style gamma tools | X11-only | Plasma Night Color replaces redshift; clipboard via Klipper |
| NVIDIA proprietary driver | Wayland support is much better than it was, still the flakiest path | Default to nouveau/mesa; document proprietary as user choice |
| Fractional scaling / portrait 720x1280 default | KWin Wayland scaling differs from X11 | Test both orientations in smoke; this is Flairium's signature screen |
| Remote preview (chroot screenshot tooling) | Xvfb/x11vnc gone | Step 5 above; QEMU VNC path unaffected |
| Apps forcing X11 (`QT_QPA_PLATFORM=xcb`) | Run via XWayland, blurry scaling | Acceptable; note in docs |
| seatd vs elogind on Alpine | Wrong pick = rework | Small spike both; seatd is lighter, elogind closer to what Plasma expects (logind API for lock/suspend) |

## Decisions needed from Alyshia

1. seatd (light, Ember-sized) vs elogind (more Plasma features: lock,
   suspend, session tracking)?
2. SDDM graphical login in 0.2.0, or keep direct-to-desktop from setup
   wizard and add SDDM with the installer?
3. Keep X11 session as fallback for one release, or cut clean at Wayland?

## Definition of done (0.2.0)

- Fresh disk image boots to Wayland Plasma, user session, no root display server.
- Smoke test green on Wayland (UEFI + BIOS), screenshot shows Ember desktop.
- XWayland app (e.g. an X11-only tool) launches; Firefox runs native Wayland.
- Screen share picker works via portal (test in Firefox/OBS).
- Preview in browser still works (QEMU/noVNC), chroot preview replaced or retired with a note.
- X11 still selectable, or removed with release-note explanation.
