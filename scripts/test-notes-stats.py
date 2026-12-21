#!/usr/bin/env python3
"""Tests for Flair Notes word count + reading time (CI picks this up by name).

`stats [id|title] [--json]` counts words/chars/lines per live note with a
200-words-a-minute reading estimate rounded up to whole seconds. Empty
notes read in 0 seconds, trashed notes are excluded, and the window list
shows the same counts. Binary checks run when cargo is available;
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


qml = open(os.path.join(ROOT, "apps/flarium-notes/qml/main.qml")).read()
check("QML list shows words + reading time",
      "modelData.words" in qml and "modelData.reading_seconds" in qml)

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-notes-stats:", "FAIL" if fails else "ok (QML only)")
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

    out = run("stats", "--json")
    data = json.loads(out.stdout)
    check("no notes: zero totals",
          out.returncode == 0 and data["totals"]["notes"] == 0
          and data["totals"]["words"] == 0)

    run("new", "Empty", "")
    run("new", "Short", "one two three")
    run("new", "Long", " ".join(["word"] * 201))
    run("new", "Lines", "héllo wörld\nsecond line here")

    out = run("stats", "--json")
    data = json.loads(out.stdout)
    by_title = {n["title"]: n for n in data["notes"]}
    check("empty note: 0 words, 0 seconds, 0 lines",
          by_title["Empty"]["words"] == 0
          and by_title["Empty"]["reading_seconds"] == 0
          and by_title["Empty"]["lines"] == 0)
    check("short note: 3 words, 1 second (rounded up)",
          by_title["Short"]["words"] == 3
          and by_title["Short"]["reading_seconds"] == 1)
    check("201 words: 61 seconds at 200 wpm",
          by_title["Long"]["words"] == 201
          and by_title["Long"]["reading_seconds"] == 61)
    check("unicode body: words/chars/lines counted by character",
          by_title["Lines"]["words"] == 5
          and by_title["Lines"]["chars"] == len("héllo wörld\nsecond line here")
          and by_title["Lines"]["lines"] == 2)
    check("totals add up",
          data["totals"]["notes"] == 4
          and data["totals"]["words"] == 209
          and data["totals"]["reading_seconds"] == 64)

    out = run("stats", "short")
    check("stats by title, case-insensitive, plain words",
          out.returncode == 0 and "3 words, under a minute" in out.stdout)
    out = run("stats", "Long")
    check("long note says about 2 min", "about 2 min" in out.stdout)
    out = run("stats", "nope")
    check("unknown note errors honestly", out.returncode != 0)

    out = run("list")
    check("list format unchanged (id + title only)",
          all(len(line.split("\t")) == 2
              for line in out.stdout.strip().splitlines()))

    short_id = by_title["Short"]["id"]
    run("delete", short_id)
    out = run("stats", "--json")
    data = json.loads(out.stdout)
    check("trashed note excluded from stats",
          data["totals"]["notes"] == 3
          and all(n["title"] != "Short" for n in data["notes"]))

print("test-notes-stats:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
