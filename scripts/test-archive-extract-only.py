#!/usr/bin/env python3
"""Tests for Flair Archive extract --only (CI picks this up by name).

Single-entry extract from zip and tar.gz keeps the entry path, the
file-destination form writes to an exact path, a missing entry exits 1
with a close-name suggestion, and unsafe entries or symlink destinations
are refused. Binary checks run when cargo is available; without it they
print SKIP.
"""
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

    # zip: one entry keeps its directory path, sibling entries stay packed.
    zpath = os.path.join(tmp, "backup.zip")
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("logs/app.log", "zip one entry\n")
        z.writestr("logs/other.log", "keep packed\n")
        z.writestr("readme.txt", "keep packed too\n")
    zdest = os.path.join(tmp, "zout")
    os.makedirs(zdest)
    out = run("extract", zpath, "--only", "logs/app.log", zdest)
    app = os.path.join(zdest, "logs", "app.log")
    check("zip --only extracts named entry with its path",
          out.returncode == 0 and os.path.isfile(app)
          and open(app).read() == "zip one entry\n")
    check("zip --only leaves other entries packed",
          not os.path.exists(os.path.join(zdest, "logs", "other.log"))
          and not os.path.exists(os.path.join(zdest, "readme.txt")))
    check("zip --only result names the entry", "logs/app.log" in out.stdout)

    # tar.gz: one entry keeps its directory path.
    tpath = os.path.join(tmp, "backup.tar.gz")
    src = os.path.join(tmp, "app.log")
    os.makedirs(os.path.join(tmp, "src", "music"))
    with open(os.path.join(tmp, "src", "music", "song.txt"), "w") as f:
        f.write("tar one entry\n")
    with open(os.path.join(tmp, "src", "music", "other.txt"), "w") as f:
        f.write("keep packed\n")
    with tarfile.open(tpath, "w:gz") as t:
        t.add(os.path.join(tmp, "src", "music", "song.txt"),
              arcname="music/song.txt")
        t.add(os.path.join(tmp, "src", "music", "other.txt"),
              arcname="music/other.txt")
    tdest = os.path.join(tmp, "tout")
    os.makedirs(tdest)
    out = run("extract", tpath, "--only", "music/song.txt", tdest)
    song = os.path.join(tdest, "music", "song.txt")
    check("tar.gz --only extracts named entry with its path",
          out.returncode == 0 and os.path.isfile(song)
          and open(song).read() == "tar one entry\n")
    check("tar.gz --only leaves other entries packed",
          not os.path.exists(os.path.join(tdest, "music", "other.txt")))

    # File-destination form: dest with no slash writes that exact file.
    exact = os.path.join(tmp, "just-app.log")
    out = run("extract", zpath, "--only", "logs/app.log", exact)
    check("file destination writes exact path",
          out.returncode == 0 and os.path.isfile(exact)
          and open(exact).read() == "zip one entry\n"
          and not os.path.exists(os.path.join(tmp, "logs")))

    # Missing entry: exit 1 and suggest a close name.
    out = run("extract", zpath, "--only", "logs/app.lgo", zdest)
    check("missing entry exits 1 with close-name suggestion",
          out.returncode == 1 and "no entry" in out.stderr
          and "logs/app.log" in out.stderr)

    # Unsafe entry: refused the same way a full extract refuses it.
    evil = os.path.join(tmp, "evil.zip")
    with zipfile.ZipFile(evil, "w") as z:
        z.writestr("../escape.txt", "bad")
    edest = os.path.join(tmp, "eout")
    os.makedirs(edest)
    out = run("extract", evil, "--only", "../escape.txt", edest)
    check("unsafe ../ entry refused",
          out.returncode == 1 and "refused unsafe path" in out.stderr
          and not os.path.exists(os.path.join(tmp, "escape.txt")))
    abs_evil = os.path.join(tmp, "abs.zip")
    with zipfile.ZipFile(abs_evil, "w") as z:
        z.writestr("/tmp/flarium-archive-abs-escape.txt", "bad")
    out = run("extract", abs_evil, "--only", "/tmp/flarium-archive-abs-escape.txt", edest)
    check("absolute entry refused",
          out.returncode == 1 and "refused unsafe path" in out.stderr
          and not os.path.exists("/tmp/flarium-archive-abs-escape.txt"))

    # Symlink destination: refuse and leave the symlink target alone.
    victim = os.path.join(tmp, "victim.txt")
    with open(victim, "w") as f:
        f.write("original\n")
    link = os.path.join(tmp, "link.log")
    os.symlink(victim, link)
    out = run("extract", zpath, "--only", "logs/app.log", link)
    check("file destination symlink refused, target untouched",
          out.returncode == 1 and "symlink" in out.stderr
          and open(victim).read() == "original\n")

    # Whole-archive extract still works with no --only.
    wdest = os.path.join(tmp, "whole")
    os.makedirs(wdest)
    out = run("extract", zpath, wdest)
    check("whole extract still works without --only",
          out.returncode == 0
          and os.path.isfile(os.path.join(wdest, "logs", "app.log"))
          and os.path.isfile(os.path.join(wdest, "readme.txt")))

    out = run("--help")
    check("usage lists --only", "--only <entry>" in out.stdout)

print(f"{'FAIL' if fails else 'PASS'}: {fails} failures")
sys.exit(1 if fails else 0)
