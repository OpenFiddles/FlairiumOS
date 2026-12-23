#!/usr/bin/env python3
"""Tests for applying `flarium-settings clock` for real.

Runs the real binary with a temporary HOME. 12 writes [General]
TimeFormat=%I:%M %p in kdeglobals and 24 writes %H:%M; every other key and
section in kdeglobals stays intact; the value reads back after writing;
show and show --json carry the current value; --dry-run changes no file;
a failed write exits non-zero and names TimeFormat.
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


cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-settings-clock:", "FAIL" if fails else "ok (skipped)")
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
    cleanbin = os.path.join(tmp, "cleanbin")
    os.makedirs(cleanbin)

    original_kdeglobals = (
        "[General]\n"
        "ColorScheme=Flarium\n"
        "font=Noto Sans,10,-1,5,50,0,0,0,0,0\n"
        "\n"
        "[Mouse]\n"
        "cursorSize=32\n"
        "\n"
        "[OtherGroup]\n"
        "KeepMe=yes\n"
    )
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

    # No TimeFormat yet: 24-hour is the default.
    r = run("clock", "--json")
    check("missing TimeFormat reads default 24",
          r.returncode == 0 and json.loads(r.stdout) == {"clock": 24})
    r = run("clock")
    check("missing TimeFormat plain says default",
          r.returncode == 0 and "24-hour" in r.stdout and "default" in r.stdout)

    # --dry-run says what it would write and changes no file at all.
    before = read_text(kdeglobals)
    r = run("clock", "12", "--dry-run")
    check("clock --dry-run exits 0 and names file/key/value",
          r.returncode == 0 and kdeglobals in r.stdout
          and "TimeFormat" in r.stdout and "%I:%M %p" in r.stdout)
    check("--dry-run changes no file", read_text(kdeglobals) == before)

    # 12 writes [General] TimeFormat=%I:%M %p, reads it back, keeps the rest.
    r = run("clock", "12", "--json")
    try:
        data = json.loads(r.stdout)
    except ValueError:
        data = {}
    check("clock 12 --json applied to kdeglobals",
          r.returncode == 0 and data.get("clock") == 12
          and data.get("applied") is True
          and data.get("dry_run") is False
          and data.get("restart_needed") is True
          and data.get("file") == kdeglobals
          and data.get("written", {}).get("TimeFormat") == "%I:%M %p")
    check("12 writes [General] TimeFormat=%I:%M %p",
          read_simple_ini(kdeglobals, "General", "TimeFormat") == "%I:%M %p")
    check("12 keeps every other key and section intact",
          read_simple_ini(kdeglobals, "General", "ColorScheme") == "Flarium"
          and read_simple_ini(kdeglobals, "General", "font")
          == "Noto Sans,10,-1,5,50,0,0,0,0,0"
          and read_simple_ini(kdeglobals, "Mouse", "cursorSize") == "32"
          and read_simple_ini(kdeglobals, "OtherGroup", "KeepMe") == "yes")
    r = run("clock", "--json")
    check("read-back after 12 says 12",
          r.returncode == 0 and json.loads(r.stdout) == {"clock": 12})
    r = run("clock")
    check("plain clock after 12 says 12-hour",
          r.returncode == 0 and "12-hour" in r.stdout)

    # 24 writes [General] TimeFormat=%H:%M and needs a Plasma restart.
    r = run("clock", "24")
    check("clock 24 plain says applied and restart Plasma",
          r.returncode == 0 and "24-hour" in r.stdout
          and "restart Plasma" in r.stdout)
    check("24 writes [General] TimeFormat=%H:%M",
          read_simple_ini(kdeglobals, "General", "TimeFormat") == "%H:%M")
    check("24 keeps every other key and section intact",
          read_simple_ini(kdeglobals, "General", "ColorScheme") == "Flarium"
          and read_simple_ini(kdeglobals, "General", "font")
          == "Noto Sans,10,-1,5,50,0,0,0,0,0"
          and read_simple_ini(kdeglobals, "Mouse", "cursorSize") == "32"
          and read_simple_ini(kdeglobals, "OtherGroup", "KeepMe") == "yes")
    r = run("clock", "--json")
    check("read-back after 24 says 24",
          r.returncode == 0 and json.loads(r.stdout) == {"clock": 24})
    r = run("clock")
    check("plain clock after 24 says 24-hour",
          r.returncode == 0 and "24-hour" in r.stdout)

    # show and show --json carry the current value.
    r = run("show", "--json")
    check("show --json carries clock",
          r.returncode == 0 and json.loads(r.stdout).get("clock") == "24")
    r = run("show")
    check("plain show carries clock", r.returncode == 0
          and "clock: 24-hour" in r.stdout)

    # Bad values exit 2 and change nothing.
    before = read_text(kdeglobals)
    r = run("clock", "13")
    check("bad clock value refused exit 2, file unchanged",
          r.returncode == 2 and read_text(kdeglobals) == before)
    r = run("clock", "12", "extra")
    check("extra argument refused exit 2, file unchanged",
          r.returncode == 2 and read_text(kdeglobals) == before)
    r = run("clock", "--dry-run")
    check("dry-run without value refused exit 2", r.returncode == 2)

    # A write that does not land fails loudly, names TimeFormat, exits non-zero.
    home2 = os.path.join(tmp, "home-fail")
    os.makedirs(os.path.join(home2, ".config"))
    kde2 = os.path.join(home2, ".config", "kdeglobals")
    with open(kde2, "w", encoding="utf-8") as f:
        f.write(original_kdeglobals)
    fakebin = os.path.join(tmp, "fakebin")
    os.makedirs(fakebin)
    fake = os.path.join(fakebin, "kwriteconfig6")
    with open(fake, "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(fake, 0o755)

    r = run("clock", "12", path=fakebin, home_dir=home2)
    check("clock failed write exits non-zero and names TimeFormat",
          r.returncode != 0 and "TimeFormat" in r.stderr
          and "did not change" in r.stderr)
    check("clock failed write leaves kdeglobals unchanged",
          read_text(kde2) == original_kdeglobals)

print("test-settings-clock:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
