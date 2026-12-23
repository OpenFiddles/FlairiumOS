#!/usr/bin/env python3
"""Tests for the Settings window USB Power page (no Qt needed).

Checks the QML has a USB Power sidebar page showing the bridge
`usbPower` rows read-only with a REFRESH button wired to the
`usb-power` action, keeps usbPower across the appData refresh, and
names the unknown/read-only honesty. Then proves the real bridge:
a fake `plasmawindowed` reads the generated QML, extracts the bridge
port/token, POSTs the exact action the button sends, and the reply
must carry the same may-sleep/always-on/unknown rows the CLI prints
over a fake sysfs tree (FLARIUM_USB_DEVICES_DIR). No window can be
opened here, so this does not claim on-screen proof.
"""
import json
import os
import re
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

check("sidebar has USB Power page", '{ id: "usb", label: "USB Power" }' in qml)
check("usb page is shown by id", 'visible: root.page === "usb"' in qml)
check("page title is USB Power", 'root.page === "usb" ? "USB Power"' in qml)
check("rows come from bridge usbPower", "text: root.appData.usbPower" in qml)
check("refresh button calls bridge", 'runAction("usb-power", "")' in qml)
check("usbPower survives appData refresh",
      "usbPower: r.usbPower || old.usbPower" in qml)
check("working label names read-only",
      '"reading USB power (read-only)"' in qml)
check("read-only + unknown honesty on the page",
      "Read-only: this page changes nothing" in qml
      and "never a guess" in qml)
check("autotest routes usb-power to usb page",
      qml.count('root.page = "usb"') == 2)
check("no toggle wired on the page",
      'runAction("usb-power", "on")' not in qml
      and 'runAction("usb-power", "auto")' not in qml)

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-settings-usb-power-window:", "FAIL" if fails else "all ok")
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

    usb = os.path.join(tmp, "usb")

    def device(name, product, control=None, delay=None, status=None):
        d = os.path.join(usb, name)
        os.makedirs(os.path.join(d, "power"), exist_ok=True)
        open(os.path.join(d, "idVendor"), "w").write("1234\n")
        open(os.path.join(d, "product"), "w").write(product + "\n")
        if control is not None:
            open(os.path.join(d, "power", "control"), "w").write(control + "\n")
        if delay is not None:
            open(os.path.join(d, "power", "autosuspend_delay_ms"),
                 "w").write(str(delay) + "\n")
        if status is not None:
            open(os.path.join(d, "power", "runtime_status"),
                 "w").write(status + "\n")

    device("1-1", "Flame Mouse", "auto", 2000, "active")
    device("1-2", "Ember Keyboard", "on", 2000, "active")
    device("1-3", "Mystery Gadget")  # no power control: unknown

    env = dict(os.environ, HOME=tmp, FLARIUM_USB_DEVICES_DIR=usb,
               XDG_DATA_HOME=os.path.join(tmp, "xdg"))
    cli = subprocess.run([binary, "usb-power"], capture_output=True,
                         text=True, env=env)
    check("cli rows unchanged", cli.returncode == 0
          and "3 device(s) -- 1 may sleep when idle, 1 always on, 1 unknown"
          in cli.stdout)

    # Fake plasmawindowed: read the generated QML the window would load,
    # then POST the exact bridge action the REFRESH button sends.
    fakebin = os.path.join(tmp, "bin")
    os.makedirs(fakebin)
    fake = os.path.join(fakebin, "plasmawindowed")
    with open(fake, "w") as fh:
        fh.write("""#!/usr/bin/env python3
import json, os, re, sys, urllib.request
qml = open(os.path.join(os.environ["XDG_DATA_HOME"],
    "plasma/plasmoids/org.flarium.settings/contents/ui/main.qml")).read()
port = int(re.search(r'"bridgePort":(\\d+)', qml).group(1))
token = re.search(r'"bridgeToken":"([^"]+)"', qml).group(1)
initial = json.loads(re.search(r'property var appData: (\\{.*\\})', qml).group(1))
print("INITIAL " + json.dumps(initial.get("usbPower", "")))
body = json.dumps({"token": token, "action": "usb-power", "value": ""}).encode()
req = urllib.request.Request("http://127.0.0.1:%d/action" % port, data=body,
                             headers={"Content-Type": "application/json"})
print("REPLY " + urllib.request.urlopen(req, timeout=10).read().decode())
""")
    os.chmod(fake, 0o755)
    win = subprocess.run([binary, "--window"], capture_output=True, text=True,
                         timeout=60,
                         env=dict(env, PATH=fakebin + ":" + os.environ["PATH"]))
    check("window bridge run exits 0", win.returncode == 0)
    initial = reply = None
    for line in win.stdout.splitlines():
        if line.startswith("INITIAL "):
            initial = json.loads(line[8:])
        if line.startswith("REPLY "):
            reply = json.loads(line[6:])
    check("initial appData carries usb rows",
          initial is not None and "Flame Mouse -- may sleep after 2s idle"
          in initial and "Ember Keyboard -- always on" in initial)
    check("unknown device plain in window rows",
          initial is not None
          and "Mystery Gadget -- unknown (kernel exposes no power control)"
          in initial)
    check("refresh action ok + read-only message",
          reply is not None and reply.get("ok") is True
          and "read-only, nothing changed" in reply.get("message", ""))
    check("refresh reply carries fresh usb rows",
          reply is not None and reply.get("usbPower") == initial)

print("test-settings-usb-power-window:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
