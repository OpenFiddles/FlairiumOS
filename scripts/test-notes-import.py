#!/usr/bin/env python3
"""Tests for Flair Notes import (CI picks this up by name).

`import <file.md|.txt> [title]` is export's other half: a leading
"# <title>" heading becomes the title, otherwise the filename stem
does; an explicit title overrides both. The source file is never
touched, an existing note is never overwritten (taken titles get
" 2", " 3", ...), and symlinks, directories, non-text extensions,
empty files, binary content and files over 2 MiB are refused by name
with nothing created. Binary checks run when cargo is available;
without it they print SKIP.
"""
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
    print("test-notes-import:", "FAIL" if fails else "ok (skipped)")
    sys.exit(1 if fails else 0)

with tempfile.TemporaryDirectory() as tmp:
    target = os.path.join(tmp, "target")
    env = dict(os.environ, CARGO_TARGET_DIR=target)
    build = subprocess.run(
        [cargo, "build", "--offline", "--manifest-path",
         os.path.join(ROOT, "apps/flarium-notes/Cargo.toml")],
        capture_output=True, text=True, env=env)
    check("flarium-notes builds", build.returncode == 0)
    if build.returncode != 0:
        print(build.stderr[-2000:])
        sys.exit(1)
    binary = os.path.join(target, "debug", "flarium-notes")
    notes = os.path.join(tmp, "notes")
    run_env = dict(os.environ, FLARIUM_NOTES_DIR=notes)

    def run(*args):
        return subprocess.run([binary, *args], capture_output=True,
                              text=True, env=run_env)

    def titles():
        return [line.split("\t", 1)[1] for line in run("list").stdout.splitlines()]

    # Export round-trip: heading becomes title, body comes back exact.
    run("new", "Weekly plan!", "mon gym\ntue code")
    out_dir = os.path.join(tmp, "out")
    run("export", "Weekly plan!", out_dir)
    exported = os.path.join(out_dir, "weekly-plan.md")
    before = open(exported).read()
    out = run("import", exported)
    check("exported .md imports back, taken title takes ' 2'",
          out.returncode == 0 and out.stdout.strip().endswith("\tWeekly plan! 2")
          and "Weekly plan! 2" in titles())
    check("imported body round-trips",
          run("show", "Weekly plan! 2").stdout == "Weekly plan! 2\n\nmon gym\ntue code\n")
    check("source file untouched", open(exported).read() == before)

    out = run("import", exported)
    check("importing again takes ' 3', never overwrites",
          out.returncode == 0 and "Weekly plan! 3" in titles())

    # No heading: filename stem is the title, whole file is the body.
    plain = os.path.join(tmp, "shopping-list.txt")
    with open(plain, "w") as f:
        f.write("eggs\nmilk\n")
    out = run("import", plain)
    check("plain .txt takes filename-stem title",
          out.returncode == 0 and "shopping list" in titles()
          and run("show", "shopping list").stdout
          == "shopping list\n\neggs\nmilk\n")

    # Explicit title overrides the heading.
    out = run("import", exported, "Brought", "back")
    check("explicit title overrides heading",
          out.returncode == 0 and "Brought back" in titles())

    # BOM + CRLF from another machine still import cleanly.
    crlf = os.path.join(tmp, "crlf.md")
    with open(crlf, "wb") as f:
        f.write(b"\xef\xbb\xbf# From Windows\r\n\r\nline one\r\n")
    out = run("import", crlf)
    check("BOM/CRLF file imports cleanly",
          out.returncode == 0 and "From Windows" in titles()
          and run("show", "From Windows").stdout
          == "From Windows\n\nline one\n")

    # Heading-only file imports as an empty-bodied note, honestly.
    head_only = os.path.join(tmp, "head.md")
    with open(head_only, "w") as f:
        f.write("# Just a title\n")
    out = run("import", head_only)
    check("heading-only file imports with empty body",
          out.returncode == 0 and "Just a title" in titles())

    count = len(titles())
    empty = os.path.join(tmp, "empty.md")
    open(empty, "w").close()
    check("empty file refused, nothing created",
          run("import", empty).returncode == 1 and len(titles()) == count)

    binary_file = os.path.join(tmp, "blob.md")
    with open(binary_file, "wb") as f:
        f.write(b"\xff\xfe\x00\x01not text")
    check("binary content refused, nothing created",
          run("import", binary_file).returncode == 1
          and len(titles()) == count)

    exe = os.path.join(tmp, "setup.exe")
    with open(exe, "w") as f:
        f.write("# nope\n")
    out = run("import", exe)
    check("non-text extension refused by name",
          out.returncode == 1 and ".md" in out.stderr
          and len(titles()) == count)

    link = os.path.join(tmp, "link.md")
    os.symlink(exported, link)
    check("symlink refused, nothing created",
          run("import", link).returncode == 1 and len(titles()) == count)

    check("directory refused", run("import", tmp).returncode == 1)
    check("missing file refused",
          run("import", os.path.join(tmp, "nope.md")).returncode == 1)
    check("import needs a file", run("import").returncode == 2)

    big = os.path.join(tmp, "big.md")
    with open(big, "w") as f:
        f.write("# Big\n\n" + "x" * (2 * 1024 * 1024))
    out = run("import", big)
    check("over-2MiB file refused by name",
          out.returncode == 1 and "2 MiB" in out.stderr
          and len(titles()) == count)

print("test-notes-import:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
