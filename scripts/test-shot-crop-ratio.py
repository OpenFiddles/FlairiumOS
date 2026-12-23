#!/usr/bin/env python3
"""Tests for Flair Shot crop-ratio (CI picks this up by name).

Crop-ratio keeps the largest rectangle of a chosen shape in a NEW
file and never touches the original.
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
    original = make_png(src, 64, 48)

    r = run("crop-ratio", src, "square")
    out = os.path.join(tmp, "shot-1x1.png")
    check("square exits 0 + default name", r.returncode == 0 and os.path.exists(out))
    w, h, px = read_rgb(out)
    check("square is centered 48x48", (w, h) == (48, 48) and px[0, 0] == (8, 0, 7) and px[47, 47] == (55, 47, 7))

    r = run("crop-ratio", src, "thumbnail", os.path.join(tmp, "thumb.png"))
    w, h, px = read_rgb(os.path.join(tmp, "thumb.png"))
    check("thumbnail is centered 64x36", r.returncode == 0 and (w, h) == (64, 36) and px[0, 0] == (0, 6, 7))

    r = run("crop-ratio", src, "9:16", os.path.join(tmp, "story.png"))
    w, h, px = read_rgb(os.path.join(tmp, "story.png"))
    check("story 9:16 is 27x48 centered", r.returncode == 0 and (w, h) == (27, 48) and px[0, 0] == (18, 0, 7))

    r = run("crop-ratio", src, "portrait", os.path.join(tmp, "port.png"), "--anchor", "right")
    w, h, px = read_rgb(os.path.join(tmp, "port.png"))
    check("portrait anchored right keeps right edge", r.returncode == 0 and (w, h) == (38, 48) and px[37, 0] == (63, 0, 7))

    r = run("crop-ratio", src, "16:9", os.path.join(tmp, "top.png"), "--anchor", "top")
    w, h, px = read_rgb(os.path.join(tmp, "top.png"))
    check("anchor top keeps top edge", r.returncode == 0 and px[0, 0] == (0, 0, 7))
    r = run("crop-ratio", src, "16/9", os.path.join(tmp, "bot.png"), "--anchor", "bottom")
    w, h, px = read_rgb(os.path.join(tmp, "bot.png"))
    check("anchor bottom + slash ratio", r.returncode == 0 and px[0, 35] == (0, 47, 7))

    exact = os.path.join(tmp, "exact.png"); make_png(exact, 32, 18)
    r = run("crop-ratio", exact, "thumbnail")
    check("already-shaped shot copies + says so", r.returncode == 0 and "already that shape" in r.stdout
          and os.path.exists(os.path.join(tmp, "exact-16x9.png")))

    check("bad ratio refused", run("crop-ratio", src, "banana").returncode == 2)
    check("zero ratio refused", run("crop-ratio", src, "0:9").returncode == 2)
    check("huge ratio refused", run("crop-ratio", src, "1000:1").returncode == 2)
    check("bad anchor refused", run("crop-ratio", src, "square", os.path.join(tmp,"a.png"), "--anchor", "diagonal").returncode == 2)
    check("overwrite refused", run("crop-ratio", src, "square", src).returncode == 2
          and open(src, "rb").read() == original)
    check("missing input fails honestly", run("crop-ratio", os.path.join(tmp, "no.png"), "square").returncode == 1)
    check("original untouched", open(src, "rb").read() == original)
    r = run("--help")
    check("usage lists crop-ratio", "crop-ratio <in.png>" in r.stdout)

print("FAILURES:", fails) if fails else print("all shot-crop-ratio checks pass")
sys.exit(1 if fails else 0)
