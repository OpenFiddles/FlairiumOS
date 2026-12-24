#!/usr/bin/env python3
"""Tests for `flarium-settings quiet-hours` (CI picks this up by name).

Recorded nudges-off window (QUIET_HOURS=off or HH:MM-HH:MM, wrapping
midnight). Recorded only: output says nothing silences nudges yet.
--at HH:MM checks a given local time (start inclusive, end exclusive).
Junk stored values read unknown/null, never echoed; bad values exit 2
and change nothing. Binary checks run when cargo is available; else SKIP.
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
    print("test-settings-quiet-hours:", "FAIL" if fails else "ok (skipped)")
    sys.exit(1 if fails else 0)

with tempfile.TemporaryDirectory() as tmp:
    target = os.path.join(tmp, "target")
    build = subprocess.run(
        [cargo, "build", "--offline", "--manifest-path",
         os.path.join(ROOT, "apps/flarium-settings/Cargo.toml")],
        capture_output=True, text=True, env=dict(os.environ, CARGO_TARGET_DIR=target))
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

    r = run("quiet-hours")
    check("default off", r.returncode == 0 and "off (default)" in r.stdout)
    r = run("quiet-hours", "--json")
    check("default json", json.loads(r.stdout) == {"quiet_hours": "off", "active": None})
    r = run("quiet-hours", "--at", "23:30", "--json")
    check("off is never active", json.loads(r.stdout)["active"] is False)

    r = run("quiet-hours", "22:00-07:00")
    check("set wrap window", r.returncode == 0 and "22:00-07:00" in r.stdout
          and "recorded only" in r.stdout)
    check("stored", "QUIET_HOURS=22:00-07:00" in open(settings).read())
    for at, want in [("22:00", True), ("23:30", True), ("06:59", True),
                     ("07:00", False), ("12:00", False), ("21:59", False)]:
        r = run("quiet-hours", "--at", at, "--json")
        check(f"wrap at {at} -> {want}",
              json.loads(r.stdout) == {"quiet_hours": "22:00-07:00", "active": want})
    r = run("quiet-hours", "--at", "23:30")
    check("plain inside", "23:30 is inside quiet hours" in r.stdout)

    r = run("quiet-hours", "09:00-17:00")
    check("set same-day window", r.returncode == 0)
    for at, want in [("09:00", True), ("16:59", True), ("17:00", False), ("08:59", False)]:
        r = run("quiet-hours", "--at", at, "--json")
        check(f"same-day at {at} -> {want}", json.loads(r.stdout)["active"] is want)

    r = run("show")
    check("show lists quiet hours", "quiet hours: 09:00-17:00" in r.stdout)
    r = run("show", "--json")
    check("show --json quietHours", json.loads(r.stdout)["quietHours"] == "09:00-17:00")

    for bad in ["22:00-22:00", "24:00-07:00", "22:60-07:00", "9-5", "22:00",
                "on", "22:00/07:00"]:
        r = run("quiet-hours", bad)
        check(f"bad {bad} exits 2", r.returncode == 2)
    check("bad values changed nothing",
          "QUIET_HOURS=09:00-17:00" in open(settings).read())
    r = run("quiet-hours", "22:00-07:00", "--at", "23:00")
    check("set+at refused", r.returncode == 2)
    r = run("quiet-hours", "--at", "25:00")
    check("bad --at exits 2", r.returncode == 2)
    r = run("quiet-hours", "--bogus")
    check("unknown flag exits 2", r.returncode == 2)

    with open(settings, "w") as f:
        f.write("QUIET_HOURS=whenever;rm\n")
    r = run("quiet-hours")
    check("junk reads unknown, not echoed",
          "unknown" in r.stdout and "whenever" not in r.stdout)
    r = run("quiet-hours", "--at", "23:30", "--json")
    check("junk json nulls", json.loads(r.stdout) == {"quiet_hours": None, "active": None})
    r = run("show", "--json")
    check("junk show --json null", json.loads(r.stdout)["quietHours"] is None)

    r = run("quiet-hours", "off", "--json")
    check("off json", json.loads(r.stdout) == {"quiet_hours": "off"})
    r = run("quiet-hours")
    check("off recorded, no default tag",
          r.stdout.strip() == "quiet hours: off")

print("test-settings-quiet-hours:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
