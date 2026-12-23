#!/usr/bin/env python3
"""Tests for `flarium-settings charge-limit` (CI picks this up by name).

80/100 percent battery-longevity cap. Applied only when a battery exposes
charge_control_end_threshold (faked here via FLARIUM_POWER_SUPPLY_DIR) and
reads back; otherwise saved-only with applied=false, never faked. Junk
stored values read unknown/null and are never echoed; bad values change
nothing. Binary checks run when cargo is available; else SKIP.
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
    print("test-settings-charge-limit:", "FAIL" if fails else "ok (skipped)")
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
    psu = os.path.join(tmp, "power_supply")
    os.makedirs(psu)

    def run(*args):
        return subprocess.run([binary, *args], capture_output=True, text=True,
                              env=dict(os.environ, HOME=tmp,
                                       FLARIUM_SETTINGS_FILE=settings,
                                       FLARIUM_POWER_SUPPLY_DIR=psu))

    def stored():
        out = {}
        if os.path.exists(settings):
            for line in open(settings):
                if "=" in line:
                    k, v = line.strip().split("=", 1)
                    out[k] = v
        return out

    r = run("charge-limit")
    check("default 100, hardware not exposed",
          r.returncode == 0 and "100% (default)" in r.stdout
          and "not exposed" in r.stdout)
    r = run("charge-limit", "--json")
    d = json.loads(r.stdout)
    check("default json", d == {"charge_limit": 100, "hardware": [],
                                 "supported": False})

    r = run("charge-limit", "80", "--dry-run")
    check("dry-run no hardware writes nothing",
          r.returncode == 0 and "would save" in r.stdout
          and "CHARGE_LIMIT" not in stored())

    r = run("charge-limit", "80", "--json")
    d = json.loads(r.stdout)
    check("no hardware: saved only, applied false",
          r.returncode == 0 and d["charge_limit"] == 80
          and d["applied"] is False and "nothing was applied" in d["message"]
          and stored().get("CHARGE_LIMIT") == "80")
    r = run("charge-limit")
    check("read back 80", "charge limit: 80%" in r.stdout)

    for bad in ["90", "0", "abc", "80%%", "-80"]:
        r = run("charge-limit", bad)
        check(f"bad value {bad} exit 2, unchanged",
              r.returncode == 2 and stored().get("CHARGE_LIMIT") == "80")
    r = run("charge-limit", "--dry-run")
    check("dry-run without value exit 2", r.returncode == 2)

    # Fake battery exposing the threshold, plus a mains adapter to ignore.
    bat = os.path.join(psu, "BAT0")
    os.makedirs(bat)
    open(os.path.join(bat, "type"), "w").write("Battery\n")
    thresh = os.path.join(bat, "charge_control_end_threshold")
    open(thresh, "w").write("100\n")
    ac = os.path.join(psu, "AC")
    os.makedirs(ac)
    open(os.path.join(ac, "type"), "w").write("Mains\n")
    open(os.path.join(ac, "charge_control_end_threshold"), "w").write("55\n")

    r = run("charge-limit", "--json")
    d = json.loads(r.stdout)
    check("supported json shows hardware 100 only",
          d["supported"] is True and d["hardware"] == [100])

    r = run("charge-limit", "100", "--dry-run")
    check("dry-run with hardware writes nothing",
          r.returncode == 0 and "would set" in r.stdout
          and open(thresh).read().strip() == "100"
          and stored().get("CHARGE_LIMIT") == "80")

    r = run("charge-limit", "80%", "--json")
    d = json.loads(r.stdout)
    check("applied to hardware and read back",
          r.returncode == 0 and d["applied"] is True
          and open(thresh).read().strip() == "80"
          and open(os.path.join(ac, "charge_control_end_threshold")).read().strip() == "55"
          and stored().get("CHARGE_LIMIT") == "80")
    r = run("charge-limit")
    check("hardware threshold shown", "hardware threshold: 80%" in r.stdout)

    r = run("charge-limit", "100")
    check("back to 100 applied",
          r.returncode == 0 and "applied" in r.stdout
          and open(thresh).read().strip() == "100")

    # Junk stored value: unknown/null, never echoed.
    with open(settings, "w") as f:
        f.write("CHARGE_LIMIT=banana\n")
    r = run("charge-limit")
    check("junk reads unknown, not echoed",
          "unknown" in r.stdout and "banana" not in r.stdout)
    r = run("charge-limit", "--json")
    check("junk json null", json.loads(r.stdout)["charge_limit"] is None)
    r = run("show", "--json")
    check("show json chargeLimit null on junk",
          json.loads(r.stdout)["chargeLimit"] is None)
    r = run("support-card", "--json")
    check("support card charge-limit unknown",
          json.loads(r.stdout)["charge-limit"] == "unknown")

    r = run("charge-limit", "80")
    r2 = run("show")
    check("show line after set", "charge limit: 80%" in r2.stdout)
    r = run("show", "--json")
    check("show json chargeLimit 80",
          json.loads(r.stdout)["chargeLimit"] == "80")

print("test-settings-charge-limit:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
