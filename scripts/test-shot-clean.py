#!/usr/bin/env python3
"""Tests for Flair Shot clean (CI picks this up by name).

Clean strips metadata chunks into a NEW file, pixels unchanged,
removed contents never echoed, originals untouched. Fixtures are real
zlib-compressed PNGs Shot did not write, with planted metadata.
Binary checks run when cargo is available; without it they print SKIP.
"""
import json
import os
import shutil
import struct
import subprocess
import tempfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = 0
SECRET = b"/home/alyshia/secret-path"


def check(name, cond):
    global fails
    print(("ok  " if cond else "FAIL"), name)
    if not cond:
        fails += 1


def chunk(kind, data):
    return (struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))


def kinds(path):
    data = open(path, "rb").read()
    out, pos = [], 8
    while pos + 12 <= len(data):
        ln = struct.unpack(">I", data[pos:pos + 4])[0]
        out.append(data[pos + 4:pos + 8])
        pos += 12 + ln
    return out


def make_png(path, extra=()):
    rows = (bytes([0]) + bytes((169, 221, 245)) * 4) * 3
    ihdr = struct.pack(">IIBBBBB", 4, 3, 8, 2, 0, 0, 0)
    parts = [b"\x89PNG\r\n\x1a\n", chunk(b"IHDR", ihdr)]
    parts += [chunk(k, d) for k, d in extra]
    parts += [chunk(b"gAMA", struct.pack(">I", 45455)),
              chunk(b"IDAT", zlib.compress(rows, 9)), chunk(b"IEND", b"")]
    data = b"".join(parts)
    open(path, "wb").write(data)
    return data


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

    def run(*args):
        return subprocess.run([binp, *args], capture_output=True, text=True)

    with tempfile.TemporaryDirectory() as td:
        src = os.path.join(td, "shot.png")
        orig = make_png(src, [(b"tEXt", b"Comment\x00" + SECRET),
                              (b"eXIf", b"II*\x00fake"),
                              (b"tIME", struct.pack(">HBBBBB", 2026, 12, 24, 1, 29, 0)),
                              (b"zzZZ", b"unknown ancillary")])
        r = run("clean", src, "--json")
        out = os.path.join(td, "shot-clean.png")
        check("clean exits 0", r.returncode == 0)
        info = json.loads(r.stdout) if r.returncode == 0 else {}
        check("json counts 4 removed", info.get("removedChunks") == 4)
        check("json names kinds only",
              info.get("removed") == {"eXIf": 1, "tEXt": 1, "tIME": 1, "zzZZ": 1})
        check("secret never echoed", SECRET.decode() not in r.stdout + r.stderr)
        check("metadata gone, render chunks kept",
              kinds(out) == [b"IHDR", b"gAMA", b"IDAT", b"IEND"])
        check("secret bytes gone from file", SECRET not in open(out, "rb").read())
        check("original untouched", open(src, "rb").read() == orig)
        # IDAT identical => pixels unchanged.
        def idat(p):
            d, pos, acc = open(p, "rb").read(), 8, b""
            while pos + 12 <= len(d):
                ln = struct.unpack(">I", d[pos:pos + 4])[0]
                if d[pos + 4:pos + 8] == b"IDAT":
                    acc += d[pos + 8:pos + 8 + ln]
                pos += 12 + ln
            return acc
        check("image data byte-identical", idat(src) == idat(out))

        plain = os.path.join(td, "plain.png")
        make_png(plain)
        r = run("clean", plain)
        check("already-clean says so", r.returncode == 0 and "already clean" in r.stdout)
        check("overwrite original refused", run("clean", src, src).returncode == 2)
        check("bad flag exit 2", run("clean", src, "--nope").returncode == 2)
        check("missing file exit 1", run("clean", os.path.join(td, "no.png")).returncode == 1)

        bad = os.path.join(td, "bad.png")
        data = bytearray(make_png(bad, [(b"tEXt", b"a\x00b")]))
        data[-13] ^= 0xFF  # break IDAT crc area / chunk bytes
        open(bad, "wb").write(bytes(data))
        check("corrupt png refused", run("clean", bad).returncode == 1)

        crit = os.path.join(td, "crit.png")
        make_png(crit, [(b"ABCD", b"unknown critical")])
        r = run("clean", crit)
        check("unknown critical refused", r.returncode == 1 and "ABCD" in r.stderr)

        trail = os.path.join(td, "trail.png")
        open(trail, "wb").write(make_png(trail) + b"junk")
        check("trailing data refused", run("clean", trail).returncode == 1)

    print("FAILURES", fails) if fails else print("all ok")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
