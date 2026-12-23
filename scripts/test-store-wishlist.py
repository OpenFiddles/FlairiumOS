#!/usr/bin/env python3
"""Tests for `flarium-store wishlist` -- save-for-later (CI picks this up).

The wishlist is local-only (user state dir): add/remove/list, duplicates
are a quiet no-op, listing joins against the cached index and installed
db (installed / not installed / not in cached index), invalid names are
refused, and an unreadable wishlist file errors without being overwritten.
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
    print("test-store-wishlist: ok (skipped)")
    sys.exit(0)

with tempfile.TemporaryDirectory() as tmp:
    target = os.path.join(tmp, "target")
    build = subprocess.run(
        [cargo, "build", "--offline", "--manifest-path",
         os.path.join(ROOT, "apps/flarium-store/Cargo.toml")],
        capture_output=True, text=True,
        env=dict(os.environ, CARGO_TARGET_DIR=target))
    check("flarium-store builds", build.returncode == 0)
    if build.returncode != 0:
        print(build.stderr[-2000:])
        sys.exit(1)
    binary = os.path.join(target, "debug", "flarium-store")
    aircake_dir = os.path.join(tmp, "aircake")
    state_dir = os.path.join(tmp, "state")
    os.makedirs(aircake_dir)
    env = dict(os.environ, FLARIUM_AIRCAKE_DIR=aircake_dir,
               FLARIUM_STORE_STATE_DIR=state_dir)
    wishlist = os.path.join(state_dir, "wishlist.json")

    def run(*args):
        return subprocess.run([binary, *args], capture_output=True,
                              text=True, env=env)

    with open(os.path.join(aircake_dir, "index-cache.json"), "w") as fh:
        json.dump({"packages": {
            "alpha": {"name": "alpha", "version": "1.0"},
            "beta": {"name": "beta", "version": "2.0"}}}, fh)
    with open(os.path.join(aircake_dir, "db.json"), "w") as fh:
        json.dump({"packages": {
            "beta": {"name": "beta", "version": "2.0"}}}, fh)

    out = run("wishlist")
    check("empty wishlist says so", out.returncode == 0
          and "wishlist is empty" in out.stdout)
    out = run("wishlist", "--json")
    check("empty wishlist json", json.loads(out.stdout) == {"wishlist": []})

    out = run("wishlist", "add", "alpha")
    check("add known package", out.returncode == 0
          and "Added alpha" in out.stdout and "not in" not in out.stdout)
    out = run("wishlist", "add", "gamma")
    check("add unknown package is honest", out.returncode == 0
          and "not in the cached index yet" in out.stdout)
    out = run("wishlist", "add", "beta")
    check("add installed package", out.returncode == 0)
    out = run("wishlist", "add", "alpha")
    check("duplicate add is a quiet no-op", out.returncode == 0
          and "already on your wishlist" in out.stdout)
    with open(wishlist) as fh:
        saved = json.load(fh)
    check("saved sorted, deduped",
          saved == {"packages": ["alpha", "beta", "gamma"]})

    out = run("wishlist", "list", "--json")
    rows = {r["name"]: r for r in json.loads(out.stdout)["wishlist"]}
    check("list json alpha", rows["alpha"] == {
        "name": "alpha", "version": "1.0",
        "installed": False, "inIndex": True})
    check("list json beta installed", rows["beta"]["installed"] is True)
    check("list json gamma unknown", rows["gamma"] == {
        "name": "gamma", "version": None,
        "installed": False, "inIndex": False})
    out = run("wishlist")
    check("list text states", "alpha\t1.0\tnot installed" in out.stdout
          and "beta\t2.0\tinstalled" in out.stdout
          and "gamma\t-\tnot in cached index" in out.stdout)

    out = run("wishlist", "add", "Bad Name!")
    check("invalid name refused", out.returncode == 2)
    out = run("wishlist", "add")
    check("add without package refused", out.returncode == 2)
    out = run("wishlist", "bogus")
    check("unknown action refused", out.returncode == 2)

    out = run("wishlist", "remove", "alpha")
    check("remove works", out.returncode == 0
          and "Removed alpha" in out.stdout)
    out = run("wishlist", "remove", "alpha")
    check("remove absent exits 1", out.returncode == 1
          and "not on your wishlist" in out.stderr)

    with open(wishlist, "w") as fh:
        fh.write("{not json")
    out = run("wishlist", "add", "delta")
    check("unreadable wishlist errors", out.returncode == 1
          and "leaving it untouched" in out.stderr)
    with open(wishlist) as fh:
        check("unreadable wishlist not overwritten", fh.read() == "{not json")

print("test-store-wishlist:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
