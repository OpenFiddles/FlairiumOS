# FlairiumOS Ember installer + first-boot prototype — testing

`setup-screen.html` is one self-contained file: no external resources, no
network, system font stack. Open it in any browser (double-click / `file://`)
and click through. It is a prototype — the disks, Wi-Fi networks and install
progress are simulated, nothing touches a real disk.

## Flow covered (20 screens)

Installer: Try vs Install (+ live-session screen) → language & keyboard →
network/Wi-Fi (skippable) → disk selection (3 fake disks) → partitioning
(guided erase / alongside with size slider + disk bar / manual partition
table) → LUKS encryption toggle + passphrase → hostname → summary of exactly
what happens (partitions, GRUB + UEFI entry, what gets erased) with explicit
confirmation → installing progress (5 stages, cancel disabled with the reason
stated) → done/reboot.

First boot (continues after the reboot fade): welcome → timezone (skippable)
→ user account (name/username/password + confirm, auto-suggested username,
autologin toggle) → desktop profile (Full Plasma / Light Xfce / Minimal TUI /
Mobile) → preferences (accent swatches apply live, clock, wallpaper, night
light) → privacy toggles in plain words → app picks via aircake with running
download total → tour → finish summary of every choice → welcome screen.

## Automated tests (actually run, 2026-12-12)

No headless browser or jsdom exists in this sandbox and the budget is $0, so
the click-through test uses a small dependency-free DOM stub
(`test-prototype.mjs`) that parses the real HTML, executes the real inline
script in Node's `vm`, and drives it with simulated clicks/inputs.

```sh
# syntax-check the inline script
python3 -c "import re;open('/tmp/proto.js','w').write(re.search(r'<script>(.*)</script>',open('setup-screen.html').read(),re.S).group(1))"
node --check /tmp/proto.js        # OK

node test-prototype.mjs           # 49 passed, 0 failed, exit 0 (~8 s; the install animation runs for real)
```

Checklist the harness ran (all PASS):

- [x] Every `$("id")` referenced in JS exists in the HTML (only exception:
      `restartProto`, created dynamically on the final screen)
- [x] No external resources (`src`/`href` to http), no emoji in markup
- [x] 20 screens present; every button (static + JS-created) has an id,
      switch/wifi/swatch class, or accessibility hook — 0 uncovered
- [x] Try path → live-session screen → Back; Install path → language screen
- [x] Secured Wi-Fi blocks Continue without an 8+ character password
- [x] Alongside on an empty disk blocked with guidance
- [x] Alongside slider updates label + disk bar (100 GB on the 256 GB disk)
- [x] Manual layout: two roots blocked; EFI partition as root blocked
- [x] Encryption on: missing passphrase blocked, mismatched passphrases blocked
- [x] Invalid hostname blocked; `.local` preview updates live
- [x] Summary reflects disk / alongside size / LUKS / UEFI entry / hostname
- [x] Install blocked until the erase-confirmation box is ticked
- [x] Guided-erase summary states exactly what is erased; switching back to
      alongside rewrites the summary
- [x] Install progress runs through 5 stages to 100% → reboot screen
- [x] Restart fades to first-boot welcome; Skip bypasses timezone
- [x] Username auto-suggested from full name; invalid username blocked;
      mismatched passwords blocked
- [x] Profile pick (Light), accent swatch (Sky) applies CSS variables live
- [x] Privacy switch toggles; app checkbox updates aircake download total
      (3 apps/136 MB → 4 apps/191 MB)
- [x] Finish summary reflects profile, accent, account, privacy, apps;
      title uses first name; progress bar reaches 100%
- [x] Final welcome screen with working "run again" button
- [x] HTML tag balance clean (Python `html.parser`, no unclosed/stray tags)

## Manual checks still needed (not run — no browser in sandbox)

- [ ] Visual pass in a real browser: liquid-glass look, slide/fade easing,
      phone width (~390 px) and desktop width, `prefers-reduced-motion`
- [ ] Browser console clean during a full click-through
- [ ] Keyboard-only run (Tab order, focus ring, Enter-to-continue in text
      fields — implemented, focus moves to each screen heading)
- [ ] Screen-reader pass (roles/labels are in place; untested with a real SR)

## Known prototype limits

- Simulated data only: disks, Wi-Fi, install timing, app sizes.
- Language/keyboard picks don't actually relocalize the UI strings.
- Accent colour changes the prototype chrome; the real thing must theme
  Plymouth → login → desktop from one token set.
- Manual partitioning can't create/delete/resize partitions, only assign
  existing ones.
