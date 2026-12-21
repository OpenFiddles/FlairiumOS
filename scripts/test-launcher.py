#!/usr/bin/env python3
"""Tests for scripts/flarium-launcher-check.py (CI picks this up by name)."""
import importlib.util
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location(
    "launcher", os.path.join(ROOT, "scripts/flarium-launcher-check.py"))
launch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launch)

fails = 0


def check(name, cond):
    global fails
    print(("ok  " if cond else "FAIL"), name)
    if not cond:
        fails += 1


problems, apps = launch.check(ROOT)
check("real app entries pass", problems == [])
check("five Flair apps found", len(apps) == 5)
check("Notes passes clicked file",
      any(e.get("Exec", "").endswith("%f") for e in apps.values()))
check("no app claims image/png",
      all("image/png" not in e.get("MimeType", "") for e in apps.values()))


def fixture(tmp, app="flarium-demo", desktop=None, svg=True, cargo=True):
    share = os.path.join(tmp, "apps", app, "share")
    os.makedirs(share)
    body = desktop if desktop is not None else f"""[Desktop Entry]
Type=Application
Name=Flair Demo
GenericName=Demo
Comment=Demo app
Exec=/usr/local/bin/{app} --window
Icon={app}
Terminal=false
Categories=Utility;
Keywords=Flair;Demo;
"""
    with open(os.path.join(share, f"{app}.desktop"), "w") as fh:
        fh.write(body)
    if svg:
        with open(os.path.join(share, f"{app}.svg"), "w") as fh:
            fh.write('<svg xmlns="http://www.w3.org/2000/svg" '
                     'viewBox="0 0 64 64"></svg>')
    if cargo:
        with open(os.path.join(tmp, "apps", app, "Cargo.toml"), "w") as fh:
            fh.write(f'[package]\nname = "{app}"\n')
    return launch.check(tmp)[0]


with tempfile.TemporaryDirectory() as tmp:
    check("clean fixture passes", fixture(tmp) == [])

with tempfile.TemporaryDirectory() as tmp:
    bad = fixture(tmp, desktop="""[Desktop Entry]
Type=Application
Name=Flair Demo
Name=Again
GenericName=Demo
Comment=Demo app
Exec=/home/someone/flarium-demo --window; rm -rf /
Icon=flarium-demo
Terminal=true
Categories=Utility;Nonsense
Keywords=Flair;Flair;
MimeType=image/png;
""")
    text = "\n".join(bad)
    check("duplicate key caught", "duplicate key Name" in text)
    check("wrong Exec binary caught", "Exec must run" in text)
    check("shell syntax / home path caught", "shell syntax" in text)
    check("Terminal=true caught", "Terminal must be false" in text)
    check("unknown category caught", "unknown category" in text)
    check("duplicate keyword caught", "duplicate keyword" in text)
    check("image/png claim caught", "claims image/png" in text)
    check("MimeType without %f caught", "passes no file" in text)

with tempfile.TemporaryDirectory() as tmp:
    bad = fixture(tmp, svg=False)
    check("missing icon file caught",
          any("does not exist" in p for p in bad))

with tempfile.TemporaryDirectory() as tmp:
    fixture(tmp, app="flarium-one")
    # Second app reusing the first app's Name/Icon identity.
    share = os.path.join(tmp, "apps/flarium-two/share")
    os.makedirs(share)
    with open(os.path.join(share, "flarium-two.desktop"), "w") as fh:
        fh.write("""[Desktop Entry]
Type=Application
Name=Flair Demo
GenericName=Other
Comment=Other app
Exec=/usr/local/bin/flarium-two --window
Icon=flarium-two
Terminal=false
Categories=Utility;
Keywords=Flair;Other;
""")
    with open(os.path.join(share, "flarium-two.svg"), "w") as fh:
        fh.write('<svg xmlns="http://www.w3.org/2000/svg" '
                 'viewBox="0 0 64 64"></svg>')
    bad, _ = launch.check(tmp)
    check("duplicate Name across apps caught",
          any("already used by" in p for p in bad))

with tempfile.TemporaryDirectory() as tmp:
    bad, _ = launch.check(tmp)
    check("empty tree fails honestly, not silently green", len(bad) == 1)

print(f"{'FAIL' if fails else 'ok'}: launcher tests, {fails} failure(s)")
sys.exit(1 if fails else 0)
