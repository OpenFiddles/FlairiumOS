#!/usr/bin/env python3
"""flarium-installer-essentials: the Windows-style essentials logic.

Implements Alyshia's approved installer plan (docs/installer.md) as
testable logic + dry-run plans: hardware check, accessibility hooks,
language/keyboard, friendly license, install type (keep-files /
alongside / clean), partitioning plan (EFI + system + recovery),
BitLocker detection + warning, encryption ask + recovery key,
boot-order ask, verified copy manifest, drivers step (.aird via
flarium-aird), restart handoff, user, desktop profiles, app
checklist, runtimes, full privacy toggles, update check,
import-from-Windows detection, welcome.

Honest limits: real disk partitioning/boot are NOT executed here;
plans are generated and config steps apply to a target root directory
(file target / chroot). Bare-metal install and boot are untested.
Stdlib only.
"""
import argparse, hashlib, json, os, secrets, string, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import importlib.util
_spec = importlib.util.spec_from_file_location(
    "flarium_aird", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "flarium-aird.py"))
aird = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(aird)

MIN_RAM_MIB, MIN_DISK_MIB = 2048, 16384
LICENSE_TEXT = ("FlairiumOS is free and open. The code always stays public; "
                "a service may be paid, the software never is. "
                "Use it, change it, share it. — OpenFiddles")
PRIVACY_TOGGLES = [
    ("location", "Let apps use your location"),
    ("crash_reports", "Send crash reports so bugs get fixed"),
    ("update_checks", "Check for updates automatically"),
    ("usage_stats", "Share anonymous usage statistics"),
    ("app_suggestions", "Suggest apps you might like"),
    ("online_accounts", "Connect online accounts (mail, calendar, files)"),
]
DESKTOPS = [
    {"id": "full", "name": "Full (Plasma)", "size_mib": 1600},
    {"id": "light", "name": "Light (Xfce)", "size_mib": 450},
    {"id": "minimal", "name": "Minimal (text)", "size_mib": 0},
    {"id": "mobile", "name": "Mobile (Plasma Mobile)", "size_mib": 1300},
]
RUNTIMES = [
    {"id": "airpacket", "name": "AirPacket (.airp)", "locked": True, "maturity": "native"},
    {"id": "android", "name": "Android apps (ART)", "locked": False, "maturity": "in progress"},
    {"id": "windows", "name": "Windows apps (Wine/Proton)", "locked": False,
     "maturity": "works, some apps slow"},
    {"id": "macos", "name": "macOS apps (Darling)", "locked": False, "maturity": "experimental"},
]
ACCESSIBILITY = ["narrator", "magnification", "high_contrast", "large_text"]

def hardware_check(ram_mib, disk_mib, uefi, secure_boot):
    problems, warnings = [], []
    if ram_mib < MIN_RAM_MIB: problems.append(f"RAM {ram_mib} MiB < {MIN_RAM_MIB} MiB minimum")
    if disk_mib < MIN_DISK_MIB: problems.append(f"Disk {disk_mib} MiB < {MIN_DISK_MIB} MiB minimum")
    if not uefi: warnings.append("Legacy BIOS boot: Flybuc BIOS path, untested on hardware")
    if secure_boot: warnings.append("Secure Boot on: signed bootloader required")
    return {"ok": not problems, "problems": problems, "warnings": warnings,
            "accessibility_available_on_screen_one": ACCESSIBILITY}

def detect_bitlocker(image_path):
    """BitLocker volumes carry the -FVE-FS- signature at offset 3."""
    try:
        with open(image_path, "rb") as fh:
            head = fh.read(512)
    except OSError:
        return False
    return b"-FVE-FS-" in head

def partition_plan(install_type, disk_mib, existing_mib=0, bitlocker=False):
    if install_type not in ("keep-files", "alongside", "clean"):
        raise ValueError(f"unknown install type {install_type!r}")
    warnings = []
    if bitlocker:
        warnings.append("BitLocker detected: suspend BitLocker in Windows before "
                        "resizing, or the Windows install may stop booting.")
    esp, recovery = 512, 2048
    if install_type == "alongside":
        free = disk_mib - existing_mib
        if free < MIN_DISK_MIB:
            raise ValueError("not enough free space alongside existing system")
        system = free - esp - recovery
        parts = [{"role": "existing", "size_mib": existing_mib, "action": "shrink/keep"},
                 {"role": "efi", "size_mib": esp, "fs": "fat32"},
                 {"role": "system", "size_mib": system, "fs": "ext4"},
                 {"role": "recovery", "size_mib": recovery, "fs": "ext4"}]
    else:
        system = disk_mib - esp - recovery
        parts = [{"role": "efi", "size_mib": esp, "fs": "fat32"},
                 {"role": "system", "size_mib": system, "fs": "ext4"},
                 {"role": "recovery", "size_mib": recovery, "fs": "ext4"}]
        if install_type == "keep-files":
            warnings.append("Keep-my-files: user files preserved, system replaced.")
    return {"install_type": install_type, "partitions": parts, "warnings": warnings,
            "executed": False, "note": "plan only; real partitioning untested on hardware"}

def recovery_key():
    alphabet = string.ascii_uppercase + string.digits
    groups = ["".join(secrets.choice(alphabet) for _ in range(5)) for _ in range(5)]
    return "-".join(groups)

