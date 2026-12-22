#!/usr/bin/env python3
"""Tests for Flair Shot crop (CI picks this up by name).

Crop trims a shot into a NEW file and never touches the original.
Fixture is a real zlib-compressed PNG Shot did not write, each pixel
encoding its own coordinates. Binary checks run when cargo is
available; without it they print SKIP.
"""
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


def make_png(path, w, h):
    rows = b""
    for y in range(h):
        rows += bytes([0]) + b"".join(bytes([x, y, 7]) for x in range(w))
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
    original = make_png(src, 40, 30)

    r = run("crop", src, "5,4,10,6")
    out = os.path.join(tmp, "shot-cropped.png")
    check("crop exits 0", r.returncode == 0)
    check("default -cropped.png written", os.path.exists(out))
    w, h, px = read_rgb(out)
    check("cropped size is 10x6", (w, h) == (10, 6))
    check("top-left pixel is source 5,4", px[0, 0] == (5, 4, 7))
    check("bottom-right pixel is source 14,9", px[9, 5] == (14, 9, 7))
    check("original untouched", open(src, "rb").read() == original)

    r = run("crop", src, "35,25,20,20", os.path.join(tmp, "clamped.png"))
    w, h, px = read_rgb(os.path.join(tmp, "clamped.png"))
    check("edge region clamps to 5x5", r.returncode == 0 and (w, h) == (5, 5))
    check("clamp is said out loud", "clamped" in r.stdout)
    check("clamped corner pixel is source 39,29", px[4, 4] == (39, 29, 7))

    r = run("crop", src, "40,0,5,5")
    check("region outside image refused", r.returncode == 2
          and "outside" in r.stderr)
    r = run("crop", src, "0,0,0,5")
    check("zero width refused", r.returncode == 2)
    r = run("crop", src, "nonsense")
    check("bad region refused", r.returncode == 2)
    r = run("crop", src, "0,0,5,5", src)
    check("overwrite of original refused", r.returncode == 2
          and open(src, "rb").read() == original)
    r = run("crop", os.path.join(tmp, "missing.png"), "0,0,5,5")
    check("missing input fails honestly", r.returncode == 1)
    r = run("--help")
    check("usage lists crop", "crop <in.png>" in r.stdout)

print("FAILURES:", fails) if fails else print("all shot-crop checks pass")
sys.exit(1 if fails else 0)
