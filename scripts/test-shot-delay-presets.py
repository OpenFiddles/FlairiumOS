#!/usr/bin/env python3
"""Tests for Flair Shot window delay presets (CI picks this up by name).

The window's DELAY mode used to be a fixed 3s. Now it offers
0/3/5/10s chips and sends the pick as "delay" in the action JSON.
These checks drive the real binary's --action hook with no display:
the countdown timing and stderr prove the preset was honoured, and
bad values must refuse fast instead of silently defaulting to 3s.
QML source checks pin the chips. Binary checks SKIP without cargo.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = 0


def check(name, cond):
    global fails
    print(("ok  " if cond else "FAIL"), name)
    if not cond:
        fails += 1


qml = open(os.path.join(ROOT, "apps/flarium-shot/qml/main.qml")).read()
check("window has 0/3/5/10 preset chips", "model: [0, 3, 5, 10]" in qml)
check("3s stays the preselected preset",
      "property int delaySecs: 3" in qml)
check("window sends the pick as delay", "delay: root.delaySecs" in qml)
check("viewfinder title follows the pick",
      "SECOND DELAY" in qml and "3 SECOND DELAY" not in qml
      and "3s DELAY" not in qml)
check("chips only show in delayed mode",
      'visible: root.mode === "delayed"' in qml)

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("FAILURES:", fails) if fails else print("all shot-delay-preset checks pass")
    sys.exit(1 if fails else 0)

with tempfile.TemporaryDirectory() as tmp:
    env = dict(os.environ, CARGO_TARGET_DIR=os.path.join(tmp, "target"))
    build = subprocess.run(
        [cargo, "build", "--offline", "--manifest-path",
         os.path.join(ROOT, "apps/flarium-shot/Cargo.toml")],
        capture_output=True, text=True, env=env)
    check("flarium-shot builds", build.returncode == 0)
    if build.returncode != 0:
        print(build.stderr[-2000:])
        sys.exit(1)
    exe = os.path.join(tmp, "target", "debug", "flarium-shot")

    def action(payload):
        run_env = {k: v for k, v in os.environ.items()
                   if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
        run_env["FLARIUM_SHOT_DIR"] = tmp
        start = time.monotonic()
        r = subprocess.run([exe, "--action", json.dumps(payload)],
                           capture_output=True, text=True,
                           env=run_env, timeout=30)
        return r, time.monotonic() - start

    r, took = action({"action": "capture", "mode": "delayed", "delay": 1})
    check("1s preset counts down 1 then now",
          "capturing in 1" in r.stderr and "capturing now" in r.stderr)
    check("1s preset actually waits", took >= 1.0)
    check("no display still fails honestly after the wait",
          r.returncode == 2 and '"ok":false' in r.stdout)

    r, took = action({"action": "capture", "mode": "delayed", "delay": 0})
    check("0s preset fires at once, no countdown",
          took < 1.0 and "capturing in" not in r.stderr)

    r, took = action({"action": "capture", "mode": "delayed"})
    check("missing delay keeps the classic 3s",
          took >= 3.0 and "capturing in 3" in r.stderr)

    for bad, label in [(61, "over-60"), (2.5, "fractional"),
                       (-1, "negative"), ("5", "string")]:
        r, took = action({"action": "capture", "mode": "delayed",
                          "delay": bad})
        check(f"{label} delay refused fast, by name",
              r.returncode == 2 and took < 1.0
              and "whole seconds 0-60" in r.stdout
              or (r.returncode == 2 and took < 1.0 and "60s" in r.stdout))

    r, took = action({"action": "capture", "mode": "full", "delay": 61})
    check("delay is ignored outside delayed mode (no refusal, no wait)",
          took < 1.0 and "whole seconds" not in r.stdout
          and "60s" not in r.stdout)

print("FAILURES:", fails) if fails else print("all shot-delay-preset checks pass")
sys.exit(1 if fails else 0)
