#!/usr/bin/env python3
"""Tests for `flarium-settings cursor-size` (CI picks this up by name).

24/32/48 px step for TV distance and little screens, recorded in
settings.conf as CURSOR_SIZE with read-back like every other toggle. Junk stored values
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
    print("test-settings-cursor-size:", "FAIL" if fails else "ok (skipped)")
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

    r = run("cursor-size", "--json")
    check("defaults to 24", r.returncode == 0
          and json.loads(r.stdout) == {"cursor_size": 24})
    r = run("cursor-size")
    check("plain read-back says default",
          r.returncode == 0 and "24px" in r.stdout and "default" in r.stdout)

    for value in ("32", "48px", "24"):
        r = run("cursor-size", value)
        want = value.removesuffix("px")
        check(f"cursor-size {value} saved", r.returncode == 0
              and stored().get("CURSOR_SIZE") == want
              and f"{want}px" in r.stdout)
        r = run("cursor-size", "--json")
        check(f"read-back {want}",
              json.loads(r.stdout) == {"cursor_size": int(want)})

    r = run("cursor-size", "36")
    check("in-between step refused exit 2, value unchanged",
          r.returncode == 2 and stored().get("CURSOR_SIZE") == "24")
    r = run("cursor-size", "huge")
    check("word refused exit 2", r.returncode == 2)
    r = run("cursor-size", "32", "extra")
    check("extra argument refused", r.returncode == 2
          and stored().get("CURSOR_SIZE") == "24")

    run("cursor-size", "32")
    r = run("show", "--json")
    check("show --json carries cursorSize",
          json.loads(r.stdout).get("cursorSize") == "32")
    r = run("show")
    check("plain show carries cursor size", "cursor size: 32px" in r.stdout)
    r = run("support-card", "--json")
    check("support card carries cursor-size",
          json.loads(r.stdout).get("cursor-size") == "32")

    with open(settings, "a") as f:
        f.write("CURSOR_SIZE=9999-secret\n")
    # write_key replaces first match on set; read_key takes first, so
    # rewrite the file to a single junk value to test junk read-back.
    with open(settings, "w") as f:
        f.write("CURSOR_SIZE=9999-secret\n")
    r = run("cursor-size", "--json")
    check("junk reads null, never echoed", r.returncode == 0
          and json.loads(r.stdout) == {"cursor_size": None}
          and "secret" not in r.stdout)
    r = run("cursor-size")
    check("junk plain reads unknown", "unknown" in r.stdout
          and "secret" not in r.stdout)
    r = run("support-card", "--json")
    check("support card junk reads unknown",
          json.loads(r.stdout).get("cursor-size") == "unknown")

print("test-settings-cursor-size:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
