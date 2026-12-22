#!/usr/bin/env python3
"""Tests for Flair Notes whole-notebook export (CI picks this up by name).

Covers `export --all [output-dir] [--json]`: every live note becomes its
own plain Markdown file, trashed notes are skipped and counted, a second
run into the same folder takes -2 names and leaves the first files
byte-for-byte unchanged, an empty notebook exits 0 with `exported 0
notes`, a plain file as the output path is refused by name, and an
empty-slug title never becomes `.md`. Std Python 3 only: the binary is
compiled directly with rustc (std-only Rust, no cargo).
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
        print("test-notes-export-all:", "FAIL" if fails else "ok (skipped)")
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
    out_dir = os.path.join(tmp, "out")
    run_env = dict(os.environ, FLARIUM_NOTES_DIR=notes)

    def run(*args, env=None):
        return subprocess.run([binary, *args], capture_output=True,
                              text=True, env=env or run_env)

    # Four live notes plus one to trash.
    live_titles = ["Alpha One", "Beta Two", "Gamma Three", "Delta Four"]
    made = {}
    for title in live_titles:
        out = run("new", title, f"body for {title}")
        note_id = os.path.basename(out.stdout.strip())[:-len(".note")]
        made[title] = note_id
    out = run("new", "Trash Me", "goes away")
    trash_id = os.path.basename(out.stdout.strip())[:-len(".note")]
    run("delete", trash_id)

    # --- First run: human output, four live notes, trashed note stays out ---
    out = run("export", "--all", out_dir)
    check("export --all exits 0", out.returncode == 0)
    files = sorted(n for n in os.listdir(out_dir) if n.endswith(".md"))
    check("four live notes became four .md files", len(files) == 4)
    check("trashed note has no file", "trash-me.md" not in files)
    check("each file starts with # <title>",
          all(open(os.path.join(out_dir, f"{t.lower().replace(' ', '-')}.md")).read()
              .startswith(f"# {t}\n\n")
              for t in live_titles))
    check("human output says exported and skipped counts",
          "exported 4 notes" in out.stdout and "skipped 1 trashed" in out.stdout)
    first_bytes = {f: open(os.path.join(out_dir, f), "rb").read() for f in files}

    # --- Second run into the same folder: -2 files, first files untouched ---
    out = run("export", "--all", out_dir, "--json")
    check("second export --all --json exits 0", out.returncode == 0)
    try:
        report = json.loads(out.stdout)
    except json.JSONDecodeError:
        report = {}
    check("json has exported, skippedTrash and bytes",
          isinstance(report, dict)
          and report.get("exported") == 4
          and report.get("skippedTrash") == 1
          and isinstance(report.get("bytes"), int))
    notes_json = report.get("notes", [])
    check("json lists id, title and path for each note",
          len(notes_json) == 4
          and all(set(("id", "title", "path")) <= set(n) for n in notes_json)
          and sorted(n["title"] for n in notes_json) == sorted(live_titles)
          and sorted(n["id"] for n in notes_json) == sorted(made.values()))
    all_files = sorted(n for n in os.listdir(out_dir) if n.endswith(".md"))
    check("second run makes -2 files beside the first four",
          len(all_files) == 8
          and all(f"{t.lower().replace(' ', '-')}-2.md" in all_files
                  for t in live_titles))
    check("first files are byte-for-byte unchanged",
          all(open(os.path.join(out_dir, f), "rb").read() == data
              for f, data in first_bytes.items()))
    check("json counts match the files on disk",
          report.get("exported") == len(notes_json)
          and all(os.path.isfile(n.get("path", "")) for n in notes_json)
          and report.get("bytes") == sum(
              os.path.getsize(n["path"]) for n in notes_json))

    # --- Empty notebook: exported 0 notes, exit 0 ---
    empty_notes = os.path.join(tmp, "empty-notes")
    empty_out = os.path.join(tmp, "empty-out")
    empty_env = dict(os.environ, FLARIUM_NOTES_DIR=empty_notes)
    out = run("export", "--all", empty_out, env=empty_env)
    check("empty notebook exits 0 and prints exported 0 notes",
          out.returncode == 0 and out.stdout.strip() == "exported 0 notes")

    # --- Output path that is a plain file is refused by name ---
    bad_path = os.path.join(tmp, "not-a-dir")
    with open(bad_path, "w") as f:
        f.write("plain file")
    out = run("export", "--all", bad_path)
    check("plain file as output path is refused with a named message",
          out.returncode != 0 and bad_path in out.stderr
          and "not a directory" in out.stderr)
    check("refused output path is left untouched",
          open(bad_path).read() == "plain file")

    # --- Empty-slug title never becomes `.md` ---
    slug_notes = os.path.join(tmp, "slug-notes")
    slug_out = os.path.join(tmp, "slug-out")
    slug_env = dict(os.environ, FLARIUM_NOTES_DIR=slug_notes)
    run("new", "!!!", "no letters here", env=slug_env)
    out = run("export", "--all", slug_out, env=slug_env)
    slug_files = os.listdir(slug_out)
    check("empty-slug title gets a real filename, never .md",
          out.returncode == 0 and len(slug_files) == 1
          and slug_files[0].endswith(".md") and slug_files[0] != ".md")

print("test-notes-export-all:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
