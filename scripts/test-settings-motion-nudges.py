#!/usr/bin/env python3
"""Tests for `flarium-settings motion` / `nudges` (CI picks this up by name).

Direct owner control of the two choices battery-saver bundles. Setting
one while battery-saver is on must also update the remembered choice,
so turning battery-saver off restores the owner's latest word.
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


cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-settings-motion-nudges:", "FAIL" if fails else "ok (skipped)")
    sys.exit(1 if fails else 0)

with tempfile.TemporaryDirectory() as tmp:
    target = os.path.join(tmp, "target")
    env = dict(os.environ, CARGO_TARGET_DIR=target)
    build = subprocess.run(
        [cargo, "build", "--offline", "--manifest-path",
         os.path.join(ROOT, "apps/flarium-settings/Cargo.toml")],
        capture_output=True, text=True, env=env)
    check("flarium-settings builds", build.returncode == 0)
    if build.returncode != 0:
        print(build.stderr[-2000:])
        sys.exit(1)
    binary = os.path.join(target, "debug", "flarium-settings")
    settings = os.path.join(tmp, "settings.conf")

    def run(*args):
        return subprocess.run([binary, *args], capture_output=True, text=True,
                              env=dict(os.environ, HOME=tmp,
                                       FLARIUM_SETTINGS_FILE=settings))

    def stored():
        out = {}
        if os.path.exists(settings):
            for line in open(settings):
                if "=" in line:
                    k, v = line.strip().split("=", 1)
                    out[k] = v
        return out

    r = run("motion", "--json")
    check("motion defaults to full",
          r.returncode == 0 and json.loads(r.stdout) == {"motion": "full"})
    r = run("nudges", "--json")
    check("nudges default to on",
          r.returncode == 0 and json.loads(r.stdout) == {"update_nudges": "on"})

    r = run("motion", "reduced")
    check("motion reduced saved",
          r.returncode == 0 and stored().get("MOTION") == "reduced")
    r = run("nudges", "quiet")
    check("nudges quiet saved",
          r.returncode == 0 and stored().get("UPDATE_NUDGES") == "quiet")
    r = run("update-nudges", "on")
    check("update-nudges alias works",
          r.returncode == 0 and stored().get("UPDATE_NUDGES") == "on")

    # Battery-saver on remembers reduced/on, then forces reduced/quiet.
    run("battery-saver", "on")
    s = stored()
    check("battery-saver on still bundles both",
          s.get("MOTION") == "reduced" and s.get("UPDATE_NUDGES") == "quiet"
          and s.get("BATTERY_SAVER_PREV_MOTION") == "reduced"
          and s.get("BATTERY_SAVER_PREV_NUDGES") == "on")

    # Owner overrides motion while battery-saver is on: latest word wins.
    r = run("motion", "full")
    s = stored()
    check("override while battery-saver on updates remembered choice",
          r.returncode == 0 and "restores" in r.stdout
          and s.get("MOTION") == "full"
          and s.get("BATTERY_SAVER_PREV_MOTION") == "full")
    r = run("nudges", "on")
    s = stored()
    check("nudges override updates remembered choice too",
          r.returncode == 0 and s.get("UPDATE_NUDGES") == "on"
          and s.get("BATTERY_SAVER_PREV_NUDGES") == "on")

    r = run("battery-saver", "off")
    s = stored()
    check("battery-saver off restores owner's latest choices",
          r.returncode == 0 and s.get("MOTION") == "full"
          and s.get("UPDATE_NUDGES") == "on")

    r = run("motion", "sideways")
    check("bad motion refused exit 2, value unchanged",
          r.returncode == 2 and stored().get("MOTION") == "full")
    r = run("nudges", "loud")
    check("bad nudges refused exit 2", r.returncode == 2)
    r = run("motion", "full", "extra")
    check("extra argument refused", r.returncode == 2)

print("test-settings-motion-nudges:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
