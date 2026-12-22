#!/usr/bin/env python3
"""Tests for Flair Archive split-for-USB + join (CI picks this up by name).

`split <archive> --size N` writes numbered parts + a rejoin card with
per-part and whole-archive SHA-256, original kept, nothing overwritten.
`join <card>` hash-checks every part and the joined bytes before the
output appears by rename. Binary checks skip without cargo.
"""
import hashlib, json, os, shutil, subprocess, sys, tempfile, zipfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = 0
def check(name, cond):
    global fails
    print(("ok  " if cond else "FAIL"), name)
    if not cond: fails += 1
cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found"); sys.exit(0)
with tempfile.TemporaryDirectory() as tmp:
    target = os.path.join(tmp, "target")
    env = dict(os.environ, CARGO_TARGET_DIR=target)
    build = subprocess.run([cargo, "build", "--offline", "--manifest-path",
        os.path.join(ROOT, "apps/flarium-archive/Cargo.toml")],
        capture_output=True, text=True, env=env)
    check("flarium-archive builds", build.returncode == 0)
    if build.returncode != 0:
        print(build.stderr[-2000:]); sys.exit(1)
    binary = os.path.join(target, "debug", "flarium-archive")
    def run(*a): return subprocess.run([binary, *a], capture_output=True, text=True)
    src = os.path.join(tmp, "big.zip")
    with zipfile.ZipFile(src, "w", zipfile.ZIP_STORED) as z:
        z.writestr("a.bin", bytes(range(256)) * 40)
    data = open(src, "rb").read()
    out = os.path.join(tmp, "stick"); os.mkdir(out)
    r = run("split", src, "--size", "4KB", "--out", out, "--json")
    check("split exits 0", r.returncode == 0)
    info = json.loads(r.stdout) if r.returncode == 0 else {}
    parts = info.get("parts", [])
    check("parts cover archive", sum(p["size"] for p in parts) == len(data) and len(parts) > 1)
    check("part hashes true", all(
        hashlib.sha256(open(os.path.join(out, p["name"]), "rb").read()).hexdigest() == p["sha256"]
        for p in parts))
    check("original kept", open(src, "rb").read() == data)
    card = os.path.join(out, "big.zip.split.json")
    check("card written", os.path.isfile(card))
    r = run("split", src, "--size", "4KB", "--out", out)
    check("re-split refuses overwrite", r.returncode == 1 and "refusing to overwrite" in r.stderr)
    r = run("join", card, "--json")
    joined = os.path.join(out, "big.zip")
    check("join exits 0 + bytes identical", r.returncode == 0 and open(joined, "rb").read() == data)
    r = run("join", card)
    check("re-join refuses overwrite", r.returncode == 1)
    # Corrupt a part: join must fail and leave no output.
    os.remove(joined)
    p0 = os.path.join(out, parts[0]["name"])
    blob = bytearray(open(p0, "rb").read()); blob[0] ^= 1
    open(p0, "wb").write(blob)
    r = run("join", card)
    check("corrupt part refused, no output", r.returncode == 1 and not os.path.exists(joined)
          and "does not match" in r.stderr)
    check("bad size exits 2", run("split", src, "--size", "lots").returncode == 2)
    check("missing size exits 2", run("split", src).returncode == 2)
    check("missing card exits 1", run("join", os.path.join(tmp, "nope.json")).returncode == 1)
    evil = os.path.join(tmp, "evil.split.json")
    open(evil, "w").write(json.dumps({"archive": "../x.zip", "archive_sha256": "0"*64,
        "size": 1, "parts": [{"name": "p", "size": 1, "sha256": "0"*64}]}))
    check("traversal card exits 2", run("join", evil).returncode == 2)
print("FAILURES:", fails) if fails else print("all split checks pass")
sys.exit(1 if fails else 0)
