#!/usr/bin/env python3
"""Tests for the Settings window Battery page controls (no Qt needed).

Checks the QML has a battery-saver on/off switch, Full/Reduced motion
choice and On/Quiet nudges choice wired to the bridge `battery-saver`,
`motion` and `nudges` actions, highlights the recorded value, names the
motion-recorded / nudges-watcher honesty, keeps all three across the appData refresh, and
round-trips the CLI against a temporary settings file. No window can be
opened here, so this does not claim on-screen proof.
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


with open(os.path.join(ROOT, "apps/flarium-settings/qml/main.qml"),
          encoding="utf-8") as fh:
    qml = fh.read()

check("battery saver on sends battery-saver action",
      'runAction("battery-saver", "on")' in qml)
check("battery saver off sends battery-saver action",
      'runAction("battery-saver", "off")' in qml)
check("battery saver state shown",
      '"Battery saver: " + root.appData.batterySaver' in qml)
check("battery saver selection highlighted",
      'batterySaver === "on" ? "#f2762e"' in qml
      and 'batterySaver === "off" ? "#f2762e"' in qml)
check("batterySaver survives appData refresh",
      "batterySaver: r.batterySaver || old.batterySaver" in qml)

check("motion full sends motion action",
      'runAction("motion", "full")' in qml)
check("motion reduced sends motion action",
      'runAction("motion", "reduced")' in qml)
check("motion state shown",
      '"Motion: " + root.appData.motion' in qml)
check("motion selection highlighted",
      'motion === "full" ? "#f2762e"' in qml
      and 'motion === "reduced" ? "#f2762e"' in qml)
check("motion survives appData refresh",
      "motion: r.motion || old.motion" in qml)

check("nudges on sends nudges action",
      'runAction("nudges", "on")' in qml)
check("nudges quiet sends nudges action",
      'runAction("nudges", "quiet")' in qml)
check("nudges state shown",
      '"Update nudges: " + root.appData.nudges' in qml)
check("nudges selection highlighted",
      'nudges === "on" ? "#f2762e"' in qml
      and 'nudges === "quiet" ? "#f2762e"' in qml)
check("nudges survives appData refresh",
      "nudges: r.nudges || old.nudges" in qml)

check("working labels name the actions",
      '"turning battery saver " + value' in qml
      and '"setting motion to " + value' in qml
      and '"setting update nudges " + value' in qml)
check("motion-recorded / nudges-watcher honesty on the page",
      "motion is recorded only; the shell does not read it yet" in qml
      and "Update nudges are read by the update watcher" in qml)

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-settings-battery-controls-window:",
          "FAIL" if fails else "all ok")
    sys.exit(1 if fails else 0)

with tempfile.TemporaryDirectory() as tmp:
    target = os.path.join(tmp, "target")
    build = subprocess.run(
        [cargo, "build", "--offline", "--manifest-path",
         os.path.join(ROOT, "apps/flarium-settings/Cargo.toml")],
        capture_output=True, text=True,
        env=dict(os.environ, CARGO_TARGET_DIR=target))
    check("flarium-settings builds", build.returncode == 0)
    if build.returncode != 0:
        print(build.stderr[-2000:])
        sys.exit(1)
    binary = os.path.join(target, "debug", "flarium-settings")
    settings = os.path.join(tmp, "settings.conf")
    env = dict(os.environ, HOME=tmp, FLARIUM_SETTINGS_FILE=settings)

    def run(*args):
        return subprocess.run([binary, *args], capture_output=True,
                              text=True, env=env)

    def stored():
        out = {}
        if os.path.exists(settings):
            for line in open(settings):
                if "=" in line:
                    k, v = line.strip().split("=", 1)
                    out[k] = v
        return out

    r = run("battery-saver", "--json")
    check("defaults: saver off, motion full, nudges on",
          stored() == {} and r.returncode == 0
          and json.loads(r.stdout)
          == {"battery_saver": "off", "motion": "full",
              "update_nudges": "on"})

    r = run("battery-saver", "on")
    r2 = run("battery-saver", "--json")
    check("saver on records motion reduced and nudges quiet",
          r.returncode == 0
          and json.loads(r2.stdout) == {"battery_saver": "on",
                                       "motion": "reduced",
                                       "update_nudges": "quiet"}
          and stored().get("BATTERY_SAVER") == "on"
          and stored().get("MOTION") == "reduced"
          and stored().get("UPDATE_NUDGES") == "quiet")
    r = run("battery-saver", "off")
    r2 = run("battery-saver", "--json")
    check("saver off restores owner's choices",
          r.returncode == 0
          and json.loads(r2.stdout) == {"battery_saver": "off",
                                       "motion": "full",
                                       "update_nudges": "on"}
          and stored().get("BATTERY_SAVER") == "off")

    r = run("motion", "reduced")
    r2 = run("motion", "--json")
    check("motion reduced saves and reads back",
          r.returncode == 0 and json.loads(r2.stdout) == {"motion": "reduced"}
          and stored().get("MOTION") == "reduced")
    r = run("motion", "full")
    r2 = run("motion", "--json")
    check("motion full saves and reads back",
          r.returncode == 0 and json.loads(r2.stdout) == {"motion": "full"}
          and stored().get("MOTION") == "full")

    r = run("nudges", "quiet")
    r2 = run("nudges", "--json")
    check("nudges quiet saves and reads back",
          r.returncode == 0
          and json.loads(r2.stdout) == {"update_nudges": "quiet"}
          and stored().get("UPDATE_NUDGES") == "quiet")
    r = run("nudges", "on")
    r2 = run("nudges", "--json")
    check("nudges on saves and reads back",
          r.returncode == 0
          and json.loads(r2.stdout) == {"update_nudges": "on"}
          and stored().get("UPDATE_NUDGES") == "on")

    # A settings.conf written by the CLI shows up in the whole-desktop read.
    with open(settings, "w") as fh:
        fh.write("BATTERY_SAVER=on\nMOTION=reduced\nUPDATE_NUDGES=quiet\n")
    r = run("show", "--json")
    d = json.loads(r.stdout)
    check("CLI-written file shows in show --json",
          d.get("batterySaver") == "on"
          and d.get("motion") == "reduced"
          and d.get("nudges") == "quiet")

print("test-settings-battery-controls-window:",
      "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
