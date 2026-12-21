#!/usr/bin/env python3
"""Tests for Flair Notes duplicate-as-template (CI picks this up by name).

`duplicate <id|title> [new title]` copies a live note's body into a fresh
note: original untouched, pin not copied, default title "<title> copy"
then "copy 2" so titles never collide, explicit title honoured, trashed
or unknown notes refused honestly. Binary checks run when cargo is
available; without it they print SKIP.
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
    print("test-notes-duplicate:", "FAIL" if fails else "ok (skipped)")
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

    def listing():
        return [line.split("\t", 1) for line in
                run("list").stdout.strip().splitlines() if line]

    run("new", "Weekly plan", "mon gym\ntue code")
    run("pin", "Weekly plan")

    out = run("duplicate", "weekly plan")
    check("duplicate by title, case-insensitive",
          out.returncode == 0 and out.stdout.startswith("duplicated ")
          and out.stdout.rstrip().endswith("\tWeekly plan copy"))
    check("copy carries the body, original untouched",
          "mon gym" in run("show", "Weekly plan copy").stdout
          and "mon gym" in run("show", "Weekly plan").stdout)
    data = json.loads(run("stats", "--json").stdout)
    by_title = {n["title"]: n for n in data["notes"]}
    check("pin is not copied to the duplicate",
          by_title["Weekly plan"]["pinned"] is True
          and by_title["Weekly plan copy"]["pinned"] is False)
    check("copy has its own id",
          by_title["Weekly plan"]["id"] != by_title["Weekly plan copy"]["id"])

    out = run("duplicate", "Weekly plan")
    check("second duplicate is copy 2, titles never collide",
          out.returncode == 0
          and out.stdout.rstrip().endswith("\tWeekly plan copy 2"))

    out = run("duplicate", "Weekly plan", "Next", "week")
    check("explicit new title honoured",
          out.returncode == 0 and out.stdout.rstrip().endswith("\tNext week"))

    check("unknown note refused",
          run("duplicate", "nope").returncode == 1)
    check("duplicate needs a key", run("duplicate").returncode == 2)

    copy_id = by_title["Weekly plan copy"]["id"]
    run("delete", copy_id)
    out = run("duplicate", "Weekly plan copy")
    check("trashed note cannot be duplicated (restore first)",
          out.returncode == 1 and "not found" in out.stderr)
    check("original still there after all that",
          "Weekly plan" in [t for _, t in listing()])

print("test-notes-duplicate:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
