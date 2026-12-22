#!/usr/bin/env python3
"""Tests for Flair Archive rename (CI picks this up by name).

Builds real zip, tar, tar.gz, tar.xz and (when 7z is installed) 7z archives,
renames one entry (and a folder) with the real binary, checks the result by
listing and extracting, and proves refused runs leave the original
byte-identical. Binary checks run when cargo is available; without it SKIP.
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
        return out.returncode, [n.rstrip("/") for n in out.stdout.splitlines()]

    entries = {"old.txt": "old content\n", "keep.txt": "keep content\n",
               "docs/note.txt": "note content\n"}

    def make_archive(path, kind_name):
        if kind_name == "zip":
            with zipfile.ZipFile(path, "w") as z:
                for name, data in entries.items():
                    z.writestr(name, data)
        elif kind_name in ("tar", "tar.gz", "tar.xz"):
            modes = {"tar": "w", "tar.gz": "w:gz", "tar.xz": "w:xz"}
            src = os.path.join(tmp, "src-" + kind_name.replace(".", "-"))
            for name, data in entries.items():
                full = os.path.join(src, name)
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "w") as f:
                    f.write(data)
            with tarfile.open(path, modes[kind_name]) as t:
                for name in entries:
                    t.add(os.path.join(src, name), arcname=name)
        elif kind_name == "7z":
            engine = shutil.which("7z") or shutil.which("7zz")
            src = os.path.join(tmp, "src-7z")
            for name, data in entries.items():
                full = os.path.join(src, name)
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "w") as f:
                    f.write(data)
            made = subprocess.run(
                [engine, "a", "-y", path, "old.txt", "keep.txt", "docs"],
                cwd=src, capture_output=True, text=True)
            return made.returncode == 0
        return True

    formats = [("zip", ".zip"), ("tar", ".tar"),
               ("tar.gz", ".tar.gz"), ("tar.xz", ".tar.xz")]
    if shutil.which("7z") or shutil.which("7zz"):
        formats.append(("7z", ".7z"))
    else:
        print("SKIP 7z rename checks: 7z/7zz not installed")

    for kind_name, ext in formats:
        arc = os.path.join(tmp, "base" + ext)
        if not make_archive(arc, kind_name):
            print(f"SKIP {kind_name} rename checks: could not create archive")
            continue
        label = kind_name
        before = read_bytes(arc)

        # Refusals first, each leaving the original byte-identical.
        for args, needle, why in [
            (("nope.txt", "new.txt"), "nope.txt", "missing entry refused"),
            (("old.txt", "keep.txt"), "already exists", "collision refused"),
            (("old.txt", "old.txt"), "already has that name", "same name refused"),
            (("docs", "docs/inner"), "into itself", "rename into itself refused"),
            (("old.txt", "../escape.txt"), "unsafe", "unsafe new name refused"),
            (("old.txt", "keep.txt/inner.txt"), "is a file", "rename into a file refused"),
        ]:
            out = run("rename", arc, *args)
            check(f"{label}: {why}",
                  out.returncode == 1 and needle in out.stderr
                  and read_bytes(arc) == before)
        leftovers = [n for n in os.listdir(tmp) if n.startswith(".flarium-rename-")]
        check(f"{label}: refused runs leave no temp archive", leftovers == [])

        # Rename one file, then a folder (contents carry along).
        before_ino = os.stat(arc).st_ino
        out = run("rename", arc, "old.txt", "renamed.txt", "--json")
        check(f"{label}: rename one entry exits 0", out.returncode == 0)
        try:
            report = json.loads(out.stdout)
        except json.JSONDecodeError:
            report = {}
        check(f"{label}: --json reports from/to",
              report.get("from") == "old.txt"
              and report.get("to") == "renamed.txt"
              and report.get("archive") == arc)
        check(f"{label}: swap used a new file (inode changed)",
              os.stat(arc).st_ino != before_ino)
        out = run("rename", arc, "docs", "papers")
        check(f"{label}: rename folder exits 0", out.returncode == 0)
        code, items = listing(arc)
        check(f"{label}: listing shows new names, not old",
              code == 0 and "renamed.txt" in items and "old.txt" not in items
              and "papers/note.txt" in items and "docs/note.txt" not in items
              and "keep.txt" in items)
        dest = os.path.join(tmp, "extract-" + label)
        out = run("extract", arc, dest)
        got = {}
        for rel in ("renamed.txt", "keep.txt", os.path.join("papers", "note.txt")):
            full = os.path.join(dest, rel)
            got[rel] = open(full).read() if os.path.isfile(full) else None
        check(f"{label}: extracted contents survive both renames",
              out.returncode == 0
              and got["renamed.txt"] == "old content\n"
              and got["keep.txt"] == "keep content\n"
              and got[os.path.join("papers", "note.txt")] == "note content\n"
              and not os.path.exists(os.path.join(dest, "old.txt"))
              and not os.path.exists(os.path.join(dest, "docs")))

    # Unsupported format fails clearly and leaves the file unchanged.
    bad = os.path.join(tmp, "base.rar")
    with open(bad, "wb") as f:
        f.write(b"not really an archive")
    before = read_bytes(bad)
    out = run("rename", bad, "old.txt", "new.txt")
    check("unsupported format fails clearly and leaves file unchanged",
          out.returncode == 1 and "unsupported archive type" in out.stderr
          and read_bytes(bad) == before)

    out = run("rename", os.path.join(tmp, "base.zip"), "only-one-name")
    check("rename with wrong argument count exits 2", out.returncode == 2)

    out = run("--help")
    check("usage lists rename",
          "rename <archive> <entry> <new-name>" in out.stdout)

print(f"{'FAIL' if fails else 'PASS'}: {fails} failures")
sys.exit(1 if fails else 0)