def encryption_step(choice):
    """Alyshia's decision: ask during setup, no pushed default."""
    if choice not in ("on", "off", None):
        raise ValueError("encryption choice must be on/off/None(ask)")
    if choice is None:
        return {"ask": True, "prompt": "Protect this computer if it is lost?",
                "detail": "Encryption locks the disk behind a startup password."}
    return {"ask": False, "enabled": choice == "on",
            "recovery_key": recovery_key() if choice == "on" else None}

def boot_order_step(install_type, choice=None):
    if install_type != "alongside":
        return {"ask": False, "first": "flairiumos"}
    if choice is None:
        return {"ask": True, "prompt": "Which system starts when you turn the computer on?",
                "options": ["flairiumos", "existing"]}
    if choice not in ("flairiumos", "existing"):
        raise ValueError("boot order choice must be flairiumos/existing")
    return {"ask": False, "first": choice}

def copy_manifest(payloads):
    """Verified-copy plan: every payload chunk hash-checked before use."""
    out = []
    for p in payloads:
        data = p["data"] if isinstance(p.get("data"), bytes) else None
        out.append({"name": p["name"], "size": p.get("size", len(data) if data else 0),
                    "sha256": hashlib.sha256(data).hexdigest() if data else p.get("sha256"),
                    "verify_before_install": True})
    return out

def detect_windows_import(mount):
    """Find importable user data on a mounted Windows partition."""
    found = {}
    users = os.path.join(mount, "Users")
    if os.path.isdir(users):
        for user in sorted(os.listdir(users)):
            home = os.path.join(users, user)
            items = [d for d in ("Documents", "Pictures", "Desktop", "Downloads")
                     if os.path.isdir(os.path.join(home, d))]
            bookmarks = os.path.join(home, "AppData", "Local", "Google", "Chrome",
                                     "User Data", "Default", "Bookmarks")
            if os.path.exists(bookmarks): items.append("Chrome bookmarks")
            if items: found[user] = items
    return found

def apply_config(root, choices):
    """Write setup choices into target root (file target / chroot).
    Passwords are never written; user creation is recorded for the
    engine's chpasswd step."""
    conf_dir = os.path.join(root, "etc", "flarium")
    os.makedirs(conf_dir, exist_ok=True)
    privacy = {k: bool(choices.get("privacy", {}).get(k, False))
               for k, _label in PRIVACY_TOGGLES}
    conf = {
        "language": choices.get("language", "en_US"),
        "keyboard": choices.get("keyboard", "us"),
        "license_accepted": bool(choices.get("license_accepted")),
        "accessibility": [a for a in choices.get("accessibility", [])
                          if a in ACCESSIBILITY],
        "desktop": choices.get("desktop", "light"),
        "apps": choices.get("apps", []),
        "runtimes": {r["id"]: True if r["locked"] else
                     bool(choices.get("runtimes", {}).get(r["id"], False))
                     for r in RUNTIMES},
        "privacy": privacy,
        "update_check": choices.get("update_check", "skipped-offline"),
        "username": choices.get("username"),
        "display_name": choices.get("display_name"),
        "empty_password_warning_shown": bool(choices.get("empty_password")),
        "welcome_tour": True,
    }
    with open(os.path.join(conf_dir, "setup.conf"), "w") as fh:
        json.dump(conf, fh, indent=2)
    return conf

def drivers_step(packages_dir, sysfs="/sys", selected=None):
    """Available .aird matched to hardware; selection defaults to
    recommended matches, user can deselect any."""
    rows = aird.catalog(packages_dir, aird.detect(sysfs))
    for r in rows:
        r["selected"] = (r["name"] in selected) if selected is not None \
            else r["recommended"]
    return rows

def full_plan(choices, packages_dir=None, sysfs="/sys"):
    plan = {
        "hardware": hardware_check(choices["ram_mib"], choices["disk_mib"],
                                   choices.get("uefi", True),
                                   choices.get("secure_boot", False)),
        "license": LICENSE_TEXT,
        "partitions": partition_plan(choices["install_type"], choices["disk_mib"],
                                     choices.get("existing_mib", 0),
                                     choices.get("bitlocker", False)),
        "encryption": encryption_step(choices.get("encryption")),
        "boot_order": boot_order_step(choices["install_type"],
                                      choices.get("boot_order")),
        "desktops": DESKTOPS, "runtimes": RUNTIMES,
        "privacy_toggles": PRIVACY_TOGGLES,
        "restart_handoff": "setup continues on the installed disk after restart",
        "proven": "logic + dry-run plan; real disk install/boot untested",
    }
    if packages_dir:
        plan["drivers"] = drivers_step(packages_dir, sysfs,
                                       choices.get("drivers_selected"))
    return plan

def main(argv=None):
    ap = argparse.ArgumentParser(prog="flarium-installer-essentials")
    ap.add_argument("--choices", required=True, help="JSON file of choices")
    ap.add_argument("--packages", help="folder of .aird driver packages")
    ap.add_argument("--sysfs", default="/sys")
    ap.add_argument("--apply-root", help="also write setup.conf into this root")
    a = ap.parse_args(argv)
    with open(a.choices) as fh: choices = json.load(fh)
    plan = full_plan(choices, a.packages, a.sysfs)
    if a.apply_root:
        plan["applied_config"] = apply_config(a.apply_root, choices)
    print(json.dumps(plan, indent=2))
    return 0

if __name__ == "__main__":
    sys.exit(main())
