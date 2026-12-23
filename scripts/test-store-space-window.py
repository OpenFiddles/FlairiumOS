#!/usr/bin/env python3
"""Tests for the Flair Store Space page (CI picks this up by name).

Checks that the QML page has the Space nav entry, the 5/10/20 --top
controls, and shows rows straight from the bridge without re-sorting or
inventing sizes. Then starts the real local Store bridge and compares its
/space reply with `flarium-store space --json --top n` row by row, so the
page and the CLI fail together when order or sizes disagree. No window
can be opened here, so this does not claim any on-screen proof.
"""
import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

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

check("QML has a Space nav entry",
      'root.page === "space"' in qml and 'showPage("space")' in qml)
check("QML asks the local bridge for space rows",
      '"/space?top="' in qml)
check("QML has 5/10/20 top controls",
      "model: [5, 10, 20]" in qml
      and "setSpaceTop(modelData)" in qml)
check("QML shows the recorded total at the top",
      "totalRecordedBytes" in qml and "spaceTotalText()" in qml)
check("QML reads free space the same way as the plan view",
      "freeSpaceText(root.spaceData ? root.spaceData.freeSpace : null)" in qml
      and "freeSpaceText(root.planData.free_space)" in qml)
check("QML shows installed size from the bridge row",
      "root.sizeText(modelData.installedBytes)" in qml)
check("QML marks unrecorded packages as unrecorded",
      "spaceUnrecorded()" in qml and "unrecorded" in qml_low)
check("QML page does not re-sort rows",
      ".sort(" not in qml[qml.find("function spaceRows()"):qml.find("function spaceRows()") + 500])

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-store-space-window:", "FAIL" if fails else "ok (QML only)")
    sys.exit(1 if fails else 0)

