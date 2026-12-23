#!/usr/bin/env python3
"""Tests for the Settings window Accessibility page (no Qt needed).

Checks the QML has an Accessibility sidebar page with text-size
100/125/150, cursor-size 24/32/48 and motion full/reduced buttons
wired to the bridge actions, shows unknown states plainly, keeps the
values across the appData refresh, and names the restart / recorded-
only honesty. Also round-trips the exact CLI values the buttons send
in a fake HOME. No window can be opened here, so this does not claim
on-screen proof.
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


with open(os.path.join(ROOT, "apps/flarium-settings/qml/main.qml"),
          encoding="utf-8") as fh:
    qml = fh.read()

check("sidebar has Accessibility page",
      '{ id: "accessibility", label: "Accessibility" }' in qml)
check("accessibility page is shown by id",
      'visible: root.page === "accessibility"' in qml)
check("page title names Accessibility",
      'root.page === "accessibility" ? "Accessibility"' in qml)
for value in ("100", "125", "150"):
    check(f"text-size {value} button calls bridge",
          f'runAction("text-size", "{value}")' in qml)
for value in ("24", "32", "48"):
    check(f"cursor-size {value} button calls bridge",
          f'runAction("cursor-size", "{value}")' in qml)
check("motion buttons call bridge",
      'runAction("motion", "full")' in qml
      and 'runAction("motion", "reduced")' in qml)
check("current text size shown",
      '"Text size: " + root.appData.textSize' in qml)
check("current cursor size shown",
      '"Cursor size: " + root.appData.cursorSize' in qml)
check("unknown states shown plainly, never echoed",
      'textSize === "unknown"' in qml
      and "saved value is not 100, 125 or 150" in qml
      and 'cursorSize === "unknown"' in qml
      and "saved value is not 24, 32 or 48" in qml)
check("selected buttons highlighted from bridge values",
      'textSize === "125" ? "#f2762e"' in qml
      and 'cursorSize === "32" ? "#f2762e"' in qml)
check("values survive appData refresh",
      "textSize: r.textSize || old.textSize" in qml
      and "cursorSize: r.cursorSize || old.cursorSize" in qml
      and "motion: r.motion || old.motion" in qml)
check("restart honesty on the page",
      "may keep the old fonts until it restarts" in qml
      and "may keep the old pointer until it restarts" in qml)
check("motion recorded-only honesty on the page",
      "does not calm animations yet" in qml)
check("autotest routes text/cursor to accessibility page",
      qml.count('root.page = "accessibility"') == 2)

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-settings-accessibility-window:", "FAIL" if fails else "all ok")
    sys.exit(1 if fails else 0)

with tempfile.TemporaryDirectory() as tmp:
    target = os.path.join(tmp, "target")
    build = subprocess.run(
        [cargo, "build", "--offline", "--manifest-path",
         os.path.join(ROOT, "apps/flarium-settings/Cargo.toml")],
        capture_output=True, text=True,
        env=dict(os.environ, CARGO_TARGET_DIR=target))
    check("flarium-settings builds", build.returncode == 0)
    if build.returncode != 0:
        print(build.stderr[-2000:])
        sys.exit(1)
    binary = os.path.join(target, "debug", "flarium-settings")
    home = os.path.join(tmp, "home")
    os.makedirs(os.path.join(home, ".config"))
    with open(os.path.join(home, ".config", "kdeglobals"), "w") as fh:
        fh.write("[General]\nfont=Noto Sans,10,-1,5,50,0,0,0,0,0\n")
    env = dict(os.environ, HOME=home)
    for key in ("FLARIUM_SETTINGS_FILE", "FLARIUM_SETUP_CONF",
                "FLARIUM_BUILD_FILE"):
        env.pop(key, None)
    # Keep kwriteconfig* out so the direct ini write path is exercised.
    env["PATH"] = os.path.dirname(binary)

    def run(*args):
        return subprocess.run([binary, *args], capture_output=True,
                              text=True, env=env)

    # The exact values the buttons send.
    r = run("text-size", "125", "--json")
    check("125 button value applies",
          r.returncode == 0 and json.loads(r.stdout).get("applied") is True)
    r = run("text-size", "--json")
    check("text read-back the window would show",
          json.loads(r.stdout) == {"text_size": 125})
    r = run("text-size", "100", "--json")
    check("100 button value restores",
          r.returncode == 0 and json.loads(r.stdout).get("applied") is True)
    r = run("cursor-size", "32", "--json")
    check("32 button value applies",
          r.returncode == 0 and json.loads(r.stdout).get("applied") is True)
    r = run("cursor-size", "--json")
    check("cursor read-back the window would show",
          json.loads(r.stdout) == {"cursor_size": 32})
    r = run("cursor-size", "24", "--json")
    check("24 button value applies back",
          r.returncode == 0 and json.loads(r.stdout).get("applied") is True)
    r = run("motion", "reduced")
    check("reduced button value records", r.returncode == 0)
    r = run("motion", "--json")
    check("motion read-back the window would show",
          json.loads(r.stdout).get("motion") == "reduced")

print("test-settings-accessibility-window:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
