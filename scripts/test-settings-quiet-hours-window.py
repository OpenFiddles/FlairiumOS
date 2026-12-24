#!/usr/bin/env python3
"""Tests for quiet hours in the Settings window (no Qt needed).

QML checks: Battery page shows bridge `quietHours`, Off/22:00-07:00/
23:00-08:00 presets call the `quiet-hours` action, quietHours survives
the appData refresh, unknown + watcher-delays honesty on the page.
Bridge proof: fake plasmawindowed reads generated QML; junk stored
value starts as unknown and is never echoed, the exact preset action
sets 22:00-07:00 (reply + settings.conf + CLI agree), and a bad value
is refused with the stored window unchanged. No on-screen claim.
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

check("quiet hours label from bridge", '"Quiet hours: " + root.appData.quietHours' in qml)
check("unknown honesty on page",
      'root.appData.quietHours === "unknown"' in qml
      and "saved value is not off or HH:MM-HH:MM" in qml)
for preset in ("off", "22:00-07:00", "23:00-08:00"):
    check(f"preset {preset} wired", f'runAction("quiet-hours", "{preset}")' in qml)
check("quietHours survives appData refresh",
      "quietHours: r.quietHours || old.quietHours" in qml)
check("watcher delays honesty",
      "delays its nudge until the window ends" in qml
      and "never drops it forever" in qml)
check("custom window CLI named", "flarium-settings quiet-hours HH:MM-HH:MM" in qml)
check("autotest routes quiet-hours to battery",
      qml.count('|| a === "quiet-hours") root.page = "battery"') == 1
      and qml.count('|| a2 === "quiet-hours") root.page = "battery"') == 1)

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-settings-quiet-hours-window:", "FAIL" if fails else "all ok")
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
    with open(settings, "w") as fh:
        fh.write("QUIET_HOURS=banana-secret\n")

    fakebin = os.path.join(tmp, "bin")
    os.makedirs(fakebin)
    fake = os.path.join(fakebin, "plasmawindowed")
    with open(fake, "w") as fh:
        fh.write("""#!/usr/bin/env python3
import json, os, re, urllib.request
qml = open(os.path.join(os.environ["XDG_DATA_HOME"],
    "plasma/plasmoids/org.flarium.settings/contents/ui/main.qml")).read()
port = int(re.search(r'"bridgePort":(\\d+)', qml).group(1))
token = re.search(r'"bridgeToken":"([^"]+)"', qml).group(1)
initial = json.loads(re.search(r'property var appData: (\\{.*\\})', qml).group(1))
print("INITIAL " + json.dumps(initial.get("quietHours")))
for value in ("22:00-07:00", "25:00-07:00"):
    body = json.dumps({"token": token, "action": "quiet-hours",
                       "value": value}).encode()
    req = urllib.request.Request("http://127.0.0.1:%d/action" % port,
                                 data=body, headers={"Content-Type": "application/json"})
    print("REPLY " + urllib.request.urlopen(req, timeout=10).read().decode())
""")
    os.chmod(fake, 0o755)
    env = dict(os.environ, HOME=tmp, FLARIUM_SETTINGS_FILE=settings,
               XDG_DATA_HOME=os.path.join(tmp, "xdg"),
               PATH=fakebin + ":" + os.environ["PATH"])
    win = subprocess.run([binary, "--window"], capture_output=True, text=True,
                         timeout=60, env=env)
    check("window bridge run exits 0", win.returncode == 0)
    check("junk never echoed", "banana-secret" not in win.stdout)
    initial, replies = None, []
    for line in win.stdout.splitlines():
        if line.startswith("INITIAL "):
            initial = json.loads(line[8:])
        if line.startswith("REPLY "):
            replies.append(json.loads(line[6:]))
    check("junk starts unknown in window", initial == "unknown")
    check("preset action ok + reply window",
          len(replies) == 2 and replies[0].get("ok") is True
          and replies[0].get("quietHours") == "22:00-07:00")
    check("bad value refused, window unchanged in reply",
          len(replies) == 2 and replies[1].get("ok") is False
          and replies[1].get("quietHours") == "22:00-07:00")
    stored = open(settings).read()
    check("settings.conf holds preset only",
          "QUIET_HOURS=22:00-07:00" in stored and "banana" not in stored)
    cli = subprocess.run([binary, "quiet-hours", "--json"],
                         capture_output=True, text=True, env=env)
    check("cli agrees with window",
          json.loads(cli.stdout)["quiet_hours"] == "22:00-07:00")

print("test-settings-quiet-hours-window:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
