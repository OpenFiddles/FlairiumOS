#!/usr/bin/env python3
"""Tests for Flair Notes links (CI picks this up by name).

`links [id|title] [--json]` reads [[Title]] links from live note
bodies: case-insensitive titles, |label form, fenced code excluded,
broken/ambiguous named, backlinks listed, trashed notes out.
"""
import json, os, shutil, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = 0
def check(name, cond):
    global fails
    print(("ok  " if cond else "FAIL"), name)
    if not cond: fails += 1
cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found"); sys.exit(0)
with tempfile.TemporaryDirectory() as tmp:
    target = os.path.join(tmp, "target")
    env = dict(os.environ, CARGO_TARGET_DIR=target)
    b = subprocess.run([cargo, "build", "--offline", "--manifest-path",
        os.path.join(ROOT, "apps/flarium-notes/Cargo.toml")],
        capture_output=True, text=True, env=env)
    check("flarium-notes builds", b.returncode == 0)
    if b.returncode != 0:
        print(b.stderr[-2000:]); sys.exit(1)
    binary = os.path.join(target, "debug", "flarium-notes")
    run_env = dict(os.environ, FLARIUM_NOTES_DIR=os.path.join(tmp, "notes"))
    def run(*a): return subprocess.run([binary, *a], capture_output=True, text=True, env=run_env)
    run("new", "Trip", "see [[Food]] and [[food|snacks]] and [[Nowhere]]\n```\n[[Ghost]]\n```")
    run("new", "Food", "back to [[trip]]")
    run("new", "Food", "second food, no links")
    run("new", "Gone", "[[Trip]] from trash")
    gone = [l.split("\t")[0] for l in run("list").stdout.splitlines() if "Gone" in l][0]
    run("delete", gone)

    out = run("links", "Trip", "--json"); d = json.loads(out.stdout)
    by = {l["target"]: l for l in d["links"]}
    check("label form + dedupe + fence excluded",
          out.returncode == 0 and set(by) == {"Food", "Nowhere"})
    check("shared title is ambiguous, both named",
          by["Food"]["status"] == "ambiguous" and len(by["Food"]["notes"]) == 2)
    check("missing target broken, named",
          by["Nowhere"]["status"] == "broken" and by["Nowhere"]["notes"] == [])
    check("backlinks: live only, trash out + counted",
          [x["title"] for x in d["backlinks"]] == ["Food"] and d["skippedTrash"] == 1)
    out = run("links", "--json"); d = json.loads(out.stdout)
    check("notebook totals honest",
          d["totalLinks"] == 3 and d["brokenLinks"] == 1 and d["skippedTrash"] == 1)
    out = run("links", "Trip")
    check("plain: broken + linked-from lines",
          "broken" in out.stdout and "linked from: Food" in out.stdout)
    check("unknown note exits 1", run("links", "Nope").returncode == 1)
    check("bad option exits 2", run("links", "--bogus").returncode == 2)
    check("read-only: notes unchanged", len(run("list").stdout.splitlines()) == 3)
print("test-notes-links:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
