#!/usr/bin/env python3
"""Tests for `flarium-settings show --json` (CI picks this up by name).

No cargo needed: the script runs an already built binary. It uses a
throwaway HOME and XDG_CONFIG_HOME with the default config locations, so
a missing config really is missing. Set FLARIUM_SETTINGS_BIN or pass the
binary path as the first argument to choose the binary; otherwise the
usual cargo output directories are searched. Without a built binary the
checks print SKIP (same as the other settings tests without cargo).
"""
import json
import os
import re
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


def find_binary():
    candidates = []
    if len(sys.argv) > 1:
        candidates.append(sys.argv[1])
    env_bin = os.environ.get("FLARIUM_SETTINGS_BIN")
    if env_bin:
        candidates.append(env_bin)
    for profile in ("release", "debug"):
        candidates.append(os.path.join(ROOT, "target", profile, "flarium-settings"))
        candidates.append(os.path.join(ROOT, "apps", "flarium-settings", "target", profile,
                                       "flarium-settings"))
    for path in candidates:
        if path and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


binary = find_binary()
if not binary:
    print("SKIP binary checks: no built flarium-settings binary found")
    print("test-settings-show-json:", "FAIL" if fails else "ok (skipped)")
    sys.exit(1 if fails else 0)


def parse_show(text):
    values = {}
    for line in text.splitlines():
        if line.startswith("appearance: "):
            values["appearance"] = line[len("appearance: "):]
        elif line.startswith("colour scheme: "):
            values["colorScheme"] = line[len("colour scheme: "):]
        elif line.startswith("night: "):
            values["night"] = line[len("night: "):]
        elif line.startswith("battery-saver: "):
            m = re.match(r"^battery-saver: (\S+) \(motion (\S+), update nudges (\S+)\)$", line)
            if m:
                values["batterySaver"], values["motion"], values["nudges"] = m.groups()
        elif line.startswith("text size: "):
            values["textSize"] = line[len("text size: "):].rstrip("%")
        elif line.startswith("cursor size: "):
            values["cursorSize"] = line[len("cursor size: "):].removesuffix("px")
        elif line.startswith("desktop profile: "):
            values["profile"] = line[len("desktop profile: "):]
        elif line.startswith("kwin night colour: enabled="):
            tokens = dict(re.findall(r"(\w+)=([^\s]+)", line))
            kwin = {}
            if "enabled" in tokens and tokens["enabled"] != "?":
                kwin["enabled"] = tokens["enabled"]
            if "running" in tokens and tokens["running"] != "?":
                kwin["running"] = tokens["running"]
            if "mode" in tokens and tokens["mode"] != "?":
                kwin["mode"] = tokens["mode"]
            if "currentTemperature" in tokens and tokens["currentTemperature"] != "?":
                kwin["currentTemperature"] = tokens["currentTemperature"]
            values["kwinNight"] = kwin
    return values


BASE_KEYS = ("appearance", "colorScheme", "night", "batterySaver", "motion",
             "nudges", "textSize", "cursorSize", "profile")

with tempfile.TemporaryDirectory() as tmp:
    home = os.path.join(tmp, "home")
    xdg = os.path.join(tmp, "xdg")
    os.makedirs(os.path.join(home, ".config", "flarium"))
    os.makedirs(xdg)
    build_file = os.path.join(tmp, "flarium-build")
    with open(build_file, "w") as f:
        f.write("NAME=Ember\nID=0.2\nCOMMIT=abc1234\nDATE=2026-12-22\n")
    setup = os.path.join(tmp, "setup.conf")
    run_env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=xdg,
                   FLARIUM_BUILD_FILE=build_file, FLARIUM_SETUP_CONF=setup)
    run_env.pop("FLARIUM_SETTINGS_FILE", None)

    def run(*args):
        return subprocess.run([binary, *args], capture_output=True, text=True,
                              env=run_env)

    # Empty home: nothing set, so every setting is null and exit stays 0.
    r = run("show", "--json")
    check("empty home show --json exits 0", r.returncode == 0)
    data = {}
    try:
        data = json.loads(r.stdout)
    except ValueError:
        pass
    check("empty home prints one JSON object", isinstance(data, dict) and len(data) >= len(BASE_KEYS))
    check("empty home has every key", all(k in data for k in BASE_KEYS))
    check("empty home values are null",
          all(data.get(k) is None for k in BASE_KEYS))
    check("empty home does not error", r.stderr.strip() == "")

    # Full config: JSON and plain show must agree on the same read.
    with open(os.path.join(home, ".config", "flarium", "settings.conf"), "w") as f:
        f.write("APPEARANCE=breeze\nBATTERY_SAVER=on\nMOTION=reduced\nUPDATE_NUDGES=quiet\nTEXT_SIZE=125\nCURSOR_SIZE=32\n")
    with open(os.path.join(home, ".config", "kdeglobals"), "w") as f:
        f.write("[General]\nColorScheme=BreezeDark\n")
    with open(os.path.join(home, ".config", "kwinrc"), "w") as f:
        f.write("[NightColor]\nActive=true\nMode=3\n")
    with open(setup, "w") as f:
        f.write("DESKTOP_PROFILE=light\n")

    j = run("show", "--json")
    t = run("show")
    check("configured show --json exits 0", j.returncode == 0)
    check("configured plain show exits 0", t.returncode == 0)
    try:
        data = json.loads(j.stdout)
    except ValueError:
        data = {}
    check("configured JSON parses", isinstance(data, dict))
    check("configured JSON holds every key", all(k in data for k in BASE_KEYS))
    parsed = parse_show(t.stdout)
    for key in BASE_KEYS:
        check(f"JSON {key} matches plain show",
              key in parsed and data.get(key) == parsed[key])
    check("configured values are the stored ones",
          data.get("appearance") == "breeze"
          and data.get("colorScheme") == "BreezeDark"
          and data.get("night") == "on"
          and data.get("batterySaver") == "on"
          and data.get("motion") == "reduced"
          and data.get("nudges") == "quiet"
          and data.get("textSize") == "125"
          and data.get("cursorSize") == "32"
          and data.get("profile") == "light")
    if "kwinNight" in parsed:
        kwin = data.get("kwinNight")
        check("kwinNight has the four keys",
              isinstance(kwin, dict)
              and set(kwin) == {"enabled", "running", "mode", "currentTemperature"})
        check("kwinNight values match plain show", kwin == parsed["kwinNight"])
    else:
        check("kwinNight omitted when KWin is not running", "kwinNight" not in data)

    r = run("show", "bogus")
    check("show bogus exits 2", r.returncode == 2)
    check("show bogus is refused by name",
          "bogus" in r.stderr and "show" in r.stderr)

    r = run("show", "--json", "extra")
    check("show --json extra exits 2", r.returncode == 2)

    r = run("--help")
    check("usage lists show [--json]", "show [--json]" in r.stdout)

print("test-settings-show-json:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
