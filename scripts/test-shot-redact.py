#!/usr/bin/env python3
"""Tests for Flair Shot redact (CI picks this up by name).

Redact pixelates a rectangle into a NEW file and never touches the
original. Fixtures are real compressed PNGs (zlib deflate, mixed
scanline filters, RGB/RGBA/gray) so the std-only decoder is proven
against files Shot did not write itself. Binary checks run when cargo
is available; without it they print SKIP.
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


def make_png(path, w, h, color, pixel, filters=None):
    ch = {0: 1, 2: 3, 4: 2, 6: 4}[color]
    rows = []
    prev = bytes(w * ch)
    for y in range(h):
        raw = b"".join(bytes(pixel(x, y)) for x in range(w))
        f = (filters or [0] * h)[y % len(filters or [0])]
        if f == 0:
            enc = raw
        elif f == 1:
            enc = bytes((raw[i] - (raw[i - ch] if i >= ch else 0)) & 0xFF
                        for i in range(len(raw)))
        elif f == 2:
            enc = bytes((raw[i] - prev[i]) & 0xFF for i in range(len(raw)))
        elif f == 3:
            enc = bytes((raw[i] - (((raw[i - ch] if i >= ch else 0) + prev[i]) // 2)) & 0xFF
                        for i in range(len(raw)))
        else:  # Paeth
            def paeth(a, b, c):
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                return a if pa <= pb and pa <= pc else (b if pb <= pc else c)
            enc = bytes((raw[i] - paeth(raw[i - ch] if i >= ch else 0, prev[i],
                                         prev[i - ch] if i >= ch else 0)) & 0xFF
                        for i in range(len(raw)))
        rows.append(bytes([f]) + enc)
        prev = raw
    ihdr = struct.pack(">IIBBBBB", w, h, 8, color, 0, 0, 0)
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
            + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(data)
    return data


def read_rgb(path):
    """Decode Shot's own output (8-bit RGB, filter 0 rows)."""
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
    exe = os.path.join(tmp, "target/debug/flarium-shot")

    def run(*args):
        return subprocess.run([exe, *args], capture_output=True, text=True)

    # Checkerboard secret in a compressed RGB PNG, all filters exercised.
    src = os.path.join(tmp, "shot.png")
    original = make_png(src, 48, 36, 2,
                        lambda x, y: (255, 255, 255) if (x + y) % 2 else (0, 0, 0),
                        filters=[0, 1, 2, 3, 4])
    r = run("redact", src, "12,12,24,12")
    out = os.path.join(tmp, "shot-redacted.png")
    check("redact succeeds, default -redacted name", r.returncode == 0 and os.path.exists(out))
    check("original untouched", open(src, "rb").read() == original)
    w, h, px = read_rgb(out)
    check("size preserved", (w, h) == (48, 36))
    inside = {px[x, y] for x in range(12, 36) for y in range(12, 24)}
    check("region pixelated to flat block average", inside == {(127, 127, 127)})
    check("outside region unchanged",
          px[0, 0] == (0, 0, 0) and px[1, 0] == (255, 255, 255)
          and px[46, 35] == (255, 255, 255) and px[47, 35] == (0, 0, 0))

    # RGBA + gray inputs decode too.
    rgba = os.path.join(tmp, "rgba.png")
    make_png(rgba, 24, 24, 6, lambda x, y: (200, 30, 30, 128))
    r = run("redact", rgba, "0,0,24,24", os.path.join(tmp, "rgba-out.png"))
    check("RGBA redacts", r.returncode == 0)
    _, _, px = read_rgb(os.path.join(tmp, "rgba-out.png"))
    check("RGBA colour kept, alpha dropped", px[5, 5] == (200, 30, 30))
    gray = os.path.join(tmp, "gray.png")
    make_png(gray, 24, 24, 0, lambda x, y: (90,))
    r = run("redact", gray, "0,0,12,12")
    check("gray redacts", r.returncode == 0)

    # Clamping + refusals.
    r = run("redact", src, "40,30,100,100", os.path.join(tmp, "clamp.png"))
    check("region clamped to image", r.returncode == 0 and "40,30,8,6" in r.stdout)
    r = run("redact", src, "100,100,5,5")
    check("non-overlapping region refused", r.returncode == 2)
    r = run("redact", src, "0,0,10,10", src)
    check("overwriting original refused", r.returncode == 2
          and open(src, "rb").read() == original)
    r = run("redact", src, "banana")
    check("bad region refused", r.returncode == 2)
    r = run("redact", src, "0,0,0,5")
    check("zero-size region refused", r.returncode == 2)
    notpng = os.path.join(tmp, "nope.png")
    open(notpng, "wb").write(b"not a png at all")
    r = run("redact", notpng, "0,0,5,5")
    check("non-PNG refused honestly", r.returncode == 1 and "not a PNG" in r.stderr)

print("FAILURES:", fails)
sys.exit(1 if fails else 0)
