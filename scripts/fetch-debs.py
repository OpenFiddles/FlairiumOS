#!/usr/bin/env python3
"""Flarium host-dependency installer.

Resolves Ubuntu .deb packages (dependencies included) and unpacks them into a
local prefix. No root, no apt database, no system modification: everything
lands under --prefix and is reached through a wrapper script.

Exists because the sandbox runs with "no new privileges", so sudo/apt-get
install is impossible.
"""
from __future__ import annotations

import argparse
import gzip
import os
import subprocess
import sys
import urllib.request

MIRROR = "https://archive.ubuntu.com/ubuntu"
ARCH = "amd64"
# Release suite first: deterministic pins. Updates only fill gaps.
INDEXES = [
    ("noble", "main"),
    ("noble", "universe"),
    ("noble-updates", "main"),
    ("noble-updates", "universe"),
]
# Never unpack these: the host already provides them at an identical or newer
# version, and shadowing libc from a prefix is how you get mysterious breakage.
NEVER_UNPACK = {"libc6", "libcrypt1", "libc-bin", "debconf", "dpkg"}


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "flarium-setup/0.1"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return r.read()


def fetch_cached(url: str, path: str) -> bytes:
    if not os.path.exists(path):
        data = fetch(url)
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    with open(path, "rb") as f:
        return f.read()


def parse_index(text: str) -> dict:
    out = {}
    for block in text.split("\n\n"):
        if "Package: " not in block:
            continue
        fields = {}
        for line in block.splitlines():
            if line.startswith((" ", "\t")) or ": " not in line:
                continue
            k, v = line.split(": ", 1)
            fields[k] = v.strip()
        name = fields.get("Package")
        if not name:
            continue
        out[name] = fields
    return out


def load_indexes(cache: str) -> dict:
    pkgs = {}
    for suite, comp in INDEXES:
        fn = os.path.join(cache, f"Packages-{suite}-{comp}.gz")
        url = f"{MIRROR}/dists/{suite}/{comp}/binary-{ARCH}/Packages.gz"
        try:
            data = fetch_cached(url, fn)
        except Exception as exc:  # network gap: keep going, report later
            print(f"  ! index {suite}/{comp} unavailable: {exc}")
            continue
        idx = parse_index(gzip.decompress(data).decode("utf-8", "replace"))
        for name, fields in idx.items():
            if name not in pkgs:  # earlier suites win
                fields["_suite"] = suite
                pkgs[name] = fields
        print(f"  . index {suite}/{comp}: {len(idx)} packages")
    return pkgs


def deps_of(fields: dict) -> list[str]:
    names = []
    for key in ("Pre-Depends", "Depends"):
        raw = fields.get(key, "")
        for clause in raw.split(","):
            clause = clause.strip()
            if not clause:
                continue
            # "a (>= 1) | b" -> "a"
            first = clause.split("|")[0].strip()
            first = first.split("(")[0].strip()
            first = first.split(":")[0].strip()
            if first:
                names.append(first)
    return names


def resolve(seeds: list[str], pkgs: dict) -> list[str]:
    provided = {}
    for name, fields in pkgs.items():
        for virt in fields.get("Provides", "").split(","):
            virt = virt.strip().split("(")[0].strip()
            if virt:
                provided.setdefault(virt, name)

    queue = list(seeds)
    seen: set[str] = set()
    plan: list[str] = []
    while queue:
        name = queue.pop(0)
        if name in seen:
            continue
        seen.add(name)
        if name in NEVER_UNPACK:
            continue
        real = name if name in pkgs else provided.get(name)
        if real is None:
            print(f"  ! unresolved dependency: {name}")
            continue
        if real not in pkgs:
            continue
        if real in plan:
            continue
        plan.append(real)
        queue.extend(deps_of(pkgs[real]))
    return plan


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prefix", required=True)
    ap.add_argument("--cache", required=True)
    ap.add_argument("packages", nargs="+")
    args = ap.parse_args()

    os.makedirs(args.prefix, exist_ok=True)
    os.makedirs(args.cache, exist_ok=True)

    print("== resolving package index ==")
    pkgs = load_indexes(args.cache)
    if not pkgs:
        print("FATAL: no package index reachable", file=sys.stderr)
        return 1

    plan = resolve(args.packages, pkgs)
    print(f"== {len(plan)} packages to unpack ==")

    total = 0
    for name in plan:
        fields = pkgs[name]
        filename = fields["Filename"]
        deb = os.path.join(args.cache, os.path.basename(filename))
        if not os.path.exists(deb):
            data = fetch(f"{MIRROR}/{filename}")
            with open(deb + ".tmp", "wb") as f:
                f.write(data)
            os.replace(deb + ".tmp", deb)
        total += os.path.getsize(deb)
        rc = subprocess.run(
            ["dpkg-deb", "-x", deb, args.prefix],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        if rc.returncode != 0:
            print(f"  ! {name}: {rc.stderr.decode()[:200]}")
    print(f"== unpacked {total / 1e6:.1f} MB into {args.prefix} ==")
    return 0


if __name__ == "__main__":
    sys.exit(main())
