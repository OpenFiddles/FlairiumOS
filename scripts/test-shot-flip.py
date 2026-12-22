#!/usr/bin/env python3
"""Tests for Flair Shot flip (CI picks this up by name).

Flip mirrors a shot into a NEW file and never touches
the original.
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
    original = make_png(src, 4, 3)

    r = run("flip", src, "horizontal")
    out = os.path.join(tmp, "shot-flippedh.png")
    check("flip horizontal exits 0", r.returncode == 0)
    check("default -flippedh.png written", os.path.exists(out))
    w, h, px = read_rgb(out)
    check("horizontal keeps 4x3", (w, h) == (4, 3))
    check("h top-left is source 3,0", px[0, 0] == (3, 0, 7))
    check("h top-right is source 0,0", px[3, 0] == (0, 0, 7))
    check("h bottom-left is source 3,2", px[0, 2] == (3, 2, 7))
    check("h rows unchanged vertically", px[1, 1] == (2, 1, 7))
    check("original untouched", open(src, "rb").read() == original)

    outv = os.path.join(tmp, "v.png")
    r = run("flip", src, "vertical", outv)
    w, h, px = read_rgb(outv)
    check("vertical keeps 4x3, top/bottom swapped",
          r.returncode == 0 and (w, h) == (4, 3)
          and px[0, 0] == (0, 2, 7) and px[3, 2] == (3, 0, 7)
          and px[1, 1] == (1, 1, 7))

    outm = os.path.join(tmp, "m.png")
    r = run("flip", src, "mirror", outm)
    w, h, px = read_rgb(outm)
    check("mirror alias = horizontal", r.returncode == 0 and px[0, 0] == (3, 0, 7))

    # flipping twice returns the original pixels
    back = os.path.join(tmp, "back.png")
    r = run("flip", out, "h", back)
    w, h, px = read_rgb(back)
    check("double flip restores pixels", r.returncode == 0 and px[0, 0] == (0, 0, 7) and px[3, 2] == (3, 2, 7))

    r = run("flip", src, "diagonal")
    check("diagonal refused by name", r.returncode == 2 and "horizontal or vertical" in r.stderr)
    r = run("flip", src)
    check("missing axis refused", r.returncode == 2)
    r = run("flip", src, "h", src)
    check("overwrite of original refused", r.returncode == 2
          and open(src, "rb").read() == original)
    r = run("flip", os.path.join(tmp, "missing.png"), "h")
    check("missing input fails honestly", r.returncode == 1)
    r = run("--help")
    check("usage lists flip", "flip <in.png>" in r.stdout)

print("FAILURES:", fails) if fails else print("all shot-flip checks pass")
sys.exit(1 if fails else 0)
