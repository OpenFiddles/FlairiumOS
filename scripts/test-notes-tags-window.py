#!/usr/bin/env python3
"""Tests for Notes tags in the window (CI picks this up by name).

The index column shows the same read-only #tag rows as the CLI
(most-used first, top 8 with an honest "+N more"), tapping one
filters the note list, and each note carries its own tags. A fake
plasmawindowed reads the generated QML appData, so no Qt is needed;
this does not claim on-screen proof.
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


with open(os.path.join(ROOT, "apps/flarium-notes/qml/main.qml"),
          encoding="utf-8") as fh:
    qml = fh.read()
check("window reads tag rows, top 8 + honest remainder",
      "(root.appData.tags || []).slice(0, 8)" in qml
      and "more tag(s)" in qml and "flarium-notes tags lists them all" in qml)
check("tap toggles the filter, list uses it",
      "root.filteredNotes()" in qml
      and 'root.tagFilter === modelData.tag ? "" : modelData.tag' in qml)
check("empty state is plain, no fake tags",
      "none yet (write #word in a note)" in qml)

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-notes-tags-window:", "FAIL" if fails else "all ok")
    sys.exit(1 if fails else 0)

with tempfile.TemporaryDirectory() as tmp:
    target = os.path.join(tmp, "target")
    build = subprocess.run(
        [cargo, "build", "--offline", "--manifest-path",
         os.path.join(ROOT, "apps/flarium-notes/Cargo.toml")],
        capture_output=True, text=True,
        env=dict(os.environ, CARGO_TARGET_DIR=target))
    check("flarium-notes builds", build.returncode == 0)
    if build.returncode != 0:
        print(build.stderr[-2000:])
        sys.exit(1)
    binary = os.path.join(target, "debug", "flarium-notes")
    notes_dir = os.path.join(tmp, "notes")
    run_env = dict(os.environ, FLARIUM_NOTES_DIR=notes_dir)

    def run(*args, env=None):
        return subprocess.run([binary, *args], capture_output=True,
                              text=True, env=env or run_env)

    run("new", "Trip", "# Trip plan\npacking #Travel and #travel again\n"
        "issue #123, C# notes\n```\n#code-tag\n```\n(#paren) end")
    run("new", "Food", "recipes #travel #food")
    run("new", "Gone", "secret #travel #ghost")
    gone_id = [l.split("\t")[0] for l in run("list").stdout.splitlines()
               if "Gone" in l][0]
    run("delete", gone_id)

    fakebin = os.path.join(tmp, "bin")
    os.makedirs(fakebin)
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
    win = run("--window", env=env)
    check("window run exits 0", win.returncode == 0)
    data = json.loads(open(os.path.join(tmp, "data.json")).read())
    tags = data.get("tags") or []
    check("appData tags most-used first, trashed/fakes out",
          [(t["tag"], t["count"]) for t in tags]
          == [("travel", 2), ("food", 1), ("paren", 1)])
    by_title = {n["title"]: n for n in data["notes"]}
    check("per-note tags for the filter",
          by_title["Trip"]["tags"] == ["travel", "paren"]
          and by_title["Food"]["tags"] == ["travel", "food"])
    travel_ids = set(tags[0]["ids"])
    check("tag ids match the notes carrying it",
          travel_ids == {by_title["Trip"]["id"], by_title["Food"]["id"]})
    cli = json.loads(run("tags", "--json").stdout)
    check("window rows agree with CLI tags",
          [t["tag"] for t in tags] == [t["tag"] for t in cli["tags"]])

print("test-notes-tags-window:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
