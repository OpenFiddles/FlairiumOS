#!/usr/bin/env python3
"""Tests for Flair Notes pin-to-top (CI picks this up by name).

`pin <id|title>` keeps a note at the top of the list (pinned group first,
newest-first inside each group); `unpin` puts it back. Pins live in a
`.pinned` sidecar, pinning twice is a no-op, a trashed note loses its
pin so restore never resurrects one silently, and hostile sidecar lines
(blank, duplicate, path-like, unknown) are ignored. Binary checks run
when cargo is available; without it they print SKIP.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = 0


def check(name, cond):
    global fails
    print(("ok  " if cond else "FAIL"), name)
    if not cond:
        fails += 1


qml = open(os.path.join(ROOT, "apps/flarium-notes/qml/main.qml")).read()
check("QML list marks pinned notes", "modelData.pinned" in qml)

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-notes-pin:", "FAIL" if fails else "ok (QML only)")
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
        return [line.split("\t", 1)[1]
                for line in run("list").stdout.strip().splitlines() if line]

    run("new", "Old favourite", "the one I live in")
    time.sleep(1.1)
    run("new", "Newer", "fresh")
    check("newest first before pinning", titles() == ["Newer", "Old favourite"])

    out = run("pin", "old favourite")
    check("pin by title, case-insensitive",
          out.returncode == 0 and out.stdout.startswith("pinned "))
    check("pinned note lists first", titles() == ["Old favourite", "Newer"])

    out = run("pin", "Old favourite")
    check("pinning twice is an honest no-op",
          out.returncode == 0 and "already pinned" in out.stdout
          and titles() == ["Old favourite", "Newer"])

    data = json.loads(run("stats", "--json").stdout)
    by_title = {n["title"]: n for n in data["notes"]}
    check("stats json reports pinned honestly",
          by_title["Old favourite"]["pinned"] is True
          and by_title["Newer"]["pinned"] is False)

    out = run("pin", "nope")
    check("pinning an unknown note errors", out.returncode != 0)
    out = run("pin")
    check("pin without a note is a usage error", out.returncode == 2)

    # Hostile sidecar: blank, duplicate, path-like and unknown lines.
    old_id = by_title["Old favourite"]["id"]
    with open(os.path.join(notes, ".pinned"), "w") as f:
        f.write("\n../escape\n%s\n%s\nghost-id\n" % (old_id, old_id))
    check("hostile .pinned lines ignored, real pin kept",
          titles() == ["Old favourite", "Newer"])

    out = run("unpin", "Old favourite")
    check("unpin restores newest-first",
          out.returncode == 0 and titles() == ["Newer", "Old favourite"])
    out = run("unpin", "Old favourite")
    check("unpinning an unpinned note is an honest no-op",
          out.returncode == 0 and "not pinned" in out.stdout)

    run("pin", "Old favourite")
    run("delete", old_id)
    check("trashed note leaves the list", titles() == ["Newer"])
    run("restore", old_id)
    data = json.loads(run("stats", "--json").stdout)
    restored = {n["title"]: n for n in data["notes"]}["Old favourite"]
    check("restore does not resurrect the pin",
          restored["pinned"] is False and titles()[0] == "Newer")

print("test-notes-pin:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
