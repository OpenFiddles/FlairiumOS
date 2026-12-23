#!/usr/bin/env python3
"""Tests for the Flair Shot sheet window control and sheet stage.

The camera face must carry a SHEET button beside REDACT, and the sheet
stage must show the finished sheet with the numbered filename map under
it plus column/cell controls and BACK. This checks the QML source for
those pieces and drives the real binary on temporary PNGs through both
the `sheet` command and the window `--action` bridge, including the
refusals (one shot, too many shots, out-of-range cell/columns, overwrite).
No Qt window is opened here; QML controls are pinned by source checks.
Binary checks run when cargo is available; without it they print SKIP.
"""
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = 0
SKY = (0xA9, 0xDD, 0xF5)
FIERY = (0xF2, 0x76, 0x2E)


def check(name, cond):
    global fails
    print(("ok  " if cond else "FAIL"), name)
    if not cond:
        fails += 1


def chunk(kind, data):
    return (struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))


def make_png(path, w, h, rgb):
    rows = (bytes([0]) + bytes(rgb) * w) * h
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(data)
    return data


def read_rgb(path):
    data = open(path, "rb").read()
    pos, idat, w, h = 8, b"", 0, 0
    while pos + 12 <= len(data):
        ln = struct.unpack(">I", data[pos:pos + 4])[0]
        kind, body = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + ln]
        if kind == b"IHDR":
            w, h = struct.unpack(">II", body[:8])
        elif kind == b"IDAT":
            idat += body
        pos += 12 + ln
    raw = zlib.decompress(idat)
    stride = w * 3
    px = {}
    for y in range(h):
        row = raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)]
        for x in range(w):
            px[x, y] = tuple(row[x * 3:x * 3 + 3])
    return w, h, px


