#!/usr/bin/env python3
"""Tests for Flair Notes checklist progress (CI picks this up by name).

`stats` reports markdown task progress (`- [ ]` / `- [x]`) per live
note and in totals, plain and `--json`; the window list shows the same
done/total. Fenced code blocks, inline markers and malformed markers
never count. Plain `list` stays id + title. Binary checks run when
cargo is available; without it they print SKIP.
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
check("QML list shows checklist progress",
      "modelData.checklist_done" in qml and "modelData.checklist_total" in qml)
src = open(os.path.join(ROOT, "apps/flarium-notes/src/main.rs")).read()
check("window data carries checklist counts",
      "checklist_done" in src and "checklist_total" in src)

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-notes-checklist:", "FAIL" if fails else "ok (source only)")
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

    run("new", "Groceries",
        "- [x] milk\n- [ ] eggs\n  - [X] nested done\n* [ ] star bullet\n"
        "+ [x] plus bullet\nplain line")
    run("new", "No tasks", "just words here")
    run("new", "Fakes",
        "see - [ ] inline\n- [] empty brackets\n- [y] wrong mark\n"
        "- [ ]nospace\n-[ ] no bullet space\n"
        "```\n- [x] fenced example\n```\n- [ ] real one")

    out = run("stats", "--json")
    data = json.loads(out.stdout)
    by_title = {n["title"]: n for n in data["notes"]}
    check("mixed bullets + nested + [X]: 3/5 done",
          by_title["Groceries"]["checklist_done"] == 3
          and by_title["Groceries"]["checklist_total"] == 5)
    check("no tasks: 0/0",
          by_title["No tasks"]["checklist_done"] == 0
          and by_title["No tasks"]["checklist_total"] == 0)
    check("fakes never count, real one does: 0/1",
          by_title["Fakes"]["checklist_done"] == 0
          and by_title["Fakes"]["checklist_total"] == 1)
    check("totals add up: 3/6",
          data["totals"]["checklist_done"] == 3
          and data["totals"]["checklist_total"] == 6)

    out = run("stats", "Groceries")
    check("plain stats names checklist",
          out.returncode == 0 and "checklist 3/5 done" in out.stdout)
    out = run("stats", "No tasks")
    check("plain stats omits checklist when none",
          out.returncode == 0 and "checklist" not in out.stdout)
    out = run("stats")
    check("plain totals name checklist",
          "3 notes" in out.stdout and "checklist 3/6 done" in out.stdout)

    out = run("list")
    check("list format unchanged (id + title only)",
          all(len(line.split("\t")) == 2
              for line in out.stdout.strip().splitlines()))

    groceries_id = by_title["Groceries"]["id"]
    run("delete", groceries_id)
    out = run("stats", "--json")
    data = json.loads(out.stdout)
    check("trashed note excluded from checklist totals",
          data["totals"]["checklist_done"] == 0
          and data["totals"]["checklist_total"] == 1)

print("test-notes-checklist:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
