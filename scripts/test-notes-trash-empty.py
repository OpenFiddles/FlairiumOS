#!/usr/bin/env python3
"""Tests for Flair Notes trash emptying (CI picks this up by name).

Covers `trash --empty`, `--older-than <days>`, `--dry-run`, `--json`,
bad `--older-than` values, live notes staying untouched, pins dropping,
and symlinks/non-note files in .trash being ignored. Std Python 3 only:
the binary is compiled directly with rustc (std-only Rust, no cargo).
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
check("QML has EMPTY TRASH action with confirmation",
      "EMPTY TRASH" in qml and "empty-trash" in qml
      and "confirmEmpty" in qml and "DELETE" not in qml)

binary = os.environ.get("FLARIUM_NOTES_BIN", "")
if not binary:
    rustc = (shutil.which("rustc")
             or os.path.expanduser("~/.cargo/bin/rustc")
             or "/tmp/rust/cargo/bin/rustc")
    if not os.path.exists(rustc):
        print("SKIP binary checks: rustc not found")
        print("test-notes-trash-empty:", "FAIL" if fails else "ok (QML only)")
        sys.exit(1 if fails else 0)

with tempfile.TemporaryDirectory() as tmp:
    if not binary:
        binary = os.path.join(tmp, "flarium-notes")
        build_env = dict(os.environ,
                         CARGO_MANIFEST_DIR=os.path.join(ROOT, "apps/flarium-notes"))
        if rustc.startswith("/tmp/rust/"):
            build_env.setdefault("RUSTUP_HOME", "/tmp/rust/rustup")
            build_env.setdefault("CARGO_HOME", "/tmp/rust/cargo")
        build = subprocess.run(
            [rustc, "--edition", "2021", "-O",
             os.path.join(ROOT, "apps/flarium-notes/src/main.rs"),
             "-o", binary],
            capture_output=True, text=True, env=build_env)
        check("flarium-notes builds with rustc", build.returncode == 0)
        if build.returncode != 0:
            print(build.stderr[-2000:])
            sys.exit(1)

    notes = os.path.join(tmp, "notes")
    trash = os.path.join(notes, ".trash")
    run_env = dict(os.environ, FLARIUM_NOTES_DIR=notes)

    def run(*args):
        return subprocess.run([binary, *args], capture_output=True,
                              text=True, env=run_env)

    def trash_notes():
        if not os.path.isdir(trash):
            return []
        return sorted(n for n in os.listdir(trash)
                      if n.endswith(".note")
                      and os.path.isfile(os.path.join(trash, n))
                      and not os.path.islink(os.path.join(trash, n)))

    def make_notes(count, prefix):
        made = []
        for i in range(count):
            title = f"{prefix} {i + 1}"
            out = run("new", title, f"body for {title}")
            check(f"new note {title}", out.returncode == 0)
            note_id = os.path.basename(out.stdout.strip())[:-len(".note")]
            made.append((note_id, title))
        return made

    # --- Phase 1: dry-run lists and removes nothing, then --empty --json ---
    live_id, live_title = make_notes(1, "Live")[0]
    trashed = make_notes(2, "Gone")
    for note_id, _ in trashed:
        out = run("delete", note_id)
        check(f"trash {note_id}", out.returncode == 0)

    live_path = os.path.join(notes, live_id + ".note")
    live_before = open(live_path).read()
    trashed_ids = [i for i, _ in trashed]
    trashed_titles = [t for _, t in trashed]
    trash_before = trash_notes()
    check("two trashed notes on disk before dry-run",
          len(trash_before) == 2
          and all(i + ".note" in trash_before for i in trashed_ids))
    sizes_before = {
        n: os.path.getsize(os.path.join(trash, n)) for n in trash_before}

    out = run("trash", "--empty", "--dry-run")
    check("dry-run exits 0", out.returncode == 0)
    check("dry-run lists both ids and titles",
          all(i in out.stdout for i in trashed_ids)
          and all(t in out.stdout for t in trashed_titles))
    check("dry-run removes nothing",
          trash_notes() == trash_before
          and os.path.isfile(live_path))

    # Pin lines for trashed notes (plus the live note) must drop on removal.
    with open(os.path.join(notes, ".pinned"), "w") as f:
        f.write("\n".join(trashed_ids + [live_id]) + "\n")

    out = run("trash", "--empty", "--json")
    check("empty --json exits 0", out.returncode == 0)
    try:
        report = json.loads(out.stdout)
    except json.JSONDecodeError:
        report = {}
    check("empty --json prints a real result",
          isinstance(report, dict)
          and report.get("removed") == 2
          and report.get("kept") == 0
          and report.get("bytes") == sum(sizes_before.values()))
    removed_notes = report.get("removed_notes", [])
    check("json lists id and title of each removed note",
          sorted(n.get("id") for n in removed_notes) == sorted(trashed_ids)
          and sorted(n.get("title") for n in removed_notes)
          == sorted(trashed_titles))
    check("both trashed notes are gone from disk", trash_notes() == [])
    check("json counts match files on disk",
          report.get("removed") == 2
          and report.get("kept") == len(trash_notes())
          and report.get("bytes") == sum(sizes_before.values()))
    check("live note is untouched",
          os.path.isfile(live_path)
          and open(live_path).read() == live_before
          and live_id in run("list").stdout)
    pins_after = open(os.path.join(notes, ".pinned")).read().split()
    check("pins for removed notes are dropped, live pin stays",
          live_id in pins_after
          and all(i not in pins_after for i in trashed_ids))

    # --- Phase 2: --older-than 30 keeps a fresh trashed note ---
    old_id, old_title = make_notes(1, "Old")[0]
    new_id, new_title = make_notes(1, "Fresh")[0]
    run("delete", old_id)
    run("delete", new_id)
    old_path = os.path.join(trash, old_id + ".note")
    new_path = os.path.join(trash, new_id + ".note")
    old_time = time.time() - 45 * 86400
    os.utime(old_path, (old_time, old_time))

    out = run("trash", "--empty", "--older-than", "30", "--json")
    check("older-than 30 exits 0", out.returncode == 0)
    report = json.loads(out.stdout)
    check("older-than 30 removes only the old note",
          report.get("removed") == 1
          and report.get("kept") == 1
          and [n.get("id") for n in report.get("removed_notes", [])] == [old_id]
          and not os.path.exists(old_path)
          and os.path.isfile(new_path))

    # --- Phase 3: --older-than 0 removes the remaining trashed note ---
    out = run("trash", "--empty", "--older-than", "0", "--json")
    check("older-than 0 exits 0", out.returncode == 0)
    report = json.loads(out.stdout)
    check("older-than 0 removes the remaining note",
          report.get("removed") == 1
          and report.get("kept") == 0
          and [n.get("id") for n in report.get("removed_notes", [])] == [new_id]
          and trash_notes() == []
          and os.path.isfile(live_path))
    check("live note still untouched after older-than runs",
          open(live_path).read() == live_before)

    # --- Phase 4: bad --older-than values refuse and change nothing ---
    bad_id, _ = make_notes(1, "Bad")[0]
    run("delete", bad_id)
    bad_path = os.path.join(trash, bad_id + ".note")
    for value in ("1.5", "abc"):
        out = run("trash", "--empty", "--older-than", value, "--json")
        check(f"bad --older-than {value} is refused with non-zero exit",
              out.returncode != 0 and "older-than" in out.stderr
              and "whole number" in out.stderr)
        check(f"bad --older-than {value} changes nothing",
              os.path.isfile(bad_path) and trash_notes() == [bad_id + ".note"]
              and out.stdout.strip() == "")
    out = run("trash", "--empty", "--older-than", "1.5")
    check("bad --older-than without --json is refused too",
          out.returncode != 0 and os.path.isfile(bad_path))

    # --- Phase 5: symlinks and non-note files in .trash are ignored ---
    os.makedirs(trash, exist_ok=True)
    junk = os.path.join(trash, "keep.txt")
    with open(junk, "w") as f:
        f.write("not a note")
    link = os.path.join(trash, "escape.note")
    os.symlink(live_path, link)
    out = run("trash", "--empty", "--json")
    report = json.loads(out.stdout)
    check("empty removes the real trashed note and ignores junk/symlink",
          out.returncode == 0
          and report.get("removed") == 1
          and [n.get("id") for n in report.get("removed_notes", [])] == [bad_id]
          and not os.path.exists(bad_path)
          and os.path.isfile(junk)
          and os.path.islink(link)
          and os.path.isfile(live_path)
          and open(live_path).read() == live_before)

print("test-notes-trash-empty:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
