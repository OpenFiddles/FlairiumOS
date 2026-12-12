# FlariumOS Ember — motion language

Overnight run 2, 2026-12-12. One motion language across the whole
journey: **GRUB → Plymouth boot → (encryption prompt) → login → setup →
desktop**, and back down for shutdown/reboot. Liquid glass surfaces,
Ember identity, no UI slop: animation is there to explain where things
came from and where they went — never decoration for its own sake.

Identity anchors (existing, from the Plymouth theme + wallpaper):
ink `#140d0b`, ground `#24140f`/`#3a1c12`, ember `#e8622c`,
horizon `#ffa15c`, soft grey `#b9a49a`. The wordmark sits at 58% of
screen height in the current `flarium.script`; this spec builds on that.

## Principles

1. **Continuity over cuts.** The same Ember disc, wordmark position and
   ink background carry through every stage, so boot feels like one
   scene settling, not five programs flashing. If an element exists in
   both stages, it moves/morphs; it never teleports or re-fades from
   nothing.
2. **Purposeful, then still.** Motion answers "what changed?" (a card
   arrived, progress advanced, the system is ready). Idle screens are
   still except the one slow boot pulse. No looping decoration on
   setup/desktop.
3. **Fast in, gentle out.** Entrances are quick and decelerate into
   place; exits are quicker. Nothing bounces on a system surface —
   overshoot reads as toy-like and fights the liquid-glass calm. (One
   exception: none. Keep it that way.)
4. **Never block on animation.** Input is accepted the moment a screen
   is logically ready; animations are interruptible and skippable by
   the next action. Boot never waits for a splash to "finish" — if the
   system is ready early, the splash hands off early.
5. **Honest progress.** Progress motion reflects real work (Plymouth
   progress, installer phases). No fake percentages, no spinner that
   spins identically whether working or hung — a stalled stage changes
   its message ("Still working on…") instead of spinning harder.
6. **Reduced motion is a first-class mode**, not a degraded one (below).

## Tokens (the whole vocabulary — use these, invent no others)

| Token | Duration | Easing | Used for |
|---|---|---|---|
| `motion.instant` | 0–80 ms | linear | state flips that must feel immediate (toggle, checkbox, keypress echo) |
| `motion.quick` | 160 ms | ease-out cubic `cubic-bezier(0.2, 0, 0, 1)` | hover/press feedback, small fades, tooltip |
| `motion.standard` | 280 ms | ease-out cubic | card/screen enter, dialog, panel pin change |
| `motion.exit` | 200 ms | ease-in cubic `cubic-bezier(0.4, 0, 1, 1)` | card/screen leave (always faster than its entrance) |
| `motion.shared` | 420 ms | ease-in-out `cubic-bezier(0.4, 0, 0.2, 1)` | shared-element morphs: disc/wordmark between stages, avatar → login, setup card → desktop |
| `motion.pulse` | 2400 ms cycle | sine in-out | the single boot pulse (ember disc glow/opacity), and nothing else |
| `motion.progress` | continuous | linear, smoothed | progress bars: value eases toward the real value over 300 ms, never backwards |

Stagger: lists/cards cascade at 40 ms intervals, max 6 items staggered
(the rest arrive together) — a long list must not take a second to exist.
Distance: entering cards travel ≤24 px (setup) / ≤2% of screen height
(boot stages); large travel reads as slop and causes motion sickness.
Scale: entrances from 0.98 → 1.0 maximum; no zooming through the user.
Opacity: crossfades only between stages sharing the ink background, so
a fade never flashes through black or white.

## Continuity rules (stage by stage)

**Anchor geometry (all stages, both orientations):** disc centre at
(50% width, 42% height), wordmark centred at 58% height (matches the
current Plymouth script), background ink `#140d0b` before any image
loads — the first frame is already Ember, never black/white flash.
Portrait 720×1280 and landscape 1280×720 use the same relative anchors
(cover-crop the wallpaper, disc stays round — as the theme already does).

1. **GRUB → Plymouth.** GRUB theme and Plymouth share the wallpaper
   render and ink background, so the handoff is a crossfade of text
   only: menu text fades (`motion.exit`), disc/wordmark already in
   place. No mode-set flash if avoidable (`gfxpayload=keep`); if the
   firmware forces one, it lands on ink, not black-with-cursor.
2. **Plymouth boot.** Disc breathes on `motion.pulse` (glow/opacity
   ±8%, no size change — a growing/shrinking logo reads as a loading
   spinner in disguise). "Starting FlariumOS" strapline static.
   Progress: a thin ember line under the wordmark fills with
   `motion.progress` from real Plymouth progress; on very fast boots
   it may never appear — that's fine, principle 4.
