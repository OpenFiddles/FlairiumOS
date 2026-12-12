# Flarium Motion — animation engine

Goal (Alyshia, 2026-12-12): Apple-quality animation — spring physics,
interruptible, 120Hz-ready, gesture-linked, blur-free solid, shared-element
transitions. No liquid glass, ever.

## Where it lives

- **KWin effect** `rootfs-kde/kwin-effects/flarium-motion/` — window
  open/close on Wayland (and X11). KWin scripted effects take a
  `QEasingCurve`, so the spring is `OutBack` (overshoot = underdamped spring
  settle) opening, `InCubic` closing, 320/220 ms via `animationTime()`
  (honours `AnimationDurationFactor`). Interruptible: a grab or a close
  cancels an in-flight open instantly. **No blur/contrast roles are forced**
  — stock Scale forces `WindowForceBlurRole`; Flarium Motion deliberately
  doesn't. Solid surfaces only.
- **QML spring** `rootfs-kde/motion/FlariumSpring.qml` — true
  `SpringAnimation` (spring 3.2, damping 0.32) for shell/setup/mobile:
  retarget mid-flight and it continues from current position + velocity.
  Gesture-linked surfaces (drawer, shade, home pill) bind the spring target
  to finger position, then release to the nearest resting state with the
  gesture's velocity.
- **Defaults** `rootfs-kde/skel/.config/kwinrc`: `flarium-motionEnabled=true`,
  stock `scaleEnabled=false`, `blurEnabled=false`, `contrastEnabled=false`,
  compositing on, `AnimationDurationFactor=1`.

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

Defined in `rootfs-kde/motion/FlariumMotionPresets.qml`; proof video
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
