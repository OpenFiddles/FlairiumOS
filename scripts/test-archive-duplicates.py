#!/usr/bin/env python3
"""Tests for Flair Archive duplicates (CI picks this up by name).

`duplicates <archive> [--json]` groups identical content stored more
than once by real SHA-256, reports unpacked wasted bytes, extracts and
removes nothing. Unhashed entries are disclosed. Report exits 0,
usage exits 2, missing archive exits 1.
Binary checks run when cargo is available; without it they SKIP.
"""
import hashlib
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

    blob = b"same bytes here!"  # 16 bytes
    arc = make_zip("dup.zip", [("a.txt", blob), ("copy/b.txt", blob),
                               ("c.txt", blob), ("solo.txt", b"unique"),
                               ("empty1", b""), ("empty2", b""),
                               ("dir/", b"")])
    before = open(arc, "rb").read()
    r = run("duplicates", arc)
    check("duplicates report exits 0", r.returncode == 0)
    check("group head + copies named",
          "= a.txt (3 copies, 16 B each, 32 B wasted)" in r.stdout
          and "  = c.txt" in r.stdout and "  = copy/b.txt" in r.stdout)
    check("empty files group with zero waste",
          "= empty1 (2 copies, 0 B each, 0 B wasted)" in r.stdout)
    check("summary counts + waste",
          "2 duplicate groups, 3 extra copies, 32 B unpacked wasted" in r.stdout)
    check("unhashed folder disclosed", "1 entries were not hashed" in r.stdout)
    check("nothing extracted or removed claim",
          "nothing was extracted or removed" in r.stdout)
    check("archive byte-identical after", open(arc, "rb").read() == before)

    r = run("duplicates", arc, "--json")
    data = json.loads(r.stdout)
    check("json counts", data["entries"] == 7 and data["hashed"] == 6
          and data["not_hashed"] == 1 and data["duplicate_groups"] == 2
          and data["extra_copies"] == 3 and data["wasted_bytes"] == 32
          and data["waste_unknown"] is False)
    g = data["groups"][0]
    check("json biggest waste first, real hash",
          g["sha256"] == hashlib.sha256(blob).hexdigest()
          and g["size"] == 16 and g["copies"] == 3 and g["wasted_bytes"] == 32
          and g["names"] == ["a.txt", "c.txt", "copy/b.txt"])

    clean = make_zip("clean.zip", [("x.txt", b"one"), ("y.txt", b"two!")])
    r = run("duplicates", clean)
    check("no duplicates exits 0 and says so",
          r.returncode == 0 and "no duplicate content: 2 hashed files" in r.stdout)
    r = run("duplicates", clean, "--json")
    check("json no groups", json.loads(r.stdout)["groups"] == [])

    # Same size, different bytes: not duplicates.
    same_size = make_zip("ss.zip", [("p.bin", b"AAAA"), ("q.bin", b"BBBB")])
    r = run("duplicates", same_size)
    check("same size different bytes not grouped",
          "no duplicate content" in r.stdout)

    check("no archive exits 2", run("duplicates").returncode == 2)
    check("two archives exits 2", run("duplicates", arc, clean).returncode == 2)
    check("unknown option exits 2",
          run("duplicates", arc, "--bogus").returncode == 2)
    r = run("duplicates", os.path.join(tmp, "missing.zip"))
    check("missing archive exits 1 with error",
          r.returncode == 1 and r.stderr.strip() != "")
    check("usage lists duplicates", "duplicates <archive>" in run("--help").stdout)

print(f"{'FAIL' if fails else 'PASS'}: archive duplicates ({fails} failures)")
sys.exit(1 if fails else 0)
