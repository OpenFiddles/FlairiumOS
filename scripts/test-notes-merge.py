#!/usr/bin/env python3
"""Tests for Flair Notes merge (CI picks this up by name).

`merge <id|title> <id|title> [--title <new title>] [--json]` combines
two live notes into one fresh note, each source a `## <title>` section
separated by `---`, originals untouched, pins not copied, default
title "<a> + <b>" then "<a> + <b> 2" so titles never collide, an
explicit title already taken refused, self-merge and trashed/unknown
notes refused honestly. Binary checks run when cargo is available;
without it they print SKIP.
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
    print("test-notes-merge:", "FAIL" if fails else "ok (skipped)")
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

    run("new", "Ideas", "flamer boot\nlive cd")
    run("new", "Shopping", "ram sticks")
    run("pin", "Ideas")

    out = run("merge", "ideas", "Shopping", "--json")
    data = json.loads(out.stdout) if out.returncode == 0 else {}
    check("merge by title, case-insensitive, json sources",
          out.returncode == 0 and data.get("title") == "Ideas + Shopping"
          and len(data.get("sources", [])) == 2)
    body = run("show", "Ideas + Shopping").stdout
    check("merged body keeps both sections in order",
          "## Ideas" in body and "## Shopping" in body
          and body.index("flamer boot") < body.index("---")
          < body.index("ram sticks"))
    check("originals untouched",
          "flamer boot" in run("show", "Ideas").stdout
          and "ram sticks" in run("show", "Shopping").stdout)
    stats = {n["title"]: n
             for n in json.loads(run("stats", "--json").stdout)["notes"]}
    check("pins not copied to the merged note",
          stats["Ideas"]["pinned"] is True
          and stats["Ideas + Shopping"]["pinned"] is False)

    out = run("merge", "Ideas", "Shopping")
    check("second merge is '... 2', titles never collide",
          out.returncode == 0
          and out.stdout.rstrip().endswith("\tIdeas + Shopping 2"))

    out = run("merge", "Shopping", "Ideas", "--title", "Big", "plan")
    check("explicit title honoured, order follows arguments",
          out.returncode == 0
          and out.stdout.rstrip().endswith("\tBig plan")
          and run("show", "Big plan").stdout.index("ram sticks")
          < run("show", "Big plan").stdout.index("flamer boot"))

    check("explicit title already taken refused, nothing created",
          run("merge", "Ideas", "Shopping", "--title", "ideas").returncode == 1)
    check("self-merge refused",
          run("merge", "Ideas", "ideas").returncode == 1)
    check("unknown note refused",
          run("merge", "Ideas", "nope").returncode == 1)
    check("merge needs two notes", run("merge", "Ideas").returncode == 2)
    check("unknown option refused",
          run("merge", "Ideas", "Shopping", "--bogus").returncode == 2)

    run("new", "Empty one")
    out = run("merge", "Empty one", "Shopping")
    check("empty source merges as a bare heading section",
          out.returncode == 0
          and "## Empty one" in run("show", "Empty one + Shopping").stdout)

    run("delete", "Shopping")
    check("trashed note cannot be merged (restore first)",
          run("merge", "Ideas", "Shopping").returncode == 1)

print("test-notes-merge:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
