#!/usr/bin/env python3
"""Tests for Flair Shot resize (CI picks this up by name).

Resize writes a smaller copy into a NEW file and never touches the
original. The fixture is a real zlib-compressed PNG with a flat colour
block on the left and a coordinate pattern on the right.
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


def check(name, cond):
    global fails
    print(("ok  " if cond else "FAIL"), name)
    if not cond:
        fails += 1


def chunk(kind, data):
    return (struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))


FLAT = (40, 200, 90)


def make_png(path, w, h):
    rows = b""
    for y in range(h):
        row = b""
        for x in range(w):
            if x < w // 2:
                row += bytes(FLAT)
            else:
                row += bytes([x, y, 7])
        rows += bytes([0]) + row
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
        assert raw[y * (stride + 1)] == 0
        for x in range(w):
            i = y * (stride + 1) + 1 + x * 3
            px[x, y] = tuple(raw[i:i + 3])
    return w, h, px


cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    sys.exit(0)

with tempfile.TemporaryDirectory() as tmp:
    env = dict(os.environ, CARGO_TARGET_DIR=os.path.join(tmp, "target"))
    build = subprocess.run(
        [cargo, "build", "--offline", "--manifest-path",
         os.path.join(ROOT, "apps/flarium-shot/Cargo.toml")],
        capture_output=True, text=True, env=env)
    check("flarium-shot builds", build.returncode == 0)
    if build.returncode != 0:
        print(build.stderr[-2000:])
        sys.exit(1)
    exe = os.path.join(tmp, "target", "debug", "flarium-shot")

    def run(*args):
        return subprocess.run([exe, *args], capture_output=True, text=True)

    src = os.path.join(tmp, "shot.png")
    original = make_png(src, 16, 8)

    # <width> keeps the shape and adds -<width> to the name.
    r = run("resize", src, "8")
    out = os.path.join(tmp, "shot-8.png")
    check("resize width exits 0", r.returncode == 0)
    check("default -8.png written", os.path.exists(out))
    w, h, px = read_rgb(out)
    check("shape kept: 16x8 -> 8x4", (w, h) == (8, 4))
    check("original untouched", open(src, "rb").read() == original)
    check("flat block keeps its colour", px[1, 1] == FLAT and px[3, 3] == FLAT)
    check("pattern side is averaged", px[7, 0] == (15, 1, 7))

    # <width>x<height> that is wider than the source crops top/bottom.
    r = run("resize", src, "8x2")
    out = os.path.join(tmp, "shot-8x2.png")
    check("resize WxH exits 0", r.returncode == 0)
    check("default -8x2.png written", os.path.exists(out))
    w, h, px = read_rgb(out)
    check("exact size 8x2", (w, h) == (8, 2))
    check("crop edge is said out loud",
          "cropped" in r.stdout and "top" in r.stdout and "bottom" in r.stdout)
    check("cropped flat block keeps its colour", px[1, 0] == FLAT)
    check("original untouched after crop", open(src, "rb").read() == original)

    # <width>x<height> that is narrower than the source crops left/right.
    r = run("resize", src, "4x8", os.path.join(tmp, "tall.png"))
    w, h, px = read_rgb(os.path.join(tmp, "tall.png"))
    check("narrow target is 4x8", r.returncode == 0 and (w, h) == (4, 8))
    check("left/right crop is said out loud",
          "cropped" in r.stdout and "left" in r.stdout and "right" in r.stdout)

    # --json carries input, output, old size and new size.
    outj = os.path.join(tmp, "json.png")
    r = run("resize", src, "8x4", outj, "--json")
    try:
        doc = json.loads(r.stdout)
    except Exception:
        doc = {}
    check("--json parses", r.returncode == 0 and isinstance(doc, dict))
    check("--json input field", doc.get("input") == src)
    check("--json output field", doc.get("output") == outj)
    check("--json old size", doc.get("oldWidth") == 16 and doc.get("oldHeight") == 8
          and doc.get("oldSize") == "16x8")
    check("--json new size", doc.get("newWidth") == 8 and doc.get("newHeight") == 4
          and doc.get("newSize") == "8x4")

    # 0 width or height is refused with exit code 2.
    r = run("resize", src, "0")
    check("0 width refused with exit 2", r.returncode == 2 and "0" in r.stderr)
    r = run("resize", src, "8x0")
    check("0 height refused with exit 2", r.returncode == 2 and "0" in r.stderr)

    # Larger sizes are refused unless --allow-larger is named.
    r = run("resize", src, "32")
    check("larger refused without --allow-larger",
          r.returncode == 2 and "--allow-larger" in r.stderr
          and not os.path.exists(os.path.join(tmp, "shot-32.png")))
    r = run("resize", src, "32", "--allow-larger")
    w, h, px = read_rgb(os.path.join(tmp, "shot-32.png"))
    check("--allow-larger permits a larger copy",
          r.returncode == 0 and (w, h) == (32, 16)
          and open(src, "rb").read() == original)

    # Bad input, overwrite and missing args are refused.
    bad = os.path.join(tmp, "bad.png")
    open(bad, "wb").write(b"not a png at all")
    r = run("resize", bad, "4")
    check("unparseable input refused", r.returncode != 0)
    r = run("resize", src, "8", src)
    check("overwrite of original refused", r.returncode == 2
          and open(src, "rb").read() == original)
    r = run("resize", src)
    check("missing size refused with exit 2", r.returncode == 2)
    r = run("--help")
    check("usage lists resize", "resize <in.png>" in r.stdout)

print("FAILURES:", fails) if fails else print("all shot-resize checks pass")
sys.exit(1 if fails else 0)
