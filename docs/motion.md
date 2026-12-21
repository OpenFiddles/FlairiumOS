# Flarium Motion — animation engine

Goal (Alyshia, 2026-12-12): Apple-quality animation — spring physics,
interruptible, 120Hz-ready, gesture-linked, blur-free solid, shared-element
transitions. No liquid glass, ever.

## Where it lives

- **KWin effect** `flarium-kde-motion` package
  (`files/share/kwin/effects/flarium-motion/`) — window
  open/close on Wayland (and X11). KWin scripted effects take a
  `QEasingCurve`, so the spring is `OutBack` (overshoot = underdamped spring
  settle) opening, `InCubic` closing, 320/220 ms via `animationTime()`
  (honours `AnimationDurationFactor`). Interruptible: a grab or a close
  cancels an in-flight open instantly. **No blur/contrast roles are forced**
  — stock Scale forces `WindowForceBlurRole`; Flarium Motion deliberately
  doesn't. Solid surfaces only.
- **QML spring** `flarium-kde-motion` package
  (`files/share/flarium/motion/FlariumSpring.qml`) — true
  `SpringAnimation` (spring 3.2, damping 0.32) for shell/setup/mobile:
  retarget mid-flight and it continues from current position + velocity.
  Gesture-linked surfaces (drawer, shade, home pill) bind the spring target
  to finger position, then release to the nearest resting state with the
  gesture's velocity.
- **Defaults** `flarium-kde-theme` skel `config/kwinrc`: `flarium-motionEnabled=true`,
  stock `scaleEnabled=false`, `blurEnabled=false`, `contrastEnabled=false`,
  compositing on, `AnimationDurationFactor=1`.

## Reduced motion

Designed in `docs/overnight/animation-language.md` (setup toggle,
`AnimationDurationFactor=0`, or `flarium.motion=reduced` cmdline; recorded
as `MOTION=reduced` in `/etc/flarium/setup.conf`): travel/scale/stagger
become a crossfade of at most 120 ms or instant, pulse goes static, shake
becomes text + border. The maths is now proven, not just described:
`scripts/test-motion.py --checks-only` asserts a critically damped
(zeta = 1) spring approaches monotonically with zero overshoot — including
on interrupt/retarget — and that the crossfade model reaches full opacity
by 120 ms with zero travel (position is not a parameter). CI runs
`--checks-only` on every push; the full video proof still runs by hand on a
host with Pillow + ffmpeg. Honest gap: the QML/KWin surfaces do not read
`MOTION=reduced` yet — this proves the model they must match, not that they
already honour it.

## 120Hz-ready

Nothing assumes 60 fps: KWin and QML animations are vsync-driven and
duration-based (ms), so a 120 Hz panel simply samples the same spring twice
as often. The proof video renders at 120 fps.

## Shared-element transitions

Windows scale from 0.92 about their centre while fading in, so the eye
tracks one element growing into place (icon → window is the same curve in
the Mobile shell/task switcher). Workspace/overview use KWin's
`windowview`/`maximize` effects, kept enabled.

## Proof

`scripts/test-motion.py` integrates the same spring, asserts overshoot +
settle + interrupt-retarget continuity, and renders
`flarium-motion.mp4` (120 fps) + a contact sheet for frame-checking.
Honest gap: the KWin effect itself is not yet boot-tested on real
Wayland/DRM hardware; the chroot is Xvfb software rendering.

## Presets (named moves)

Defined in `flarium-kde-motion` (`files/share/flarium/motion/FlariumMotionPresets.qml`); proof video
`scripts/render-motion-presets.py` renders all eight at 60 fps
(`flarium-motion-presets.mp4` + contact sheet, frame-checked).

| Preset | Move |
|---|---|
| Boot stamp | Desktop lands from 1.06 scale + drop, firm spring, panel 60 ms later — planted, not floaty |
| Blur to unblur | Focus arriving: blur 18→0 px, scale 0.985→1, 280 ms. **Transition only** — resting surfaces are solid + sharp, no liquid glass |
| Notification | Slides from right edge, spring overshoot, stack pushes down; dismiss flicks with gesture velocity |
| Window open/close | Open 0.92→1 OutBack 320 ms; close →0.94 InCubic 220 ms; interruptible |
| Workspace | Shared-element slide, wallpaper parallax 0.85 |
| App launch | Icon morphs into window (shared element), radius 18→24 |
| Lock/unlock | Lock sheet springs up with swipe velocity; desktop already stamped beneath |
| Setup steps | Card slides+fades, sidebar indicator springs between steps |

## Implemented (2026-12-12, Alyshia: "I like it. Implement it")

All eight presets are wired, not just rendered:

- **KWin effect** (`flarium-motion`, one scripted effect): boot stamp
  (desktop 1.06→1 + drop, panel +60 ms, once), focus unblur compositor
  half (0.985→1, 280 ms on activation), notification slide from right
  (+420 px OutBack, flick out InCubic; popups fade-settle, stock
  `fadingpopups` disabled in skel kwinrc so nothing fights it), window
  open/close springs, workspace shared-element slide with 0.85 desktop
  parallax + direction, app-launch icon morph (Size+Translation from
  `iconGeometry` when present, else open spring), lock sheet spring-in
  and unlock desktop re-stamp. Interruptible: grabs/close cancel.
- **Setup window** (`flarium-setup.qml`): true blur-to-unblur entrance
  (MultiEffect 18px→0, 280 ms, layer off at rest) + boot stamp scale.
- **Installer** (`flarium-installer.qml`): sidebar indicator springs
  between steps, card slides ±64 px by direction with spring + fade,
  wizard content boot-stamps in.
- **Mobile lock** (`LockScreen.qml` override): sheet springs in
  1.04→1 + 48 px rise; opacity behavior is a spring.
- **Notifications config**: skel `plasmanotifyrc` pins popups
  bottom-right so the slide-from-right preset reads correctly.
- Presets file ships in the image beside the spring
  (`/usr/local/share/flarium/motion/`) and in the `flarium-kde-motion`
  AirCake package (OpenFiddles/Flairium-KDE).

Honest gaps: KWin scripted effects cannot animate blur radius, so
window-focus unblur is scale/opacity in the compositor and true blur
only on QML surfaces; resting surfaces stay solid/sharp either way.
App-launch morph needs taskbar icon geometry (present with a panel;
absent → open spring). None of this is boot-tested on real
Wayland/DRM yet — chroot Xvfb proof only.
