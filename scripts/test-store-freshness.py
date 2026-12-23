#!/usr/bin/env python3
"""Tests for `flarium-store freshness` (CI picks this up by name).

The honesty card reads only the local cached index: never-checked when
there is no cache, unreadable when it cannot be parsed, otherwise the
cache age band. It must never claim packages are up to date.
Binary checks run when cargo is available; without it they print SKIP.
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
    print("test-store-freshness: ok (skipped)")
    sys.exit(0)

NOW = 1_800_000_000
INDEX = {"packages": {
    "alpha": {"name": "alpha", "version": "1.0"},
    "beta": {"name": "beta", "version": "2.0"},
}}

with tempfile.TemporaryDirectory() as tmp:
    target = os.path.join(tmp, "target")
    env = dict(os.environ, CARGO_TARGET_DIR=target)
    build = subprocess.run(
        [cargo, "build", "--offline", "--manifest-path",
         os.path.join(ROOT, "apps/flarium-store/Cargo.toml")],
        capture_output=True, text=True, env=env)
    check("flarium-store builds", build.returncode == 0)
    if build.returncode != 0:
        print(build.stderr[-2000:])
        sys.exit(1)
    binary = os.path.join(target, "debug", "flarium-store")

    aircake_dir = os.path.join(tmp, "aircake")
    os.makedirs(aircake_dir)
    run_env = dict(os.environ, FLARIUM_AIRCAKE_DIR=aircake_dir,
                   FLARIUM_STORE_NOW_EPOCH=str(NOW))
    cache = os.path.join(aircake_dir, "index-cache.json")

    def run(*args):
        return subprocess.run([binary] + list(args),
                              capture_output=True, text=True, env=run_env)

    out = run("freshness")
    check("no cache -> never checked, exit 0",
          out.returncode == 0 and "Never checked" in out.stdout
          and "flarium-store update" in out.stdout)
    check("never claims up to date",
          "cannot say whether packages are up to date" in out.stdout)
    out = run("freshness", "--json")
    data = json.loads(out.stdout)
    check("never json", data == {"state": "never-checked", "freshness": "never",
          "checkedAtEpoch": None, "ageSeconds": None,
          "packageCount": None, "upToDate": None})

    def write_cache(body, mtime):
        with open(cache, "w") as fh:
            fh.write(body)
        os.utime(cache, (mtime, mtime))

    write_cache(json.dumps(INDEX), NOW - 3 * 3600)
    before = (open(cache).read(), os.stat(cache).st_mtime)
    out = run("freshness")
    check("3h cache -> fresh words + count",
          out.returncode == 0 and "last checked 3 hours ago" in out.stdout
          and "2 packages in the cached index" in out.stdout)
    out = run("freshness", "--json")
    data = json.loads(out.stdout)
    check("fresh json", data["state"] == "cached"
          and data["freshness"] == "fresh"
          and data["checkedAtEpoch"] == NOW - 3 * 3600
          and data["ageSeconds"] == 3 * 3600
          and data["packageCount"] == 2 and data["upToDate"] is None)
    check("read-only: cache untouched",
          (open(cache).read(), os.stat(cache).st_mtime) == before)

    write_cache(json.dumps(INDEX), NOW - 3 * 86400)
    data = json.loads(run("freshness", "--json").stdout)
    check("3d cache -> aging", data["freshness"] == "aging")

    write_cache(json.dumps(INDEX), NOW - 9 * 86400)
    out = run("freshness")
    data = json.loads(run("freshness", "--json").stdout)
    check("9d cache -> stale + update hint",
          data["freshness"] == "stale" and "over a week old" in out.stdout)

    write_cache(json.dumps(INDEX), NOW + 3600)
    out = run("freshness")
    data = json.loads(run("freshness", "--json").stdout)
    check("future timestamp -> age unknown, never negative",
          data["freshness"] == "unknown" and data["ageSeconds"] is None
          and "in the future" in out.stdout)

    write_cache("{not json", NOW - 3600)
    out = run("freshness")
    check("corrupt cache -> unreadable exit 1",
          out.returncode == 1 and "could not be read" in out.stdout)
    out = run("freshness", "--json")
    data = json.loads(out.stdout)
    check("unreadable json still printed, count null",
          out.returncode == 1 and data["state"] == "unreadable"
          and data["packageCount"] is None and data["upToDate"] is None)

    write_cache('{"packages": [1, 2]}', NOW - 3600)
    out = run("freshness", "--json")
    check("non-map packages -> unreadable, not zero",
          out.returncode == 1
          and json.loads(out.stdout)["state"] == "unreadable")

    for bad in (["freshness", "--bogus"], ["freshness", "extra"]):
        out = run(*bad)
        check(f"bad args refused: {' '.join(bad)}", out.returncode == 2)

print("test-store-freshness:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
