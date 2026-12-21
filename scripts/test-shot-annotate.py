#!/usr/bin/env python3
"""Tests for Flair Shot annotate (CI picks this up by name).

Annotate draws one fiery arrow into a NEW file and never touches the
original. Fixture is a real zlib-compressed PNG Shot did not write.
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
FIERY = (0xF2, 0x76, 0x2E)
CREAM = (0xFF, 0xF7, 0xED)


def check(name, cond):
    global fails
    print(("ok  " if cond else "FAIL"), name)
    if not cond:
        fails += 1


def chunk(kind, data):
    return (struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))


def make_png(path, w, h, rgb):
    rows = b"".join(bytes([0]) + bytes(rgb) * w for _ in range(h))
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
    original = make_png(src, 120, 90, (0x0F, 0x2B, 0x3D))  # ink
    r = run("annotate", src, "10,45,100,45")
    check("annotate exits 0", r.returncode == 0)
    out = os.path.join(tmp, "shot-annotated.png")
    check("default -annotated.png written", os.path.isfile(out))
    check("original untouched", open(src, "rb").read() == original)
    w, h, px = read_rgb(out)
    check("size preserved", (w, h) == (120, 90))
    check("shaft centre is fiery", px[55, 45] == FIERY)
    check("tip is fiery", px[100, 45] == FIERY)
    check("cream halo beside shaft", CREAM in (px[55, 40], px[55, 41], px[55, 49], px[55, 50]))
    check("arrowhead wing drawn", any(px[x, y] == FIERY
                                      for x in range(80, 101) for y in range(28, 40)))
    check("far corner untouched", px[2, 2] == (0x0F, 0x2B, 0x3D))
    check("no retired harsh orange", (0xE8, 0x62, 0x2C) not in px.values())

    r = run("annotate", src, "10,45,100,45", src)
    check("overwrite of original refused (exit 2)", r.returncode == 2)
    check("original still untouched", open(src, "rb").read() == original)
    r = run("annotate", src, "50,45,50,45")
    check("zero-length arrow refused (exit 2)", r.returncode == 2)
    r = run("annotate", src, "10,45,500,45")
    check("tip outside image refused by name (exit 2)",
          r.returncode == 2 and "outside the 120x90" in r.stderr)
    r = run("annotate", src, "left,top,right,bottom")
    check("non-numeric arrow refused (exit 2)", r.returncode == 2)
    r = run("annotate", os.path.join(tmp, "missing.png"), "1,1,9,9")
    check("missing input fails (exit 1)", r.returncode == 1)
    r = run("--help")
    check("help lists annotate", "annotate <in.png>" in r.stdout)

print(f"{'FAIL' if fails else 'PASS'}: {fails} failures")
sys.exit(1 if fails else 0)
