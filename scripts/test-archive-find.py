#!/usr/bin/env python3
"""Tests for Flair Archive find (CI picks this up by name).

Find searches entry names case-insensitively without extracting;
exit 1 when nothing matches, unsafe matches flagged. Binary checks
run when cargo is available; without it they print SKIP.
"""
import json
import os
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


cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    sys.exit(0)

with tempfile.TemporaryDirectory() as tmp:
    target = os.path.join(tmp, "target")
    env = dict(os.environ, CARGO_TARGET_DIR=target)
    build = subprocess.run(
        [cargo, "build", "--offline", "--manifest-path",
         os.path.join(ROOT, "apps/flarium-archive/Cargo.toml")],
        capture_output=True, text=True, env=env)
    check("flarium-archive builds", build.returncode == 0)
    if build.returncode != 0:
        print(build.stderr[-2000:])
        sys.exit(1)
    binary = os.path.join(target, "debug", "flarium-archive")

    def run(*args):
        return subprocess.run([binary, *args], capture_output=True, text=True)

    zpath = os.path.join(tmp, "kit.zip")
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("ReadMe First.txt", "hi")
        z.writestr("photos/Flamer.PNG", b"x")
        z.writestr("../escape.txt", "no")
    out = run("find", zpath, "readme")
    check("case-insensitive match", out.returncode == 0
          and "ReadMe First.txt" in out.stdout and "1 of 3" in out.stdout)
    out = run("find", zpath, "readme", "first", "--json")
    data = json.loads(out.stdout) if out.stdout else {}
    check("multi-word query joins", out.returncode == 0
          and data.get("query") == "readme first"
          and [m["name"] for m in data.get("matches", [])] == ["ReadMe First.txt"])
    out = run("find", zpath, "escape", "--json")
    data = json.loads(out.stdout) if out.stdout else {}
    check("unsafe match flagged", data.get("matches", [{}])[0].get("unsafe") is True)
    out = run("find", zpath, "nope-nothing")
    check("no match exits 1, says so", out.returncode == 1
          and "no entries" in out.stdout)
    out = run("find", zpath)
    check("missing query exits 2", out.returncode == 2)
    out = run("find", os.path.join(tmp, "gone.zip"), "x")
    check("missing archive errors", out.returncode == 1 and "not found" in out.stderr)
    check("find extracts nothing", not os.path.exists(os.path.join(tmp, "ReadMe First.txt")))

    tpath = os.path.join(tmp, "kit.tar.gz")
    src = os.path.join(tmp, "song list.txt")
    with open(src, "w") as f:
        f.write("la")
    with tarfile.open(tpath, "w:gz") as t:
        t.add(src, arcname="music/Song List.txt")
    out = run("find", tpath, "SONG")
    check("tar find works", out.returncode == 0 and "music/Song List.txt" in out.stdout)
    out = run("--help")
    check("usage lists peek and find", "peek <archive>" in out.stdout
          and "find <archive>" in out.stdout)

print(f"{'FAIL' if fails else 'PASS'}: {fails} failures")
sys.exit(1 if fails else 0)
