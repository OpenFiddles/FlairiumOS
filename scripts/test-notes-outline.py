#!/usr/bin/env python3
"""Tests for Flair Notes outline (CI picks this up by name).

`outline <id|title> [--json]` lists a long note's markdown headings
with 1-based line numbers for jump-to. Headings inside fenced code
blocks, `#` with no space, seven-plus hashes and empty headings are
plain text, not sections. Binary checks run when cargo is available;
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
    print("test-notes-outline: ok (skipped)")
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
    run_env = dict(os.environ, FLARIUM_NOTES_DIR=os.path.join(tmp, "notes"))

    def run(*args):
        return subprocess.run([binary, *args], capture_output=True,
                              text=True, env=run_env)

    body = "\n".join([
        "# Trip plan",            # 1
        "intro words",            # 2
        "## Packing ##",          # 3 closing hashes stripped
        "#not-a-heading",         # 4 no space
        "####### too deep",       # 5 seven hashes
        "##",                     # 6 empty
        "```sh",                  # 7
        "# shell comment",        # 8 inside fence: not a section
        "~~~",                    # 9 other fence kind is content
        "```",                    # 10
        "### C# notes",           # 11 trailing # in text kept
        "    # indented code",    # 12
        "###### Deepest",         # 13
    ])
    run("new", "Long Note", body)
    run("new", "Plain", "just words\nmore words")

    out = run("outline", "long note", "--json")
    data = json.loads(out.stdout)
    check("outline by title, case-insensitive",
          out.returncode == 0 and data["title"] == "Long Note")
    check("headings with levels + line numbers, fakes excluded",
          data["headings"] == [
              {"level": 1, "text": "Trip plan", "line": 1},
              {"level": 2, "text": "Packing", "line": 3},
              {"level": 3, "text": "C# notes", "line": 11},
              {"level": 6, "text": "Deepest", "line": 13},
          ])

    out = run("outline", "Long Note")
    lines = out.stdout.splitlines()
    check("plain outline indents by level, names the line",
          lines[0] == "Trip plan  (line 1)"
          and lines[1] == "  Packing  (line 3)"
          and lines[3] == "          Deepest  (line 13)")

    out = run("outline", "Plain")
    check("no headings said plainly, still success",
          out.returncode == 0 and "no headings yet" in out.stdout)
    out = run("outline", "Plain", "--json")
    check("no headings: empty json list",
          json.loads(out.stdout)["headings"] == [])

    out = run("outline")
    check("missing note argument refused (exit 2)", out.returncode == 2)
    out = run("outline", "nope")
    check("unknown note errors honestly (exit 1)", out.returncode == 1)

    out = run("outline", data["id"], "--json")
    check("outline by id too",
          json.loads(out.stdout)["headings"][0]["text"] == "Trip plan")

print("test-notes-outline:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
