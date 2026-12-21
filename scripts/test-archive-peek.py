#!/usr/bin/env python3
"""Tests for Flair Archive peek (CI picks this up by name).

Peek is read-only: it reports entries, sizes, unpacked total and
expansion before anything is extracted, names unsafe entries extract
would refuse, and warns on zip-bomb-style expansion. Binary checks run
when cargo is available; without it they print SKIP.
"""
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = 0


def check(name, cond):
    global fails
    print(("ok  " if cond else "FAIL"), name)
    if not cond:
        fails += 1


cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    sys.exit(0)

with tempfile.TemporaryDirectory() as tmp:
    target = os.path.join(tmp, "target")
    env = dict(os.environ, CARGO_TARGET_DIR=target)
    build = subprocess.run(
        [cargo, "build", "--offline", "--manifest-path",
         os.path.join(ROOT, "apps/flarium-archive/Cargo.toml")],
        capture_output=True, text=True, env=env)
    check("flarium-archive builds", build.returncode == 0)
    if build.returncode != 0:
        print(build.stderr[-2000:])
        sys.exit(1)
    binary = os.path.join(target, "debug", "flarium-archive")

    def run(*args):
        return subprocess.run([binary, *args], capture_output=True, text=True)

    zpath = os.path.join(tmp, "kit.zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("hello world.txt", "hi there")
        z.writestr("sub/", "")
        z.writestr("sub/big.bin", b"\0" * 2_000_000)
    out = run("peek", zpath, "--json")
    data = json.loads(out.stdout) if out.returncode == 0 else {}
    check("zip peek json ok", out.returncode == 0 and data.get("entries") == 3)
    check("zip names with spaces kept",
          any(i["name"] == "hello world.txt" and i["size"] == 8
              for i in data.get("items", [])))
    check("zip unpacked total honest", data.get("unpacked_bytes") == 2_000_008)
    check("small expansion is no bomb", data.get("bomb_warning") is False)
    check("peek extracts nothing", not os.path.exists(os.path.join(tmp, "sub")))

    bomb = os.path.join(tmp, "bomb.zip")
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("zeros.bin", b"\0" * 20_000_000)
    out = run("peek", bomb)
    check("bomb expansion warned in words",
          out.returncode == 0 and "zip bomb" in out.stdout)

    evil = os.path.join(tmp, "evil.tar")
    with tarfile.open(evil, "w") as t:
        info = tarfile.TarInfo("../escape.txt")
        info.size = 3
        import io
        t.addfile(info, io.BytesIO(b"bad"))
        info = tarfile.TarInfo("fine.txt")
        info.size = 4
        t.addfile(info, io.BytesIO(b"good"))
    out = run("peek", evil, "--json")
    data = json.loads(out.stdout) if out.returncode == 0 else {}
    check("tar peek sizes", data.get("unpacked_bytes") == 7)
    check("unsafe entry named", data.get("unsafe") == ["../escape.txt"])

    out = run("peek", os.path.join(tmp, "nope.zip"))
    check("missing archive errors", out.returncode == 1)
    out = run("peek")
    check("peek needs an archive", out.returncode == 2)

print("test-archive-peek:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
