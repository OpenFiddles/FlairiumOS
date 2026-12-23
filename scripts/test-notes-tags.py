#!/usr/bin/env python3
"""Tests for Flair Notes tags (CI picks this up by name).

`tags [tag] [--json]` is a read-only #tag index over live notes.
Headings, issue numbers, mid-word hashes and fenced-code tags never
count; names fold to lowercase; a note counts once per tag; trashed
notes stay out. Binary checks run when cargo is available; without
it they print SKIP.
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
    print("test-notes-tags: ok (skipped)")
    sys.exit(0)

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
    notes_dir = os.path.join(tmp, "notes")
    run_env = dict(os.environ, FLARIUM_NOTES_DIR=notes_dir)

    def run(*args):
        return subprocess.run([binary, *args], capture_output=True,
                              text=True, env=run_env)

    run("new", "Trip", "# Trip plan\npacking #Travel and #travel again\n"
        "see issue #123 and C# notes, a#b mid-word\n"
        "```\n#code-tag in a fence\n```\n(#paren) end #trip-")
    run("new", "Food", "recipes #travel #food")
    run("new", "Gone", "secret #travel #ghost")
    gone_id = [l.split("\t")[0] for l in run("list").stdout.splitlines()
               if "Gone" in l][0]
    run("delete", gone_id)

    out = run("tags", "--json")
    data = json.loads(out.stdout)
    by_tag = {r["tag"]: [n["title"] for n in r["notes"]] for r in data["tags"]}
    check("index: lowercase fold, dedupe, fakes excluded",
          out.returncode == 0 and by_tag == {
              "travel": ["Food", "Trip"] if by_tag.get("travel", [None])[0] == "Food"
                        else ["Trip", "Food"],
              "food": ["Food"], "paren": ["Trip"], "trip": ["Trip"]})
    check("most-used first", data["tags"][0]["tag"] == "travel"
          and len(data["tags"][0]["notes"]) == 2)
    check("trashed note out, counted skipped",
          "ghost" not in by_tag and data["skippedTrash"] == 1)

    out = run("tags", "#TRAVEL", "--json")
    data = json.loads(out.stdout)
    check("one tag, # optional, case folded",
          out.returncode == 0 and len(data["tags"]) == 1
          and data["tags"][0]["tag"] == "travel")
    out = run("tags", "nope")
    check("unused tag says so, exit 0",
          out.returncode == 0 and "no live note is tagged #nope" in out.stdout)
    check("numeric tag refused exit 2", run("tags", "123").returncode == 2)
    check("extra args refused exit 2", run("tags", "a", "b").returncode == 2)
    check("unknown flag refused exit 2", run("tags", "--bogus").returncode == 2)

    plain = run("tags").stdout
    check("plain lists tag + count + summary",
          "#travel\t2 notes" in plain and "4 tags across 2 live notes" in plain)

print("test-notes-tags:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
