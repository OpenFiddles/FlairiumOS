#!/usr/bin/env python3
"""Tests for `flarium-settings ports` (CI picks this up by name).

Read-only maker-port honesty over a fake /dev (FLARIUM_DEV_DIR):
ttyACM/ttyUSB with numeric suffixes list in numeric order, lookalikes
are skipped, a non-character-device entry is named not usable,
permission bits are reported as bits, empty tree is honest, missing
tree exits 1, extra words exit 2. Fixtures are regular files, so
usable stays 0 here -- that is the honesty being tested, not a bug.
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
    print("test-settings-ports:", "FAIL" if fails else "ok (skipped)")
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
    os.makedirs(dev)

    def run(*args, tree=dev):
        return subprocess.run([binary, "ports", *args], capture_output=True, text=True,
                              env=dict(os.environ, HOME=tmp, FLARIUM_DEV_DIR=tree))

    empty = run()
    check("empty tree honest, exit 0", empty.returncode == 0
          and "none found" in empty.stdout and "ttyACM0" in empty.stdout)
    empty_j = json.loads(run("--json").stdout)
    check("empty json", empty_j == {"ports": [], "count": 0, "usable": 0, "opened": False})

    for name, mode in [("ttyACM10", 0o660), ("ttyACM2", 0o600), ("ttyUSB0", 0o666),
                       ("ttyACM", 0o660), ("ttyUSBx", 0o660), ("ttyS0", 0o660),
                       ("ttyACM0.bak", 0o660)]:
        path = os.path.join(dev, name)
        open(path, "w").write("fixture\n")
        os.chmod(path, mode)

    out = run()
    check("only real maker names, numeric order", out.returncode == 0
          and out.stdout.index("ttyACM2") < out.stdout.index("ttyACM10")
          < out.stdout.index("ttyUSB0")
          and "ttyS0" not in out.stdout and "ttyUSBx" not in out.stdout)
    check("regular files named not usable", "3 found, 0 usable" in out.stdout
          and "not a character device" in out.stdout)
    check("permission bits in plain words", "owner can read/write" in out.stdout
          and "group can read/write" in out.stdout
          and "everyone else can read/write" in out.stdout)
    check("never-opened honesty", "nothing was opened" in out.stdout
          and "can reset a board" in out.stdout)

    data = json.loads(run("--json").stdout)
    check("json shape", data["count"] == 3 and data["usable"] == 0
          and data["opened"] is False
          and [p["name"] for p in data["ports"]] == ["ttyACM2", "ttyACM10", "ttyUSB0"]
          and [p["kind"] for p in data["ports"]] == ["acm", "acm", "usb-bridge"]
          and data["ports"][0]["mode"] == "0600"
          and data["ports"][0]["character_device"] is False)

    missing = run(tree=os.path.join(tmp, "nope"))
    check("missing tree exits 1", missing.returncode == 1 and "cannot read" in missing.stderr)
    missing_j = run("--json", tree=os.path.join(tmp, "nope"))
    check("missing tree json exits 1", missing_j.returncode == 1
          and json.loads(missing_j.stdout)["error"] == "cannot read device directory")
    check("extra words exit 2", run("open").returncode == 2)
    check("fixture bytes untouched",
          open(os.path.join(dev, "ttyACM2")).read() == "fixture\n")

print("test-settings-ports:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
