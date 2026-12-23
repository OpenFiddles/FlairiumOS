#!/usr/bin/env python3
"""Tests for Flair Archive diff (CI picks this up by name).

`diff <old> <new> [--json]` compares two archives entry by entry --
added, removed, changed by real SHA-256 -- without extracting.
Folders/links compare by kind/size and the summary says so.
Identical exits 0, any difference exits 1, usage exits 2.
Binary checks run when cargo is available; without it they SKIP.
"""
import hashlib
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

    def make_zip(name, entries):
        path = os.path.join(tmp, name)
        with zipfile.ZipFile(path, "w") as z:
            for arc, data in entries:
                z.writestr(arc, data)
        return path

    old = make_zip("old.zip", [("keep.txt", b"same"), ("gone.txt", b"bye"),
                               ("edit.txt", b"version one"), ("dir/", b"")])
    new = make_zip("new.zip", [("keep.txt", b"same"), ("edit.txt", b"version two!"),
                               ("fresh.txt", b"hello"), ("dir/", b"")])

    r = run("diff", old, new)
    check("diff with changes exits 1", r.returncode == 1)
    check("added named with +", "+ fresh.txt" in r.stdout)
    check("removed named with -", "- gone.txt" in r.stdout)
    check("changed named with ~", "~ edit.txt (content changed" in r.stdout)
    check("summary counts", "1 added, 1 removed, 1 changed, 2 unchanged" in r.stdout)
    check("unhashed folder disclosed", "compared by kind/size only" in r.stdout)
    check("nothing extracted claim", "nothing was extracted" in r.stdout)

    r = run("diff", old, old)
    check("self-diff exits 0", r.returncode == 0)
    check("self-diff says no differences", "no differences" in r.stdout)

    # Same entries, different container bytes (zip timestamps): still identical.
    twin = make_zip("twin.zip", [("keep.txt", b"same"), ("gone.txt", b"bye"),
                                 ("edit.txt", b"version one"), ("dir/", b"")])
    r = run("diff", old, twin)
    check("repacked same entries identical", r.returncode == 0)

    r = run("diff", old, new, "--json")
    data = json.loads(r.stdout)
    check("json exits 1 on difference", r.returncode == 1)
    check("json identical false", data["identical"] is False)
    check("json added/removed", data["added"] == ["fresh.txt"] and data["removed"] == ["gone.txt"])
    ch = data["changed"][0]
    check("json changed hashes real",
          ch["name"] == "edit.txt"
          and ch["old_sha256"] == hashlib.sha256(b"version one").hexdigest()
          and ch["new_sha256"] == hashlib.sha256(b"version two!").hexdigest())
    check("json unchanged + unhashed counts",
          data["unchanged"] == 2 and data["compared_without_hash"] == 1)

    # Same size, different bytes: hash catches what size cannot.
    a = make_zip("a.zip", [("f.bin", b"AAAA")])
    b = make_zip("b.zip", [("f.bin", b"BBBB")])
    r = run("diff", a, b)
    check("same-size change caught by hash",
          r.returncode == 1 and "~ f.bin (content changed)" in r.stdout)

    # Tar duplicates compare per occurrence.
    def make_tar(name, entries):
        path = os.path.join(tmp, name)
        with tarfile.open(path, "w") as t:
            for arc, data in entries:
                info = tarfile.TarInfo(arc)
                info.size = len(data)
                import io
                t.addfile(info, io.BytesIO(data))
        return path

    t_old = make_tar("old.tar", [("dup.txt", b"one"), ("dup.txt", b"two")])
    t_new = make_tar("new.tar", [("dup.txt", b"one"), ("dup.txt", b"TWO")])
    r = run("diff", t_old, t_new)
    check("tar duplicate occurrence 2 changed",
          r.returncode == 1 and "~ dup.txt (occurrence 2)" in r.stdout
          and "occurrence 1" not in r.stdout)

    r = run("diff", old)
    check("one archive exits 2", r.returncode == 2)
    r = run("diff", old, new, "--bogus")
    check("unknown option exits 2", r.returncode == 2)
    r = run("diff", old, os.path.join(tmp, "missing.zip"))
    check("missing archive exits 1 with error", r.returncode == 1 and r.stderr.strip() != "")

print(f"{'FAIL' if fails else 'PASS'}: archive diff ({fails} failures)")
sys.exit(1 if fails else 0)
