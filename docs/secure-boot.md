# Secure Boot — FlairiumOS / Flybuc

How FlairiumOS boots with UEFI Secure Boot **on**, what is implemented,
and the two ways to get there. Short version: firmware trusts Microsoft's
UEFI CA → a Microsoft-signed **shim** trusts our **MOK** (Machine Owner
Key) → shim loads MOK-signed **Flybuc/GRUB** → GRUB (in lockdown) loads
the MOK-signed **EmberKen kernel**. The unsigned image stays as the
fallback for hardware that refuses enrollment.

```
firmware db (Microsoft UEFI CA, factory)
  -> shimx64.efi        signed by Microsoft, embedded vendor cert
       -> MokManager (mmx64.efi)   first boot: enroll our MOK cert
       -> grubx64.efi / FLYBUC.EFI signed with our MOK  (Flybuc)
            -> vmlinuz-ember       signed with our MOK  (EmberKen)
                 -> modules        kernel module signing (phase 2)
```

ESP layout of a signed image (unsigned image is unchanged):

```
/EFI/BOOT/BOOTX64.EFI     shim (removable-media path firmware finds)
/EFI/BOOT/grubx64.efi     Flybuc/GRUB, MOK-signed (shim loads this name)
/EFI/BOOT/mmx64.efi       MokManager (shim runs this for enrollment)
/EFI/FLYBUC/FLYBUC.EFI    same signed Flybuc, our own path
/EFI/FLYBUC/flarium-mok.cer  our public MOK cert (DER), for enrollment
```

## The two options

### A. Own MOK, self-signed (implemented, usable now)

We generate our own keypair (`scripts/secure-boot-make-key.sh`), sign
Flybuc + EmberKen with it in CI (`scripts/secure-boot-sign.sh`, key from
Actions secrets, never in the repo), and ship a Microsoft-signed shim
(interim: a distro shim, e.g. Ubuntu `shim-signed` / Fedora `shim-x64`;
its embedded vendor cert is theirs, but shim also trusts keys the machine
owner enrolls — that is exactly what MOK is for).

Cost: **one enrollment step per machine**. First boot with Secure Boot
on, shim cannot verify Flybuc yet, so it opens MokManager: *Enroll key
from disk* → pick `flarium-mok.cer` on the ESP → confirm → reboot.
After that every signed FlairiumOS image boots with no prompts. On an
installed system the same enrollment can be queued from Linux:
`flarium-secureboot enroll` (wraps `mokutil --import`, asks for a
one-time password, reboot into MokManager to confirm).

This is the honest near-term path: no review queue, works on any
machine whose owner can touch firmware settings, and the key is ours.

### B. Distro shim review (the long-term, zero-prompt path)

Submit our own shim build (with **our** vendor cert embedded) to the
shim-review process (github.com/rhboot/shim-review); if accepted,
Microsoft signs it with the UEFI CA. Then Flybuc signed with our vendor
key boots on factory firmware with **no enrollment step at all** — the
Fedora/Ubuntu experience.

Requirements that process will hold us to, so build toward them now:
a secure boot chain end-to-end (signed GRUB in lockdown mode, signed
kernel, module signing / lockdown so unsigned code can't load), a
revocation story (shim SBAT + dbx updates), reproducible shim builds,
and an organization/contact that answers security mail. This is a
months-scale, reputation-based gate — right for FlairiumOS 1.0, not a
blocker for shipping signed images today via option A.

Not recommended: replacing the firmware PK/KEK/db with our own keys
("custom mode"). It works on some boards, breaks dual-boot Windows and
option ROMs, and one bad db update bricks boot. MOK exists so we never
have to.

## What is implemented

- `scripts/secure-boot-make-key.sh [dir]` — generates the MOK keypair
  (RSA-2048, 10-year self-signed cert, PEM + DER). Refuses to overwrite.
  Private key is gitignored (`*.key`, `*mok*.pem`); it belongs in a
  password manager / Actions secret, never in git.
- `scripts/secure-boot-sign.sh KEY CERT_PEM FILE...` — `sbsign` each EFI
  binary / kernel in place (via temp file), then `sbverify` against the
  cert. Fails loud if sbsigntool is missing.
- `scripts/disk-image.sh` — when `FLARIUM_SB_SHIM`, `FLARIUM_SB_MM`,
  `FLARIUM_SB_KEY`, `FLARIUM_SB_CERT` are set, the image is built
  signed: kernel signed in the stage, Flybuc signed, shim at
  BOOTX64.EFI, `grubx64.efi` + `mmx64.efi` + `flarium-mok.cer` on the
  ESP. **Unset (default) = today's unsigned image, byte-for-byte the
  fallback.** Partial config fails the build instead of half-signing.
- `scripts/make-iso.sh` — carries `grubx64.efi`/`mmx64.efi`/cert into
  the ISO tree when the ESP has them, so the plain .iso keeps the chain.
- CI (`.github/workflows/build-image.yml`) — optional signing step:
  if the `FLARIUM_MOK_KEY_B64` / `FLARIUM_MOK_CERT_B64` secrets exist,
  they are decoded into the runner temp dir (mode 600, paths only in
  env) and the distro shim/mm are installed; otherwise the build is
  unsigned and says so. No keys in the repo, ever.
- `flarium-secureboot` on the installed system: `status` (Secure Boot
  state via mokutil / efivars), `enroll` (queue MOK enrollment),
  `verify` (sbverify Flybuc + kernel if tools present).

## Signing the kernel and modules

- Kernel: `vmlinuz-ember` is a PE/EFI binary, signed with the same MOK
  via sbsign. GRUB's shim lockdown then refuses an unsigned/tampered
  kernel. Note the initramfs is **not** signed by this — full chain
  needs either GRUB initrd verification or a UKI (Unified Kernel Image:
  kernel+initrd+cmdline in one signed PE). UKI is the phase-2 move.
- Modules: EmberKen should build with `CONFIG_MODULE_SIG=y` +
  `CONFIG_MODULE_SIG_FORCE` only after the signing key is wired into
  the EmberKen Actions build (key as secret there too, public cert
  trusted via the kernel keyring / MOK). Until then, do **not** enable
  kernel lockdown `confidentiality` — it would break unsigned WiFi/GPU
  modules. Order: sign modules in EmberKen CI → test → force → lockdown.

## Key custody

- One MOK keypair per release line; private key only in: Alyshia's
  password manager + GitHub Actions secrets (`FLARIUM_MOK_KEY_B64`,
  `FLARIUM_MOK_CERT_B64`) on the mirror repo. Rotate by generating a
  new key, shipping both certs for one release, then dropping the old.
- If the key leaks: revoke via MokManager (`mokutil --delete`), ship a
  new key, and (option B) push an SBAT/dbx revocation. A leaked MOK
  only affects machines that enrolled it — another reason MOK beats
  replacing firmware db.

## User walkthrough (option A, first boot)

1. Write the signed .iso to USB, boot it with Secure Boot **on**.
2. Shim shows "Verification failed" / MokManager opens: choose
   **Enroll key from disk** → the FlairiumOS stick → `EFI/FLYBUC/
   flarium-mok.cer` → **Continue** → **Yes** → reboot.
3. Flybuc menu appears; boot normally. Done forever for this key.
4. No MokManager / enrollment refused: use the unsigned image and
   disable Secure Boot, or legacy BIOS boot — the fallback always ships.
