#!/usr/bin/env python3
"""Tests for `flarium-settings appearance|night` read-back (CI by name).

No argument (or --json) now reports the recorded state like every
other toggle, instead of erroring. Junk stored values read "unknown"
and are never echoed; a recorded appearance that disagrees with the
scheme kdeglobals names is flagged, not papered over.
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
    print("test-settings-appearance-night:", "FAIL" if fails else "ok (skipped)")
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
    config = os.path.join(tmp, ".config")
    os.makedirs(config)

    def run(*args):
        return subprocess.run([binary, *args], capture_output=True, text=True,
                              env=dict(os.environ, HOME=tmp,
                                       FLARIUM_SETTINGS_FILE=settings))

    def write(path, text):
        with open(path, "w") as f:
            f.write(text)

    r = run("appearance", "--json")
    check("appearance defaults ember, scheme missing, no match claimed",
          r.returncode == 0 and json.loads(r.stdout) ==
          {"appearance": "ember", "colour_scheme": "missing", "matches": False})
    r = run("night", "--json")
    check("night defaults off, mode null",
          r.returncode == 0 and json.loads(r.stdout) ==
          {"night": "off", "mode": None})

    write(settings, "APPEARANCE=breeze\n")
    write(os.path.join(config, "kdeglobals"),
          "[General]\nColorScheme=BreezeDark\n")
    r = run("appearance")
    check("breeze + BreezeDark reads back matching",
          r.returncode == 0 and "appearance: breeze" in r.stdout
          and "colour scheme: BreezeDark" in r.stdout
          and "do not match" not in r.stdout)

    write(os.path.join(config, "kdeglobals"),
          "[General]\nColorScheme=Flarium\n")
    r = run("appearance", "--json")
    check("mismatch flagged, not hidden",
          r.returncode == 0 and json.loads(r.stdout)["matches"] is False)

    write(settings, "APPEARANCE=../../etc/passwd\n")
    write(os.path.join(config, "kdeglobals"),
          "[General]\nColorScheme=../../etc/passwd\n")
    r = run("appearance", "--json")
    check("junk stored values unknown, never echoed",
          r.returncode == 0 and "passwd" not in r.stdout
          and json.loads(r.stdout) ==
          {"appearance": "unknown", "colour_scheme": "unknown",
           "matches": False})

    write(os.path.join(config, "kwinrc"),
          "[NightColor]\nActive=true\nMode=3\n")
    r = run("night")
    check("night on + recorded mode reads back",
          r.returncode == 0 and "night: on" in r.stdout
          and "mode: 3" in r.stdout)
    write(os.path.join(config, "kwinrc"),
          "[NightColor]\nActive=false\nMode=../../etc/passwd\n")
    r = run("night", "--json")
    check("junk mode is null, never echoed",
          r.returncode == 0 and "passwd" not in r.stdout
          and json.loads(r.stdout) == {"night": "off", "mode": None})

    check("extra appearance argument refused",
          run("appearance", "ember", "extra").returncode == 2)
    check("extra night argument refused",
          run("night", "on", "extra").returncode == 2)
    check("bad appearance value still refused exit 2",
          run("appearance", "sideways").returncode == 2)
    check("bad night value still refused exit 2",
          run("night", "dim").returncode == 2)

print("test-settings-appearance-night:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
