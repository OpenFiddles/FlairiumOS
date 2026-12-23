#!/usr/bin/env python3
"""Tests for `flarium-settings usb-power` (CI picks this up by name).

Read-only USB autosuspend honesty over a fake sysfs tree
(FLARIUM_USB_DEVICES_DIR): auto may sleep with its delay, on is always
on, missing/junk control is unknown and never echoed, interfaces and
non-devices are skipped, empty tree is honest, missing tree exits 1,
extra words exit 2. Binary checks run when cargo is available.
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
    print("test-settings-usb-power:", "FAIL" if fails else "ok (skipped)")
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
    usb = os.path.join(tmp, "usb")
    os.makedirs(usb)

    def device(name, product=None, control=None, delay=None, status=None):
        d = os.path.join(usb, name)
        os.makedirs(os.path.join(d, "power"), exist_ok=True)
        open(os.path.join(d, "idVendor"), "w").write("1234\n")
        if product is not None:
            open(os.path.join(d, "product"), "w").write(product + "\n")
        if control is not None:
            open(os.path.join(d, "power", "control"), "w").write(control + "\n")
        if delay is not None:
            open(os.path.join(d, "power", "autosuspend_delay_ms"), "w").write(str(delay) + "\n")
        if status is not None:
            open(os.path.join(d, "power", "runtime_status"), "w").write(status + "\n")

    def run(*args, tree=usb):
        return subprocess.run([binary, "usb-power", *args] if not args or args[0] != "--help" else [binary, *args], capture_output=True, text=True,
                              env=dict(os.environ, HOME=tmp,
                                       FLARIUM_USB_DEVICES_DIR=tree))

    empty = run()
    check("empty tree honest, exit 0", empty.returncode == 0
          and "no USB devices" in empty.stdout)

    device("1-1", "Flame Mouse", "auto", 2000, "active")
    device("1-2", "Ember Keyboard", "on", 2000, "active")
    device("1-3", "Mystery Gadget")                      # no power control
    device("1-4", "Junk Gadget", "sometimes", "soon", "sleepy")
    device("1-5", "Never Nap", "auto", -1, "suspended")
    device("1-1:1.0", "Interface, not a device", "auto", 0)
    os.makedirs(os.path.join(usb, "not-a-device"))

    out = run()
    check("summary counts", out.returncode == 0
          and "5 device(s)" in out.stdout and "2 may sleep" in out.stdout
          and "1 always on" in out.stdout and "2 unknown" in out.stdout)
    check("auto delay in seconds", "Flame Mouse -- may sleep after 2s idle, now active" in out.stdout)
    check("on is always on", "Ember Keyboard -- always on" in out.stdout)
    check("missing control unknown", "Mystery Gadget -- unknown" in out.stdout)
    check("junk never echoed", "sometimes" not in out.stdout and "sleepy" not in out.stdout)
    check("negative delay stays awake", "Never Nap -- allowed to sleep, but its idle delay is off" in out.stdout)
    check("interface skipped", "Interface, not a device" not in out.stdout)
    check("read-only named", "read-only: nothing was changed" in out.stdout)

    data = json.loads(run("--json").stdout)
    by_id = {d["id"]: d for d in data["devices"]}
    check("json counts", (data["may_sleep"], data["always_on"], data["unknown"]) == (2, 1, 2))
    check("json auto row", by_id["1-1"]["may_sleep"] is True
          and by_id["1-1"]["autosuspend_delay_ms"] == 2000
          and by_id["1-1"]["runtime_status"] == "active")
    check("json on row", by_id["1-2"]["may_sleep"] is False)
    check("json unknown row nulls", by_id["1-3"]["may_sleep"] is None
          and by_id["1-3"]["control"] is None)
    check("json junk row nulls", by_id["1-4"]["control"] is None
          and by_id["1-4"]["autosuspend_delay_ms"] is None
          and by_id["1-4"]["runtime_status"] is None)

    missing = run(tree=os.path.join(tmp, "nope"))
    check("missing tree exit 1, cannot tell", missing.returncode == 1
          and "cannot tell" in missing.stderr)
    bad = run("auto")
    check("extra words exit 2 (read-only)", bad.returncode == 2)
    help_out = run("--help")
    check("usage lists usb-power", "usb-power [--json]" in help_out.stdout)

print("test-settings-usb-power:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
