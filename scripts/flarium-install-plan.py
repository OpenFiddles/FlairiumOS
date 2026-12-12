#!/usr/bin/env python3
"""FlariumOS install *planner* — dry-run only, by construction.

Takes installer choices (JSON file and/or CLI args) and emits a validated
install PLAN as JSON plus a human summary: partition table, the exact
command sequence that WOULD run, files that WOULD be written, warnings.

Safety contract (hard):
  * This program NEVER executes an install command. There is no execute
    path: no subprocess, no os.system, no shell. Commands are data
    (argv lists) in the plan, for a future privileged installer helper
    to review and run after explicit user confirmation.
  * --dry-run is the default and the only mode. --execute is refused.
  * A passphrase VALUE is never accepted, only the boolean fact that
    one was set in the UI (`passphrase_set`). Secrets stay out of plans,
    logs and JSON.

Design choices (see INSTALLER-FLOW.md for the full spec):
  * GPT + 512 MiB FAT32 ESP at /boot/efi (EF00). 512 MiB leaves room for
    GRUB + fallback EFI binaries + future firmware-update capsules;
    256 MiB is the manual-mode floor.
  * Root is ext4, plain or inside LUKS2. ext4 over btrfs for Ember:
    Alpine mkinitfs/tooling maturity, trivial swapfile support (btrfs
    swapfiles have restrictions), predictable fsck/recovery story, and
    no snapshot tooling exists yet to justify btrfs subvolumes. Revisit
    when rollback/snapshots land (gap analysis P2).
  * Swap is a swapfile on root, not a partition: resizable, keeps
    alongside/manual layouts simple, one less partition to get wrong.
    Trade-off, stated in the plan: no hibernation-to-swapfile in v1.
  * fstab by UUID (placeholders here; real UUIDs only exist after mkfs,
    filled in by the installer via blkid at run time).
  * Bootloader: GRUB x86_64-efi + an efibootmgr entry labelled
    "FlariumOS", matching the existing themed-GRUB boot design.
"""
import argparse
import json
import re
import shlex
import sys

SCHEMA_VERSION = 1
MIN_DISK_GIB = 16
MIN_ALONGSIDE_GIB = 16        # each side of an alongside install
ESP_MIB = 512
ESP_MIN_MANUAL_MIB = 256
ALIGN_MIB = 1                 # GPT partitions start at 1 MiB
GPT_TAIL_MIB = 1              # backup GPT at end of disk
PROFILES = {
    # profile -> aircake package (None = already in the base/KDE image)
    "full": None,             # Plasma, in the image
    "light": "desktop-xfce",
    "minimal": "desktop-tui",
    "mobile": "desktop-mobile",
}
MODES = ("erase", "alongside", "manual")
RESERVED_USERNAMES = {"root", "daemon", "bin", "sys", "nobody", "flarium-setup"}

HOSTNAME_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
USERNAME_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
DEVICE_RE = re.compile(r"^/dev/[a-zA-Z0-9/_-]+$")
TIMEZONE_RE = re.compile(r"^(UTC|[A-Za-z_]+(/[A-Za-z_+-]+)+)$")
LANGUAGE_RE = re.compile(r"^[a-z]{2,3}(_[A-Z]{2})?(\.UTF-8)?$")


