#!/usr/bin/env python3
"""Tests for scripts/flarium-distinct-check.py (CI picks this up by name)."""
import importlib.util
import os
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location(
    "distinct", os.path.join(ROOT, "scripts/flarium-distinct-check.py"))
distinct = importlib.util.module_from_spec(spec)
spec.loader.exec_module(distinct)

fails = 0


def check(name, cond):
    global fails
    print(("ok  " if cond else "FAIL"), name)
    if not cond:
        fails += 1


problems, apps = distinct.check(ROOT)
check("real Flair faces pass", problems == [])
check("five Flair faces found", len(apps) == 5)


def fixture(tmp, faces):
    for app, qml in faces.items():
        path = os.path.join(tmp, "apps", app, "qml")
        os.makedirs(path)
        with open(os.path.join(path, "main.qml"), "w") as fh:
            fh.write(qml)
    return distinct.check(tmp)[0]


ALPHA = """import QtQuick
Rectangle { color: "#0f2b3d"
  border.color: "#2a5a7a"
  border.width: 1
  radius: 8
  ColumnLayout {
    anchors.fill: parent
    anchors.margins: 16
    spacing: 10
    Text { text: "Alpha home" }
    Text { text: "Alpha only" }
    Rectangle { height: 2; color: "#f2762e" }
    Rectangle { width: 110; height: 38; radius: 4; color: "#f2762e"
      Text { text: "Go alpha" } }
  }
}
"""
BETA = """import QtQuick
Rectangle { color: "#0f2b3d"
  RowLayout { ListView {} MouseArea {}
    Text { text: "Beta shelf" } Text { text: "Beta picks" }
    Text { text: "Open beta" } } }
"""

with tempfile.TemporaryDirectory() as tmp:
    check("distinct fixture passes (shared palette allowed)",
          fixture(tmp, {"flarium-alpha": ALPHA, "flarium-beta": BETA}) == [])

with tempfile.TemporaryDirectory() as tmp:
    bad = fixture(tmp, {"flarium-alpha": ALPHA, "flarium-beta": ALPHA})
    check("identical copy caught", any("identical QML" in p for p in bad))

with tempfile.TemporaryDirectory() as tmp:
    # Same template, labels swapped: words differ, body still a copy.
    twin = ALPHA.replace("Alpha home", "Beta home").replace(
        "Alpha only", "Beta only").replace("Go alpha", "Go beta")
    bad = fixture(tmp, {"flarium-alpha": ALPHA, "flarium-beta": twin})
    text = "\n".join(bad)
    check("relabelled template caught by line similarity",
          "of QML lines shared" in text)
    check("relabelled template caught by structure",
          "identical layout/control structure" in text)

with tempfile.TemporaryDirectory() as tmp:
    shared = BETA.replace("Beta shelf", "Alpha home")
    bad = fixture(tmp, {"flarium-alpha": ALPHA, "flarium-beta": shared})
    check("shared label caught",
          any("shared static label" in p for p in bad))

with tempfile.TemporaryDirectory() as tmp:
    quiet = 'Rectangle { Text { text: "Only words" } }\n'
    bad = fixture(tmp, {"flarium-alpha": ALPHA, "flarium-beta": quiet})
    check("wordless face caught",
          any("needs its own words" in p for p in bad))

with tempfile.TemporaryDirectory() as tmp:
    bad = fixture(tmp, {"flarium-alpha": ALPHA})
    check("single face cannot pass by default",
          any("at least 2" in p for p in bad))

raise SystemExit(1 if fails else 0)
