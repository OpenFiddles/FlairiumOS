#!/usr/bin/env python3
"""Tests for Flair Notes word-goal progress (CI picks this up by name).

`goal <id|title> <target-words> [--json]` is read-only: words, target,
remaining, floored uncapped percent, reached. Bad targets / extra
words exit 2; unknown or trashed notes exit 1. Binary checks run when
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


src = open(os.path.join(ROOT, "apps/flarium-notes/src/main.rs")).read()
check("usage names goal", "goal <id|title> <target-words>" in src)

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-notes-goal:", "FAIL" if fails else "ok (source only)")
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

    run("new", "Draft", " ".join(["word"] * 75))
    run("new", "Empty", "")

    out = run("goal", "Draft", "100")
    check("plain under goal: 75/100, 75%, 25 to go",
          out.returncode == 0 and "75/100 words (75%)" in out.stdout
          and "25 to go" in out.stdout)
    out = run("goal", "draft", "50", "--json")
    data = json.loads(out.stdout)
    check("json over goal uncapped: 150%, reached, 0 remaining",
          data["words"] == 75 and data["target"] == 50
          and data["percent"] == 150 and data["reached"] is True
          and data["remaining"] == 0)
    out = run("goal", "Draft", "75")
    check("exact goal reached, not over",
          "goal reached" in out.stdout and "over" not in out.stdout)
    out = run("goal", "Draft", "60")
    check("over goal names surplus", "15 over" in out.stdout)
    out = run("goal", "Empty", "10", "--json")
    data = json.loads(out.stdout)
    check("empty note: 0%, 10 remaining, not reached",
          data["words"] == 0 and data["percent"] == 0
          and data["remaining"] == 10 and data["reached"] is False)
    out = run("goal", "Draft", "333", "--json")
    check("percent floored: 75/333 = 22%",
          json.loads(out.stdout)["percent"] == 22)

    for bad in ["0", "-5", "many", "10.5", ""]:
        check(f"bad target {bad!r} exits 2",
              run("goal", "Draft", bad).returncode == 2)
    check("missing target exits 2", run("goal", "Draft").returncode == 2)
    check("extra words exit 2",
          run("goal", "Draft", "100", "extra").returncode == 2)
    check("unknown flag exits 2",
          run("goal", "Draft", "100", "--bogus").returncode == 2)
    check("unknown note exits 1",
          run("goal", "Nope", "100").returncode == 1)

    # Read-only: note body unchanged after goal checks.
    out = run("show", "Draft")
    check("goal stored nothing / changed nothing",
          out.stdout.count("word") == 75)

print("test-notes-goal:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
