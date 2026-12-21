#!/usr/bin/env python3
"""Tests for the Flair Store offline badge (CI picks this up by name).

The badge is tri-state and must never guess: permissions recorded with no
network permission -> works-offline; a network permission recorded ->
needs-network; no usable permissions recorded -> no label at all.
Binary checks run when cargo is available; without it they print SKIP
(the QML guard checks below still run).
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


# QML guard: badge words exist and unknown (null) shows nothing.
qml = open(os.path.join(ROOT, "apps/flarium-store/qml/main.qml")).read()
check("QML shows Works offline", "Works offline" in qml)
check("QML shows Needs network", "Needs network" in qml)
check("QML badge hidden when offline unknown",
      "modelData.offline === true || modelData.offline === false" in qml)

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-store-offline:", "FAIL" if fails else "ok (QML only)")
    sys.exit(1 if fails else 0)

INDEX = {"packages": {
    "notes": {"name": "notes", "version": "1.0", "description": "local notes",
              "permissions": ["files"]},
    "chat": {"name": "chat", "version": "2.0", "description": "talks online",
             "permissions": ["network"]},
    "plain": {"name": "plain", "version": "3.0", "description": "no record"},
    "empty": {"name": "empty", "version": "1.0", "description": "asks nothing",
              "permissions": []},
    "mapoff": {"name": "mapoff", "version": "1.0", "description": "map shape",
               "permissions": {"network": False, "files": True}},
    "mapon": {"name": "mapon", "version": "1.0", "description": "map shape on",
              "permissions": {"internet": True}},
    "broken": {"name": "broken", "version": "1.0", "description": "bad record",
               "permissions": [42]},
    "wrongtype": {"name": "wrongtype", "version": "1.0",
                  "description": "bad type", "permissions": "network"},
}}

with tempfile.TemporaryDirectory() as tmp:
    target = os.path.join(tmp, "target")
    env = dict(os.environ, CARGO_TARGET_DIR=target)
    build = subprocess.run(
        [cargo, "build", "--offline", "--manifest-path",
         os.path.join(ROOT, "apps/flarium-store/Cargo.toml")],
        capture_output=True, text=True, env=env)
    check("flarium-store builds", build.returncode == 0)
    if build.returncode != 0:
        print(build.stderr[-2000:])
        sys.exit(1)
    binary = os.path.join(target, "debug", "flarium-store")

    aircake_dir = os.path.join(tmp, "aircake")
    os.makedirs(aircake_dir)
    with open(os.path.join(aircake_dir, "index-cache.json"), "w") as fh:
        json.dump(INDEX, fh)
    run_env = dict(os.environ, FLARIUM_AIRCAKE_DIR=aircake_dir)

    out = subprocess.run([binary, "list"], capture_output=True, text=True,
                         env=run_env)
    check("list exits 0", out.returncode == 0)
    rows = {line.split("\t")[0]: line.split("\t") for line in out.stdout.splitlines()}
    label = lambda name: rows[name][3] if len(rows[name]) > 3 else "<missing>"
    check("no network permission -> works-offline", label("notes") == "works-offline")
    check("network permission -> needs-network", label("chat") == "needs-network")
    check("no permissions recorded -> no label", label("plain") == "")
    check("empty permissions -> works-offline", label("empty") == "works-offline")
    check("map network:false -> works-offline", label("mapoff") == "works-offline")
    check("map internet:true -> needs-network", label("mapon") == "needs-network")
    check("malformed permissions -> no label", label("broken") == "")
    check("wrong-type permissions -> no label", label("wrongtype") == "")

    out = subprocess.run([binary, "search", "notes"], capture_output=True,
                         text=True, env=run_env)
    check("search carries the label", "works-offline" in out.stdout)

print("test-store-offline:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
