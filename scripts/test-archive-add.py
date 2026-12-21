#!/usr/bin/env python3
"""Tests for Flair Archive add (CI picks this up by name).

Adds a file and a folder to real archives on disk with the real binary,
checks duplicates are refused without --replace and replaced with it,
and proves a missing input leaves the original byte-identical. Binary
checks run when cargo is available; without it they print SKIP.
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


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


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

    def listing(path):
        out = run("list", path)
        return out.returncode, out.stdout.splitlines()

    work = os.path.join(tmp, "work")
    os.makedirs(work)
    new_file = os.path.join(work, "new.txt")
    with open(new_file, "w") as f:
        f.write("new file content\n")
    folder = os.path.join(work, "newdir")
    os.makedirs(os.path.join(folder, "sub"))
    with open(os.path.join(folder, "a.txt"), "w") as f:
        f.write("folder a\n")
    with open(os.path.join(folder, "sub", "b.txt"), "w") as f:
        f.write("folder b\n")

    # 1. Add one file to a zip; listing shows old and new entries.
    zpath = os.path.join(tmp, "base.zip")
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("old.txt", "old content\n")
    out = run("add", zpath, new_file)
    check("add one file to zip exits 0", out.returncode == 0)
    code, items = listing(zpath)
    check("zip listing shows old and new entries",
          code == 0 and "old.txt" in items and "new.txt" in items)
    with zipfile.ZipFile(zpath) as z:
        check("zip new file has its content",
              z.read("new.txt").decode() == "new file content\n"
              and z.read("old.txt").decode() == "old content\n")

    # 2. Add a folder with its contents to a tar.gz.
    tpath = os.path.join(tmp, "base.tar.gz")
    with tarfile.open(tpath, "w:gz") as t:
        old = os.path.join(work, "old.txt")
        with open(old, "w") as f:
            f.write("tar old\n")
        t.add(old, arcname="old.txt")
    out = run("add", tpath, folder)
    check("add folder to tar.gz exits 0", out.returncode == 0)
    code, items = listing(tpath)
    check("tar.gz listing shows folder contents",
          code == 0 and "newdir/a.txt" in items
          and "newdir/sub/b.txt" in items and "old.txt" in items)
    with tarfile.open(tpath, "r:gz") as t:
        names = t.getnames()
        a = t.extractfile("newdir/a.txt").read().decode()
        b = t.extractfile("newdir/sub/b.txt").read().decode()
        check("tar.gz folder contents kept",
              "newdir/a.txt" in names and "newdir/sub/b.txt" in names
              and a == "folder a\n" and b == "folder b\n"
              and "old.txt" in names)

    # 3. Duplicate name refused without --replace; original untouched.
    before = read_bytes(zpath)
    out = run("add", zpath, new_file)
    check("duplicate name refused without --replace",
          out.returncode == 1 and "new.txt" in out.stderr)
    check("refused duplicate leaves zip byte-identical",
          read_bytes(zpath) == before)
    before_t = read_bytes(tpath)
    out = run("add", tpath, folder)
    check("duplicate folder refused and names entry",
          out.returncode == 1 and "newdir" in out.stderr)
    check("refused duplicate leaves tar.gz byte-identical",
          read_bytes(tpath) == before_t)

    # 4. --replace works and does not leave a second copy.
    changed = os.path.join(work, "changed")
    os.makedirs(changed)
    replacement = os.path.join(changed, "new.txt")
    with open(replacement, "w") as f:
        f.write("replaced content\n")
    out = run("add", zpath, replacement, "--replace")
    check("--replace exits 0", out.returncode == 0)
    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
        check("--replace replaces entry once with new content",
              names.count("new.txt") == 1
              and z.read("new.txt").decode() == "replaced content\n"
              and "old.txt" in names)
    code, items = listing(zpath)
    check("listing after --replace shows entry once",
          code == 0 and items.count("new.txt") == 1)

    # Folder replace removes old contents that are not in the new folder.
    folder2 = os.path.join(work, "v2", "newdir")
    os.makedirs(folder2)
    with open(os.path.join(folder2, "c.txt"), "w") as f:
        f.write("folder c\n")
    out = run("add", tpath, folder2, "--replace")
    check("replace folder exits 0", out.returncode == 0)
    with tarfile.open(tpath, "r:gz") as t:
        names = t.getnames()
        check("folder replace drops old files and adds new",
              "newdir/c.txt" in names and "newdir/a.txt" not in names
              and "newdir/sub/b.txt" not in names and "old.txt" in names)

    # 5. Missing input exits 1, names the path, original byte-identical.
    for arc in (zpath, tpath):
        before = read_bytes(arc)
        missing = os.path.join(work, "no-such-input.txt")
        out = run("add", arc, missing)
        check(f"missing input exits 1 for {os.path.basename(arc)}",
              out.returncode == 1 and missing in out.stderr)
        check(f"missing input leaves {os.path.basename(arc)} byte-identical",
              read_bytes(arc) == before)
    leftovers = [n for n in os.listdir(tmp) if n.startswith(".flarium-add-")]
    check("failed adds leave no temp archive", leftovers == [])

    # 6. Other writable formats: tar, tar.xz, and 7z when an engine exists.
    plain = os.path.join(tmp, "base.tar")
    with tarfile.open(plain, "w") as t:
        t.add(os.path.join(work, "old.txt"), arcname="old.txt")
    out = run("add", plain, new_file)
    code, items = listing(plain)
    check("add to tar works", out.returncode == 0 and code == 0
          and "new.txt" in items and "old.txt" in items)

    txz = os.path.join(tmp, "base.tar.xz")
    with tarfile.open(txz, "w:xz") as t:
        t.add(os.path.join(work, "old.txt"), arcname="old.txt")
    out = run("add", txz, new_file)
    code, items = listing(txz)
    check("add to tar.xz works", out.returncode == 0 and code == 0
          and "new.txt" in items and "old.txt" in items)

    if shutil.which("7z") or shutil.which("7zz"):
        sz = os.path.join(tmp, "base.7z")
        made = run("create", sz, os.path.join(work, "old.txt"))
        if made.returncode == 0:
            out = run("add", sz, new_file)
            code, items = listing(sz)
            check("add to 7z works", out.returncode == 0 and code == 0
                  and "new.txt" in items)
        else:
            print("SKIP 7z add check: 7z create failed")
    else:
        print("SKIP 7z add check: 7z/7zz not installed")

    # 7. Unsupported format fails clearly and leaves the file unchanged.
    bad = os.path.join(tmp, "base.rar")
    with open(bad, "wb") as f:
        f.write(b"not really an archive")
    before = read_bytes(bad)
    out = run("add", bad, new_file)
    check("unsupported format fails clearly and leaves file unchanged",
          out.returncode == 1 and "unsupported archive type" in out.stderr
          and read_bytes(bad) == before)

    # 8. Unsafe base name refused before writing anything.
    before = read_bytes(zpath)
    out = run("add", zpath, os.path.join(work, "newdir", ".."))
    check("unsafe entry name refused and archive unchanged",
          out.returncode == 1 and "refused unsafe entry name" in out.stderr
          and read_bytes(zpath) == before)

    out = run("--help")
    check("usage lists add", "add <archive> <paths...> [--replace]" in out.stdout)

print(f"{'FAIL' if fails else 'PASS'}: {fails} failures")
sys.exit(1 if fails else 0)
