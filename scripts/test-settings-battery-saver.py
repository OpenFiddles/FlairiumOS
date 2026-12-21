#!/usr/bin/env python3
"""Tests for `flarium-settings battery-saver` (CI picks this up by name).

One toggle: on calms motion + quiets update nudges after remembering the
owner's choices; off restores exactly those choices. On-twice must not
clobber the remembered choices, hostile stored values are never echoed.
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
    print("test-settings-battery-saver:", "FAIL" if fails else "ok (skipped)")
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

    # Owner already chose reduced motion; nudges still on.
    with open(settings, "w") as f:
        f.write("APPEARANCE=ember\nMOTION=reduced\n")
    r = run("battery-saver", "--json")
    data = json.loads(r.stdout) if r.returncode == 0 else {}
    check("starts off, owner motion shown",
          data == {"battery_saver": "off", "motion": "reduced",
                   "update_nudges": "on"})

    r = run("battery-saver", "on")
    s = stored()
    check("on calms motion + quiets nudges",
          r.returncode == 0 and s.get("BATTERY_SAVER") == "on"
          and s.get("MOTION") == "reduced" and s.get("UPDATE_NUDGES") == "quiet")
    check("on remembers owner choices",
          s.get("BATTERY_SAVER_PREV_MOTION") == "reduced"
          and s.get("BATTERY_SAVER_PREV_NUDGES") == "on")
    check("appearance untouched", s.get("APPEARANCE") == "ember")

    r = run("battery-saver", "on")
    s = stored()
    check("on twice is a no-op that keeps remembered choices",
          r.returncode == 0 and "already on" in r.stdout
          and s.get("BATTERY_SAVER_PREV_MOTION") == "reduced")

    r = run("battery-saver", "off")
    s = stored()
    check("off restores owner choices exactly",
          r.returncode == 0 and s.get("BATTERY_SAVER") == "off"
          and s.get("MOTION") == "reduced" and s.get("UPDATE_NUDGES") == "on")

    r = run("battery-saver", "off")
    check("off twice is a friendly no-op",
          r.returncode == 0 and "already off" in r.stdout)

    # Defaults round-trip: full motion comes back, not stuck reduced.
    os.remove(settings)
    run("battery-saver", "on")
    r = run("battery-saver", "off")
    s = stored()
    check("default choices round-trip",
          s.get("MOTION") == "full" and s.get("UPDATE_NUDGES") == "on")

    # Hostile stored values fall back to defaults, never echoed.
    with open(settings, "w") as f:
        f.write("BATTERY_SAVER=on\nBATTERY_SAVER_PREV_MOTION=../../etc/passwd\n"
                "BATTERY_SAVER_PREV_NUDGES=quiet; rm -rf /\n")
    r = run("battery-saver", "off")
    s = stored()
    check("hostile remembered values become defaults, never echoed",
          s.get("MOTION") == "full" and s.get("UPDATE_NUDGES") == "on"
          and "passwd" not in r.stdout and "rm -rf" not in r.stdout)

    r = run("battery-saver", "sideways")
    check("bad value refused with exit 2", r.returncode == 2)
    r = run("battery-saver", "on", "extra")
    check("extra argument refused", r.returncode == 2)

print("test-settings-battery-saver:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
