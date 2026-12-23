#!/usr/bin/env python3
"""Tests for the Settings window Battery page (no Qt needed).

Checks the QML has a Battery sidebar page with 80/100 charge-limit
buttons wired to the bridge `charge-limit` action, shows the unknown
state plainly, keeps chargeLimit across the appData refresh, and names
the saved-only honesty. Also round-trips the CLI the buttons call
(fake sysfs via FLARIUM_POWER_SUPPLY_DIR). No window can be opened
here, so this does not claim on-screen proof.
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

check("sidebar has Battery page", '{ id: "battery", label: "Battery" }' in qml)
check("battery page is shown by id", 'visible: root.page === "battery"' in qml)
check("80 button calls bridge", 'runAction("charge-limit", "80")' in qml)
check("100 button calls bridge", 'runAction("charge-limit", "100")' in qml)
check("current limit shown", '"Charge limit: " + root.appData.chargeLimit' in qml)
check("unknown shown plainly, never echoed",
      'chargeLimit === "unknown"' in qml
      and "saved value is not 80 or 100" in qml)
check("selected button highlighted from bridge value",
      'chargeLimit === "80" ? "#f2762e"' in qml
      and 'chargeLimit === "100" ? "#f2762e"' in qml)
check("chargeLimit survives appData refresh",
      "chargeLimit: r.chargeLimit || old.chargeLimit" in qml)
check("working label names the action",
      '"setting charge limit to " + value + "%"' in qml)
check("saved-only honesty on the page",
      "never a fake success" in qml and "resets the threshold on reboot" in qml)
check("autotest routes charge-limit to battery page",
      qml.count('root.page = "battery"') == 2)

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-settings-charge-limit-window:", "FAIL" if fails else "all ok")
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
    psu = os.path.join(tmp, "power_supply")
    bat = os.path.join(psu, "BAT0")
    os.makedirs(bat)
    with open(os.path.join(bat, "type"), "w") as fh:
        fh.write("Battery\n")
    with open(os.path.join(bat, "charge_control_end_threshold"), "w") as fh:
        fh.write("100\n")
    env = dict(os.environ, HOME=tmp,
               FLARIUM_SETTINGS_FILE=os.path.join(tmp, "settings.conf"),
               FLARIUM_POWER_SUPPLY_DIR=psu)

    def run(*args):
        return subprocess.run([binary, *args], capture_output=True,
                              text=True, env=env)

    # The exact values the two buttons send.
    r = run("charge-limit", "80", "--json")
    check("80 button value applies to fake battery",
          r.returncode == 0 and json.loads(r.stdout).get("applied") is True)
    check("threshold file now 80",
          open(os.path.join(bat, "charge_control_end_threshold")).read().strip() == "80")
    r = run("charge-limit", "--json")
    check("read-back the window would show",
          json.loads(r.stdout) == {"charge_limit": 80, "hardware": [80],
                                   "supported": True})
    r = run("charge-limit", "100", "--json")
    check("100 button value applies back",
          r.returncode == 0 and json.loads(r.stdout).get("applied") is True)

print("test-settings-charge-limit-window:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
