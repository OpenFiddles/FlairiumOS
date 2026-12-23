#!/usr/bin/env python3
"""Tests for Flair Archive largest (CI picks this up by name).

Largest reads the archive index read-only: biggest entries first, total
recorded size and entry count, unrecorded entries in their own list,
plain KB/MB sizes and exact-byte JSON. Binary checks run when cargo is
available; without it they print SKIP.
"""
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


def human_plain(n):
    if n < 1024:
        return f"{n} B"
    v = float(n)
    units = ["B", "KB", "MB", "GB", "TB"]
    u = 0
    while v >= 1024.0 and u < len(units) - 1:
        v /= 1024.0
        u += 1
    return f"{v:.1f} {units[u]}"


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

    def read_bytes(path):
        with open(path, "rb") as f:
            return f.read()

    # A normal zip: several sizes, a tie, a stored zero, 14 entries total
    # so the default 10-row limit can be checked too.
    zpath = os.path.join(tmp, "kit.zip")
    files = [
        ("big.bin", b"B" * (2 * 1024 * 1024)),
        ("mid.bin", b"M" * (3 * 1024)),
        ("tie-b.bin", b"T" * 2048),
        ("tie-a.bin", b"t" * 2048),
        ("zero.txt", b""),
    ]
    files += [(f"z{i:02d}.txt", b"x" * (i + 1)) for i in range(9)]
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files:
            z.writestr(name, data)
    recorded_total = sum(len(d) for _, d in files)
    before = read_bytes(zpath)

    out = run("largest", zpath)
    lines = out.stdout.splitlines()
    check("zip largest exits 0", out.returncode == 0, )
    check("summary has total recorded and entry count",
          f"{len(files)} entries" in lines[0]
          and f"{human_plain(recorded_total)} recorded" in lines[0])
    check("largest on top with plain MB/KB",
          "1." in lines[1] and "2.0 MB" in lines[1] and "big.bin" in lines[1]
          and "2." in lines[2] and "3.0 KB" in lines[2] and "mid.bin" in lines[2])
    check("default shows 10 rows", sum(1 for l in lines if ". " in l and "  " in l) == 10
          and "showing 10 of 14" in lines[0])
    check("tie breaks by name, same size",
          any("tie-a.bin" in l for l in lines) and any("tie-b.bin" in l for l in lines)
          and next(i for i, l in enumerate(lines) if "tie-a.bin" in l)
          < next(i for i, l in enumerate(lines) if "tie-b.bin" in l)
          and "2.0 KB" in next(l for l in lines if "tie-a.bin" in l)
          and "2.0 KB" in next(l for l in lines if "tie-b.bin" in l))
    check("largest writes nothing", read_bytes(zpath) == before)

    out = run("largest", zpath, "20")
    lines = out.stdout.splitlines()
    zero_line = next((l for l in lines if "zero.txt" in l), "")
    check("stored zero shown as zero and ranked",
          out.returncode == 0 and "0 B" in zero_line and "zero.txt" in zero_line
          and "no recorded size" not in out.stdout)
    check("all 14 ranked when n is large",
          sum(1 for l in lines if ". " in l and "  " in l) == 14)

    out = run("largest", zpath, "3")
    rows = [l for l in out.stdout.splitlines() if ". " in l and "  " in l]
    check("n limits rows but totals still cover everything",
          out.returncode == 0 and len(rows) == 3
          and f"{human_plain(recorded_total)} recorded" in out.stdout
          and f"{len(files)} entries" in out.stdout)

    # JSON matches plain output: same rows, order, exact bytes, totals, counts.
    plain = run("largest", zpath, "5")
    js = run("largest", zpath, "5", "--json")
    data = json.loads(js.stdout) if js.returncode == 0 else {}
    plain_rows = [l for l in plain.stdout.splitlines() if ". " in l and "  " in l]
    check("json exits 0 with exact bytes and counts",
          js.returncode == 0 and data.get("entries") == len(files)
          and data.get("recorded") == len(files) and data.get("shown") == 5
          and data.get("unknown_sizes") == 0
          and data.get("total_bytes") == recorded_total
          and data.get("unrecorded") == [])
    check("json rows match plain rows in order",
          len(plain_rows) == len(data.get("rows", [])) == 5
          and all(f"{r['rank']}." in pr and r["name"] in pr
                  and human_plain(r["size"]) in pr
                  for r, pr in zip(data.get("rows", []), plain_rows)))
    check("json has no hidden rounding",
          all(isinstance(r.get("size"), int) for r in data.get("rows", []))
          and data["rows"][0]["size"] == 2 * 1024 * 1024
          and data["rows"][1]["size"] == 3 * 1024
          and json.dumps(data).count("2.0 MB") == 0)

    # A real tar character device: tar's listing has "1,3" where a byte
    # size goes, so the reader records no size for it. It must stay out
    # of the ranking and out of the recorded total, and zero stays zero.
    tpath = os.path.join(tmp, "devices.tar")
    with tarfile.open(tpath, "w") as t:
        dev = tarfile.TarInfo("dev/null")
        dev.type = tarfile.CHRTYPE
        dev.devmajor = 1
        dev.devminor = 3
        t.addfile(dev)
        info = tarfile.TarInfo("small.txt")
        info.size = 5
        t.addfile(info, io.BytesIO(b"hello"))
        empty = tarfile.TarInfo("empty.txt")
        empty.size = 0
        t.addfile(empty, io.BytesIO(b""))
    out = run("largest", tpath, "--json")
    tdata = json.loads(out.stdout) if out.returncode == 0 else {}
    check("tar unrecorded entry in its own json list",
          out.returncode == 0 and tdata.get("entries") == 3
          and tdata.get("recorded") == 2 and tdata.get("unknown_sizes") == 1
          and tdata.get("unrecorded") == ["dev/null"]
          and tdata.get("total_bytes") == 5
          and [r["name"] for r in tdata.get("rows", [])] == ["small.txt", "empty.txt"])
    out = run("largest", tpath)
    check("tar unrecorded entry shown below, not ranked",
          out.returncode == 0 and "no recorded size (not ranked)" in out.stdout
          and "dev/null" in out.stdout
          and out.stdout.index("empty.txt") < out.stdout.index("dev/null")
          and "5 B recorded" in out.stdout and "3 entries" in out.stdout)

    # Bad counts are refused by name with exit 2.
    for bad in ["abc", "0", "-2", "3x"]:
        out = run("largest", zpath, bad)
        check(f"bad n {bad!r} exits 2 and names it",
              out.returncode == 2 and "bad count" in out.stderr and bad in out.stderr)
    out = run("largest", zpath, "3", "extra")
    check("extra word exits 2", out.returncode == 2 and "extra word" in out.stderr)
    out = run("largest", zpath, "--bogus")
    check("unknown option exits 2", out.returncode == 2 and "unknown option" in out.stderr)
    out = run("largest")
    check("missing archive argument exits 2", out.returncode == 2)

    # Missing and unsupported archives exit non-zero and say why in words.
    out = run("largest", os.path.join(tmp, "gone.zip"))
    check("missing file exits 1 and says not found",
          out.returncode == 1 and "archive not found" in out.stderr)
    weird = os.path.join(tmp, "notes.txt")
    with open(weird, "w") as f:
        f.write("not an archive")
    out = run("largest", weird)
    check("unsupported archive exits 1 and says why",
          out.returncode == 1 and "unsupported archive type" in out.stderr)
    out = run("--help")
    check("usage lists largest", "largest <archive> [n] [--json]" in out.stdout)

print(f"{'FAIL' if fails else 'PASS'}: {fails} failures")
sys.exit(1 if fails else 0)
