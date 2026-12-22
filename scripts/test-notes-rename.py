#!/usr/bin/env python3
"""Tests for Flair Notes rename-in-place (CI picks this up by name).

`rename <id|title> <new title>` changes only the title line: same id
(so the pin survives), body preserved byte for byte, another live
note's title refused, own title an honest no-op, trashed or unknown
notes refused. Binary checks run when cargo is available; without it
they print SKIP.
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
    print("test-notes-rename:", "FAIL" if fails else "ok (skipped)")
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

    def by_title():
        data = json.loads(run("stats", "--json").stdout)
        return {n["title"]: n for n in data["notes"]}

    run("new", "Weekly plan", "mon gym\n\n  tue code  \n")
    run("new", "Shopping", "milk")
    run("pin", "Weekly plan")
    before = by_title()["Weekly plan"]

    out = run("rename", "weekly plan", "Week", "ahead")
    check("rename by title, multi-word new title",
          out.returncode == 0
          and out.stdout.rstrip().endswith("\tWeekly plan -> Week ahead"))
    after = by_title()
    check("same id, pin survives the rename",
          after["Week ahead"]["id"] == before["id"]
          and after["Week ahead"]["pinned"] is True)
    check("body preserved, old title gone",
          "mon gym" in run("show", "Week ahead").stdout
          and "Weekly plan" not in after)
    with open(os.path.join(notes, before["id"] + ".note")) as fh:
        check("file body byte-for-byte after the title line",
              fh.read() == "Week ahead\nmon gym\n\n  tue code  \n")

    out = run("rename", "Week ahead", "shopping")
    check("another live note's title refused (any case)",
          out.returncode == 1 and "already called" in out.stderr
          and "Week ahead" in by_title())

    out = run("rename", before["id"], "Week ahead")
    check("own title is an honest no-op",
          out.returncode == 0 and "already called" in out.stdout)

    out = run("rename", "Week ahead", "WEEK AHEAD")
    check("case-only rename of own title works",
          out.returncode == 0 and "WEEK AHEAD" in by_title())

    check("unknown note refused", run("rename", "nope", "X").returncode == 1)
    check("rename needs a key and a title",
          run("rename").returncode == 2
          and run("rename", "WEEK AHEAD").returncode == 2)
    check("blank new title refused",
          run("rename", "WEEK AHEAD", "   ").returncode == 1)

    run("delete", by_title()["Shopping"]["id"])
    out = run("rename", "Shopping", "Groceries")
    check("trashed note cannot be renamed (restore first)",
          out.returncode == 1 and "not found" in out.stderr)

print("test-notes-rename:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
