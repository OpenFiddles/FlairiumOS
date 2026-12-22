#!/usr/bin/env python3
"""Tests for Flair Archive verify-against-card (CI picks this up by name).

`verify <archive> <card>` is the receiver half of `checksums`: it
re-hashes read-only (nothing extracted) and names every difference --
archive itself changed, entry changed/missing/extra, hashed-ness
flipped. Mismatch exits 1, a malformed card exits 2. Binary checks run
when cargo is available; without it they print SKIP.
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

    def make_zip(path, entries, date=(2026, 12, 22, 7, 29, 0)):
        with zipfile.ZipFile(path, "w") as z:
            for name, body in entries:
                info = zipfile.ZipInfo(name, date_time=date)
                if name.endswith("/"):
                    info.external_attr = 0o40755 << 16
                z.writestr(info, body)

    entries = [("dir with space/a file.txt", "hello ember\n"),
               ("empty.txt", ""), ("photos/", ""),
               ("../escape.txt", "no"),
               ("dup.txt", "first"), ("dup.txt", "second")]
    zpath = os.path.join(tmp, "kit.zip")
    make_zip(zpath, entries)
    card = run("checksums", zpath)
    card_path = os.path.join(tmp, "kit.card")
    with open(card_path, "w") as f:
        f.write(card.stdout)

    out = run("verify", zpath, card_path)
    check("matching card verifies (unsafe + duplicate rows included)",
          out.returncode == 0 and "verified:" in out.stdout
          and "nothing was extracted" in out.stdout)
    check("verify extracts nothing",
          not os.path.exists(os.path.join(tmp, "empty.txt")))
    out = run("verify", zpath, card_path, "--json")
    data = json.loads(out.stdout) if out.stdout else {}
    check("json verify reports ok + archive checked",
          out.returncode == 0 and data.get("ok") is True
          and data.get("archive_checked") is True
          and data.get("problems") == [])

    # Entry content changed under the same names.
    changed = os.path.join(tmp, "changed.zip")
    make_zip(changed, [(n, "tampered\n" if n.endswith("a file.txt") else b)
                       for n, b in entries])
    out = run("verify", changed, card_path)
    check("changed entry named, exit 1",
          out.returncode == 1
          and "changed since the card: dir with space/a file.txt" in out.stdout)

    # Same entries, different zip timestamps: entries match, archive differs.
    repacked = os.path.join(tmp, "repacked.zip")
    make_zip(repacked, entries, date=(2026, 12, 22, 8, 29, 0))
    out = run("verify", repacked, card_path)
    check("repacked archive differs from card, entries not blamed",
          out.returncode == 1 and "archive itself differs" in out.stdout
          and "changed since the card" not in out.stdout)

    extra = os.path.join(tmp, "extra.zip")
    make_zip(extra, entries + [("surprise.txt", "boo")])
    out = run("verify", extra, card_path)
    check("extra entry named as not on the card",
          out.returncode == 1 and "not on the card: surprise.txt" in out.stdout)

    fewer = os.path.join(tmp, "fewer.zip")
    make_zip(fewer, [e for e in entries if e[0] != "empty.txt"])
    out = run("verify", fewer, card_path, "--json")
    data = json.loads(out.stdout) if out.stdout else {}
    check("missing entry named in json problems",
          out.returncode == 1 and data.get("ok") is False
          and any("missing from archive: empty.txt" in p
                  for p in data.get("problems", [])))

    # Plain sha256sum-style card: entries only, said plainly.
    plain_path = os.path.join(tmp, "plain.card")
    with open(plain_path, "w") as f:
        f.write(f"{sha(b'hello ember' + bytes([10]))}  dir with space/a file.txt\n")
        f.write(f"{sha(b'')}  empty.txt\n")
    small = os.path.join(tmp, "small.zip")
    make_zip(small, entries[:2])
    out = run("verify", small, plain_path)
    check("plain sha256sum card verifies entries only",
          out.returncode == 0 and "entries only" in out.stdout)

    # Tar duplicates hash per occurrence and verify in order.
    tpath = os.path.join(tmp, "kit.tar.gz")
    with tarfile.open(tpath, "w:gz") as t:
        for name, body in [("dup.txt", b"first"), ("dup.txt", b"second")]:
            info = tarfile.TarInfo(name)
            info.size = len(body)
            t.addfile(info, io.BytesIO(body))
    tcard_path = os.path.join(tmp, "kit-tar.card")
    with open(tcard_path, "w") as f:
        f.write(run("checksums", tpath).stdout)
    out = run("verify", tpath, tcard_path)
    check("tar duplicate card verifies", out.returncode == 0)

    bad_path = os.path.join(tmp, "bad.card")
    with open(bad_path, "w") as f:
        f.write("not a card at all\n")
    out = run("verify", zpath, bad_path)
    check("malformed card exits 2 naming the line",
          out.returncode == 2 and "line 1" in out.stderr)

    json_card_path = os.path.join(tmp, "kit.json")
    with open(json_card_path, "w") as f:
        f.write(run("checksums", zpath, "--json").stdout)
    out = run("verify", zpath, json_card_path)
    check("json card refused with the plain-card fix, exit 2",
          out.returncode == 2 and "plain text card" in out.stderr)

    out = run("verify", zpath, os.path.join(tmp, "gone.card"))
    check("missing card exits 1", out.returncode == 1
          and "cannot read card" in out.stderr)
    out = run("verify", zpath)
    check("missing card argument exits 2", out.returncode == 2)
    out = run("verify", zpath, card_path, "--bogus")
    check("unknown option exits 2", out.returncode == 2)
    out = run("--help")
    check("usage lists verify", "verify <archive> <card>" in out.stdout)

print(f"{'FAIL' if fails else 'PASS'}: {fails} failures")
sys.exit(1 if fails else 0)
