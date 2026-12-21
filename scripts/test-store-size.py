#!/usr/bin/env python3
"""Tests for the Flair Store size-on-the-card line (CI picks this up by name).

Sizes are recorded-only: download_bytes (or payload size) and
unpacked_bytes show when AirCake recorded a non-negative whole number;
absent, negative, fractional or junk values show nothing, never a guess.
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


qml = open(os.path.join(ROOT, "apps/flarium-store/qml/main.qml")).read()
check("QML card size line exists", "function cardSize(p)" in qml)
check("QML size line hidden when unrecorded",
      'visible: root.cardSize(modelData) !== ""' in qml)
check("QML download half labelled", '" download"' in qml)
check("QML installed half labelled", '" installed"' in qml)

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-store-size:", "FAIL" if fails else "ok (QML only)")
    sys.exit(1 if fails else 0)

INDEX = {"packages": {
    "both": {"name": "both", "version": "1.0", "description": "both sizes",
             "download_bytes": 12000000, "unpacked_bytes": 45000000},
    "payload": {"name": "payload", "version": "1.0", "description": "size only",
                "size": 2500000},
    "unpacked": {"name": "unpacked", "version": "1.0",
                 "description": "unpacked only", "unpacked_bytes": 999},
    "none": {"name": "none", "version": "1.0", "description": "no record"},
    "negative": {"name": "negative", "version": "1.0",
                 "description": "bad record", "download_bytes": -5,
                 "unpacked_bytes": -1},
    "fraction": {"name": "fraction", "version": "1.0",
                 "description": "bad record", "download_bytes": 1.5},
    "junk": {"name": "junk", "version": "1.0", "description": "bad record",
             "download_bytes": "lots", "unpacked_bytes": True},
    "stringy": {"name": "stringy", "version": "1.0",
                "description": "numeric string", "size": "3000000"},
    "zero": {"name": "zero", "version": "1.0", "description": "empty pkg",
             "download_bytes": 0, "unpacked_bytes": 0},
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
    rows = {line.split("\t")[0]: line.split("\t")
            for line in out.stdout.splitlines()}
    label = lambda name: rows[name][4] if len(rows[name]) > 4 else "<missing>"
    check("both sizes shown", label("both") == "12 MB download, 45 MB installed")
    check("payload size is the download half",
          label("payload") == "2.5 MB download")
    check("unpacked only, bytes stay bytes", label("unpacked") == "999 B installed")
    check("no record -> no size line", label("none") == "")
    check("negative sizes -> no size line", label("negative") == "")
    check("fractional size -> no size line", label("fraction") == "")
    check("junk sizes -> no size line", label("junk") == "")
    check("numeric string size read", label("stringy") == "3 MB download")
    check("recorded zero is a real size",
          label("zero") == "0 B download, 0 B installed")

    out = subprocess.run([binary, "search", "both"], capture_output=True,
                         text=True, env=run_env)
    check("search carries the size", "12 MB download, 45 MB installed" in out.stdout)

print("test-store-size:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
