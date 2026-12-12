#!/usr/bin/env python3
"""make-payloads.py -- build a payloads/ directory for install media.

    scripts/make-payloads.py OUT_DIR file.airp [more.airp ...]
        [--kind NAME=KIND]... [--url NAME=URL]... [--chunk-mib N]

Copies each .airp into OUT_DIR, splitting files larger than the chunk
size (default 1900 MiB: under FAT32's 4 GiB cap and GitHub Releases'
2 GiB asset cap) into .partNNN chunks, and writes payloads.json with
name/version parsed from <name>-<version>.airp plus size + SHA-256 for
the whole file and every chunk. The installer verifies all of it
before AirCake installs anything (rootfs-kde/flarium-payloads).
Kinds: desktop, runtime, app (default app). A --url records the
external-artifact fallback for mediums that do not carry the file.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys

NAME_RE = re.compile(r"^(?P<name>.+)-(?P<version>[0-9][^-]*)\.airp$")


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("files", nargs="+")
    ap.add_argument("--kind", action="append", default=[])
    ap.add_argument("--url", action="append", default=[])
    ap.add_argument("--chunk-mib", type=int, default=1900)
    args = ap.parse_args()
    kinds = dict(kv.split("=", 1) for kv in args.kind)
    urls = dict(kv.split("=", 1) for kv in args.url)
    chunk = args.chunk_mib * 1024 * 1024
    os.makedirs(args.out, exist_ok=True)
    payloads = []
    for src in args.files:
        base = os.path.basename(src)
        m = NAME_RE.match(base)
        if not m:
            raise SystemExit(f"make-payloads: {base} is not "
                             "<name>-<version>.airp")
        name, version = m.group("name"), m.group("version")
        size = os.path.getsize(src)
        entry = {"name": name, "version": version,
                 "kind": kinds.get(name, "app"), "file": base,
                 "size": size}
        if name in urls:
            entry["url"] = urls[name]
        whole = hashlib.sha256()
        if size <= chunk:
            shutil.copyfile(src, os.path.join(args.out, base))
            with open(src, "rb") as fh:
                for block in iter(lambda: fh.read(1024 * 1024), b""):
                    whole.update(block)
        else:
            chunks = []
            with open(src, "rb") as fh:
                index = 0
                while True:
                    data = fh.read(chunk)
                    if not data:
                        break
                    whole.update(data)
                    part = f"{base}.part{index:03d}"
                    with open(os.path.join(args.out, part), "wb") as out:
                        out.write(data)
                    chunks.append({"file": part, "size": len(data),
                                   "sha256": sha256_bytes(data)})
                    index += 1
            entry["chunks"] = chunks
        entry["sha256"] = whole.hexdigest()
        payloads.append(entry)
        print(f"{name} {version}: {size/1048576:.1f} MiB"
              + (f", {len(entry['chunks'])} chunks"
                 if entry.get("chunks") else ""))
    manifest = {"format": 1, "generated_by": "make-payloads.py",
                "payloads": payloads}
    with open(os.path.join(args.out, "payloads.json"), "w",
              encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
        fh.write("\n")
    print(f"wrote {os.path.join(args.out, 'payloads.json')} "
          f"({len(payloads)} payloads)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
