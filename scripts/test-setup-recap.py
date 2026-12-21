#!/usr/bin/env python3
"""Checks for flarium-setup-recap: both setup.conf shapes, paste-safety."""
import importlib.util, json, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location(
    "setup_recap", os.path.join(HERE, "flarium-setup-recap.py"))
recap_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(recap_mod)
ok = 0

def check(name, cond):
    global ok
    assert cond, name
    ok += 1
    print(f"  ok {name}")

# KEY=VALUE shape (installer plan / first-boot wizard), with secrets planted.
kv = recap_mod.recap(recap_mod.parse(
    "DESKTOP_PROFILE=full\nHOSTNAME=secret-box\nUSERNAME=someone\n"
    "TIMEZONE=America/Chicago\nLANGUAGE=en_US\nKEYBOARD=us\nDONE=1\n"
    "MOTION=reduced\nPASSWORD=hunter2\nSOME_FUTURE_KEY=whatever\n"))
check("kv desktop named", kv["desktop"] == "Full (Plasma)")
check("kv finished", kv["setup_finished"] is True)
check("kv motion reduced", "reduced" in kv["motion"])
check("kv identity recorded not shown", kv["identity_recorded"] is True)
text = recap_mod.card(kv)
check("card leaks no identity/secret/unknown",
      all(s not in text for s in
          ("secret-box", "someone", "hunter2", "whatever", "PASSWORD")))
check("unknown keys counted", kv["unknown_keys"] == 2)  # PASSWORD + future

# JSON shape (flarium-installer-essentials apply_config).
js = recap_mod.recap(recap_mod.parse(json.dumps({
    "language": "en_US", "keyboard": "us", "desktop": "light",
    "apps": ["flair-notes", "bad name; rm -rf"],
    "runtimes": {"airpacket": False, "android": True, "windows": False,
                 "macos": False},
    "privacy": {"location": False, "crash_reports": True,
                "update_checks": True, "usage_stats": False,
                "app_suggestions": False, "online_accounts": False},
    "accessibility": ["large_text", "nonsense"],
    "username": "someone", "empty_password_warning_shown": True})))
check("json desktop named", js["desktop"] == "Light (Xfce)")
check("airpacket never reported off",
      any("AirPacket" in r for r in js["runtimes_on"])
      and not any("AirPacket" in r for r in js["runtimes_off"]))
check("android on, windows/macos off",
      any("Android" in r for r in js["runtimes_on"])
      and any("Windows" in r for r in js["runtimes_off"]))
check("privacy split", js["privacy_on"] and js["privacy_off"]
      and any("location" in p for p in js["privacy_off"]))
check("accessibility allow-listed", js["accessibility"] == ["large text"])
check("unsafe app name dropped", js["apps_picked"] == ["flair-notes"])
check("empty-password warning surfaced",
      any("empty password" in w for w in js["warnings"]))
check("missing DONE is unknown, not guessed", js["setup_finished"] is None)

# Glass on + unfinished setup both warn; defaults stay quiet.
g = recap_mod.recap(recap_mod.parse("DONE=0\nFLARIUM_EXPERIMENTAL_GLASS=1\n"))
check("glass + unfinished warn", len(g["warnings"]) == 2)
check("glass off by default",
      recap_mod.recap(recap_mod.parse("DONE=1\n"))["warnings"] == [])

# Missing / malformed files through the real CLI.
with tempfile.TemporaryDirectory() as td:
    missing = os.path.join(td, "nope.conf")
    r = subprocess.run([sys.executable, os.path.join(HERE, "flarium-setup-recap.py"),
                        "--conf", missing], capture_output=True, text=True)
    check("missing conf is a friendly card, exit 0",
          r.returncode == 0 and "No setup choices recorded yet" in r.stdout)
    bad = os.path.join(td, "bad.conf")
    open(bad, "w").write('{"username": "someone", broken')
    r = subprocess.run([sys.executable, os.path.join(HERE, "flarium-setup-recap.py"),
                        "--conf", bad], capture_output=True, text=True)
    check("malformed JSON exits 2 without echoing content",
          r.returncode == 2 and "someone" not in (r.stdout + r.stderr))
    good = os.path.join(td, "setup.conf")
    open(good, "w").write("DESKTOP_PROFILE=mobile\nDONE=1\n")
    r = subprocess.run([sys.executable, os.path.join(HERE, "flarium-setup-recap.py"),
                        "--conf", good, "--json"], capture_output=True, text=True)
    check("cli --json", r.returncode == 0
          and json.loads(r.stdout)["desktop"] == "Mobile (Plasma Mobile)")

print(f"setup-recap: {ok} checks pass")
