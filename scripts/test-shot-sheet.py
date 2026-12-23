#!/usr/bin/env python3
"""Tests for Flair Shot sheet (CI picks this up by name).

Sheet lays shots into a contact grid in a NEW file, fitted never
stretched/upscaled, originals untouched. Fixtures are real
zlib-compressed PNGs Shot did not write, solid colours.
Binary checks run when cargo is available; without it they print SKIP.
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
    if not shutil.which("cargo"):
        print("SKIP no cargo")
        return 0
    build = subprocess.run(
        ["cargo", "build", "--quiet", "--manifest-path",
         os.path.join(ROOT, "apps/flarium-shot/Cargo.toml")],
        capture_output=True, text=True)
    check("shot builds", build.returncode == 0)
    if build.returncode:
        print(build.stderr[-2000:])
        return 1
    binp = os.path.join(ROOT, "apps/flarium-shot/target/debug/flarium-shot")
    with tempfile.TemporaryDirectory() as td:
        red = os.path.join(td, "red.png")
        green = os.path.join(td, "green.png")
        blue = os.path.join(td, "blue.png")
        orig = make_png(red, 64, 32, (255, 0, 0))       # wide
        make_png(green, 16, 64, (0, 255, 0))            # tall
        make_png(blue, 8, 8, (0, 0, 255))               # tiny, no upscale

        def run(*a):
            return subprocess.run([binp, "sheet", *a],
                                  capture_output=True, text=True)

        r = run(red, green, blue, "--cell", "32")
        out = os.path.join(td, "red-sheet.png")
        check("sheet exits 0, default -sheet.png", r.returncode == 0 and os.path.exists(out))
        check("map lists numbered files + real sizes",
              "1. " in r.stdout and "red.png (64x32)" in r.stdout
              and "3. " in r.stdout and "blue.png (8x8)" in r.stdout)
        w, h, px = read_rgb(out)
        # default cols = ceil(sqrt(3)) = 2, rows 2: 32+4+32 square
        check("near-square grid 68x68", (w, h) == (68, 68))
        check("wide shot fitted 32x16 centred", px[16, 16] == (255, 0, 0)
              and px[16, 0] == SKY and px[16, 31] == SKY)
        check("fiery gap between cells", px[33, 16] == FIERY and px[16, 33] == FIERY)
        check("tall shot fitted 8x32 centred", px[36 + 16, 16] == (0, 255, 0)
              and px[36, 16] == SKY)
        check("tiny shot never upscaled", px[16, 36 + 16] == (0, 0, 255)
              and px[16, 36] == SKY)
        check("empty trailing cell is sky", px[52, 52] == SKY)
        check("original untouched", open(red, "rb").read() == orig)

        r = run(red, green, blue, "--cols", "3", "--cell", "16",
                "--out", os.path.join(td, "row.png"))
        w, h, _ = read_rgb(os.path.join(td, "row.png"))
        check("--cols 3 one row 56x16", r.returncode == 0 and (w, h) == (56, 16))
        check("one shot refused exit 2", run(red).returncode == 2)
        check("--cols too big exit 2", run(red, green, "--cols", "3").returncode == 2)
        check("--cell too small exit 2", run(red, green, "--cell", "8").returncode == 2)
        check("junk --cols exit 2", run(red, green, "--cols", "x").returncode == 2)
        check("unknown option exit 2", run(red, green, "--zoom").returncode == 2)
        check("overwrite original refused exit 2",
              run(red, green, "--out", red).returncode == 2
              and open(red, "rb").read() == orig)
        check("missing file exit 1",
              run(red, os.path.join(td, "nope.png")).returncode == 1)
    print("FAILURES", fails) if fails else print("all sheet checks pass")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
