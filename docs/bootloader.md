# Flybuc — bootloader and boot chain

**Flybuc** is the name of FlairiumOS's bootloader (Alyshia, 2026-12-12:
"make GRUB our own, name Flybuc"). Today Flybuc is our name, theme,
menu, EFI path (`\EFI\FLYBUC\FLYBUC.EFI`, with `BOOTX64.EFI` kept as
the removable-media fallback) and configuration layer over **GNU GRUB**.
The boot screen says so on its face: "Flybuc bootloader — based on GNU
GRUB (GPLv3)", plus an "About Flybuc" menu entry and a licence/source
notice shipped on every image at `/boot/flybuc/README.txt`.

## Flybuc and the GPL (non-negotiable)

GRUB is GPLv3. Making it "our own" means forking and branding it the
free-software way, never relicensing it:

- Flybuc binaries stay **GPLv3**; GRUB copyright notices stay intact.
- Every image ships the licence/source notice (`/boot/flybuc/README.txt`)
  naming the GRUB version used and where its source lives.
- When we fork GRUB source (below), the fork is public
  (`OpenFiddles/Flybuc`), patches are ours under GPLv3, and each release
  publishes corresponding source next to the binaries.
- "Flybuc" is our name for our build; we do not claim the GRUB name or
  imply GNU/FSF endorsement.

## Flybuc fork plan

1. **Now (shipped):** theme + menu + `FLYBUC.EFI` path + About entry +
   on-image GPL notice, built with `grub-mkimage` in
   `scripts/disk-image.sh`. No GRUB source changes yet.
2. **Fork:** `OpenFiddles/Flybuc` = GRUB 2.12 source (the version the
   image build uses), Ember/Flybuc patches on top: version string
   (`Flybuc 0.1 (based on GNU GRUB 2.12)`), default theme baked in,
   only the modules FlairiumOS needs, touch-friendly menu sizing.
   Built in GitHub Actions (cached, never-cancel, like EmberKen),
   releases publish binaries **and** corresponding source.
3. **Signing:** shim + MOK-signed Flybuc (see Secure Boot below).
4. **Later, only if it earns it:** our own Rust UEFI bootloader could
   still replace the GRUB base — it would keep the Flybuc name. Until
   it boots on Alyshia's hardware, Flybuc-on-GRUB is the bootloader.

Design direction (Alyshia, 2026-12-12): **OpenFiddles colours** — baby
sky blue (`#a9ddf5`) balanced with fiery orange (`#f2762e`, softened from
the old harsh `#e8622c` and kept as an accent, never a text background),
on deep-sky ink (`#0f2b3d`), with soft peach (`#ffb27a`) and cream
(`#fff7ed`). Clean flat shapes. **No liquid glass**, no translucency, no
gradients. Contrast: baby sky on ink 10.0:1 (selection bar, ink text),
cream on ink 13.8:1 (menu text), fiery orange on ink 5.2:1 (progress bar
and disc only). This supersedes both the 2026-12-11 liquid-glass direction
and the first solid-Ember orange; the overnight prototype and any
`flarium-glass` Plymouth work are not the direction.

## What customizing GRUB does for us now

Honest answer: today it changes **what the user sees and chooses**, not how
the kernel boots. Concretely, Flybuc-on-GRUB gives us:

- **Identity at power-on** — Flybuc name, OpenFiddles sky/ember theme,
  cursive wordmark and gem-E icons instead of a stock GRUB screen, so the
  machine reads as FlairiumOS from the first second.
- **Our menu, our choices** — Start, the one-boot desktop-profile submenu
  (Full/Light/Minimal/Mobile via `flarium.profile=`), safe mode, and
  About Flybuc, with an 8s timeout. No fallback kernel entry, because
  EmberKen is the only kernel.
- **Our EFI path** — `\EFI\FLYBUC\FLYBUC.EFI` (plus the `BOOTX64.EFI`
  removable fallback), so firmware boot entries say Flybuc, and a future
  fork/signing story has a stable place to land.
- **A safe failure mode** — if theme/font/background go missing, GRUB
  falls back to its text menu and still boots; theming can never brick a
  boot.
