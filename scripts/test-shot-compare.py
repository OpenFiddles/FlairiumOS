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
    before = os.path.join(tmp, "before.png")
    orig_b = make_png(before, 4, 3)
    after = os.path.join(tmp, "after.png")
    orig_a = make_png(after, 4, 3)  # identical pixels

    r = run("compare", before, after)
    out = os.path.join(tmp, "before-compare.png")
    check("compare exits 0", r.returncode == 0)
    check("default -compare.png written", os.path.exists(out))
    w, h, px = read_rgb(out)
    check("sheet is 4+4+4 wide, 3 tall", (w, h) == (12, 3))
    check("left half is before pixel-for-pixel", px[0, 0] == (0, 0, 7) and px[3, 2] == (3, 2, 7))
    check("divider is softened fiery", px[4, 0] == (0xF2, 0x76, 0x2E) and px[7, 2] == (0xF2, 0x76, 0x2E))
    check("right half is after pixel-for-pixel", px[8, 0] == (0, 0, 7) and px[11, 2] == (3, 2, 7))
    check("identical shots: 0 changed said plainly", "0 of 12 pixels changed (0.0%)" in r.stdout)
    check("originals untouched", open(before, "rb").read() == orig_b and open(after, "rb").read() == orig_a)

    # one changed pixel in after
    rows = b""
    for y in range(3):
        rows += bytes([0]) + b"".join(bytes([99, 99, 99]) if (x, y) == (1, 1) else bytes([x, y, 7]) for x in range(4))
    ihdr = struct.pack(">IIBBBBB", 4, 3, 8, 2, 0, 0, 0)
    open(after, "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))
    out2 = os.path.join(tmp, "c2.png")
    r = run("compare", before, after, out2)
    w, h, px = read_rgb(out2)
    check("one changed pixel counted", "1 of 12 pixels changed (8.3%)" in r.stdout)
    check("changed pixel lands right side only", px[9, 1] == (99, 99, 99) and px[1, 1] == (1, 1, 7))

    # different heights: sky padding under the shorter, no invented count
    tall = os.path.join(tmp, "tall.png"); make_png(tall, 2, 5)
    out3 = os.path.join(tmp, "c3.png")
    r = run("compare", before, tall, out3)
    w, h, px = read_rgb(out3)
    check("diff sizes: sheet 4+4+2 x max height", r.returncode == 0 and (w, h) == (10, 5))
    check("sky padding under shorter before", px[0, 4] == (0xA9, 0xDD, 0xF5))
    check("diff sizes: no pixel count invented", "sizes differ, no pixel count" in r.stdout)

    r = run("compare", before, after, before)
    check("overwrite of before refused", r.returncode == 2 and open(before, "rb").read() == orig_b)
    r = run("compare", before, after, after)
    check("overwrite of after refused", r.returncode == 2)
    r = run("compare", before)
    check("missing after refused", r.returncode == 2)
    r = run("compare", os.path.join(tmp, "missing.png"), after)
    check("missing input fails honestly", r.returncode == 1)
    r = run("--help")
    check("usage lists compare", "compare <before.png>" in r.stdout)

print("FAILURES:", fails) if fails else print("all shot-compare checks pass")
sys.exit(1 if fails else 0)
