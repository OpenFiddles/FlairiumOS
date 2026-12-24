#!/usr/bin/env python3
"""Tests for the Notes live word count beside the editor.

The count is a pure QML function mirroring the Rust `stats` rules
(note_stats: whitespace words, code-point chars, trailing newline adds
no line, 200 wpm rounded up). This suite extracts that exact function
from main.qml and runs it under node when available, checks the editor
binds it to the live body with an unsaved-edits marker, and cross-checks
the word count against the real CLI `stats --json` on the same bodies.
No Qt window is opened; this does not claim on-screen proof.
"""
import json
import os
import re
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


qml = open(os.path.join(ROOT, "apps/flarium-notes/qml/main.qml"),
           encoding="utf-8").read()
src = open(os.path.join(ROOT, "apps/flarium-notes/src/main.rs"),
           encoding="utf-8").read()

check("editor binds live count to the body being typed",
      "root.liveStatsText(root.noteBody)" in qml)
check("unsaved edits are named, saved text is not flagged",
      '" \\u00b7 unsaved edits"' in qml
      and "root.currentNote().body !== root.noteBody" in qml)
check("count mirrors the Rust stats rules it names",
      "fn note_stats" in src and "split_whitespace" in src
      and "mirroring the Rust `stats` rules" in qml)

m = re.search(r"// live-stats-start(.*?)// live-stats-end", qml, re.S)
check("live count function is extractable for testing", m is not None)
func = m.group(1) if m else ""

cases = [
    ("", "0 words \u00b7 0 chars \u00b7 0 lines"),
    ("hello", "1 word \u00b7 5 chars \u00b7 1 line, under a minute to read"),
    ("one two\nthree\n", "3 words \u00b7 14 chars \u00b7 2 lines, under a minute to read"),
    ("  spaced   out\twords  ", "3 words \u00b7 22 chars \u00b7 1 line, under a minute to read"),
    ("\U0001F525 fire", "2 words \u00b7 6 chars \u00b7 1 line, under a minute to read"),
    (" ".join(["word"] * 250),
     "250 words \u00b7 1249 chars \u00b7 1 line, about 2 min to read"),
]

node = shutil.which("node") or shutil.which("nodejs")
if node and func:
    js = func + "\nconst cases = %s;\nfor (const c of cases) "
    js += "console.log(liveStatsText(c));\n"
    out = subprocess.run([node, "-e", js % json.dumps([c for c, _ in cases])],
                         capture_output=True, text=True)
    got = out.stdout.splitlines()
    check("live count runs under node", out.returncode == 0)
    for (body, expected), actual in zip(cases, got):
        check("count for %r" % (body[:24] or "empty"), actual == expected)
else:
    print("SKIP node checks: node not found")

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-notes-live-count:", "FAIL" if fails else "all ok (skipped)")
    sys.exit(1 if fails else 0)

with tempfile.TemporaryDirectory() as tmp:
    target = os.path.join(tmp, "target")
    build = subprocess.run(
        [cargo, "build", "--offline", "--manifest-path",
         os.path.join(ROOT, "apps/flarium-notes/Cargo.toml")],
        capture_output=True, text=True,
        env=dict(os.environ, CARGO_TARGET_DIR=target))
    check("flarium-notes builds", build.returncode == 0)
    if build.returncode != 0:
        print(build.stderr[-2000:])
        sys.exit(1)
    binary = os.path.join(target, "debug", "flarium-notes")
    env = dict(os.environ, FLARIUM_NOTES_DIR=os.path.join(tmp, "notes"))
    subprocess.run([binary, "new", "Counted", "one two\nthree"],
                   capture_output=True, text=True, env=env)
    out = subprocess.run([binary, "stats", "Counted", "--json"],
                         capture_output=True, text=True, env=env)
    data = json.loads(out.stdout)
    row = data["notes"][0] if "notes" in data else data
    check("CLI stats agrees: 3 words, 2 lines",
          out.returncode == 0 and row["words"] == 3 and row["lines"] == 2)

print("test-notes-live-count:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
