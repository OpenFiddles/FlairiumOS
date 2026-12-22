#!/usr/bin/env python3
"""Tests for Flair Notes notebook-wide replace (CI picks this up by name).

Covers `replace <old> <new> [--write] [--json]`: preview writes
nothing, `--write` rewrites only the matched text, line endings and
trailing newlines are kept byte-for-byte, a note with no match is left
byte-for-byte alone, trashed notes stay out and are counted as skipped,
empty `<old>` and `<old> == <new>` are refused, and `--json` lists each
affected note's id, title and places changed. Std Python 3 only: the
binary is compiled directly with rustc (std-only Rust, no cargo).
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


binary = os.environ.get("FLARIUM_NOTES_BIN", "")
if not binary:
    candidates = [shutil.which("rustc"),
                  os.path.expanduser("~/.cargo/bin/rustc"),
                  "/tmp/rust/cargo/bin/rustc"]
    rustc = next((p for p in candidates
                  if p and os.path.exists(p)), "")
    if not rustc:
        print("SKIP binary checks: rustc not found")
        print("test-notes-replace:", "FAIL" if fails else "ok (skipped)")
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
    run_env = dict(os.environ, FLARIUM_NOTES_DIR=notes)

    def run(*args, env=None):
        return subprocess.run([binary, *args], capture_output=True,
                              text=True, env=env or run_env)

    def note_path(note_id):
        return os.path.join(notes, note_id + ".note")

    def read_bytes(note_id):
        with open(note_path(note_id), "rb") as f:
            return f.read()

    # Note files are written directly so the test controls exact bytes
    # (CRLF, no trailing newline, title occurrences).
    os.makedirs(notes, exist_ok=True)
    a_bytes = b"Trip Alpha\r\nCall Alpha today\r\nAlpha again\r\n"
    b_bytes = b"Plain note\nno match here\n"
    c_bytes = b"Only Alpha\nAlpha in body without final newline"
    d_bytes = b"Trashed Alpha\nAlpha should not change"
    for note_id, data in [("a", a_bytes), ("b", b_bytes),
                          ("c", c_bytes)]:
        with open(os.path.join(notes, note_id + ".note"), "wb") as f:
            f.write(data)
    os.makedirs(os.path.join(notes, ".trash"), exist_ok=True)
    with open(os.path.join(notes, ".trash", "d.note"), "wb") as f:
        f.write(d_bytes)

    # --- Refusals: empty old, old == new, missing args, bad option ---
    out = run("replace", "", "Beta")
    check("empty <old> refused (exit 2)", out.returncode == 2 and out.stderr)
    out = run("replace", "Alpha", "Alpha")
    check("<old> equal to <new> refused (exit 2)",
          out.returncode == 2 and out.stderr)
    out = run("replace", "Alpha")
    check("missing arguments refused (exit 2)", out.returncode == 2)
    out = run("replace", "Alpha", "Beta", "--nope")
    check("unknown option refused (exit 2)", out.returncode == 2)
    check("refusals changed nothing",
          read_bytes("a") == a_bytes and read_bytes("c") == c_bytes)

    # --- Preview: writes nothing, human counts notes/places/skipped ---
    out = run("replace", "Alpha", "Beta")
    check("preview exits 0", out.returncode == 0)
    check("preview says places and notes would change",
          "would change 5 place(s) in 2 note(s)" in out.stdout)
    check("preview mentions the skipped trashed note",
          "skipped 1 trashed note(s)" in out.stdout)
    check("preview writes nothing",
          read_bytes("a") == a_bytes and read_bytes("b") == b_bytes
          and read_bytes("c") == c_bytes
          and open(os.path.join(notes, ".trash", "d.note"), "rb").read() == d_bytes)

    # --- JSON preview ---
    out = run("replace", "Alpha", "Beta", "--json")
    try:
        report = json.loads(out.stdout)
    except json.JSONDecodeError:
        report = {}
    check("json preview parses and reports dry_run",
          out.returncode == 0 and report.get("dry_run") is True)
    check("json totals: 2 notes, 5 places, 1 trashed skipped",
          report.get("changed") == 2 and report.get("places") == 5
          and report.get("skippedTrash") == 1)
    by_id = {n.get("id"): n for n in report.get("notes", [])}
    check("json lists id, title and places per changed note",
          set(by_id) == {"a", "c"}
          and by_id["a"].get("title") == "Trip Alpha"
          and by_id["a"].get("places") == 3
          and by_id["c"].get("title") == "Only Alpha"
          and by_id["c"].get("places") == 2)
    check("json preview writes nothing",
          read_bytes("a") == a_bytes and read_bytes("c") == c_bytes)

    # --- Write: only matched text changes, line endings kept ---
    out = run("replace", "Alpha", "Beta", "--write")
    check("write exits 0 and says what changed",
          out.returncode == 0
          and "changed 5 place(s) in 2 note(s)" in out.stdout
          and "skipped 1 trashed note(s)" in out.stdout)
    check("CRLF and all other bytes kept on the matched note",
          read_bytes("a") == a_bytes.replace(b"Alpha", b"Beta"))
    check("no trailing newline added on the matched note",
          read_bytes("c") == c_bytes.replace(b"Alpha", b"Beta"))
    check("note with no match is byte-for-byte unchanged",
          read_bytes("b") == b_bytes)
    check("trashed note untouched and stays in trash",
          open(os.path.join(notes, ".trash", "d.note"), "rb").read() == d_bytes)

    # --- JSON write on a second pass ---
    out = run("replace", "Beta", "Gamma", "--write", "--json")
    report = json.loads(out.stdout)
    check("json write reports dry_run false and counts",
          out.returncode == 0 and report.get("dry_run") is False
          and report.get("changed") == 2 and report.get("places") == 5
          and report.get("skippedTrash") == 1)
    check("second write replaced only Beta",
          read_bytes("a") == a_bytes.replace(b"Alpha", b"Gamma")
          and read_bytes("b") == b_bytes)

    # --- Empty <new> is allowed (deletes the word) ---
    out = run("replace", "Gamma", "", "--write")
    check("empty <new> removes the matched text",
          out.returncode == 0
          and read_bytes("a") == a_bytes.replace(b"Alpha", b""))

    # --- No matches: honest zero, nothing written ---
    out = run("replace", "absent", "x", "--json")
    report = json.loads(out.stdout)
    check("no matches reports 0 notes and 0 places",
          out.returncode == 0 and report.get("changed") == 0
          and report.get("places") == 0 and report.get("notes") == [])

    # --- Help lists replace ---
    out = run("--help")
    check("--help lists the replace command",
          out.returncode == 0 and "replace <old> <new>" in out.stdout)

print("test-notes-replace:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
