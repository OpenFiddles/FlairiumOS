#!/usr/bin/env python3
"""Tests for `flarium-store space` (CI picks this up by name).

Biggest installed packages first, ranked only by the installed size
AirCake recorded in db.json; download size is never substituted, and
packages with no recorded installed size are named as unrecorded.
Binary checks run when cargo is available; without it they print SKIP.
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
    print("test-store-space: ok (skipped)")
    sys.exit(0)

DB = {"packages": {
    "big": {"name": "big", "version": "2.0", "unpacked_bytes": 45000000},
    "mid": {"name": "mid", "version": "1.0", "unpacked_bytes": 12000000},
    "tie-b": {"name": "tie-b", "version": "1.0", "unpacked_bytes": 3000000},
    "tie-a": {"name": "tie-a", "version": "1.0", "unpacked_bytes": 3000000},
    "dl-only": {"name": "dl-only", "version": "1.0", "download_bytes": 99000000},
    "junk": {"name": "junk", "version": "1.0", "unpacked_bytes": -5},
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
    run_env = dict(os.environ, FLARIUM_AIRCAKE_DIR=aircake_dir)

    out = subprocess.run([binary, "space"], capture_output=True, text=True, env=run_env)
    check("no db.json -> exit 1, says so", out.returncode == 1 and "no installed-package record" in out.stderr)

    with open(os.path.join(aircake_dir, "db.json"), "w") as fh:
        json.dump(DB, fh)

    out = subprocess.run([binary, "space"], capture_output=True, text=True, env=run_env)
    lines = out.stdout.splitlines()
    check("space exits 0", out.returncode == 0)
    check("total recorded named", "63 MB total recorded" in lines[0])
    rows = [l.split("\t") for l in lines[1:5]]
    check("ranked biggest first, ties by name",
          [r[0] for r in rows] == ["big", "mid", "tie-a", "tie-b"])
    check("human size + share", rows[0][2] == "45 MB" and rows[0][3] == "71.4%")
    check("download-only not ranked, named unrecorded",
          "dl-only" in lines[-1] and "junk" in lines[-1]
          and "not ranked" in lines[-1])

    out = subprocess.run([binary, "space", "--top", "2"], capture_output=True,
                         text=True, env=run_env)
    check("--top limits rows and counts the rest",
          "big\t" in out.stdout and "tie-a\t" not in out.stdout
          and "2 more with a recorded size" in out.stdout)

    out = subprocess.run([binary, "space", "--json"], capture_output=True,
                         text=True, env=run_env)
    data = json.loads(out.stdout)
    check("json total + order", data["totalRecordedBytes"] == 63000000
          and [r["name"] for r in data["ranked"]] == ["big", "mid", "tie-a", "tie-b"])
    check("json share + unrecorded", data["ranked"][0]["sharePercent"] == 71.4
          and data["unrecorded"] == ["dl-only", "junk"])

    for bad in (["space", "--top", "0"], ["space", "--top", "lots"],
                ["space", "--top"], ["space", "--bogus"]):
        out = subprocess.run([binary] + bad, capture_output=True, text=True, env=run_env)
        check(f"bad args refused: {' '.join(bad)}", out.returncode == 2)

print("test-store-space:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
