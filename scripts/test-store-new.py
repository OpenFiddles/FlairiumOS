#!/usr/bin/env python3
"""Tests for `flarium-store new` -- new since last visit (CI picks this up).

The snapshot is local-only (user state dir): a first visit flags nothing,
later visits name new / version-changed / gone packages, --peek never
marks seen, an unreadable snapshot starts fresh instead of flooding, and
no cached index is an honest error that touches no snapshot.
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
    print("test-store-new: ok (skipped)")
    sys.exit(0)


def write_index(aircake_dir, pkgs):
    with open(os.path.join(aircake_dir, "index-cache.json"), "w") as fh:
        json.dump({"packages": {
            name: {"name": name, "version": ver, "description": name}
            for name, ver in pkgs.items()}}, fh)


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
    snapshot = os.path.join(state_dir, "seen-index.json")

    def run(*args):
        return subprocess.run([binary, *args], capture_output=True,
                              text=True, env=env)

    # No index yet: honest error, no snapshot created.
    out = run("new")
    check("no index exits 1", out.returncode == 1)
    check("no index says so", "no cached index" in out.stderr)
    check("no index touches no snapshot", not os.path.exists(snapshot))

    # First visit: nothing flagged, snapshot recorded.
    write_index(aircake_dir, {"alpha": "1.0", "beta": "2.0"})
    out = run("new", "--json")
    data = json.loads(out.stdout)
    check("first visit exits 0", out.returncode == 0)
    check("first visit flagged as such", data["firstVisit"] is True)
    check("first visit flags nothing new",
          data["new"] == [] and data["changed"] == [] and data["gone"] == [])
    check("first visit marks seen", data["seenMarked"] is True
          and os.path.exists(snapshot))

    # Second visit, same index: quiet.
    out = run("new")
    check("unchanged index is quiet",
          "Nothing new since your last Store visit." in out.stdout)

    # Index moves: gamma appears, alpha changes version, beta leaves.
    write_index(aircake_dir, {"alpha": "1.1", "gamma": "0.1"})
    out = run("new", "--peek", "--json")
    data = json.loads(out.stdout)
    check("peek sees the new package",
          data["new"] == [{"name": "gamma", "version": "0.1"}])
    check("peek sees the version change, direction unclaimed",
          data["changed"] == [{"name": "alpha", "from": "1.0", "to": "1.1"}])
    check("peek sees the gone package", data["gone"] == ["beta"])
    check("peek does not mark seen", data["seenMarked"] is False)

    # Peek left the snapshot alone, so a real visit reports the same...
    out = run("new")
    check("text form names all three",
          "new\tgamma\t0.1" in out.stdout
          and "changed\talpha\t1.0 -> 1.1" in out.stdout
          and "gone\tbeta" in out.stdout)
    # ...and marks seen, so the next visit is quiet again.
    out = run("new")
    check("visit marks seen", "Nothing new" in out.stdout)

    # Unreadable snapshot: start fresh, never flood.
    with open(snapshot, "w") as fh:
        fh.write("{not json")
    out = run("new", "--json")
    data = json.loads(out.stdout)
    check("unreadable snapshot starts fresh",
          data["firstVisit"] is True and data["snapshotUnreadable"] is True
          and data["new"] == [])
    out = run("new")
    check("fresh snapshot works after repair", "Nothing new" in out.stdout)

print("test-store-new:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
