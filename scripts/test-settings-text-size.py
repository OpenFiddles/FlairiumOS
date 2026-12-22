#!/usr/bin/env python3
"""Tests for `flarium-settings text-size` (CI picks this up by name).

100/125/150 percent step for little screens, recorded in settings.conf
as TEXT_SIZE with read-back like every other toggle. Junk stored values
read unknown/null and are never echoed; bad values change nothing.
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
    print("test-settings-text-size:", "FAIL" if fails else "ok (skipped)")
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

    r = run("text-size", "--json")
    check("defaults to 100", r.returncode == 0
          and json.loads(r.stdout) == {"text_size": 100})
    r = run("text-size")
    check("plain read-back says default",
          r.returncode == 0 and "100%" in r.stdout and "default" in r.stdout)

    for value in ("125", "150%", "100"):
        r = run("text-size", value)
        want = value.rstrip("%")
        check(f"text-size {value} saved", r.returncode == 0
              and stored().get("TEXT_SIZE") == want
              and f"{want}%" in r.stdout)
        r = run("text-size", "--json")
        check(f"read-back {want}",
              json.loads(r.stdout) == {"text_size": int(want)})

    r = run("text-size", "137")
    check("in-between step refused exit 2, value unchanged",
          r.returncode == 2 and stored().get("TEXT_SIZE") == "100")
    r = run("text-size", "huge")
    check("word refused exit 2", r.returncode == 2)
    r = run("text-size", "125", "extra")
    check("extra argument refused", r.returncode == 2
          and stored().get("TEXT_SIZE") == "100")

    run("text-size", "125")
    r = run("show", "--json")
    check("show --json carries textSize",
          json.loads(r.stdout).get("textSize") == "125")
    r = run("show")
    check("plain show carries text size", "text size: 125%" in r.stdout)
    r = run("support-card", "--json")
    check("support card carries text-size",
          json.loads(r.stdout).get("text-size") == "125")

    with open(settings, "a") as f:
        f.write("TEXT_SIZE=9999-secret\n")
    # write_key replaces first match on set; read_key takes first, so
    # rewrite the file to a single junk value to test junk read-back.
    with open(settings, "w") as f:
        f.write("TEXT_SIZE=9999-secret\n")
    r = run("text-size", "--json")
    check("junk reads null, never echoed", r.returncode == 0
          and json.loads(r.stdout) == {"text_size": None}
          and "secret" not in r.stdout)
    r = run("text-size")
    check("junk plain reads unknown", "unknown" in r.stdout
          and "secret" not in r.stdout)
    r = run("support-card", "--json")
    check("support card junk reads unknown",
          json.loads(r.stdout).get("text-size") == "unknown")

print("test-settings-text-size:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
