# Overnight run 2 — test report (2026-12-12)

Liquid-glass installer + first-boot prototype, Plymouth glass theme,
installer plan logic, animation language. Branch
`overnight/flairium-demolish` only; main untouched. Spent: $0 of $0.

| Item | How tested | Result | Evidence |
|---|---|---|---|
| Prototype logic (20 screens) | `node prototype/test-prototype.mjs` — DOM-stub click-through of the real inline script: branching, Wi-Fi gate, partitioning guards, encryption/hostname/account validation, summary accuracy, install progress, skip logic | **49 passed, 0 failed** | test file in repo; rerun any time |
| Prototype rendering | Real Firefox (KDE rootfs, headless) screenshots 1280×800 and 390×844, inspected visually | Renders clean, liquid glass, no overlap after phone badge fix | `prototype/shots/proto-desktop.png`, `proto-phone.png` |
| Prototype console errors / screen reader | No headless-browser console capture or SR in sandbox | **Untested** — manual checklist in `prototype/TESTING.md` | — |
| Installer plan logic | `python3 scripts/test-install-plan.py` (unittest): erase/alongside/manual math, encryption plan, every refusal guard, validation, no-execute structural checks | **22 passed, 0 failed** | `scripts/flarium-install-plan.py` is plan-only: no subprocess/os imports, `--execute` refused, passphrase values refused |
| Plymouth glass theme format | `.plymouth` keys vs stock script theme; every script API string-checked against shipped `script.so`; PNG assets decode RGBA | Pass | `rootfs-kde/plymouth-themes/flarium-glass/` |
| Plymouth previews | `scripts/plymouth-preview.py` (PIL) renders boot 0/35/70/100%, password, shutdown from the same assets/layout; frames inspected, 2 defects found + fixed (shadow edge, prompt collision) | Pass | `docs/overnight/preview/*.png` |
| Plymouth boot test | Rootfs ships only drm/frame-buffer renderers, no X11 renderer → cannot run under plymouthd in Xvfb chroot | **Not boot-tested** — needs QEMU image boot or bare metal; commands in `plymouth.md` | — |
| Repo checks | `bash scripts/ci-check.sh` | **Blocked at step 1**: shellcheck not installed in sandbox and `set -e` aborts (pre-existing gap). Steps run manually: `bash -n` all shell files ok, `py_compile` new Python ok | — |
| Regression | No existing files changed except `prototype/setup-screen.html` (upgraded); aircake/desktop untouched, so no chroot regression run needed | N/A by construction | `git diff --stat` |

## Waiting on Alyshia (one action each)

1. Encryption default on laptops: on or off? (`installer-flow.md`)
2. Alongside install: should FlariumOS take first boot order, or keep the
   existing system's? (`installer-flow.md`)
3. Privacy toggles: stats / location / auto security updates — keep set?
4. First-boot app-pick bundles: which apps headline? (`installer-flow.md`)
5. Plymouth: approve glass look from previews, then QEMU/bare-metal boot
   test before it replaces the current theme on main.
6. Prototype: click through `prototype/setup-screen.html` — does the flow
   feel right? Anything slop, say so and it gets redone or cut.
