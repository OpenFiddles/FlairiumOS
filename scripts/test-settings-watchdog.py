#!/usr/bin/env python3
"""Tests for `flarium-settings watchdog` (CI picks this up by name).

Read-only watchdog honesty over a fake /dev + fake sysfs
(FLARIUM_DEV_DIR / FLARIUM_WATCHDOG_DIR): watchdog/watchdogN list,
lookalikes skipped, a non-character-device entry is named not
usable, identity/timeout/state/nowayout come from sysfs with junk
reading null, empty tree is honest, missing tree exits 1, extra
words exit 2, and nothing is ever opened (opening a real watchdog
starts its reset countdown). Fixtures are regular files, so usable
stays 0 here -- that is the honesty being tested, not a bug.
Binary checks run when cargo is available.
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
    print("test-settings-watchdog:", "FAIL" if fails else "ok (skipped)")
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
    dev = os.path.join(tmp, "dev")
    sysdir = os.path.join(tmp, "sys-watchdog")
    os.makedirs(dev)
    os.makedirs(sysdir)

    def run(*args, tree=dev):
        return subprocess.run([binary, "watchdog", *args], capture_output=True, text=True,
                              env=dict(os.environ, HOME=tmp, FLARIUM_DEV_DIR=tree,
                                       FLARIUM_WATCHDOG_DIR=sysdir))

    empty = run()
    check("empty tree honest, exit 0", empty.returncode == 0
          and "none found" in empty.stdout and "nothing can reset" in empty.stdout)
    empty_j = json.loads(run("--json").stdout)
    check("empty json", empty_j == {"watchdogs": [], "count": 0, "usable": 0, "opened": False})

    for name in ["watchdog", "watchdog0", "watchdog2",
                 "watchdogx", "watchdog0.bak", "watchdog-1"]:
        open(os.path.join(dev, name), "w").write("fixture\n")
    # sysfs report for watchdog0 (also the /dev/watchdog alias) + junk for 2
    for num, fields in [(0, {"identity": "iTCO_wdt\n", "timeout": "30\n",
                             "state": "inactive\n", "nowayout": "0\n"}),
                        (2, {"identity": "evil<script>\n", "timeout": "0\n",
                             "state": "banana\n", "nowayout": "maybe\n"})]:
        d = os.path.join(sysdir, f"watchdog{num}")
        os.makedirs(d)
        for k, v in fields.items():
            open(os.path.join(d, k), "w").write(v)

    out = run()
    check("only real watchdog names", out.returncode == 0
          and "3 found, 0 usable" in out.stdout
          and "watchdogx" not in out.stdout and "watchdog-1" not in out.stdout)
    check("regular files named not usable", "not a character device" in out.stdout)
    check("never-opened honesty", "nothing was opened" in out.stdout
          and "starts its countdown" in out.stdout)

    data = json.loads(run("--json").stdout)
    rows = {r["name"]: r for r in data["watchdogs"]}
    check("json shape + order", data["count"] == 3 and data["usable"] == 0
          and data["opened"] is False
          and [r["name"] for r in data["watchdogs"]] == ["watchdog", "watchdog0", "watchdog2"])
    check("sysfs report read (alias pairs watchdog0)",
          rows["watchdog"]["identity"] == "iTCO_wdt"
          and rows["watchdog0"]["timeout_seconds"] == 30
          and rows["watchdog0"]["state"] == "inactive"
          and rows["watchdog0"]["nowayout"] is False
          and rows["watchdog0"]["character_device"] is False)
    check("junk sysfs reads null, never echoed",
          rows["watchdog2"]["identity"] is None
          and rows["watchdog2"]["timeout_seconds"] is None
          and rows["watchdog2"]["state"] is None
          and rows["watchdog2"]["nowayout"] is None
          and "evil" not in run("--json").stdout)

    missing = run(tree=os.path.join(tmp, "nope"))
    check("missing tree exits 1", missing.returncode == 1 and "cannot read" in missing.stderr)
    missing_j = run("--json", tree=os.path.join(tmp, "nope"))
    check("missing tree json exits 1", missing_j.returncode == 1
          and json.loads(missing_j.stdout)["error"] == "cannot read device directory")
    check("extra words exit 2", run("pet").returncode == 2)
    check("fixture bytes untouched",
          open(os.path.join(dev, "watchdog0")).read() == "fixture\n")

print("test-settings-watchdog:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
