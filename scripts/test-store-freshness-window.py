#!/usr/bin/env python3
"""Tests for the Flair Store freshness card in the window (CI by name).

The card must show the same report as `flarium-store freshness`: the QML
reads headline/detail from the local bridge `/freshness` view and never
invents an up-to-date claim. Starts the real bridge, compares its reply
with the CLI field by field across never/fresh/stale/unreadable caches,
and checks the generated QML embeds the same freshness in appData. No
window can be opened here, so this does not claim on-screen proof.
"""
import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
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

check("QML asks the local bridge for freshness", '"/freshness"' in qml)
check("QML card shows bridge headline/detail verbatim",
      "root.freshnessHeadline()" in qml and "root.freshnessDetail()" in qml
      and "freshnessData.headline" in qml and "freshnessData.detail" in qml)
check("QML card is labelled local-cache-only",
      "LOCAL CACHE ONLY" in qml)
check("QML refreshes the card after an action",
      "if (r.freshness) root.freshnessData = r.freshness" in qml)
check("QML seeds the card from appData freshness",
      "root.appData.freshness" in qml)
check("QML never claims packages are up to date",
      "up to date" not in qml.lower().replace(
          "never that packages are\n    // up to date", ""))

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-store-freshness-window:", "FAIL" if fails else "ok (QML only)")
    sys.exit(1 if fails else 0)

NOW = 1_800_000_000
INDEX = {"packages": {
    "alpha": {"name": "alpha", "version": "1.0"},
    "beta": {"name": "beta", "version": "2.0"},
}}
FIELDS = ("state", "freshness", "checkedAtEpoch", "ageSeconds",
          "packageCount", "upToDate")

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
    os.makedirs(aircake_dir)
    xdg = os.path.join(tmp, "xdg")
    env = dict(os.environ, FLARIUM_AIRCAKE_DIR=aircake_dir,
               FLARIUM_STORE_NOW_EPOCH=str(NOW),
               FLARIUM_STORE_QML=qml_path, XDG_DATA_HOME=xdg)
    cache = os.path.join(aircake_dir, "index-cache.json")

    def cli_json():
        out = subprocess.run([binary, "freshness", "--json"],
                             capture_output=True, text=True, env=env)
        return out.returncode, json.loads(out.stdout)

    proc = subprocess.Popen(
        [binary], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        env=dict(env, FLARIUM_STORE_BRIDGE_STDOUT="1"))
    port = None
    try:
        deadline = select.select([proc.stdout], [], [], 10)[0]
        if deadline:
            line = proc.stdout.readline()
            if line.startswith("{"):
                port = json.loads(line)["bridgePort"]
    except Exception as exc:
        print("bridge start error:", exc)
    check("local bridge started", isinstance(port, int))
    if not isinstance(port, int):
        proc.kill()
        print(proc.stderr.read()[-2000:])
        sys.exit(1)

    def bridge_freshness():
        with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/freshness", timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def write_cache(body, mtime):
        with open(cache, "w") as fh:
            fh.write(body)
        os.utime(cache, (mtime, mtime))

    try:
        cases = [
            ("never-checked", None, "Never checked for updates"),
            ("fresh", (json.dumps(INDEX), NOW - 3 * 3600),
             "Package index checked 3 hours ago"),
            ("stale", (json.dumps(INDEX), NOW - 9 * 86400),
             "Package index checked 9 days ago"),
            ("unreadable", ("{not json", NOW - 3600),
             "Update check unknown"),
        ]
        for label, fixture, headline in cases:
            if fixture is None:
                if os.path.exists(cache):
                    os.remove(cache)
            else:
                write_cache(*fixture)
            _, cli = cli_json()
            status, view = bridge_freshness()
            check(f"{label}: bridge /freshness replies 200", status == 200)
            check(f"{label}: card fields match CLI exactly",
                  all(view[f] == cli[f] for f in FIELDS))
            check(f"{label}: headline is plain and honest",
                  view["headline"] == headline)
            check(f"{label}: detail cannot claim up to date",
                  "cannot say whether packages are up to date" in view["detail"]
                  and view["upToDate"] is None)
        write_cache(json.dumps(INDEX), NOW - 9 * 86400)
        _, view = bridge_freshness()
        check("stale detail says over a week + Fetch Index",
              "Over a week old" in view["detail"]
              and "Fetch Index" in view["detail"]
              and "2 packages in the cached index" in view["detail"])

        # Generated QML embeds the same freshness in appData.
        generated = None
        for base, _dirs, files in os.walk(xdg):
            if "main.qml" in files:
                generated = open(os.path.join(base, "main.qml"),
                                 encoding="utf-8").read()
        check("generated QML written for the window", generated is not None)
        if generated:
            marker = "property var appData: "
            start = generated.index(marker) + len(marker)
            app_data, _ = json.JSONDecoder().raw_decode(generated[start:])
            # appData was generated at bridge start, before any cache
            # fixture existed, so it must say never-checked plainly.
            check("appData freshness matches startup state (never-checked)",
                  app_data["freshness"]["state"] == "never-checked"
                  and app_data["freshness"]["headline"]
                  == "Never checked for updates"
                  and app_data["freshness"]["upToDate"] is None)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

print("test-store-freshness-window:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