- **The fork on-ramp** — theme, menu and config are already ours and
  GPL-clean, so forking GRUB source later (version string, baked theme,
  trimmed modules, signing) is branding a base we already ship, not a
  rewrite.

What it does **not** do yet: no GRUB source changes, no Secure Boot
signing, no touch, no faster boot. Those are the fork/signing/Rust steps
in the plan above.

## The chain today

```
firmware (UEFI or BIOS)
  -> Flybuc (EFI/FLYBUC/FLYBUC.EFI + BOOTX64.EFI fallback on the ESP,
       or core.img in the BIOS boot partition; based on GNU GRUB)
       early config finds root by LABEL=flarium, reads /boot/grub/grub.cfg
       themed gfxmenu: wallpaper background, flat icons, baby-sky
       selection bar, fiery-orange timeout bar (8s)
  -> kernel (/boot/vmlinuz-ember, EmberKen — the only kernel; Alpine's
       linux-lts is dropped, see docs/custom-kernel.md)
  -> initramfs (/boot/flarium-initramfs.gz, busybox + storage/display modules)
  -> Plymouth splash (theme `flarium`: wallpaper, wordmark, quiet pulse)
  -> flarium-session (profile from setup.conf, or flarium.profile= for
       one boot from the GRUB profile submenu)
  -> Full Plasma / Light Xfce / Minimal TUI / Mobile Plasma Mobile
```

No fallback kernel: Alyshia dropped the Alpine kernel (2026-12-12), so
default, profile submenu and safe mode all boot EmberKen. Safe mode
(`flarium.safe=1`, same kernel) stops at a root shell — that is the
recovery path. The image build fails loudly if the pinned EmberKen
release (EMBERKEN_VERSION) does not exist; it never falls back.

Theme pieces:

- `rootfs-disk/grub-theme/theme.txt` — layout, colours, progress bar.
- `scripts/grub-theme-assets.py` — generates flat solid icons
  (`icons/<class>.png`, matched by `--class` on each entry) and the
  selection/progress pixmap slices at image-build time. No binary blobs in
  the repo, no translucency anywhere.
- `scripts/boot-theme.py` — renders the background from the wallpaper SVG,
  the same render Plymouth uses, so menu, splash and desktop cannot drift.
- Plymouth theme in `rootfs-kde/plymouth-themes/flarium/`, installed by
  `scripts/plymouth-theme.sh` into both QEMU and disk images.

If the font, theme or background is missing, GRUB keeps its text menu and
still boots. A pretty menu must never be a boot dependency.

## Secure Boot plan

GRUB is currently unsigned, so Secure Boot usually needs disabling.
Plan, in order:

1. Ship Fedora-style `shim` + signed GRUB, or sign our GRUB with a Flarium
   MOK (Machine Owner Key) and walk the user through MOK enrollment on
   first boot — one firmware screen, documented with pictures.
2. Sign the EmberKen kernel with the same key; lockdown mode
   only after module signing is proven not to break WiFi/GPU modules.
3. Keep an unsigned fallback image for hardware that refuses enrollment.

Key custody: private key never in the repo; CI signing via GitHub Actions
secrets once the image workflow is the release path.

## Custom bootloader options (future)

- **Limine** — small, pretty, easy config, BIOS+UEFI, protocol support.
  Lowest-effort upgrade if GRUB theming limits bite.
- **systemd-boot** — UEFI only, dead simple, no theming to speak of.
  Fine for a Mobile-only image, wrong for the flagship menu.
- **Rust Flybuc** — a future own Rust UEFI bootloader keeping the Flybuc name: OpenFiddles sky/ember menu,
  touch support for Mobile, profile picker as big flat tiles, kernel +
  initramfs loading, fallback entry baked in. The long-term Flarium way;
  GRUB stays until it boots on Alyshia's hardware. Rust UEFI (`uefi` crate)
  makes this realistic as a small project, not a research project.

## Mobile / touch

GRUB has no touch. Mobile boot today: timeout boots the default, volume
keys navigate on some firmware. The touch menu arrives with Rust Flybuc / the Flybuc fork
(or Limine on devices where it supports the panel). Until then Mobile
images should set a short timeout and a sane default profile so no menu
interaction is required at all.
