#!/usr/bin/env python3
"""Tests for Archive largest in the window (CI picks this up by name).

The opened-archive panel shows the same read-only largest ranking as
the CLI (top 5, plain sizes, unrecorded named not ranked), and a
LARGEST button sends the `largest` window action. A fake
plasmawindowed reads the generated QML appData and emits the exact
action line, so no Qt is needed; this does not claim on-screen proof.
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = 0


def check(name, cond):
    global fails
    print(("ok  " if cond else "FAIL"), name)
    if not cond:
        fails += 1


with open(os.path.join(ROOT, "apps/flarium-archive/qml/main.qml"),
          encoding="utf-8") as fh:
    qml = fh.read()
check("opened panel reads largest rows", "appData.opened.largest" in qml
      and "text: root.openedLargest" in qml)
check("LARGEST button sends largest action",
      'root.send("largest", root.selected)' in qml and '"LARGEST"' in qml)

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-archive-largest-window:", "FAIL" if fails else "all ok")
    sys.exit(1 if fails else 0)

with tempfile.TemporaryDirectory() as tmp:
    target = os.path.join(tmp, "target")
    build = subprocess.run(
        [cargo, "build", "--offline", "--manifest-path",
         os.path.join(ROOT, "apps/flarium-archive/Cargo.toml")],
        capture_output=True, text=True,
        env=dict(os.environ, CARGO_TARGET_DIR=target))
    check("flarium-archive builds", build.returncode == 0)
    if build.returncode != 0:
        print(build.stderr[-2000:])
        sys.exit(1)
    binary = os.path.join(target, "debug", "flarium-archive")

    zpath = os.path.join(tmp, "kit.zip")
    files = [("big.bin", b"B" * (2 * 1024 * 1024)),
             ("mid.bin", b"M" * (3 * 1024)),
             ("small.txt", b"hello")]
    files += [(f"z{i}.txt", b"x" * (i + 1)) for i in range(5)]
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files:
            z.writestr(name, data)
    before = open(zpath, "rb").read()

    # Fake plasmawindowed: dump appData.opened, then emit the exact
    # action line the LARGEST button sends.
    fakebin = os.path.join(tmp, "bin")
    os.makedirs(fakebin)
    fake = os.path.join(fakebin, "plasmawindowed")
    with open(fake, "w") as fh:
        fh.write("""#!/usr/bin/env python3
import json, os, re, sys
qml = open(os.path.join(os.environ["XDG_DATA_HOME"],
    "plasma/plasmoids/org.flarium.archive/contents/ui/main.qml")).read()
data = json.loads(re.search(r'property var appData: (\\{.*\\})', qml).group(1))
open(os.environ["OPENED_OUT"], "w").write(json.dumps(data.get("opened")))
print('FLARIUM_ACTION {"action":"largest","path":' + json.dumps(sys.argv and os.environ["ARCHIVE_PATH"]) + '}')
""")
    os.chmod(fake, 0o755)
    env = dict(os.environ, HOME=tmp, XDG_DATA_HOME=os.path.join(tmp, "xdg"),
               ARCHIVE_PATH=zpath, OPENED_OUT=os.path.join(tmp, "opened.json"),
               PATH=fakebin + ":" + os.environ["PATH"])
    win = subprocess.run([binary, "open", zpath], capture_output=True,
                         text=True, timeout=60, env=env)
    check("window run exits 0", win.returncode == 0)
    opened = json.loads(open(os.path.join(tmp, "opened.json")).read())
    largest_text = (opened or {}).get("largest", "")
    check("opened appData carries largest rows",
          "LARGEST (read-only, from the archive index)" in largest_text
          and "1. 2.0 MB  big.bin" in largest_text
          and "2. 3.0 KB  mid.bin" in largest_text)
    check("window shows top 5 + honest remainder",
          "5." in largest_text and "6." not in largest_text
          and "+ 3 more ranked below the top 5" in largest_text)
    check("LARGEST action prints CLI ranking",
          "largest entries in" in win.stdout
          and "big.bin" in win.stdout.split("largest entries in")[1])
    check("window largest writes nothing",
          open(zpath, "rb").read() == before)

    # Tar device node: unrecorded named, never ranked, in window text.
    tpath = os.path.join(tmp, "devices.tar")
    with tarfile.open(tpath, "w") as t:
        dev = tarfile.TarInfo("dev/null")
        dev.type = tarfile.CHRTYPE
        dev.devmajor = 1
        dev.devminor = 3
        t.addfile(dev)
        info = tarfile.TarInfo("small.txt")
        info.size = 5
        t.addfile(info, io.BytesIO(b"hello"))
    win = subprocess.run([binary, "open", tpath], capture_output=True,
                         text=True, timeout=60,
                         env=dict(env, ARCHIVE_PATH=tpath))
    opened = json.loads(open(os.path.join(tmp, "opened.json")).read())
    largest_text = (opened or {}).get("largest", "")
    check("unrecorded named not ranked in window",
          "1. 5 B  small.txt" in largest_text
          and "no recorded size (not ranked): 1 entry" in largest_text
          and "dev/null" not in largest_text)

print("test-archive-largest-window:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
