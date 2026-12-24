#!/usr/bin/env python3
"""Tests for the Flair Shot filmstrip metadata-count hint (CI by name).

Each filmstrip card shows how many metadata chunks CLEAN would strip
("N metadata chunks - CLEAN strips"), "already clean", or "metadata
unknown". The count comes from walking chunk headers only; contents
are never read or echoed. QML is pinned by source checks; counts are
read back through the real binary's bridge reply. No Qt window here.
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


def make_png(path, extra=()):
    rows = (bytes([0]) + bytes((169, 221, 245)) * 4) * 3
    ihdr = struct.pack(">IIBBBBB", 4, 3, 8, 2, 0, 0, 0)
    parts = [b"\x89PNG\r\n\x1a\n", chunk(b"IHDR", ihdr)]
    parts += [chunk(k, d) for k, d in extra]
    parts += [chunk(b"IDAT", zlib.compress(rows, 9)), chunk(b"IEND", b"")]
    open(path, "wb").write(b"".join(parts))


def main():
    qml = open(os.path.join(ROOT, "apps/flarium-shot/qml/main.qml")).read()
    check("qml hint reads metadataChunks", "modelData.metadataChunks" in qml)
    check("qml hint wording",
          "metadata unknown" in qml and "already clean" in qml
          and "CLEAN strips" in qml)
    check("qml hint singular/plural",
          '" metadata chunk"' in qml and '=== 1 ? "" : "s"' in qml)

    if not shutil.which("cargo"):
        print("SKIP no cargo")
        return 1 if fails else 0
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
        shots = os.path.join(td, "shots")
        os.makedirs(shots)
        env = dict(os.environ, FLARIUM_SHOT_DIR=shots)

        make_png(os.path.join(shots, "dirty.png"),
                 [(b"tEXt", b"Comment\x00" + SECRET),
                  (b"eXIf", b"II*\x00fake"), (b"tIME", b"\x07\xea\x01\x01\x00\x00\x00")])
        make_png(os.path.join(shots, "one.png"), [(b"tEXt", b"a\x00b")])
        make_png(os.path.join(shots, "plain.png"))
        # Rendering ancillary chunks are kept by clean, never counted.
        make_png(os.path.join(shots, "gamma.png"), [(b"gAMA", struct.pack(">I", 45455))])
        open(os.path.join(shots, "junk.png"), "wb").write(b"not a png at all")
        trunc = os.path.join(shots, "trunc.png")
        make_png(trunc, [(b"tEXt", b"a\x00b")])
        data = open(trunc, "rb").read()
        open(trunc, "wb").write(data[:-5])
        # Unknown critical chunk: clean refuses, hint must say unknown.
        make_png(os.path.join(shots, "crit.png"), [(b"ABCD", b"nope")])

        # Any bridge action returns the refreshed filmstrip; clean the
        # dirty shot so the reply also carries its -clean.png copy.
        r = subprocess.run(
            [binp, "--action",
             json.dumps({"action": "clean",
                         "input": os.path.join(shots, "dirty.png")})],
            capture_output=True, text=True, env=env)
        check("clean action ok", r.returncode == 0)
        reply = json.loads(r.stdout)
        counts = {s["name"]: s.get("metadataChunks", "missing")
                  for s in reply.get("shots", [])}
        check("dirty counts 3", counts.get("dirty.png") == 3)
        check("one counts 1", counts.get("one.png") == 1)
        check("plain counts 0", counts.get("plain.png") == 0)
        check("gAMA not counted", counts.get("gamma.png") == 0)
        check("clean copy counts 0", counts.get("dirty-clean.png") == 0)
        check("junk is unknown", counts.get("junk.png") is None)
        check("truncated is unknown", counts.get("trunc.png") is None)
        check("unknown critical is unknown", counts.get("crit.png") is None)
        check("secret never echoed", SECRET.decode() not in r.stdout)

    print("FAILURES", fails) if fails else print("all ok")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