def main():
    # ---- QML source checks: button, stage, both controls, BACK -----------
    qml = open(os.path.join(ROOT, "apps/flarium-shot/qml/main.qml")).read()
    check("camera face has SHEET button beside REDACT",
          '"SHEET"' in qml and '"REDACT"' in qml
          and "root.openSheet()" in qml)
    check("sheet stage exists and opens on stage 2",
          'SHEET STAGE' in qml and "root.stage === 2" in qml
          and "id: sheetStage" in qml and "id: sheetPreview" in qml)
    check("sheet stage shows fitted preview with numbered map under it",
          "fillMode: Image.PreserveAspectFit" in qml
          and "model: root.sheetMap" in qml
          and "NUMBERED FILENAME MAP" in qml
          and "root.sheetMap = r.map || []" in qml)
    check("sheet stage has columns and cell controls",
          "sheetColsInput" in qml and "sheetCellInput" in qml
          and '"COLUMNS"' in qml and '"CELL (PX)"' in qml
          and "root.sheetCols" in qml and "root.sheetCell" in qml)
    check("sheet controls carry the command limits and refusals",
          "16-1024" in qml and "--cols must be 1-" in qml
          and "--cell must be a whole number" in qml
          and "--cols must be a whole number" in qml)
    check("sheet stage sends the real sheet action",
          'action: "sheet"' in qml and "inputs: inputs" in qml
          and "cols: cols" in qml and "cell: cell" in qml)
    check("sheet stage has BACK that returns to camera",
          '"BACK"' in qml and "onClicked: root.backToCamera()" in qml)
    check("one shot is refused in the window with a plain line",
          "shots.length < 2" in qml
          and "Pick at least two shots from the filmstrip first." in qml)

    cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
    if not os.path.exists(cargo):
        print("SKIP binary checks: cargo not found")
        print("FAILURES:", fails) if fails else print("all shot-window-sheet checks pass")
        return 1 if fails else 0

    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, CARGO_TARGET_DIR=os.path.join(tmp, "target"))
        build = subprocess.run(
            [cargo, "build", "--offline", "--manifest-path",
             os.path.join(ROOT, "apps/flarium-shot/Cargo.toml")],
            capture_output=True, text=True, env=env)
        check("flarium-shot builds", build.returncode == 0)
        if build.returncode != 0:
            print(build.stderr[-2000:])
            return 1
        exe = os.path.join(tmp, "target/debug/flarium-shot")

        shotdir = os.path.join(tmp, "shots")
        os.makedirs(shotdir)
        shot_env = dict(os.environ, FLARIUM_SHOT_DIR=shotdir)
        shot_env.pop("FLARIUM_SHOT_OPENED", None)

        def cli(*a):
            return subprocess.run([exe, "sheet", *a],
                                  capture_output=True, text=True)

        def action(obj):
            p = subprocess.run([exe, "--action", json.dumps(obj)],
                               capture_output=True, text=True, env=shot_env)
            try:
                reply = json.loads(p.stdout.strip())
            except Exception:
                reply = {}
            return p, reply

        # Real CLI round trip on temporary PNGs.
        red = os.path.join(shotdir, "red.png")
        green = os.path.join(shotdir, "green.png")
        blue = os.path.join(shotdir, "blue.png")
        orig_red = make_png(red, 64, 32, (255, 0, 0))
        orig_green = make_png(green, 16, 64, (0, 255, 0))
        orig_blue = make_png(blue, 8, 8, (0, 0, 255))

        r = cli(red, green, blue, "--cell", "32")
        out = os.path.join(shotdir, "red-sheet.png")
        check("CLI sheet round trip exits 0 and writes -sheet.png",
              r.returncode == 0 and os.path.exists(out))
        check("CLI sheet map lists numbered files with sizes",
              "1. " in r.stdout and "red.png (64x32)" in r.stdout
              and "3. " in r.stdout and "blue.png (8x8)" in r.stdout)
        w, h, px = read_rgb(out)
        check("CLI sheet grid is real 68x68 with sky/fiery pixels",
              (w, h) == (68, 68) and px[16, 16] == (255, 0, 0)
              and px[16, 0] == SKY and px[33, 16] == FIERY)
        check("CLI originals untouched",
              open(red, "rb").read() == orig_red
              and open(green, "rb").read() == orig_green
              and open(blue, "rb").read() == orig_blue)

        # CLI refusals.
        r = cli(red)
        check("CLI one shot refused exit 2", r.returncode == 2)
        r = cli(red, green, "--cols", "3")
        check("CLI columns over shot count refused exit 2",
              r.returncode == 2 and "--cols must be 1-2, not 3" in r.stderr)
        r = cli(red, green, "--cols", "0")
        check("CLI zero columns refused exit 2",
              r.returncode == 2 and "--cols must be 1-2, not 0" in r.stderr)
        r = cli(red, green, "--cols", "x")
        check("CLI junk columns refused exit 2",
              r.returncode == 2 and "whole number" in r.stderr)
        r = cli(red, green, "--cell", "15")
        check("CLI cell below 16 refused exit 2",
              r.returncode == 2 and "--cell must be 16-1024 px, not 15" in r.stderr)
        r = cli(red, green, "--cell", "1025")
        check("CLI cell above 1024 refused exit 2",
              r.returncode == 2 and "--cell must be 16-1024 px, not 1025" in r.stderr)
        r = cli(red, green, "--out", red)
        check("CLI overwrite of original refused exit 2",
              r.returncode == 2 and "refusing to overwrite an original" in r.stderr
              and open(red, "rb").read() == orig_red)

        many = []
        for i in range(65):
            p = os.path.join(shotdir, "many-%02d.png" % i)
            make_png(p, 8, 8, (i * 3 % 256, 40, 90))
            many.append(p)
        r = cli(*many)
        check("CLI 65 shots refused exit 2",
              r.returncode == 2
              and "sheet takes at most 64 shots, not 65" in r.stderr)

        # Real window action round trip (the same handler the QML bridge calls).
        p, reply = action({"action": "sheet", "inputs": [red, green, blue],
                           "cols": 3, "cell": 16})
        win_out = os.path.join(shotdir, "red-sheet.png")
        check("window sheet action succeeds and reports output",
              p.returncode == 0 and reply.get("ok") is True
              and reply.get("output") == win_out
              and os.path.exists(win_out))
        check("window sheet action returns numbered map for the stage",
              reply.get("map") == [
                  "1. %s (64x32)" % red,
                  "2. %s (16x64)" % green,
                  "3. %s (8x8)" % blue,
              ])
        check("window sheet action summary names shots, cols and cell",
              "3 shots, 3 across, 16px cells" in reply.get("message", ""))
        w, h, _ = read_rgb(win_out)
        check("window sheet one row is 56x16", (w, h) == (56, 16))
        check("window sheet leaves originals untouched",
              open(red, "rb").read() == orig_red
              and open(green, "rb").read() == orig_green
              and open(blue, "rb").read() == orig_blue)

        p, reply = action({"action": "sheet", "inputs": [red]})
        check("window action one shot refused with usage line",
              p.returncode != 0 and reply.get("ok") is False
              and "usage: flarium-shot sheet" in reply.get("message", ""))
        p, reply = action({"action": "sheet", "inputs": many, "cell": 16})
        check("window action 65 shots refused with same words",
              p.returncode != 0 and reply.get("ok") is False
              and "sheet takes at most 64 shots, not 65" in reply.get("message", ""))
        p, reply = action({"action": "sheet", "inputs": [red, green],
                           "cols": 3})
        check("window action bad columns refused with same words",
              p.returncode != 0 and reply.get("ok") is False
              and "--cols must be 1-2, not 3" in reply.get("message", ""))
        p, reply = action({"action": "sheet", "inputs": [red, green],
                           "cell": 15})
        check("window action cell below 16 refused with same words",
              p.returncode != 0 and reply.get("ok") is False
              and "--cell must be 16-1024 px, not 15" in reply.get("message", ""))
        p, reply = action({"action": "sheet", "inputs": [red, green],
                           "cell": 1025})
        check("window action cell above 1024 refused with same words",
              p.returncode != 0 and reply.get("ok") is False
              and "--cell must be 16-1024 px, not 1025" in reply.get("message", ""))
        p, reply = action({"action": "sheet", "inputs": [red, green],
                           "out": red})
        check("window action overwrite of original refused, unchanged",
              p.returncode != 0 and reply.get("ok") is False
              and "refusing to overwrite an original" in reply.get("message", "")
              and open(red, "rb").read() == orig_red)
        outside = os.path.join(tmp, "outside.png")
        make_png(outside, 8, 8, (1, 2, 3))
        p, reply = action({"action": "sheet", "inputs": [outside, red]})
        check("window action refuses input outside the shots directory",
              p.returncode != 0 and reply.get("ok") is False
              and "not in the shots directory" in reply.get("message", ""))

        print("SKIP live Qt window check: no display; QML pinned by source, "
              "backend driven through the real action")

    print("FAILURES:", fails) if fails else print("all shot-window-sheet checks pass")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
