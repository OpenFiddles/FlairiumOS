#!/usr/bin/env python3
"""Tests for Flair Notes undoable delete (CI picks this up by name).

Delete must move a note into .trash/, never erase it: `trash` lists it,
`restore` brings it back (fresh id rather than overwriting a live note),
and a trashed note is invisible to list/show/search. Binary checks run
when cargo is available; without it they print SKIP.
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


qml = open(os.path.join(ROOT, "apps/flarium-notes/qml/main.qml")).read()
check("QML button says TRASH, not DELETE", '"TRASH"' in qml and '"DELETE"' not in qml)

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-notes-trash:", "FAIL" if fails else "ok (QML only)")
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

    out = run("trash")
    check("empty trash says so", out.returncode == 0 and "empty" in out.stdout)

    out = run("new", "Shopping", "oat milk")
    check("new note created", out.returncode == 0)
    note_id = os.path.basename(out.stdout.strip())[:-len(".note")]

    out = run("delete", note_id)
    check("delete trashes, does not erase",
          out.returncode == 0 and out.stdout.startswith("trashed ")
          and os.path.isfile(os.path.join(notes, ".trash", note_id + ".note"))
          and not os.path.exists(os.path.join(notes, note_id + ".note")))
    check("list hides trashed note", note_id not in run("list").stdout)
    check("search hides trashed note", note_id not in run("search", "oat").stdout)
    check("show cannot see trashed note", run("show", note_id).returncode != 0)
    out = run("trash")
    check("trash lists it", note_id in out.stdout and "Shopping" in out.stdout)

    out = run("restore", "Shopping")
    check("restore by title brings it back",
          out.returncode == 0 and "oat milk" in run("show", note_id).stdout
          and not os.path.exists(os.path.join(notes, ".trash", note_id + ".note")))

    # Delete again, recreate a live note with the same id, then restore:
    # the restored copy must get a fresh id, never overwrite the live one.
    run("delete", note_id)
    run("save", note_id, "Shopping", "new list")
    out = run("restore", note_id)
    check("restore never overwrites a live note",
          out.returncode == 0 and "restored" in out.stdout
          and "new list" in run("show", note_id).stdout
          and run("list").stdout.count("Shopping") == 2
          and "oat milk" in run(
              "show", out.stdout.strip().split()[-1]).stdout)

    check("delete of unknown note fails honestly",
          run("delete", "no-such-note").returncode != 0)
    check("restore of unknown note fails honestly",
          run("restore", "no-such-note").returncode != 0)
    check("path-traversal delete cannot escape",
          run("delete", "../notes").returncode != 0
          and os.path.isdir(notes))

print("test-notes-trash:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
