#!/usr/bin/env python3
"""Tests for the Flair Shot timer countdown (CI picks this up by name).

`delayed` used to sleep silently for any length (even 999999).
Now it counts down visibly on stderr, caps at 60s, and refuses
fractional/negative lengths by name. Capture itself needs a
display, so these checks strip DISPLAY/WAYLAND_DISPLAY and assert
on the countdown, timing and honest capture failure instead.
Binary checks run when cargo is available; without it they SKIP.
"""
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


cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    sys.exit(0)

with tempfile.TemporaryDirectory() as tmp:
    env = dict(os.environ, CARGO_TARGET_DIR=os.path.join(tmp, "target"))
    build = subprocess.run(
        [cargo, "build", "--offline", "--manifest-path",
         os.path.join(ROOT, "apps/flarium-shot/Cargo.toml")],
        capture_output=True, text=True, env=env)
    check("flarium-shot builds", build.returncode == 0)
    if build.returncode != 0:
        print(build.stderr[-2000:])
        sys.exit(1)
    exe = os.path.join(tmp, "target", "debug", "flarium-shot")
    out = os.path.join(tmp, "timed.png")

    def run(*args, **extra):
        run_env = {k: v for k, v in os.environ.items()
                   if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
        run_env.update(extra)
        start = time.monotonic()
        r = subprocess.run([exe, *args], capture_output=True, text=True,
                           env=run_env, timeout=30)
        return r, time.monotonic() - start

    r, took = run("delayed", "2", out)
    check("countdown ticks 2 then 1 then now",
          "capturing in 2" in r.stderr and "capturing in 1" in r.stderr
          and "capturing now" in r.stderr)
    check("countdown actually waits", took >= 2.0)
    check("no display fails honestly after countdown",
          r.returncode == 1 and "capture failed" in r.stderr)
    check("stdout stays clean on failure", r.stdout == "")

    r, took = run("timer", "1", out)
    check("timer alias counts down", "capturing in 1" in r.stderr
          and took >= 1.0)

    r, took = run("delayed", "0", out)
    check("zero timer fires at once, no countdown lines",
          took < 1.0 and "capturing in" not in r.stderr
          and r.returncode == 1)

    r, took = run("delayed", "61", out)
    check("over-60 timer refused fast, by name",
          r.returncode == 2 and took < 1.0 and "60s" in r.stderr)

    r, took = run("delayed", "-1", out)
    check("negative timer refused, not a filename",
          r.returncode == 2 and "whole seconds" in r.stderr)

    r, took = run("delayed", "2.5", out)
    check("fractional timer refused", r.returncode == 2)

    r, took = run("timer")
    check("timer without secs shows usage", r.returncode == 2
          and "timer <secs>" in r.stderr)

    r, took = run("delayed", "1", out, FLARIUM_SHOT_COUNTDOWN="0")
    check("countdown can be silenced, wait unchanged",
          "capturing in" not in r.stderr and took >= 1.0)

    r, _ = run("--help")
    check("usage lists timer", "timer <secs>" in r.stdout)

print("FAILURES:", fails) if fails else print("all shot-timer checks pass")
sys.exit(1 if fails else 0)
