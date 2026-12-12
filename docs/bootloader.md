# Bootloader and boot chain

Design direction (Alyshia, 2026-12-12): **solid Ember** — dark ink
(`#140d0b`), ember orange (`#e8622c`), horizon (`#ffa15c`), clean flat
shapes. **No liquid glass**, no translucency, no gradients. This supersedes
the 2026-12-11 liquid-glass direction; the overnight prototype and any
`flarium-glass` Plymouth work are not the direction.

## The chain today

```
firmware (UEFI or BIOS)
  -> GRUB (BOOTX64.EFI on the ESP, or core.img in the BIOS boot partition)
       early config finds root by LABEL=flarium, reads /boot/grub/grub.cfg
       themed gfxmenu: wallpaper background, flat icons, solid ember
       selection bar, horizon timeout bar (8s)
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
- **`flarium-boot`** — our own Rust UEFI bootloader: solid Ember menu,
  touch support for Mobile, profile picker as big flat tiles, kernel +
  initramfs loading, fallback entry baked in. The long-term Flarium way;
  GRUB stays until it boots on Alyshia's hardware. Rust UEFI (`uefi` crate)
  makes this realistic as a small project, not a research project.

## Mobile / touch

GRUB has no touch. Mobile boot today: timeout boots the default, volume
keys navigate on some firmware. The touch menu arrives with `flarium-boot`
(or Limine on devices where it supports the panel). Until then Mobile
images should set a short timeout and a sane default profile so no menu
interaction is required at all.
