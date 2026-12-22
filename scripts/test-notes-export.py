#!/usr/bin/env python3
"""Tests for Flair Notes export (CI picks this up by name).

`export <id|title> [output-dir]` writes one live note as a plain
Markdown file named from the title slug: "# <title>" then the body,
existing files never overwritten (-2, -3, ... suffixes), hostile
titles slugified so nothing escapes the output dir, trashed or
unknown notes refused honestly. Binary checks run when cargo is
available; without it they print SKIP.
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


cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-notes-export:", "FAIL" if fails else "ok (skipped)")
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
    out_dir = os.path.join(tmp, "out")
    run_env = dict(os.environ, FLARIUM_NOTES_DIR=notes)

    def run(*args):
        return subprocess.run([binary, *args], capture_output=True,
                              text=True, env=run_env)

    run("new", "Weekly plan!", "mon gym\ntue code")
    out = run("export", "weekly plan!", out_dir)
    path = os.path.join(out_dir, "weekly-plan.md")
    check("export by title, slug filename",
          out.returncode == 0 and os.path.isfile(path)
          and out.stdout.strip() == f"exported {path}")
    check("markdown is title heading then body, trailing newline",
          open(path).read() == "# Weekly plan!\n\nmon gym\ntue code\n")

    out = run("export", "Weekly plan!", out_dir)
    check("second export never overwrites, takes -2",
          out.returncode == 0
          and os.path.isfile(os.path.join(out_dir, "weekly-plan-2.md"))
          and open(path).read().startswith("# Weekly plan!"))

    with open(os.path.join(out_dir, "weekly-plan-3.md"), "w") as f:
        f.write("keep me")
    run("export", "Weekly plan!", out_dir)
    check("pre-existing -3 kept, export lands on -4",
          open(os.path.join(out_dir, "weekly-plan-3.md")).read() == "keep me"
          and os.path.isfile(os.path.join(out_dir, "weekly-plan-4.md")))

    run("new", "../../etc/passwd", "hostile title body")
    out = run("export", "../../etc/passwd", out_dir)
    check("hostile title slugified inside the output dir",
          out.returncode == 0
          and os.path.isfile(os.path.join(out_dir, "etc-passwd.md")))

    run("new", "Empty one", "")
    run("export", "Empty one", out_dir)
    check("empty note exports heading only, honestly",
          open(os.path.join(out_dir, "empty-one.md")).read()
          == "# Empty one\n\n")

    check("unknown note refused", run("export", "nope", out_dir).returncode == 1)
    check("export needs a key", run("export").returncode == 2)

    note_id = [line.split("\t")[0] for line in
               run("list").stdout.splitlines()
               if line.endswith("\tWeekly plan!")][0]
    run("delete", note_id)
    out = run("export", "Weekly plan!", out_dir)
    check("trashed note cannot be exported (restore first)",
          out.returncode == 1 and "not found" in out.stderr)

print("test-notes-export:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