aircake_py = os.path.join(ROOT, "aircake.py")
if not os.access(aircake_py, os.X_OK):
    print("SKIP binary checks: aircake.py is not executable")
    print("test-store-space-window:", "FAIL" if fails else "ok (QML only)")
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

    root = os.path.join(tmp, "root")
    aircake_dir = os.path.join(root, "var/lib/aircake")
    state_dir = os.path.join(tmp, "state")
    os.makedirs(aircake_dir)
    os.makedirs(os.path.join(root, "etc/aircake/trusted-keys"))
    conf = os.path.join(root, "etc/aircake.conf")
    secret = os.path.join(tmp, "fixture.key")
    public = os.path.join(tmp, "fixture.pub")
    base_env = dict(os.environ,
                    AIRCAKE_ROOT=root,
                    AIRCAKE_CONF=conf,
                    AIRCAKE_INDEX="github:OpenFiddles/Flairium-KDE@main",
                    AIRCAKE_FREE_SPACE_BYTES="424242",
                    FLARIUM_AIRCAKE_DIR=aircake_dir,
                    FLARIUM_AIRCAKE_BIN=aircake_py,
                    FLARIUM_STORE_STATE_DIR=state_dir,
                    FLARIUM_STORE_QML=qml_path)

    subprocess.run([aircake_py, "init"], capture_output=True, text=True, env=base_env)
    subprocess.run([aircake_py, "keygen", "--secret", secret, "--public", public],
                   capture_output=True, text=True, env=base_env)
    shutil.copyfile(public, os.path.join(root, "etc/aircake/trusted-keys/fixture.pub"))

    # Trusted key + cache header so AirCake can answer the dry-run plan that
    # supplies free space (the same field the plan view reads).
    import base64
    pub_lines = open(public).read().splitlines()
    encoded = next(line.strip() for line in pub_lines
                   if line.strip() and not line.startswith("untrusted comment:"))
    raw = base64.b64decode(encoded)
    kid = f"{int.from_bytes(raw[2:10], 'little'):016X}"
    spec = "github:OpenFiddles/Flairium-KDE@main"
    entry = {
        "format": 2, "name": "pkg-01", "version": "1.0", "release": 1,
        "arch": ["any"], "license": "MIT", "maintainer": "",
        "homepage": "", "description": "fixture", "icon": "",
        "requires": {}, "conflicts": [], "provides": [], "kind": "app",
        "scope": "local", "hardware": {},
        "source": "airp:/nowhere/pkg-01-1.0.airp",
        "url": "http://127.0.0.1:1/pkg-01-1.0.airp",
        "sha256": "0" * 64,
    }
    cache = {
        "fetched_at": time.time(),
        "specs": [["main", spec]],
        "trust": [["main", spec, [kid]]],
        "packages": {"pkg-01": entry},
    }
    with open(os.path.join(aircake_dir, "index-cache.json"), "w") as fh:
        json.dump(cache, fh)

    packages = {}
    for i in range(1, 23):
        name = f"pkg-{i:02d}"
        packages[name] = {"name": name, "version": "1.0",
                          "unpacked_bytes": (30 - i) * 1000000}
    packages["tie-b"] = {"name": "tie-b", "version": "1.0",
                         "unpacked_bytes": 3000000}
    packages["tie-a"] = {"name": "tie-a", "version": "1.0",
                         "unpacked_bytes": 3000000}
    packages["dl-only"] = {"name": "dl-only", "version": "1.0",
                           "download_bytes": 99000000}
    packages["junk"] = {"name": "junk", "version": "1.0",
                        "unpacked_bytes": -5}
    with open(os.path.join(aircake_dir, "db.json"), "w") as fh:
        json.dump({"packages": packages}, fh)

    def cli(*args):
        return subprocess.run([binary, *args], capture_output=True,
                              text=True, env=base_env)

    bridge_env = dict(base_env, FLARIUM_STORE_BRIDGE_STDOUT="1")
    proc = subprocess.Popen([binary], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, env=bridge_env)
    port = None
    try:
        deadline = time.time() + 10
        while time.time() < deadline and port is None:
            ready, _, _ = select.select([proc.stdout], [], [], 0.5)
            if not ready:
                continue
            line = proc.stdout.readline()
            if not line:
                break
            if line.startswith("{"):
                port = json.loads(line)["bridgePort"]
    except Exception as exc:
        print("bridge start error:", exc)
    check("local bridge started", isinstance(port, int))
    if not isinstance(port, int):
        proc.kill()
        print(proc.stderr.read()[-2000:])
        sys.exit(1)

    def bridge(path):
        try:
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}{path}", timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    try:
        for top in (5, 10, 20):
            cli_out = cli("space", "--json", "--top", str(top))
            check(f"CLI space --json --top {top} exits 0", cli_out.returncode == 0)
            cli_data = json.loads(cli_out.stdout)
            status, page = bridge(f"/space?top={top}")
            check(f"bridge /space?top={top} replies 200", status == 200)
            check(f"top {top}: page rows match CLI rows (order and sizes)",
                  [(r["name"], r["installedBytes"]) for r in page["ranked"]]
                  == [(r["name"], r["installedBytes"]) for r in cli_data["ranked"]])
            check(f"top {top}: page shares match CLI shares",
                  [r["sharePercent"] for r in page["ranked"]]
                  == [r["sharePercent"] for r in cli_data["ranked"]])
            check(f"top {top}: page total matches CLI total",
                  page["totalRecordedBytes"] == cli_data["totalRecordedBytes"])
            check(f"top {top}: page unrecorded matches CLI unrecorded",
                  page["unrecorded"] == cli_data["unrecorded"])
            check(f"top {top}: page shows exactly {top} ranked rows",
                  len(page["ranked"]) == top)

        status, default_page = bridge("/space")
        cli_default = json.loads(cli("space", "--json").stdout)
        check("default top is 10 like the CLI",
              status == 200
              and [r["name"] for r in default_page["ranked"]]
              == [r["name"] for r in cli_default["ranked"]]
              and len(default_page["ranked"]) == 10)

        _, page5 = bridge("/space?top=5")
        check("page says how many ranked rows are left",
              page5.get("rankedCount") == 24
              and page5.get("rankedCount") - len(page5["ranked"]) == 19)
        check("page marks unrecorded rows out of the order",
              page5["unrecorded"] == ["dl-only", "junk"]
              and all(r["name"] not in ("dl-only", "junk")
                      for r in page5["ranked"]))
        check("page free space is the real AirCake dry-run value",
              isinstance(page5["freeSpace"], dict)
              and page5["freeSpace"]
              and all(v == 424242 for v in page5["freeSpace"].values()))

        status, bad = bridge("/space?top=0")
        check("bridge refuses top 0 like the CLI", status == 400)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

print("test-store-space-window:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
