#!/usr/bin/env python3
"""Tests for Archive duplicates in the window (CI picks this up by name).

Opening an archive never hashes it: the opened panel says duplicates
are not checked yet, and only the DUPLICATES button runs the same
read-only twin hunt as the CLI (top 5 groups, wasted bytes, not-hashed
named). A fake plasmawindowed reads the generated QML appData and
emits the exact action line, so no Qt is needed; this does not claim
on-screen proof.
"""
import json
import os
import shutil
import subprocess
import sys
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
check("opened panel reads duplicates hint",
      "appData.opened.duplicates" in qml
      and "text: root.openedDuplicates" in qml)
check("DUPLICATES button sends duplicates action",
      'root.send("duplicates", root.selected)' in qml
      and '"DUPLICATES"' in qml)

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-archive-duplicates-window:", "FAIL" if fails else "all ok")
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

    zpath = os.path.join(tmp, "twins.zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("a/photo.bin", b"P" * 2048)
        z.writestr("b/photo-copy.bin", b"P" * 2048)
        z.writestr("c/photo-again.bin", b"P" * 2048)
        z.writestr("solo.txt", b"only me")
        for i in range(6):
            z.writestr(f"t{i}/same.txt", b"twins everywhere")
            z.writestr(f"u{i}/same.txt", b"twins everywhere")
    before = open(zpath, "rb").read()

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
print('FLARIUM_ACTION {"action":"duplicates","path":' + json.dumps(os.environ["ARCHIVE_PATH"]) + '}')
""")
    os.chmod(fake, 0o755)
    env = dict(os.environ, HOME=tmp, XDG_DATA_HOME=os.path.join(tmp, "xdg"),
               ARCHIVE_PATH=zpath, OPENED_OUT=os.path.join(tmp, "opened.json"),
               PATH=fakebin + ":" + os.environ["PATH"])
    win = subprocess.run([binary, "open", zpath], capture_output=True,
                         text=True, timeout=60, env=env)
    check("window run exits 0", win.returncode == 0)
    opened = json.loads(open(os.path.join(tmp, "opened.json")).read())
    hint = (opened or {}).get("duplicates", "")
    check("open does not hash: hint says not checked yet",
          "not checked yet" in hint and "press DUPLICATES" in hint)
    check("DUPLICATES action reports groups + wasted",
          "DUPLICATES (read-only, hashed on request): 2 groups, 13 extra copies"
          in win.stdout
          and "= a/photo.bin (3 copies, 2.0 KB each)" in win.stdout
          and "= b/photo-copy.bin" in win.stdout)
    check("big group names capped honestly",
          "+ 8 more copies of this one" in win.stdout)
    check("window duplicates writes nothing",
          open(zpath, "rb").read() == before)

    # CLI output unchanged by the shared report refactor.
    cli = subprocess.run([binary, "duplicates", zpath, "--json"],
                         capture_output=True, text=True, timeout=60)
    data = json.loads(cli.stdout)
    check("CLI duplicates JSON unchanged",
          cli.returncode == 0 and data["duplicate_groups"] == 2
          and data["extra_copies"] == 13
          and data["wasted_bytes"] == 2048 * 2 + 16 * 11)

    # No twins: plain words, still exit 0.
    spath = os.path.join(tmp, "solo.zip")
    with zipfile.ZipFile(spath, "w") as z:
        z.writestr("one.txt", b"one")
        z.writestr("two.txt", b"two")
    win = subprocess.run([binary, "open", spath], capture_output=True,
                         text=True, timeout=60,
                         env=dict(env, ARCHIVE_PATH=spath))
    check("no duplicates says so plainly",
          win.returncode == 0
          and "0 groups, 0 extra copies, 0 B unpacked wasted" in win.stdout
          and "no duplicate content: 2 hashed files all differ" in win.stdout)

print("test-archive-duplicates-window:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
