#!/usr/bin/env python3
"""Tests for Flair Archive remove (CI picks this up by name).

Builds real zip, tar, tar.gz, tar.xz and (when 7z is installed) 7z archives,
removes one entry with the real binary, checks the result by listing and
extracting, and proves a failed run leaves the original byte-identical.
Binary checks run when cargo is available; without it they print SKIP.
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
    old = os.path.join(work, "old.txt")
    keep = os.path.join(work, "keep.txt")
    only = os.path.join(work, "only.txt")
    with open(old, "w") as f:
        f.write("old content\n")
    with open(keep, "w") as f:
        f.write("keep content\n")
    with open(only, "w") as f:
        f.write("only content\n")

    def make_archive(path, kind_name, files):
        if kind_name == "zip":
            with zipfile.ZipFile(path, "w") as z:
                for src in files:
                    with open(src) as f:
                        z.writestr(os.path.basename(src), f.read())
        elif kind_name in ("tar", "tar.gz", "tar.xz"):
            modes = {"tar": "w", "tar.gz": "w:gz", "tar.xz": "w:xz"}
            with tarfile.open(path, modes[kind_name]) as t:
                for src in files:
                    t.add(src, arcname=os.path.basename(src))
        elif kind_name == "7z":
            engine = shutil.which("7z") or shutil.which("7zz")
            names = [os.path.basename(src) for src in files]
            made = subprocess.run(
                [engine, "a", "-y", path, *names],
                cwd=work, capture_output=True, text=True)
            return made.returncode == 0
        return True

    formats = [("zip", ".zip"), ("tar", ".tar"),
               ("tar.gz", ".tar.gz"), ("tar.xz", ".tar.xz")]
    if shutil.which("7z") or shutil.which("7zz"):
        formats.append(("7z", ".7z"))
    else:
        print("SKIP 7z remove checks: 7z/7zz not installed")

    for kind_name, ext in formats:
        before_skip = fails
        arc = os.path.join(tmp, "base" + ext)
        if not make_archive(arc, kind_name, [old, keep]):
            print(f"SKIP {kind_name} remove checks: could not create archive")
            continue
        label = kind_name

        # 1. Missing entries are all named and refused; original byte-identical.
        before = read_bytes(arc)
        out = run("remove", arc, "old.txt", "nope1.txt", "nope2.txt")
        check(f"{label}: missing entries refused with exit 1",
              out.returncode == 1)
        check(f"{label}: every missing entry is named",
              "nope1.txt" in out.stderr and "nope2.txt" in out.stderr
              and "old.txt" not in out.stderr.split("close names")[0])
        check(f"{label}: failed missing-entry run leaves original byte-identical",
              read_bytes(arc) == before)
        leftovers = [n for n in os.listdir(tmp) if n.startswith(".flarium-remove-")]
        check(f"{label}: failed run leaves no temp archive", leftovers == [])

        # 2. Emptying is refused without --allow-empty; original untouched.
        single = os.path.join(tmp, "single" + ext)
        if make_archive(single, kind_name, [only]):
            before_single = read_bytes(single)
            out = run("remove", single, "only.txt")
            check(f"{label}: emptying refused without --allow-empty",
                  out.returncode == 1 and "--allow-empty" in out.stderr)
            check(f"{label}: refused empty leaves original byte-identical",
                  read_bytes(single) == before_single)
            # 3. --allow-empty allows it and leaves an empty archive.
            out = run("remove", single, "only.txt", "--allow-empty")
            code, items = listing(single)
            check(f"{label}: --allow-empty removes last entry",
                  out.returncode == 0 and code == 0 and items == [])
        else:
            print(f"SKIP {label} empty checks: 7z create failed")

        # 4. Remove one entry; result keeps the other entry and its content.
        before_ino = os.stat(arc).st_ino
        out = run("remove", arc, "old.txt", "--json")
        check(f"{label}: remove one entry exits 0", out.returncode == 0)
        try:
            report = json.loads(out.stdout)
        except json.JSONDecodeError:
            report = {}
        check(f"{label}: --json reports removed entry and remaining count",
              report.get("removed") == ["old.txt"]
              and report.get("remaining") == 1
              and report.get("archive") == arc)
        code, items = listing(arc)
        check(f"{label}: listing shows kept entry and not removed entry",
              code == 0 and "keep.txt" in items and "old.txt" not in items)
        check(f"{label}: swap used a new file (inode changed)",
              os.stat(arc).st_ino != before_ino)
        dest = os.path.join(tmp, "extract-" + label)
        out = run("extract", arc, dest)
        kept = os.path.join(dest, "keep.txt")
        gone = os.path.join(dest, "old.txt")
        content = ""
        if os.path.isfile(kept):
            with open(kept) as f:
                content = f.read()
        check(f"{label}: extracted copy keeps entry content and drops removed entry",
              out.returncode == 0 and content == "keep content\n"
              and not os.path.exists(gone))

    # Unsupported format fails clearly and leaves the file unchanged.
    bad = os.path.join(tmp, "base.rar")
    with open(bad, "wb") as f:
        f.write(b"not really an archive")
    before = read_bytes(bad)
    out = run("remove", bad, "old.txt")
    check("unsupported format fails clearly and leaves file unchanged",
          out.returncode == 1 and "unsupported archive type" in out.stderr
          and read_bytes(bad) == before)

    out = run("--help")
    check("usage lists remove",
          "remove <archive> <entry...>" in out.stdout)

print(f"{'FAIL' if fails else 'PASS'}: {fails} failures")
sys.exit(1 if fails else 0)
