#!/usr/bin/env python3
"""Tests for Flair Archive checksums (CI picks this up by name).

The checksum card hashes the archive itself plus every file entry by
streaming bytes through the engine -- nothing is extracted. Folders,
links and zip duplicate names are named but not hashed; tar duplicates
hash per occurrence. Binary checks run when cargo is available;
without it they print SKIP.
"""
import hashlib
import io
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


def sha(data):
    return hashlib.sha256(data).hexdigest()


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

    # Zip: nested file with spaces, empty file, wildcard name, folder,
    # symlink (unix mode), unsafe entry, duplicate names.
    zpath = os.path.join(tmp, "kit.zip")
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("dir with space/a file.txt", "hello ember\n")
        z.writestr("empty.txt", "")
        z.writestr("star*file.txt", "x")
        z.writestr("photos/", "")
        link = zipfile.ZipInfo("link.txt")
        link.create_system = 3
        link.external_attr = 0o120777 << 16
        z.writestr(link, "dir with space/a file.txt")
        z.writestr("../escape.txt", "no")
        z.writestr("dup.txt", "first")
        z.writestr("dup.txt", "second")
    out = run("checksums", zpath, "--json")
    data = json.loads(out.stdout) if out.stdout else {}
    items = {i["name"]: i for i in data.get("items", [])}
    check("zip card exits 0", out.returncode == 0)
    with open(zpath, "rb") as f:
        check("archive itself hashed", data.get("archive_sha256") == sha(f.read()))
    check("file entry hash matches hashlib",
          items.get("dir with space/a file.txt", {}).get("sha256") == sha(b"hello ember\n"))
    check("empty file hash is the empty hash",
          items.get("empty.txt", {}).get("sha256") == sha(b""))
    check("wildcard name hashes only itself",
          items.get("star*file.txt", {}).get("sha256") == sha(b"x"))
    check("folder named, not hashed",
          items.get("photos/", {}).get("kind") == "folder"
          and items.get("photos/", {}).get("sha256") is None)
    check("symlink named as link, not hashed as its target",
          items.get("link.txt", {}).get("kind") == "link"
          and items.get("link.txt", {}).get("sha256") is None)
    check("unsafe entry hashed but flagged",
          items.get("../escape.txt", {}).get("sha256") == sha(b"no")
          and items.get("../escape.txt", {}).get("unsafe") is True)
    dups = [i for i in data.get("items", []) if i["name"] == "dup.txt"]
    check("zip duplicates named, not hashed separately",
          len(dups) == 2 and all(i["sha256"] is None and i["duplicate"] for i in dups))
    check("hashed/skipped counts honest",
          data.get("hashed") == 4 and data.get("skipped") == 4)
    check("checksums extracts nothing",
          not os.path.exists(os.path.join(tmp, "empty.txt")))

    out = run("checksums", zpath)
    check("text card is sha256sum-shaped",
          f"{sha(b'hello ember' + bytes([10]))}  dir with space/a file.txt" in out.stdout
          and "# archive sha256: " in out.stdout
          and "duplicate name, not hashed separately: dup.txt" in out.stdout)

    # Tar: duplicates hash per occurrence; symlink skipped; big-ish
    # entry crosses the 8 KiB streaming chunks and SHA block edges.
    tpath = os.path.join(tmp, "kit.tar.gz")
    big = bytes(range(256)) * 200  # 51200 bytes
    with tarfile.open(tpath, "w:gz") as t:
        for name, body in [("song.txt", b"la"), ("dup.txt", b"first"),
                           ("dup.txt", b"second"), ("big.bin", big)]:
            info = tarfile.TarInfo(name)
            info.size = len(body)
            t.addfile(info, io.BytesIO(body))
        link = tarfile.TarInfo("link.txt")
        link.type = tarfile.SYMTYPE
        link.linkname = "song.txt"
        t.addfile(link)
    out = run("checksums", tpath, "--json")
    data = json.loads(out.stdout) if out.stdout else {}
    items = data.get("items", [])
    by_name = {}
    for i in items:
        by_name.setdefault(i["name"], []).append(i)
    check("tar card exits 0", out.returncode == 0)
    check("tar duplicates hash per occurrence",
          [i["sha256"] for i in by_name.get("dup.txt", [])] == [sha(b"first"), sha(b"second")])
    check("streamed big entry hash matches",
          by_name.get("big.bin", [{}])[0].get("sha256") == sha(big))
    check("tar symlink named as link, not hashed",
          by_name.get("link.txt", [{}])[0].get("kind") == "link"
          and by_name.get("link.txt", [{}])[0].get("sha256") is None)

    out = run("checksums", os.path.join(tmp, "gone.zip"))
    check("missing archive errors", out.returncode == 1 and "not found" in out.stderr)
    out = run("checksums")
    check("missing archive argument exits 2", out.returncode == 2)
    out = run("--help")
    check("usage lists checksums", "checksums <archive>" in out.stdout)

print(f"{'FAIL' if fails else 'PASS'}: {fails} failures")
sys.exit(1 if fails else 0)
