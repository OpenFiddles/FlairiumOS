# Flarium Glass — Plymouth pretty startup

Next iteration of the Flarium splash: a liquid-glass panel floating over the
wallpaper, ember disc, eased progress, disk-unlock prompt, shutdown/reboot
variants. Replaces nothing yet — it sits beside the current `flarium` theme
(wallpaper + wordmark + pulse, never boot-tested) until it has been seen on a
real boot.

## Why the glass is PNGs, not script drawing

Plymouth's `script` plugin has **no drawing primitives** — only `Image`,
`Sprite`, and `Image.Text` (confirmed against the shipped
`usr/lib/plymouth/script.so` in the KDE rootfs, whose embedded script library
defines exactly `Image.Crop/Scale/Rotate/Tile/Text`, `Math.*`,
`Plymouth.Set*Function`, `Plymouth.GetMode`, `Window.*`). So the translucent
layered surfaces are baked PNGs with alpha, and the script positions, crops
and fades them:

| Asset | Size | What it is |
|---|---|---|
| `glass-panel.png` | 616×404 | 560×348 panel + 28px shadow padding: soft shadow, warm vertical glass gradient (lighter at top), 1px light border, brighter top-edge highlight |
| `ember-disc.png` | 76×76 | Radial ember `#e8622c` → hot core `#ffa658` |
| `halo.png` | 320×320 | Ember radial glow behind the disc (breathing) |
| `progress-track.png` / `progress-fill.png` | 320×6 | Translucent track; ember-gradient fill, **cropped** not scaled so the gradient/rounding never distort |
| `glass-entry.png` | 340×50 | Dark glass inset for the passphrase field |
| `bullet.png` | 16×16 | Ember passphrase bullet |
| `background.png` | optional | Wallpaper render (same flow as `scripts/plymouth-theme.sh`); shown cover-scaled at 50% behind the glass. Absent → ink gradient only |

`render_preview.py` generates the assets **and** the preview frames from the
same PNGs at the same layout, so previews cannot drift from the theme.
Layout is authored at 1280×720; the script scales by one unit
`u = min(screen_h/720, screen_w·0.88/560)` so the panel fits portrait
(720×1280) as well as landscape. Panel is screen-centered; disc center is at
panel top + 82u; wordmark under it; strapline; 320u progress bar 52u above
the panel's bottom edge; message line 26u below the panel.

## States

- **Boot** — "Starting FlariumOS", eased progress bar, message line
  (`SetDisplayMessageFunction`, e.g. fsck/service notices).
- **Disk unlock** — `SetDisplayPasswordFunction`: strapline and bar hide,
  prompt text + glass entry + ember bullets (recentered as you type) show in
  the same panel. `SetDisplayNormalFunction` restores boot state.
- **Shutdown / reboot / updates** — `Plymouth.GetMode()` picks the strapline:
  "Shutting down" / "Restarting" / "Updating FlariumOS". Same panel, same bar.
- **Quit** — `SetQuitFunction` settles everything to full opacity and clears
  the message, so the retained final frame is the clean composition.

## Timing / easing spec

Plymouth refresh is nominally 50 Hz; all durations assume that.

| Motion | Spec |
|---|---|
| Fade-in | 0.45 s (22 frames), ease-out cubic `1-(1-t)³`, panel/disc/wordmark/strapline/bar together |
| Halo + disc breathing | 2.4 s sine cycle; halo opacity 0.55–1.0, disc 0.94–1.0. Alive, not a spinner |
| Progress | Displayed value lerps toward reported: `shown += (target-shown)·0.07` per frame (~0.3 s time constant). Reported jumps never teleport; bar never moves backwards visibly |
| Password ↔ normal | Instant swap of strapline/bar vs prompt/entry (typing must feel zero-latency; no fade on bullets) |
| Quit | Settle to opacity 1, no fade-out (the next stage owns the transition) |

No motion moves anything's position — only opacity and bar width. That is
what makes the handoff below possible.

## Flicker-free handoff: Plymouth → SDDM → Plasma

Flicker comes from any stage changing background color, resolution, or logo
position. The chain must agree on all three:

1. **Background**: ink `#140d0b` everywhere — GRUB background, Plymouth
   `Window.SetBackgroundTopColor` (already ink, first frame), SDDM theme
   background, Plasma splash background. Never black, never white.
2. **Wallpaper**: same Flarium render in Plymouth (`background.png`), SDDM,
   and the desktop, cover-scaled the same way.
3. **Logo position**: panel is screen-centered and the disc center sits at
   screen center x, `screen_h/2 − 92u` y. The SDDM theme and Plasma splash
   should place the same disc+wordmark at the same spot (or omit the logo —
   but not move it).
