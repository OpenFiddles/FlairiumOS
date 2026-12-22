#!/usr/bin/env python3
"""Tests for applying `flarium-settings text-size` and `cursor-size` for real.

Runs the real binary with a fake HOME. 125% must scale every kdeglobals font
entry by 1.25 and keep the family and field list; 100% must restore the
original numbers; 32 writes [Mouse] cursorSize=32 in kcminputrc; 24 writes
nothing and says default; junk stored values read unknown and are never
written; --dry-run changes no file; a failed write exits non-zero.
Binary checks run when cargo is available; without it they print SKIP.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = 0


def check(name, cond):
    global fails
    print(("ok  " if cond else "FAIL"), name)
    if not cond:
        fails += 1


def read_text(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return f.read()


def read_simple_ini(path, group, key):
    text = read_text(path)
    if text is None:
        return None
    section = ""
    for line in text.splitlines():
        t = line.strip()
        if t.startswith("[") and t.endswith("]"):
            section = t[1:-1]
        elif section == group and t.startswith(key + "="):
            return t.split("=", 1)[1].strip()
    return None


def stored(path):
    out = {}
    text = read_text(path)
    if text is None:
        return out
    for line in text.splitlines():
        if "=" in line:
            k, v = line.strip().split("=", 1)
            out[k] = v
    return out


cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-settings-apply-size:", "FAIL" if fails else "ok (skipped)")
    sys.exit(1 if fails else 0)

with tempfile.TemporaryDirectory() as tmp:
    target = os.path.join(tmp, "target")
    build_env = dict(os.environ, CARGO_TARGET_DIR=target)
    build = subprocess.run(
        [cargo, "build", "--offline", "--manifest-path",
         os.path.join(ROOT, "apps/flarium-settings/Cargo.toml")],
        capture_output=True, text=True, env=build_env)
    check("flarium-settings builds", build.returncode == 0)
    if build.returncode != 0:
        print(build.stderr[-2000:])
        sys.exit(1)
    binary = os.path.join(target, "debug", "flarium-settings")

    home = os.path.join(tmp, "home")
    os.makedirs(os.path.join(home, ".config"))
    kdeglobals = os.path.join(home, ".config", "kdeglobals")
    kcminputrc = os.path.join(home, ".config", "kcminputrc")
    settings = os.path.join(home, ".config", "flarium", "settings.conf")
    cleanbin = os.path.join(tmp, "cleanbin")
    os.makedirs(cleanbin)

    original_entries = {
        "font": "Noto Sans,10,-1,5,50,0,0,0,0,0",
        "smallFont": "Noto Sans,8,-1,5,50,0,0,0,0,0",
        "toolbarFont": "Noto Sans,9,-1,5,50,0,0,0,0,0",
        "menuFont": "Noto Sans,10,-1,5,50,0,0,0,0,0",
        "activeFont": "Noto Sans,10,-1,5,50,0,0,0,0,0",
        "fixed": "Hack,10,-1,5,50,0,0,0,0,0",
    }
    original_kdeglobals = "[General]\nColorScheme=Flarium\n" + "".join(
        f"{k}={v}\n" for k, v in original_entries.items())
    with open(kdeglobals, "w", encoding="utf-8") as f:
        f.write(original_kdeglobals)

    base_env = dict(os.environ, HOME=home)
    for key in ("FLARIUM_SETTINGS_FILE", "FLARIUM_SETUP_CONF", "FLARIUM_BUILD_FILE"):
        base_env.pop(key, None)
    base_env["PATH"] = cleanbin

    def run(*args, path=None, home_dir=None):
        env = dict(base_env)
        if home_dir is not None:
            env["HOME"] = home_dir
        if path is not None:
            env["PATH"] = path
        return subprocess.run([binary, *args], capture_output=True, text=True, env=env)

    # --dry-run says what it would write and changes no file at all.
    before = (read_text(kdeglobals), read_text(kcminputrc), read_text(settings))
    r = run("text-size", "125", "--dry-run")
    check("text-size --dry-run exits 0 and names file/keys",
          r.returncode == 0 and kdeglobals in r.stdout and "font" in r.stdout)
    r = run("cursor-size", "32", "--dry-run")
    check("cursor-size --dry-run exits 0 and names file/key",
          r.returncode == 0 and kcminputrc in r.stdout and "cursorSize" in r.stdout)
    after = (read_text(kdeglobals), read_text(kcminputrc), read_text(settings))
    check("--dry-run changes no file", before == after and after[1] is None
          and after[2] is None)

    # 125% scales every font entry by 1.25, keeps family and field list.
    r = run("text-size", "125", "--json")
    try:
        data = json.loads(r.stdout)
    except ValueError:
        data = {}
    check("text-size 125 --json applied to kdeglobals",
          r.returncode == 0 and data.get("text_size") == 125
          and data.get("applied") is True
          and data.get("restart_needed") is True
          and data.get("file") == kdeglobals)
    check("text-size 125 --json reports written entries",
          isinstance(data.get("written"), dict)
          and set(data["written"]) == set(original_entries))
    expected_125 = {
        "font": "12.5", "smallFont": "10", "toolbarFont": "11.25",
        "menuFont": "12.5", "activeFont": "12.5", "fixed": "12.5",
    }
    all_scaled = True
    families_kept = True
    rest_kept = True
    for entry, want_size in expected_125.items():
        got = read_simple_ini(kdeglobals, "General", entry)
        orig = original_entries[entry]
        if got is None:
            all_scaled = families_kept = rest_kept = False
            continue
        fields = got.split(",")
        orig_fields = orig.split(",")
        if len(fields) < 2 or fields[1] != want_size:
            all_scaled = False
        if fields[0] != orig_fields[0]:
            families_kept = False
        if fields[2:] != orig_fields[2:]:
            rest_kept = False
    check("125% scales every font entry by 1.25", all_scaled)
    check("125% keeps every font family", families_kept)
    check("125% keeps the rest of each field list", rest_kept)
    check("125% saves TEXT_SIZE and original sizes in TEXT_SIZE_BASE",
          stored(settings).get("TEXT_SIZE") == "125"
          and "TEXT_SIZE_BASE" in stored(settings))

    # 150% scales from the saved base (not compounded), and plain output says
    # the honest restart line.
    r = run("text-size", "150")
    check("text-size 150 plain says applied and restart Plasma",
          r.returncode == 0 and "150%" in r.stdout and "restart Plasma" in r.stdout)
    check("150% scales base 10 to 15",
          read_simple_ini(kdeglobals, "General", "font").split(",")[1] == "15")

    # 100% restores the original numbers exactly.
    r = run("text-size", "100")
    check("text-size 100 plain says applied and restart Plasma",
          r.returncode == 0 and "100%" in r.stdout and "restart Plasma" in r.stdout)
    restored = all(read_simple_ini(kdeglobals, "General", entry) == orig
                   for entry, orig in original_entries.items())
    check("100% restores the original font numbers and entries", restored)
    check("100% recorded in settings.conf", stored(settings).get("TEXT_SIZE") == "100")

    # 24 is the default: when no step was applied, writes nothing.
    r = run("cursor-size", "24")
    check("cursor-size 24 fresh default writes nothing and says default",
          r.returncode == 0 and "24px" in r.stdout and "default" in r.stdout
          and not os.path.exists(kcminputrc)
          and "CURSOR_SIZE" not in stored(settings))

    # 32 writes [Mouse] cursorSize=32 and verifies it.
    r = run("cursor-size", "32", "--json")
    try:
        data = json.loads(r.stdout)
    except ValueError:
        data = {}
    check("cursor-size 32 --json applied to kcminputrc",
          r.returncode == 0 and data.get("cursor_size") == 32
          and data.get("applied") is True
          and data.get("restart_needed") is True
          and data.get("file") == kcminputrc
          and data.get("written", {}).get("cursorSize") == "32")
    check("32 writes [Mouse] cursorSize=32",
          read_simple_ini(kcminputrc, "Mouse", "cursorSize") == "32"
          and stored(settings).get("CURSOR_SIZE") == "32")

    r = run("cursor-size", "48")
    check("cursor-size 48 plain says applied and restart Plasma",
          r.returncode == 0 and "48px" in r.stdout and "restart Plasma" in r.stdout
          and read_simple_ini(kcminputrc, "Mouse", "cursorSize") == "48")

    # Junk stored values read unknown/null and are never written or echoed.
    with open(settings, "w", encoding="utf-8") as f:
        f.write("TEXT_SIZE=9999-secret\nCURSOR_SIZE=9999-secret\n")
    kde_before = read_text(kdeglobals)
    input_before = read_text(kcminputrc)
    r = run("text-size", "--json")
    check("junk TEXT_SIZE reads null and is never echoed",
          r.returncode == 0 and json.loads(r.stdout) == {"text_size": None}
          and "secret" not in r.stdout)
    r = run("text-size")
    check("junk TEXT_SIZE plain reads unknown and is never echoed",
          r.returncode == 0 and "unknown" in r.stdout and "secret" not in r.stdout)
    r = run("cursor-size", "--json")
    check("junk CURSOR_SIZE reads null and is never echoed",
          r.returncode == 0 and json.loads(r.stdout) == {"cursor_size": None}
          and "secret" not in r.stdout)
    r = run("cursor-size")
    check("junk CURSOR_SIZE plain reads unknown and is never echoed",
          r.returncode == 0 and "unknown" in r.stdout and "secret" not in r.stdout)
    r = run("support-card", "--json")
    card = json.loads(r.stdout) if r.returncode == 0 else {}
    check("support card junk sizes read unknown",
          card.get("text-size") == "unknown" and card.get("cursor-size") == "unknown")
    check("junk stored values are never written to the desktop files",
          read_text(kdeglobals) == kde_before
          and read_text(kcminputrc) == input_before
          and "secret" not in (read_text(kdeglobals) or "")
          and "secret" not in (read_text(kcminputrc) or ""))

    # A write that does not land fails loudly, names the entry, and is not
    # recorded as applied. kwriteconfig6 exits 0 here but writes nothing.
    home2 = os.path.join(tmp, "home-fail")
    os.makedirs(os.path.join(home2, ".config"))
    kde2 = os.path.join(home2, ".config", "kdeglobals")
    kcminput2 = os.path.join(home2, ".config", "kcminputrc")
    settings2 = os.path.join(home2, ".config", "flarium", "settings.conf")
    with open(kde2, "w", encoding="utf-8") as f:
        f.write(original_kdeglobals)
    fakebin = os.path.join(tmp, "fakebin")
    os.makedirs(fakebin)
    fake = os.path.join(fakebin, "kwriteconfig6")
    with open(fake, "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(fake, 0o755)

    r = run("text-size", "125", path=fakebin, home_dir=home2)
    check("text-size failed write exits non-zero and names the entry",
          r.returncode != 0 and "font" in r.stderr and "did not change" in r.stderr)
    check("text-size failed write is not recorded as applied",
          stored(settings2).get("TEXT_SIZE") != "125"
          and read_text(kde2) == original_kdeglobals)

    r = run("cursor-size", "32", path=fakebin, home_dir=home2)
    check("cursor-size failed write exits non-zero and names the entry",
          r.returncode != 0 and "cursorSize" in r.stderr and "did not change" in r.stderr)
    check("cursor-size failed write is not recorded as applied",
          stored(settings2).get("CURSOR_SIZE") != "32"
          and not os.path.exists(kcminput2))

print("test-settings-apply-size:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
