#!/usr/bin/env python3
"""Tests for Notes links in the window (CI picks this up by name).

The LINKS panel shows the same outgoing/backlink rows as
`links --json` for the open note, from saved bodies; broken and
ambiguous targets are named, tapping an ok target or a backlink
opens that note. A fake plasmawindowed reads the generated QML
appData, so no Qt is needed; this does not claim on-screen proof.
"""
import json, os, shutil, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = 0
def check(name, cond):
    global fails
    print(("ok  " if cond else "FAIL"), name)
    if not cond: fails += 1

with open(os.path.join(ROOT, "apps/flarium-notes/qml/main.qml"), encoding="utf-8") as fh:
    qml = fh.read()
check("LINKS button + panel with saved-notes honesty",
      'text: "LINKS"' in qml and "From saved notes" in qml
      and "SAVE, then reopen to refresh" in qml)
check("broken/ambiguous named, tap opens ok target + backlink",
      "broken (no live note with that title)" in qml
      and "ambiguous (" in qml and "root.openNoteById(modelData.notes[0].id)" in qml
      and "LINKED FROM" in qml)
check("empty states plain", "Nowhere yet (write [[Title]]" in qml and "Nobody yet" in qml)

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-notes-links-window:", "FAIL" if fails else "all ok"); sys.exit(1 if fails else 0)
with tempfile.TemporaryDirectory() as tmp:
    target = os.path.join(tmp, "target")
    b = subprocess.run([cargo, "build", "--offline", "--manifest-path",
        os.path.join(ROOT, "apps/flarium-notes/Cargo.toml")],
        capture_output=True, text=True, env=dict(os.environ, CARGO_TARGET_DIR=target))
    check("flarium-notes builds", b.returncode == 0)
    if b.returncode != 0:
        print(b.stderr[-2000:]); sys.exit(1)
    binary = os.path.join(target, "debug", "flarium-notes")
    run_env = dict(os.environ, FLARIUM_NOTES_DIR=os.path.join(tmp, "notes"))
    def run(*a, env=None):
        return subprocess.run([binary, *a], capture_output=True, text=True, env=env or run_env)
    run("new", "Trip", "see [[Food]] and [[Nowhere]]\n```\n[[Ghost]]\n```")
    run("new", "Food", "back to [[trip]]")
    run("new", "Food", "second food")
    run("new", "Gone", "[[Trip]] from trash")
    gone = [l.split("\t")[0] for l in run("list").stdout.splitlines() if "Gone" in l][0]
    run("delete", gone)
    fakebin = os.path.join(tmp, "bin"); os.makedirs(fakebin)
    fake = os.path.join(fakebin, "plasmawindowed")
    with open(fake, "w") as fh:
        fh.write("""#!/usr/bin/env python3
import json, os, re
qml = open(os.path.join(os.environ["XDG_DATA_HOME"],
    "plasma/plasmoids/org.flarium.notes/contents/ui/main.qml")).read()
data = json.loads(re.search(r'property var appData: (\\{.*\\})', qml).group(1))
open(os.environ["DATA_OUT"], "w").write(json.dumps(data))
""")
    os.chmod(fake, 0o755)
    env = dict(run_env, HOME=tmp, XDG_DATA_HOME=os.path.join(tmp, "xdg"),
               DATA_OUT=os.path.join(tmp, "data.json"),
               PATH=fakebin + ":" + os.environ["PATH"])
    check("window run exits 0", run("--window", env=env).returncode == 0)
    data = json.loads(open(os.path.join(tmp, "data.json")).read())
    trip = [n for n in data["notes"] if n["title"] == "Trip"][0]
    by = {l["target"]: l for l in trip["links"]}
    check("window outgoing: ambiguous + broken, fence/trash out",
          set(by) == {"Food", "Nowhere"} and by["Food"]["status"] == "ambiguous"
          and len(by["Food"]["notes"]) == 2 and by["Nowhere"]["status"] == "broken")
    check("window backlinks live only",
          [x["title"] for x in trip["backlinks"]] == ["Food"])
    cli = json.loads(run("links", "Trip", "--json").stdout)
    check("window rows agree with CLI links",
          trip["links"] == cli["links"] and trip["backlinks"] == cli["backlinks"])
    food = [n for n in data["notes"] if n["body"].startswith("back")][0]
    check("ok link carries target id for tap-to-open",
          food["links"][0]["status"] == "ok"
          and food["links"][0]["notes"][0]["id"] == trip["id"])
print("test-notes-links-window:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
