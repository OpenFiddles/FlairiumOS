#!/usr/bin/env python3
"""Tests for scripts/flarium-palette-check.py (CI picks this up by name)."""
import importlib.util
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location(
    "palette", os.path.join(ROOT, "scripts/flarium-palette-check.py"))
pal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pal)

fails = 0


def check(name, cond):
    global fails
    print(("ok  " if cond else "FAIL"), name)
    if not cond:
        fails += 1


# Documented ratios in docs/flarium-look.md.
check("baby sky on ink ~10:1", abs(pal.contrast("#a9ddf5", "#0f2b3d") - 10.0) < 0.15)
check("cream on ink ~13.8:1", abs(pal.contrast("#fff7ed", "#0f2b3d") - 13.8) < 0.15)
check("fiery on ink ~5.2:1", abs(pal.contrast("#f2762e", "#0f2b3d") - 5.2) < 0.15)
check("contrast is symmetric",
      pal.contrast("#a9ddf5", "#0f2b3d") == pal.contrast("#0f2b3d", "#a9ddf5"))
check("same colour is 1:1", pal.contrast("#0f2b3d", "#0f2b3d") == 1.0)

problems, seen, _ = pal.check(ROOT)
check("real app QML passes", problems == [])
check("baby sky actually used", seen.get("#a9ddf5", 0) > 0)
check("no retired colour in tree", not (set(seen) & pal.RETIRED))

with tempfile.TemporaryDirectory() as tmp:
    qml = os.path.join(tmp, "apps/demo/qml")
    os.makedirs(qml)
    with open(os.path.join(qml, "main.qml"), "w") as fh:
        fh.write('color: "#E8622C"\ncolor: "#123456"\ncolor: "#a9ddf5"\n')
    bad, _, _ = pal.check(tmp)
    check("retired harsh orange caught (any case)",
          any("retired" in p for p in bad))
    check("unknown colour caught", any("unknown colour #123456" in p for p in bad))
    check("known colour not flagged",
          not any("unknown colour #a9ddf5" in p for p in bad))

with tempfile.TemporaryDirectory() as tmp:
    bad, _, _ = pal.check(tmp)
    check("empty tree fails honestly, not silently green", len(bad) == 1)

print(f"{'FAIL' if fails else 'ok'}: palette tests, {fails} failure(s)")
sys.exit(1 if fails else 0)