3. **Encryption prompt (LUKS).** The boot scene does not change: a
   liquid-glass card rises (`motion.standard`, ≤24 px) under the
   wordmark with the passphrase field. Wrong passphrase: card shakes
   *once*, 6 px, 240 ms, then still — plus plain text "That passphrase
   didn't unlock the disk. Try again." (motion never carries the
   message alone). Success: card sinks/fades, pulse resumes.
4. **Plymouth → login.** Disc + wordmark morph (`motion.shared`) from
   anchor position to the login card's header; wallpaper is the same
   image, already on screen — the desktop/login background must not
   reload or re-fade. This is the flicker-free handoff: same
   framebuffer content, compositor takes over the scene.
5. **Login → desktop.** Avatar/name morph into the panel user area if
   present (`motion.shared`); desktop cards/widgets cascade in
   (`motion.standard`, 40 ms stagger); panel slides from its edge
   280 ms. First boot only: setup card instead of desktop (below).
6. **Setup / installer.** Liquid-glass card centred on the Ember
   wallpaper; screen changes are a shared-element slide: outgoing card
   content exits left/right 24 px + fade (`motion.exit`), incoming
   enters from the opposite side (`motion.standard`) — direction tells
   you whether you went forward or back. Progress dots animate width
   (`motion.quick`), not colour alone. The disc stays as a small static
   header mark; it does not pulse here (the system is waiting for the
   user, not working).
7. **Desktop.** Plasma effects tuned to the tokens: window open/close
   `motion.standard`/`motion.exit` with 0.98 scale, minimise morphs to
   the panel icon, workspace switch slides with the wallpaper parallax
   capped at 2%. Liquid-glass blur radius animates only on
   open/close, never continuously (GPU cost + slop).
8. **Shutdown / reboot.** The boot scene in reverse, honestly: desktop
   cards fade (`motion.exit`), disc/wordmark return to anchor
   (`motion.shared`), strapline "Shutting down" / "Restarting", pulse
   slows and dims to ink over the final 600 ms. If shutdown stalls on a
   service, the strapline names it after 5 s ("Waiting for …") —
   principle 5. Reboot keeps the ink background through firmware where
   possible so the loop feels continuous.

## Reduced motion

- Respected from three sources, any one enables it: setup accessibility
  toggle (screen B1), KDE setting (`AnimationDurationFactor=0` /
  "reduce animations"), kernel cmdline `flarium.motion=reduced` for
  Plymouth/login before a user exists. Recorded as `MOTION=reduced` in
  `/etc/flarium/setup.conf` so every stage agrees.
- In reduced mode: all travel/scale/stagger → crossfade ≤120 ms or
  instant; pulse → static disc at mid-glow; progress line still fills
  (information, not decoration) but without smoothing lag; shake →
  text + border change only. Nothing becomes unusable or unexplained —
  every motion-carried meaning already has a text/static equivalent
  (principle: motion never carries the message alone).

## What NOT to animate

- **Text being read:** no animated body text, no typewriter effects,
  no moving warnings. Warnings arrive still and stay still.
- **The passphrase/password fields** beyond the single wrong-passphrase
  shake: no per-keystroke effects, no strength-meter bounce (width
  change only, `motion.quick`).
- **Anything during disk operations** that implies progress not made:
  installer phase card is static except real phase changes; no
  shimmering skeletons over partition diagrams.
- **Backgrounds on setup/desktop:** no animated wallpaper, no drifting
  gradients, no parallax on scroll. The Ember wallpaper is a still
  picture; its calm is the identity.
- **Blur/glass continuously:** liquid glass is a material, not an
  effect loop. No pulsing translucency, no animated highlights.
- **Errors as entertainment:** no bouncing icons, no confetti on
  install success (a calm check + "Done" is the celebration), no
  mascot. Ember is warm, not wacky, on system surfaces.
- **Boot logo size/rotation:** the disc never spins, flips or grows.
  It is a sun, not a spinner.

## Verification (when implemented)

Frame-capture each handoff (GRUB→Plymouth→login→setup→desktop,
shutdown) in QEMU/chroot preview; check: no black/white flash frame,
disc/wordmark within 1% of anchor at every stage, durations within
±20% of tokens, reduced-motion pass with zero travel, 720×1280 and
1280×720 both. A handoff with a flash frame is a bug, filed as such.