class PlanError(ValueError):
    """A refusal: the choices are unsafe or invalid. Carries a stable code."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def gib_to_mib(gib):
    return int(round(float(gib) * 1024))


def partition_device(device, number):
    """sda -> sda1, nvme0n1 -> nvme0n1p1, mmcblk0 -> mmcblk0p1."""
    if re.search(r"\d$", device):
        return f"{device}p{number}"
    return f"{device}{number}"


def validate_inputs(inp):
    """Normalize + validate raw choices. Raises PlanError on any refusal."""
    out = {}
    out["disk_device"] = inp.get("disk_device", "/dev/sda")
    if not DEVICE_RE.match(str(out["disk_device"])):
        raise PlanError("bad_device", f"disk_device {out['disk_device']!r} is not a /dev path")
    out["disk_model"] = str(inp.get("disk_model", "unknown disk"))[:80]
    try:
        out["disk_size_gib"] = float(inp["disk_size_gib"])
    except (KeyError, TypeError, ValueError):
        raise PlanError("bad_disk_size", "disk_size_gib is required and must be a number")
    if out["disk_size_gib"] < MIN_DISK_GIB:
        raise PlanError(
            "disk_too_small",
            f"disk is {out['disk_size_gib']:g} GiB; FlariumOS needs at least "
            f"{MIN_DISK_GIB} GiB. Refusing to plan an install that cannot fit.")
    out["mode"] = inp.get("mode", "erase")
    if out["mode"] not in MODES:
        raise PlanError("bad_mode", f"mode must be one of {MODES}, got {out['mode']!r}")

    out["encryption"] = bool(inp.get("encryption", False))
    # Only the boolean is accepted. If a caller passes an actual passphrase
    # value, refuse loudly rather than letting it leak into a plan/log.
    if "passphrase" in inp or "password" in inp:
        raise PlanError("secret_in_plan",
                        "passphrase/password values are never accepted here; "
                        "pass passphrase_set=true instead")
    out["passphrase_set"] = bool(inp.get("passphrase_set", False))
    if out["encryption"] and not out["passphrase_set"]:
        raise PlanError("encryption_without_passphrase",
                        "encryption is on but no passphrase was set; refusing "
                        "(an encrypted disk nobody can unlock is data loss)")

    out["hostname"] = str(inp.get("hostname", "flarium")).lower()
    if not HOSTNAME_RE.match(out["hostname"]):
        raise PlanError("bad_hostname",
                        f"hostname {out['hostname']!r} is not a valid DNS label "
                        "(lowercase letters/digits/hyphens, no leading/trailing hyphen)")
    out["username"] = str(inp.get("username", "flarium"))
    if not USERNAME_RE.match(out["username"]) or out["username"] in RESERVED_USERNAMES:
        raise PlanError("bad_username",
                        f"username {out['username']!r} is invalid or reserved "
                        "(start lowercase/underscore, then lowercase/digits/_/-)")
    out["profile"] = inp.get("profile", "full")
    if out["profile"] not in PROFILES:
        raise PlanError("bad_profile", f"profile must be one of {tuple(PROFILES)}")
    out["timezone"] = str(inp.get("timezone", "UTC"))
    if not TIMEZONE_RE.match(out["timezone"]):
        raise PlanError("bad_timezone", f"timezone {out['timezone']!r} is not Area/City or UTC")
    out["language"] = str(inp.get("language", "en_US"))
    if not LANGUAGE_RE.match(out["language"]):
        raise PlanError("bad_language", f"language {out['language']!r} is not like en_US")
    out["keyboard"] = str(inp.get("keyboard", "us"))
    if not re.match(r"^[a-z0-9_-]+$", out["keyboard"]):
        raise PlanError("bad_keyboard", f"keyboard {out['keyboard']!r} is invalid")
    out["reuse_esp"] = bool(inp.get("reuse_esp", out["mode"] == "alongside"))
    out["alongside_size_gib"] = inp.get("alongside_size_gib")
    out["manual_partitions"] = inp.get("manual_partitions") or []
    return out


def swapfile_mib(disk_mib):
    """2 GiB normally, 4 GiB on roomy disks. Capped so small installs fit."""
    return 4096 if disk_mib >= 64 * 1024 else 2048


def build_partitions(inp):
    """Return (partitions, warnings). Sizes/offsets in MiB, GPT, 1MiB align."""
    disk_mib = gib_to_mib(inp["disk_size_gib"])
    dev = inp["disk_device"]
    warnings = []
    parts = []

    def part(number, role, start, size, fstype, mount, label):
        return {"number": number, "device": partition_device(dev, number),
                "role": role, "start_mib": start, "size_mib": size,
                "end_mib": start + size, "filesystem": fstype,
                "mountpoint": mount, "label": label}

    if inp["mode"] == "erase":
        warnings.append("ERASE: every partition and all data on "
                        f"{dev} ({inp['disk_model']}) will be destroyed.")
        esp = part(1, "esp", ALIGN_MIB, ESP_MIB, "fat32", "/boot/efi", "FLARIUM_ESP")
        root_start = ALIGN_MIB + ESP_MIB
        root_size = disk_mib - root_start - GPT_TAIL_MIB
        root = part(2, "root", root_start, root_size,
                    "luks2+ext4" if inp["encryption"] else "ext4", "/", "flarium-root")
        parts = [esp, root]

    elif inp["mode"] == "alongside":
        if inp["alongside_size_gib"] is None:
            raise PlanError("alongside_size_missing",
                            "alongside mode needs alongside_size_gib "
                            "(GiB given to FlariumOS)")
        alloc = gib_to_mib(inp["alongside_size_gib"])
        existing = disk_mib - alloc
        if alloc < MIN_ALONGSIDE_GIB * 1024:
            raise PlanError("alongside_too_small",
                            f"alongside allocation {alloc // 1024} GiB leaves "
                            f"FlariumOS under {MIN_ALONGSIDE_GIB} GiB; refusing")
        if existing < MIN_ALONGSIDE_GIB * 1024:
            raise PlanError("alongside_starves_existing",
                            f"alongside allocation leaves the existing system "
                            f"{existing // 1024} GiB (under {MIN_ALONGSIDE_GIB} GiB); refusing")
        warnings.append("ALONGSIDE: the existing system's partition must be "
                        "shrunk first (installer verifies free space and a "
                        "clean filesystem; it never shrinks a dirty NTFS). "
                        "Back up first — shrinking is the risky step.")
        start = existing  # FlariumOS lives in the freed tail of the disk
        number = 3  # 1/2 assumed to belong to the existing system; verified live
        if inp["reuse_esp"]:
            warnings.append("Reusing the existing ESP for /boot/efi; GRUB is "
                            "installed beside the existing bootloader, which "
                            "is left untouched.")
            parts.append({"number": None, "device": "<existing-esp>",
                          "role": "esp", "start_mib": None, "size_mib": None,
                          "end_mib": None, "filesystem": "fat32 (existing, not formatted)",
                          "mountpoint": "/boot/efi", "label": None})
        else:
            parts.append(part(number, "esp", start, ESP_MIB, "fat32",
                              "/boot/efi", "FLARIUM_ESP"))
            number += 1
            start += ESP_MIB
            alloc -= ESP_MIB
        parts.append(part(number, "root", start, alloc - GPT_TAIL_MIB,
                          "luks2+ext4" if inp["encryption"] else "ext4",
                          "/", "flarium-root"))

    else:  # manual
        spec = inp["manual_partitions"]
        roles = [p.get("role") for p in spec]
        if "esp" not in roles or "root" not in roles:
            raise PlanError("manual_incomplete",
                            "manual plan must include an ESP (role=esp) and a "
                            "root (role=root) partition; refusing")
        warnings.append("MANUAL: partitions are used exactly as specified; "
                        "only partitions marked format=true are formatted.")
        start = ALIGN_MIB
        for i, p in enumerate(spec, start=1):
            size = gib_to_mib(p.get("size_gib", 0))
            if size <= 0:
                raise PlanError("manual_bad_size", f"manual partition {i} has no size_gib")
            if p["role"] == "esp" and size < ESP_MIN_MANUAL_MIB:
                raise PlanError("manual_esp_too_small",
                                f"manual ESP is {size} MiB; minimum {ESP_MIN_MANUAL_MIB} MiB")
            if p["role"] == "esp" and size < ESP_MIB:
                warnings.append(f"Manual ESP is {size} MiB (recommended {ESP_MIB} MiB).")
            if p["role"] == "root" and size < MIN_DISK_GIB * 1024 - ESP_MIB:
                warnings.append("Manual root is small; profile packages may not fit.")
            fs = p.get("filesystem") or ("fat32" if p["role"] == "esp" else "ext4")
            if p["role"] == "root" and inp["encryption"]:
                fs = "luks2+ext4"
            mount = p.get("mountpoint") or {"esp": "/boot/efi", "root": "/",
                                            "home": "/home"}.get(p["role"])
            entry = part(i, p["role"], start, size, fs, mount,
                         p.get("label") or f"flarium-{p['role']}")
            entry["format"] = bool(p.get("format", True))
            parts.append(entry)
            start += size
        if start > disk_mib - GPT_TAIL_MIB:
            raise PlanError("manual_overflow",
                            "manual partitions exceed the disk size; refusing")
    return parts, warnings


def cmd(phase, argv, description, destructive=False):
    return {"phase": phase, "argv": argv, "description": description,
            "destructive": destructive}


def build_commands(inp, parts):
    """The exact sequence a future installer WOULD run. Data only."""
    dev = inp["disk_device"]
    esp = next(p for p in parts if p["role"] == "esp")
    root = next(p for p in parts if p["role"] == "root")
    cmds = [cmd("preflight", ["lsblk", "-o", "NAME,SIZE,MODEL,TYPE,MOUNTPOINTS", dev],
                "Verify the target disk identity/size against the plan; abort on mismatch"),
            cmd("preflight", ["test", "-d", "/sys/firmware/efi"],
                "Require UEFI boot for the x86_64-efi GRUB target; BIOS path is separate")]

    if inp["mode"] == "erase":
        cmds.append(cmd("partition", ["sgdisk", "--zap-all", dev],
                        "Destroy existing partition tables", destructive=True))
        cmds.append(cmd("partition",
                        ["sgdisk", f"--new=1:{esp['start_mib']}MiB:+{esp['size_mib']}MiB",
                         "--typecode=1:EF00", "--change-name=1:FLARIUM_ESP",
                         f"--new=2:{root['start_mib']}MiB:0",
                         "--typecode=2:8300", "--change-name=2:flarium-root", dev],
                        "Create GPT: ESP + root", destructive=True))
    elif inp["mode"] == "alongside":
        cmds.append(cmd("partition", ["sgdisk", "--verify", dev],
                        "Verify GPT and that the planned free space really exists"))
        new = [p for p in parts if p["number"] is not None]
        args = ["sgdisk"]
        for p in new:
            args += [f"--new={p['number']}:{p['start_mib']}MiB:+{p['size_mib']}MiB",
                     f"--typecode={p['number']}:{'EF00' if p['role'] == 'esp' else '8300'}",
                     f"--change-name={p['number']}:{p['label']}"]
        args.append(dev)
        cmds.append(cmd("partition", args,
                        "Create FlariumOS partition(s) in freed space only; "
                        "existing partitions are never renumbered or moved",
                        destructive=True))
    else:
        cmds.append(cmd("partition", ["sgdisk", "--verify", dev],
                        "Manual mode: verify the user's partition table as-is; "
                        "the planner does not create manual partitions"))

    if not (inp["mode"] == "alongside" and inp["reuse_esp"]):
        if inp["mode"] != "manual" or esp.get("format", True):
            cmds.append(cmd("format", ["mkfs.fat", "-F", "32", "-n", "FLARIUM_ESP",
                                       esp["device"]],
                            "Format ESP as FAT32", destructive=True))
    if inp["encryption"]:
        cmds += [
            cmd("format", ["cryptsetup", "luksFormat", "--type", "luks2",
                           "--cipher", "aes-xts-plain64", "--key-size", "512",
                           "--hash", "sha256", root["device"]],
                "LUKS2-format root (passphrase read interactively by the "
                "installer; never in argv, plan or log)", destructive=True),
            cmd("format", ["cryptsetup", "open", root["device"], "flarium-root"],
                "Open the LUKS2 container as /dev/mapper/flarium-root"),
            cmd("format", ["mkfs.ext4", "-L", "flarium-root", "/dev/mapper/flarium-root"],
                "ext4 inside LUKS2", destructive=True),
        ]
        root_dev = "/dev/mapper/flarium-root"
    else:
        if inp["mode"] != "manual" or root.get("format", True):
            cmds.append(cmd("format", ["mkfs.ext4", "-L", "flarium-root", root["device"]],
                            "Format root as ext4", destructive=True))
        root_dev = root["device"]
    for p in parts:
        if p["role"] not in ("esp", "root") and p.get("format"):
            cmds.append(cmd("format", [f"mkfs.{p['filesystem']}", p["device"]],
                            f"Format manual {p['role']} partition", destructive=True))

    swap_mib = swapfile_mib(gib_to_mib(inp["disk_size_gib"]))
    cmds += [
        cmd("mount", ["mount", root_dev, "/mnt/flarium-target"], "Mount new root"),
        cmd("mount", ["mkdir", "-p", "/mnt/flarium-target/boot/efi"], "ESP mountpoint"),
        cmd("mount", ["mount", esp["device"], "/mnt/flarium-target/boot/efi"],
            "Mount ESP at /boot/efi"),
        cmd("install", ["rsync", "-aHAX", "--numeric-ids",
                        "/run/flarium/live-rootfs/", "/mnt/flarium-target/"],
            "Copy the live rootfs to the target (offline-first: no network needed)"),
        cmd("install", ["fallocate", "-l", f"{swap_mib}MiB",
                        "/mnt/flarium-target/swapfile"], "Create swapfile on root"),
        cmd("install", ["chmod", "600", "/mnt/flarium-target/swapfile"],
            "Swapfile must be root-only"),
        cmd("install", ["mkswap", "/mnt/flarium-target/swapfile"], "Initialise swapfile"),
    ]
    if inp["encryption"]:
        cmds.append(cmd("config",
                        ["sh", "-c", "echo 'flarium-root UUID=<LUKS-UUID> none luks' "
                                     "> /mnt/flarium-target/etc/crypttab"],
                        "crypttab entry (UUID filled from blkid at install time)"))
    cmds += [
        cmd("config", ["sh", "-c", "blkid -o export " + root["device"] +
                       " > /run/flarium/uuids.env"],
            "Read real UUIDs after mkfs; fstab/crypttab placeholders are filled from these"),
        cmd("config", ["install", "-m", "0644", "/run/flarium/fstab",
                       "/mnt/flarium-target/etc/fstab"],
            "Install /etc/fstab (by UUID, see files_to_write)"),
        cmd("config", ["sh", "-c", f"echo {inp['hostname']} > "
                                   "/mnt/flarium-target/etc/hostname"], "Set hostname"),
        cmd("config", ["ln", "-sf", f"/usr/share/zoneinfo/{inp['timezone']}",
                       "/mnt/flarium-target/etc/localtime"], "Set timezone symlink"),
        cmd("config", ["sh", "-c", f"echo {inp['timezone']} > "
                                   "/mnt/flarium-target/etc/timezone"], "Record timezone name"),
        cmd("config", ["chroot", "/mnt/flarium-target", "adduser", "-D",
                       inp["username"]],
            "Create the user (password set via chpasswd stdin, never argv)"),
        cmd("config", ["sh", "-c",
                       "for g in wheel audio video input tty; do "
                       f"chroot /mnt/flarium-target addgroup {inp['username']} $g; done"],
            "Add user to wheel/audio/video/input/tty (BusyBox addgroup, one at a time)"),
        cmd("config", ["chroot", "/mnt/flarium-target", "passwd", "-l", "root"],
            "Root stays locked by default (wheel + doas/sudo policy)"),
    ]
    if inp["encryption"]:
        cmds.append(cmd("initramfs",
                        ["chroot", "/mnt/flarium-target", "mkinitfs",
                         "-F", "base keymap kms cryptsetup"],
                        "Rebuild initramfs WITH the cryptsetup hook, or the "
                        "encrypted root cannot be unlocked at boot (Plymouth "
                        "asks the passphrase)"))
    else:
        cmds.append(cmd("initramfs", ["chroot", "/mnt/flarium-target", "mkinitfs"],
                        "Rebuild initramfs for the installed root"))
    cmds += [
        cmd("bootloader",
            ["grub-install", "--target=x86_64-efi",
             "--efi-directory=/mnt/flarium-target/boot/efi",
             "--boot-directory=/mnt/flarium-target/boot",
             "--bootloader-id=FlariumOS", "--recheck"],
            "Install GRUB for UEFI (creates EFI/FlariumOS/grubx64.efi)"),
        cmd("bootloader",
            ["efibootmgr", "--create", "--disk", dev,
             "--part", str(esp["number"] or 1), "--label", "FlariumOS",
             "--loader", "\\EFI\\FlariumOS\\grubx64.efi"],
            "Register UEFI boot entry labelled 'FlariumOS' (existing entries kept)"),
        cmd("bootloader", ["chroot", "/mnt/flarium-target", "grub-mkconfig",
                           "-o", "/boot/grub/grub.cfg"],
            "Generate grub.cfg (themed menu; os-prober finds other systems)"),
    ]
    pkg = PROFILES[inp["profile"]]
    if pkg:
        cmds.append(cmd("profile", ["chroot", "/mnt/flarium-target",
                                    "aircake", "install", "--yes", pkg],
                        f"Install {inp['profile']} profile package {pkg} via aircake"))
    cmds += [
        cmd("finish", ["sync"], "Flush writes before unmount"),
        cmd("finish", ["umount", "-R", "/mnt/flarium-target"], "Unmount target"),
    ]
    if inp["encryption"]:
        cmds.append(cmd("finish", ["cryptsetup", "close", "flarium-root"],
                        "Close the LUKS2 container"))
    return cmds


def build_plan(raw):
    inp = validate_inputs(raw)
    parts, warnings = build_partitions(inp)
    if inp["encryption"]:
        warnings.append("ENCRYPTION: forgetting the passphrase means the data "
                        "is unrecoverable. There is no backdoor and no reset.")
    swap_mib = swapfile_mib(gib_to_mib(inp["disk_size_gib"]))
    root = next(p for p in parts if p["role"] == "root")
    esp = next(p for p in parts if p["role"] == "esp")
    fstab = [
        "UUID=<ROOT-UUID>  /          ext4  defaults,noatime  0 1",
        "UUID=<ESP-UUID>   /boot/efi  vfat  umask=0077        0 2",
        "/swapfile         none       swap  defaults          0 0",
    ]
    files = {
        "/etc/fstab": "\n".join(fstab),
        "/etc/hostname": inp["hostname"],
        "/etc/hosts": f"127.0.0.1 localhost\n127.0.1.1 {inp['hostname']}",
        "/etc/localtime": f"symlink -> /usr/share/zoneinfo/{inp['timezone']}",
        "/etc/timezone": inp["timezone"],
        "/etc/locale.conf": f"LANG={inp['language']}.UTF-8" if "." not in inp["language"]
                            else f"LANG={inp['language']}",
        "/etc/flarium/setup.conf": (
            f"DESKTOP_PROFILE={inp['profile']}\nHOSTNAME={inp['hostname']}\n"
            f"USERNAME={inp['username']}\nTIMEZONE={inp['timezone']}\n"
            f"LANGUAGE={inp['language']}\nKEYBOARD={inp['keyboard']}\nDONE=0\n"
            "# DONE flips to 1 when first-boot setup finishes; installer "
            "pre-fills answers so setup only asks what install did not"),
    }
    if inp["encryption"]:
        files["/etc/crypttab"] = "flarium-root UUID=<LUKS-UUID> none luks"
    return {
        "schema_version": SCHEMA_VERSION,
        "dry_run": True,
        "executes": False,
        "inputs": {k: inp[k] for k in ("disk_device", "disk_model", "disk_size_gib",
                                       "mode", "encryption", "passphrase_set",
                                       "hostname", "username", "profile",
                                       "timezone", "language", "keyboard",
                                       "reuse_esp", "alongside_size_gib")},
        "disk": {"device": inp["disk_device"], "model": inp["disk_model"],
                 "size_gib": inp["disk_size_gib"], "table": "gpt"},
        "partitions": parts,
        "swap": {"type": "swapfile", "path": "/swapfile", "size_mib": swap_mib,
                 "note": "swapfile, not a partition: resizable, simpler layouts; "
                         "no hibernation in v1"},
        "encryption": {"enabled": inp["encryption"],
                       "type": "luks2" if inp["encryption"] else None,
                       "container": root["device"] if inp["encryption"] else None,
                       "mapper": "/dev/mapper/flarium-root" if inp["encryption"] else None,
                       "initramfs_hook": "cryptsetup" if inp["encryption"] else None,
                       "passphrase_in_plan": False},
        "boot": {"firmware": "uefi", "bootloader": "grub",
                 "grub_target": "x86_64-efi", "efi_entry_label": "FlariumOS",
                 "efi_loader": "\\EFI\\FlariumOS\\grubx64.efi",
                 "esp_mountpoint": "/boot/efi", "esp_device": esp["device"]},
        "system": {"hostname": inp["hostname"], "username": inp["username"],
                   "profile": inp["profile"],
                   "profile_package": PROFILES[inp["profile"]],
                   "timezone": inp["timezone"], "language": inp["language"],
                   "root_filesystem": "ext4",
                   "root_filesystem_justification":
                       "ext4 (inside LUKS2 when encrypted) over btrfs for Ember: "
                       "Alpine tooling maturity, simple swapfile, predictable "
                       "recovery; btrfs returns when snapshot/rollback tooling exists"},
        "commands": build_commands(inp, parts),
        "files_to_write": files,
        "warnings": warnings,
        "notes": [
            "PLAN ONLY: nothing in this document has been executed.",
            "UUID placeholders (<ROOT-UUID> etc.) are filled from blkid after "
            "mkfs at install time; fstab is by UUID, never by device name.",
            "Offline-first: the rootfs copy and profile install work with no "
            "network; updates/app picks happen after first boot.",
        ],
    }


def human_summary(plan):
    i, lines = plan["inputs"], []
    lines.append(f"FlariumOS install PLAN (dry-run, nothing executed)")
    lines.append(f"Disk: {i['disk_device']} ({i['disk_model']}, "
                 f"{i['disk_size_gib']:g} GiB)  mode={i['mode']}  "
                 f"encryption={'LUKS2' if i['encryption'] else 'off'}  "
                 f"profile={i['profile']}")
    lines.append(f"Host: {i['hostname']}  user: {i['username']}  "
                 f"tz: {i['timezone']}  lang: {i['language']}")
    lines.append("Partitions:")
    for p in plan["partitions"]:
        size = f"{p['size_mib']} MiB" if p["size_mib"] else "existing"
        lines.append(f"  {p['device']:<22} {p['role']:<5} {size:>12}  "
                     f"{p['filesystem']:<28} -> {p['mountpoint']}")
    lines.append(f"Swap: {plan['swap']['size_mib']} MiB swapfile at /swapfile")
    lines.append(f"Boot: GRUB x86_64-efi, UEFI entry 'FlariumOS'")
    for w in plan["warnings"]:
        lines.append(f"WARNING: {w}")
    lines.append(f"Commands that WOULD run ({len(plan['commands'])}):")
    for n, c in enumerate(plan["commands"], 1):
        mark = " [destructive]" if c["destructive"] else ""
        lines.append(f"  {n:2}. ({c['phase']}) {shlex.join(c['argv'])}{mark}")
    lines.append("This plan executed nothing. A real install requires the "
                 "installer helper plus explicit confirmation.")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--input", help="JSON file of installer choices")
    ap.add_argument("--disk-device", default=None)
    ap.add_argument("--disk-model", default=None)
    ap.add_argument("--disk-size-gib", type=float, default=None)
    ap.add_argument("--mode", choices=MODES, default=None)
    ap.add_argument("--alongside-size-gib", type=float, default=None)
    ap.add_argument("--encryption", action="store_true", default=None)
    ap.add_argument("--passphrase-set", action="store_true", default=None,
                    help="assert a passphrase was set in the UI (value never passed)")
    ap.add_argument("--reuse-esp", action="store_true", default=None)
    ap.add_argument("--hostname", default=None)
    ap.add_argument("--username", default=None)
    ap.add_argument("--profile", choices=tuple(PROFILES), default=None)
    ap.add_argument("--timezone", default=None)
    ap.add_argument("--language", default=None)
    ap.add_argument("--keyboard", default=None)
    ap.add_argument("--format", choices=("json", "summary", "both"), default="both")
    ap.add_argument("--dry-run", action="store_true", default=True,
                    help="the default and only mode")
    ap.add_argument("--execute", action="store_true",
                    help="refused: this planner has no execute path")
    args = ap.parse_args(argv)
    if args.execute:
        print("REFUSED: flarium-install-plan.py is plan-only and has no "
              "execute path. Nothing was run.", file=sys.stderr)
        return 2
    raw = {}
    if args.input:
        with open(args.input, encoding="utf-8") as fh:
            raw = json.load(fh)
    for key in ("disk_device", "disk_model", "disk_size_gib", "mode",
                "alongside_size_gib", "hostname", "username", "profile",
                "timezone", "language", "keyboard"):
        val = getattr(args, key)
        if val is not None:
            raw[key] = val
    for key in ("encryption", "passphrase_set", "reuse_esp"):
        if getattr(args, key):
            raw[key] = True
    try:
        plan = build_plan(raw)
    except PlanError as exc:
        print(json.dumps({"refused": True, "code": exc.code,
                          "message": exc.message}, indent=2))
        return 1
    if args.format in ("summary", "both"):
        print(human_summary(plan))
    if args.format == "both":
        print("\n--- plan JSON ---")
    if args.format in ("json", "both"):
        print(json.dumps(plan, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
