#!/usr/bin/env python3
"""Tests for Flair Shot grid (CI picks this up by name).

Grid burns rule-of-thirds lines into a NEW file and never touches
the original. Fixture is a real zlib-compressed PNG Shot did not
write, each pixel encoding its own coordinates. Binary checks run
when cargo is available; without it they print SKIP.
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
        rows += bytes([0]) + b"".join(bytes([x & 0xFF, y & 0xFF, 7])
                                       for x in range(w))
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

FIERY = (0xF2, 0x76, 0x2E)
CREAM = (0xFF, 0xF3, 0xE2)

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
    original = make_png(src, 90, 60)

    r = run("grid", src)
    out = os.path.join(tmp, "shot-grid.png")
    check("grid exits 0", r.returncode == 0)
    check("default -grid.png written", os.path.exists(out))
    w, h, px = read_rgb(out)
    check("size unchanged 90x60", (w, h) == (90, 60))
    check("vertical thirds are fiery", px[30, 0] == FIERY and px[60, 59] == FIERY)
    check("horizontal thirds are fiery", px[0, 20] == FIERY and px[89, 40] == FIERY)
    check("crossing stays fiery, not halo", px[30, 20] == FIERY)
    check("cream halo beside lines", px[29, 0] == CREAM and px[0, 19] == CREAM)
    check("pixels away from grid preserved",
          px[0, 0] == (0, 0, 7) and px[45, 30] == (45, 30, 7))
    check("original untouched", open(src, "rb").read() == original)

    named = os.path.join(tmp, "named.png")
    r = run("grid", src, named)
    check("named output written", r.returncode == 0 and os.path.exists(named))

    big = os.path.join(tmp, "big.png")
    make_png(big, 720, 480)
    r = run("grid", big)
    w, h, px = read_rgb(os.path.join(tmp, "big-grid.png"))
    check("big shot gets 2px lines", r.returncode == 0
          and px[239, 0] == FIERY and px[240, 0] == FIERY
          and px[238, 0] == CREAM and px[241, 0] == CREAM)

    tiny = os.path.join(tmp, "tiny.png")
    make_png(tiny, 8, 20)
    r = run("grid", tiny)
    check("tiny shot refused by name", r.returncode == 2 and "9px" in r.stderr
          and not os.path.exists(os.path.join(tmp, "tiny-grid.png")))
    r = run("grid", src, src)
    check("overwrite of original refused", r.returncode == 2
          and open(src, "rb").read() == original)
    r = run("grid", os.path.join(tmp, "missing.png"))
    check("missing input fails honestly", r.returncode == 1)
    r = run("--help")
    check("usage lists grid", "grid <in.png>" in r.stdout)

print("FAILURES:", fails) if fails else print("all shot-grid checks pass")
sys.exit(1 if fails else 0)
