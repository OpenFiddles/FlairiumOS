#!/usr/bin/env python3
"""Tests for the Settings window Maker Ports page (no Qt needed).

Checks the QML has a Maker Ports sidebar page showing the bridge
`makerPorts` rows read-only with a REFRESH button wired to the
`ports` action, keeps makerPorts across the appData refresh, and
names the never-opened honesty. Then proves the real bridge: a fake
`plasmawindowed` reads the generated QML, extracts the bridge
port/token, POSTs the exact action the button sends, and the reply
must carry the same rows the CLI prints over a fake /dev tree
(FLARIUM_DEV_DIR). An unreadable tree must say cannot-tell in the
window and fail the refresh honestly. No window can be opened here,
so this does not claim on-screen proof.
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

check("sidebar has Maker Ports page", '{ id: "ports", label: "Maker Ports" }' in qml)
check("ports page is shown by id", 'visible: root.page === "ports"' in qml)
check("page title is Maker Ports", 'root.page === "ports" ? "Maker Ports"' in qml)
check("rows come from bridge makerPorts", "text: root.appData.makerPorts" in qml)
check("refresh button calls bridge", 'runAction("ports", "")' in qml)
check("makerPorts survives appData refresh",
      "makerPorts: r.makerPorts || old.makerPorts" in qml)
check("working label names read-only + opening nothing",
      '"reading maker ports (read-only, opening nothing)"' in qml)
check("never-opened honesty on the page",
      "this page opens nothing" in qml and "can reset a board" in qml
      and "not a promise your user is in the right group" in qml)
check("autotest routes ports to ports page",
      qml.count('root.page = "ports"') == 2)
check("no open/connect control wired",
      'runAction("ports", "open")' not in qml
      and 'runAction("ports", "connect")' not in qml)

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-settings-ports-window:", "FAIL" if fails else "all ok")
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

    dev = os.path.join(tmp, "dev")
    os.makedirs(dev)
    for name, mode in [("ttyACM2", 0o660), ("ttyUSB0", 0o600), ("ttyS0", 0o660)]:
        path = os.path.join(dev, name)
        open(path, "w").write("fixture\n")
        os.chmod(path, mode)

    env = dict(os.environ, HOME=tmp, FLARIUM_DEV_DIR=dev,
               XDG_DATA_HOME=os.path.join(tmp, "xdg"))
    cli = subprocess.run([binary, "ports"], capture_output=True,
                         text=True, env=env)
    check("cli rows unchanged", cli.returncode == 0
          and "maker ports: 2 found, 0 usable" in cli.stdout
          and "ttyS0" not in cli.stdout)

    fakebin = os.path.join(tmp, "bin")
    os.makedirs(fakebin)
    fake = os.path.join(fakebin, "plasmawindowed")
    with open(fake, "w") as fh:
        fh.write("""#!/usr/bin/env python3
import json, os, re, urllib.request
qml = open(os.path.join(os.environ["XDG_DATA_HOME"],
    "plasma/plasmoids/org.flarium.settings/contents/ui/main.qml")).read()
port = int(re.search(r'"bridgePort":(\\d+)', qml).group(1))
tok = re.search(r'"bridgeToken":"([^"]*)"', qml).group(1)
initial = json.loads(re.search(r'property var appData: (\\{.*\\})', qml).group(1))
print("INITIAL " + json.dumps(initial.get("makerPorts", "")))
body = json.dumps({"token": tok, "action": "ports", "value": ""}).encode()
req = urllib.request.Request("http://127.0.0.1:%d/action" % port, data=body,
                             headers={"Content-Type": "application/json"})
print("REPLY " + urllib.request.urlopen(req, timeout=10).read().decode())
""")
    os.chmod(fake, 0o755)

    def window(extra_env):
        win = subprocess.run(
            [binary, "--window"], capture_output=True, text=True, timeout=60,
            env=dict(env, PATH=fakebin + ":" + os.environ["PATH"], **extra_env))
        initial = reply = None
        for line in win.stdout.splitlines():
            if line.startswith("INITIAL "):
                initial = json.loads(line[8:])
            if line.startswith("REPLY "):
                reply = json.loads(line[6:])
        return win, initial, reply

    win, initial, reply = window({})
    check("window bridge run exits 0", win.returncode == 0)
    check("initial appData carries port rows, lookalike skipped",
          initial is not None and initial.startswith("2 found, 0 usable")
          and "ttyACM2 -- not a character device" in initial
          and "ttyUSB0 -- not a character device" in initial
          and "ttyS0" not in initial)
    check("permission bits in window rows",
          initial is not None and "group can read/write" in initial)
    check("refresh action ok + never-opened message",
          reply is not None and reply.get("ok") is True
          and "nothing was opened" in reply.get("message", ""))
    check("refresh reply carries fresh port rows",
          reply is not None and reply.get("makerPorts") == initial)

    win2, initial2, reply2 = window(
        {"FLARIUM_DEV_DIR": os.path.join(tmp, "nope")})
    check("unreadable tree cannot-tell in window, refresh fails honestly",
          win2.returncode == 0 and initial2 is not None
          and "cannot tell which maker ports exist" in initial2
          and reply2 is not None and reply2.get("ok") is False
          and "cannot tell" in reply2.get("message", ""))
    check("fixture bytes untouched",
          open(os.path.join(dev, "ttyACM2")).read() == "fixture\n")

print("test-settings-ports-window:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
