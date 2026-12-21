#!/usr/bin/env python3
"""Tests for `flarium-settings support-card` (CI picks this up by name).

The card must be paste-safe: allow-listed build/profile/appearance values
only, never a username, hostname, path, address or free-form config value.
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
    print("test-settings-support-card:", "FAIL" if fails else "ok (skipped)")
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
    home = os.path.join(tmp, "home-secret-name")
    os.makedirs(os.path.join(home, ".config"))
    build_file = os.path.join(tmp, "flarium-build")
    with open(build_file, "w") as f:
        f.write("NAME=Ember\nID=0.1\nCOMMIT=abc1234\nDATE=2026-12-21\n"
                "OWNER=someone-private\nTOKEN=should-never-show\n")
    setup = os.path.join(tmp, "setup.conf")
    with open(setup, "w") as f:
        f.write("DESKTOP_PROFILE=light\nUSERNAME=someone-private\n")
    settings = os.path.join(tmp, "settings.conf")
    with open(settings, "w") as f:
        f.write("APPEARANCE=breeze\n")
    run_env = dict(os.environ, HOME=home, FLARIUM_BUILD_FILE=build_file,
                   FLARIUM_SETUP_CONF=setup, FLARIUM_SETTINGS_FILE=settings)

    def run(*args):
        return subprocess.run([binary, *args], capture_output=True,
                              text=True, env=run_env)

    r = run("support-card")
    check("text card exits 0", r.returncode == 0)
    check("text card names OS + build", "FlairiumOS" in r.stdout
          and "build commit: abc1234" in r.stdout)
    check("text card shows profile/appearance", "profile: light" in r.stdout
          and "appearance: breeze" in r.stdout)
    check("no private values leak", "someone-private" not in r.stdout
          and "should-never-show" not in r.stdout
          and "home-secret-name" not in r.stdout and tmp not in r.stdout)

    r = run("support-card", "--json")
    data = json.loads(r.stdout) if r.returncode == 0 else {}
    check("json card parses with allow-listed fields",
          data.get("os") == "FlairiumOS" and data.get("build id") == "0.1"
          and data.get("profile") == "light" and "arch" in data
          and "kernel" in data)
    check("json leaks nothing private", "someone-private" not in r.stdout
          and tmp not in r.stdout)

    # Hostile / free-form values are refused, never echoed.
    with open(build_file, "w") as f:
        f.write("NAME=/home/someone/secret\nCOMMIT=" + "x" * 200 + "\n")
    with open(setup, "w") as f:
        f.write("DESKTOP_PROFILE=full; rm -rf /\n")
    with open(settings, "w") as f:
        f.write("APPEARANCE=../../etc/passwd\n")
    r = run("support-card", "--json")
    data = json.loads(r.stdout) if r.returncode == 0 else {}
    check("unsafe build values become not recorded",
          data.get("build name") == "not recorded"
          and data.get("build commit") == "not recorded")
    check("unsafe profile/appearance become unknown",
          data.get("profile") == "unknown"
          and data.get("appearance") == "unknown")
    check("hostile text never echoed", "secret" not in r.stdout
          and "rm -rf" not in r.stdout and "passwd" not in r.stdout)

    r = run("support-card", "--bogus")
    check("unknown flag refused", r.returncode == 2)

print("test-settings-support-card:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
