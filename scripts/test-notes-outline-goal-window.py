#!/usr/bin/env python3
"""Tests for Notes outline panel and word goal in the window.

The QML source must carry the OUTLINE button, the scrollable outline
panel (headings indented by level with line numbers) and the word-goal
control with its action. The real CLI is driven on temporary notes:
outline with nested headings, a fenced heading kept plain, a note with
no headings, a reached and an unreached goal, bad targets refused with
a non-zero exit, and --json agreeing with the plain output. No Qt
window is opened here; this does not claim on-screen proof.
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


qml = open(os.path.join(ROOT, "apps/flarium-notes/qml/main.qml"),
           encoding="utf-8").read()
src = open(os.path.join(ROOT, "apps/flarium-notes/src/main.rs"),
           encoding="utf-8").read()

check("editor face has OUTLINE button",
      '"OUTLINE"' in qml and "root.openOutline()" in qml)
check("outline panel is scrollable, indented by level with line numbers",
      "model: root.outlineHeadings" in qml
      and "ListView" in qml
      and "leftPadding: Math.max(0, (modelData.level - 1) * 12)" in qml
      and 'modelData.text + "  (line " + modelData.line + ")"' in qml)
check("outline panel says plainly when there are no headings",
      "No headings yet (add a line starting with # )" in qml)
check("outline action sends the editor body to the shared parser",
      'action: "outline"' in qml and "body: root.noteBody" in qml
      and "let headings = note_outline(&body);" in src)
check("outline closes and clears stale headings on note change",
      "clearNotePanels()" in qml and "outlineOpen = false" in qml
      and "outlineHeadings = []" in qml and "seq !== root.outlineSeq" in qml)
check("goal control has target field, GOAL button and its action",
      "goalTargetInput" in qml and '"GOAL"' in qml
      and "root.requestGoal()" in qml
      and 'action: "goal"' in qml
      and "target: root.goalTarget" in qml
      and "body: root.noteBody" in qml)
check("goal uses share word count and goal maths",
      "note_stats(&body)" in src and "fn goal_progress" in src
      and "fn goal_line" in src and "fn parse_goal_target" in src)
check("goal control says the target is not stored",
      "Word goal is not stored" in qml and "enter a target each time" in qml)
check("goal refusal keeps the previous result and uses CLI words",
      "root.goalError = r.message" in qml
      and "goal target must be a positive whole number of words" in src)

cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-notes-outline-goal-window:", "FAIL" if fails else "all ok (skipped)")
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
    run_env = dict(os.environ, FLARIUM_NOTES_DIR=os.path.join(tmp, "notes"))

    def run(*args):
        return subprocess.run([binary, *args], capture_output=True,
                              text=True, env=run_env)

    body = "\n".join([
        "# Trip plan",            # 1
        "intro words",            # 2
        "## Packing ##",          # 3
        "### Bags",               # 4
        "#not-a-heading",         # 5
        "##",                     # 6
        "```sh",                  # 7
        "# shell comment",        # 8 fenced: plain text
        "```",                    # 9
        "# After fence",          # 10
    ])
    run("new", "Long Note", body)
    run("new", "Plain", "just words\nmore words")
    run("new", "Draft", " ".join(["word"] * 75))

    out = run("outline", "long note", "--json")
    data = json.loads(out.stdout)
    check("outline finds headings and nested headings, skips fakes",
          out.returncode == 0 and data["headings"] == [
              {"level": 1, "text": "Trip plan", "line": 1},
              {"level": 2, "text": "Packing", "line": 3},
              {"level": 3, "text": "Bags", "line": 4},
              {"level": 1, "text": "After fence", "line": 10},
          ])
    out = run("outline", "Long Note")
    expected_plain = [
        "  " * (h["level"] - 1) + h["text"] + "  (line %d)" % h["line"]
        for h in data["headings"]
    ]
    check("plain outline matches --json headings",
          out.returncode == 0 and out.stdout.splitlines() == expected_plain)

    out = run("outline", "Plain")
    check("note with no headings says so plainly",
          out.returncode == 0 and "no headings yet" in out.stdout)
    out = run("outline", "Plain", "--json")
    check("no headings: plain and --json agree",
          json.loads(out.stdout)["headings"] == [])

    out = run("goal", "Draft", "100")
    plain = out.stdout.strip()
    out_json = run("goal", "Draft", "100", "--json")
    data = json.loads(out_json.stdout)
    check("unreached goal: 75/100, 75%, 25 to go",
          out.returncode == 0 and data["words"] == 75
          and data["target"] == 100 and data["remaining"] == 25
          and data["percent"] == 75 and data["reached"] is False)
    check("plain goal matches --json for unreached",
          plain == "Draft: 75/100 words (75%) \u2014 25 to go")

    out = run("goal", "Draft", "50")
    plain = out.stdout.strip()
    out_json = run("goal", "Draft", "50", "--json")
    data = json.loads(out_json.stdout)
    check("reached goal over target: 150%, reached, 25 over",
          out.returncode == 0 and data["words"] == 75
          and data["target"] == 50 and data["remaining"] == 0
          and data["percent"] == 150 and data["reached"] is True)
    check("plain goal matches --json and names goal reached",
          plain == "Draft: 75/50 words (150%) \u2014 goal reached, 25 over")

    for bad in ["0", "-5", "many", "10.5", ""]:
        out = run("goal", "Draft", bad)
        check("bad target %r refused non-zero with CLI words" % bad,
              out.returncode != 0
              and "goal target must be a positive whole number of words" in out.stderr)
    out = run("goal", "Draft", "100")
    check("refused targets change nothing",
          out.returncode == 0 and "75/100 words (75%)" in out.stdout)

print("test-notes-outline-goal-window:", "FAIL" if fails else "all ok")
sys.exit(1 if fails else 0)