4. **Retain splash**: quit Plymouth with `--retain-splash` so its final
   frame stays on screen until SDDM's first frame replaces it; SDDM should
   start only once it can draw. On Alpine/OpenRC this means the plymouth
   quit in the display-manager init script, not a separate earlier service.
5. **Same mode**: kernel `quiet splash`, Plymouth on the DRM/KMS renderer
   (the rootfs ships `drm.so` + `frame-buffer.so`), no console text between
   stages (`loglevel=3`, no `console=` chatter on the graphical VT).

Not yet done: the SDDM theme and Plasma splash do not exist in this form —
items 1–3 are the spec they must be built to. That is the remaining work for
a truly flicker-free chain; the Plymouth side is ready for it.

## Install / boot-test

```sh
# into a staged rootfs (adapt scripts/plymouth-theme.sh to copy this dir):
cp -a flarium-glass <rootfs>/usr/share/plymouth/themes/
python3 scripts/boot-theme.py --svg rootfs-kde/wallpapers/Flarium/contents/images/flarium-wallpaper.svg \
  --out <rootfs>/usr/share/plymouth/themes/flarium-glass/background.png --width 1920 --height 1080
# select it:
sed -i 's/^Theme=.*/Theme=flarium-glass/' <rootfs>/etc/plymouth/plymouthd.conf
# rebuild the initramfs so the theme is inside it (Alpine: mkinitfs with the
# plymouth feature — verify the feature exists in the image's mkinitfs.conf),
# then boot the disk image in QEMU and screenshot, or boot bare metal.
```

On a running system with a real VT (this takes over the display — do it on
hardware/QEMU console, not over SSH):

```sh
plymouthd --mode=boot --tty=/dev/tty1
plymouth show-splash
plymouth display-message --text="Starting display manager"
plymouth ask-for-password --prompt="Enter passphrase to unlock the disk"
plymouth quit --retain-splash
```

## Test report (honest)

**Validated here:**

- `.plymouth` file parses as INI with the keys Plymouth expects
  (`[Plymouth Theme] Name/Description/ModuleName=script`,
  `[script] ImageDir/ScriptFile`), matching the stock `script` theme's
  format in the rootfs.
- Every API the script calls (`Plymouth.GetMode`, `SetBootProgressFunction`,
  `SetDisplayPasswordFunction`, `SetDisplayNormalFunction`,
  `SetDisplayMessageFunction`, `SetHideMessageFunction`,
  `SetRefreshFunction`, `SetQuitFunction`, `Window.GetX/Y/Width/Height`,
  `Window.SetBackgroundTop/BottomColor`, `Math.Int/Sin/Pi`, `Image.Text`,
  `Image.Scale/Crop`, sprite `SetPosition/SetOpacity/SetImage/SetX/SetY/SetZ`)
  exists in the shipped `script.so` (string-checked) or the stock script
  theme. No JS-isms (`===`, `var/let/const`, arrow functions, `Math.floor`…);
  braces/parens balanced.
- All referenced PNGs exist (except optional `background.png`), decode as
  RGBA at the sizes above.
- Preview frames rendered at 1280×720 from the real assets and **inspected**:
  boot 0/35/70/100%, password (7 bullets), shutdown. Two defects found and
  fixed by looking: hard-edged panel shadow (blur was clipped to the shadow
  canvas) and password prompt colliding with the strapline (strapline now
  hides in password state, in preview and script). Final frames: clear
  hierarchy disc → wordmark → strapline → bar, aligned, no slop.
- The rootfs `plymouth` client runs via the musl loader
  (`ld-musl-x86_64.so.1 --library-path … plymouth --help` prints usage;
  `--version` is not an option and exits 1). Direct execution fails on the
  host (musl interpreter), as expected.

**NOT boot-tested, and why:**

- The theme has **never run under plymouthd**. The rootfs ships only `drm.so`
  and `frame-buffer.so` renderers — no X11 renderer — so it cannot run in the
  Xvfb chroot; it needs a DRM/fb device, i.e. a QEMU image boot or bare
  metal. That is the next test, and until then animation timing, font
  rendering ("Sans Bold" via label-pango; missing font → empty text image,
  panel/disc/bar still show), and the password flow are unverified on device.
- Preview text is DejaVu Sans; on device Plymouth uses the system Sans, so
  wordmark width will differ slightly (script centers by measured width, so
  alignment holds).
- Preview background is a stand-in gradient+glow, not the real wallpaper
  render; with `background.png` installed the glass will sit over the actual
  Flarium picture at 50% opacity — contrast should be re-checked then.
- Long password prompts will overflow the panel: `Image.Text` does not wrap.
  Keep prompts short ("Enter passphrase to unlock the disk" fits at 720p).
- Refresh-rate assumption (50 Hz) sets fade/pulse durations; if the DRM
  renderer refreshes differently, durations scale with it.
