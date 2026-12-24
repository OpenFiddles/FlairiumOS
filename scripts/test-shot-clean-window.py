#!/usr/bin/env python3
"""Tests for the Flair Shot CLEAN window control (CI picks this up by name).

The filmstrip must carry a CLEAN button that sends the `clean` bridge
action for the selected shot; the backend must strip metadata into
`-clean.png` (original untouched, contents never echoed), refuse
inputs outside the shots directory, and say so plainly when a shot is
already clean. QML is pinned by source checks; the action is driven
through the real binary. No Qt window is opened here.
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
    data = b"".join(parts)
    open(path, "wb").write(data)
    return data


def kinds(path):
    data = open(path, "rb").read()
    out, pos = [], 8
    while pos + 12 <= len(data):
        ln = struct.unpack(">I", data[pos:pos + 4])[0]
        out.append(data[pos + 4:pos + 8])
        pos += 12 + ln
    return out


def main():
    qml = open(os.path.join(ROOT, "apps/flarium-shot/qml/main.qml")).read()
    check("qml CLEAN button", 'text: "CLEAN"' in qml)
    check("qml cleanSelected sends clean action",
          "function cleanSelected()" in qml and 'action: "clean"' in qml)
    check("qml clean honesty (original untouched)",
          "stripping metadata from " in qml and "(original untouched)" in qml)
    check("qml clean guards busy/no-shot/backend",
          "Pick a shot from the filmstrip first." in qml
          and "Shot backend is not available." in qml)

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

        def act(payload):
            r = subprocess.run([binp, "--action", json.dumps(payload)],
                               capture_output=True, text=True, env=env)
            try:
                return r.returncode, json.loads(r.stdout)
            except ValueError:
                return r.returncode, {}

        src = os.path.join(shots, "shot.png")
        orig = make_png(src, [(b"tEXt", b"Comment\x00" + SECRET),
                              (b"eXIf", b"II*\x00fake")])
        code, r = act({"action": "clean", "input": src})
        out = os.path.join(shots, "shot-clean.png")
        check("clean action ok", code == 0 and r.get("ok") is True)
        check("clean output is -clean.png", r.get("output") == out)
        check("message names kinds+counts only",
              "tEXt x1" in r.get("message", "") and "eXIf x1" in r.get("message", ""))
        check("secret never echoed", SECRET.decode() not in json.dumps(r))
        check("metadata gone from copy", kinds(out) == [b"IHDR", b"IDAT", b"IEND"])
        check("original untouched", open(src, "rb").read() == orig)
        check("filmstrip refresh includes clean copy",
              any(s.get("name") == "shot-clean.png" for s in r.get("shots", [])))

        plain = os.path.join(shots, "plain.png")
        make_png(plain)
        code, r = act({"action": "clean", "input": plain})
        check("already-clean says so",
              code == 0 and "already clean" in r.get("message", ""))

        outside = os.path.join(td, "outside.png")
        make_png(outside, [(b"tEXt", b"a\x00b")])
        code, r = act({"action": "clean", "input": outside})
        check("outside shots dir refused",
              code != 0 and r.get("ok") is False
              and "not in the shots directory" in r.get("message", ""))
        check("refused clean wrote nothing",
              not os.path.exists(os.path.join(td, "outside-clean.png")))

        code, r = act({"action": "clean"})
        check("missing input refused",
              code != 0 and "needs an input path" in r.get("message", ""))

    print("FAILURES", fails) if fails else print("all ok")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
