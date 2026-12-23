#!/usr/bin/env python3
"""Tests for the Flair Store wishlist window (no Qt needed).

Checks that the QML window names the shared wishlist file, shows each of
the three index state words, and has the Save for later button on the
details page. Also checks that `flarium-store wishlist list` and
`flarium-store wishlist list --json` still give the same packages after a
round trip in a temporary state dir. No window can be opened here, so
this script does not claim any on-screen proof.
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


qml_path = os.path.join(ROOT, "apps/flarium-store/qml/main.qml")
with open(qml_path, encoding="utf-8") as fh:
    qml = fh.read()
qml_low = qml.lower()

check("QML names the shared wishlist file", "wishlist.json" in qml)
check("QML shows installed state", '"installed"' in qml_low)
check("QML shows not installed state", '"not installed"' in qml_low)
check("QML shows not in the cached index state",
      '"not in the cached index"' in qml_low)
check("QML has a Wishlist nav entry with count",
      "wishlist (" in qml_low and "wishlistcount()" in qml_low)
check("details page has Save for later button",
      "save for later" in qml_low)
check("saved details package turns into Remove from wishlist",
      "remove from wishlist" in qml_low and "iswishlisted(" in qml_low)
check("QML has a Remove button on wishlist rows",
      "REMOVE" in qml and 'changeWishlist("remove"' in qml)
check("QML has a Browse button on the empty state",
      "BROWSE" in qml and 'showPage("packages")' in qml)
check("QML uses the local bridge wishlist endpoint", '"/wishlist"' in qml)

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-store-wishlist-window:", "FAIL" if fails else "all ok")
    sys.exit(1 if fails else 0)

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
    with open(os.path.join(aircake_dir, "index-cache.json"), "w") as fh:
        json.dump({"packages": {
            "alpha": {"name": "alpha", "version": "1.0"},
            "beta": {"name": "beta", "version": "2.0"}}}, fh)
    with open(os.path.join(aircake_dir, "db.json"), "w") as fh:
        json.dump({"packages": {
            "beta": {"name": "beta", "version": "2.0"}}}, fh)

    def run(*args):
        return subprocess.run([binary, *args], capture_output=True,
                              text=True, env=env)

    for name in ("alpha", "beta", "gamma"):
        out = run("wishlist", "add", name)
        check("add " + name, out.returncode == 0)

    def snapshot():
        text_out = run("wishlist", "list")
        json_out = run("wishlist", "list", "--json")
        check("list exits 0", text_out.returncode == 0)
        check("list --json exits 0", json_out.returncode == 0)
        rows = json.loads(json_out.stdout)["wishlist"]
        text_names = [line.split("\t")[0]
                      for line in text_out.stdout.strip().splitlines() if line]
        return text_names, rows

    names1, rows1 = snapshot()
    check("round trip before: env names", names1 == ["alpha", "beta", "gamma"])
    check("round trip before: json matches names",
          [r["name"] for r in rows1] == names1)
    check("round trip before: states",
          {r["name"]: (r["installed"], r["inIndex"]) for r in rows1} == {
              "alpha": (False, True), "beta": (True, True),
              "gamma": (False, False)})

    out = run("wishlist", "remove", "beta")
    check("remove beta", out.returncode == 0)
    out = run("wishlist", "add", "beta")
    check("re-add beta", out.returncode == 0)

    names2, rows2 = snapshot()
    check("round trip after: same packages", names1 == names2)
    check("round trip after: same list text", names1 == names2)
    check("round trip after: same json rows", rows1 == rows2)
    check("round trip after: list text states still agree",
          "alpha\t1.0\tnot installed" in run("wishlist").stdout
          and "beta\t2.0\tinstalled" in run("wishlist").stdout
          and "gamma\t-\tnot in cached index" in run("wishlist").stdout)

    wishlist_file = os.path.join(state_dir, "wishlist.json")
    with open(wishlist_file) as fh:
        check("wishlist.json holds sorted names",
              json.load(fh) == {"packages": ["alpha", "beta", "gamma"]})

print("test-store-wishlist-window:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
