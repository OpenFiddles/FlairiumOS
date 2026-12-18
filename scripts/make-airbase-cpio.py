#!/usr/bin/env python3
"""Pack a directory tree into a gzip-compressed Linux newc cpio initramfs.

Writes the device nodes PID 1 needs on the serial console (/dev/console,
/dev/null, /dev/ttyS0) without requiring root. No external cpio tool needed.
"""
import gzip
import os
import stat
import struct
import sys


def newc_entry(ino, mode, uid, gid, nlink, mtime, data, name, devmajor=0, devminor=0, rdevmajor=0, rdevminor=0):
    namebytes = name.encode() + b"\0"
    header = (
        b"070701"
        + b"%08x" % ino
        + b"%08x" % mode
        + b"%08x" % uid
        + b"%08x" % gid
        + b"%08x" % nlink
        + b"%08x" % mtime
        + b"%08x" % len(data)
        + b"%08x" % devmajor
        + b"%08x" % devminor
        + b"%08x" % rdevmajor
        + b"%08x" % rdevminor
        + b"%08x" % len(namebytes)
        + b"%08x" % 0
    )
    out = bytearray(header + namebytes)
    while len(out) % 4:
        out.append(0)
    out += data
    while len(out) % 4:
        out.append(0)
    return bytes(out)


def main():
    if len(sys.argv) != 3:
        sys.exit("usage: make-airbase-cpio.py ROOT OUT.cpio.gz")
    root, outpath = sys.argv[1], sys.argv[2]
    entries = []  # (name, kind, fullpath, st)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        filenames.sort()
        rel = os.path.relpath(dirpath, root)
        if rel != ".":
            entries.append((rel, "d", dirpath, None))
        for fn in filenames:
            full = os.path.join(dirpath, fn)
            r = os.path.relpath(full, root)
            entries.append((r, "f", full, None))
    # Top-level dir first, sorted for determinism.
    entries.sort(key=lambda e: e[0])

    buf = bytearray()
    ino = 1
    mtime = 0
    # /dev nodes that PID 1 opens before any devtmpfs exists.
    for name, mode, rdev in [
        ("dev", stat.S_IFDIR | 0o755, None),
        ("dev/console", stat.S_IFCHR | 0o600, (5, 1)),
        ("dev/null", stat.S_IFCHR | 0o666, (1, 3)),
        ("dev/ttyS0", stat.S_IFCHR | 0o600, (4, 64)),
    ]:
        if mode & stat.S_IFDIR:
            buf += newc_entry(ino, mode, 0, 0, 2, mtime, b"", name)
        else:
            buf += newc_entry(ino, mode, 0, 0, 1, mtime, b"", name, rdevmajor=rdev[0], rdevminor=rdev[1])
        ino += 1

    for name, kind, full, _ in entries:
        if name == "dev" or name.startswith("dev/"):
            continue  # kernel-owned /dev entries already added
        st = os.lstat(full)
        if kind == "d":
            buf += newc_entry(ino, stat.S_IFDIR | (st.st_mode & 0o7777), 0, 0, 2, mtime, b"", name)
        elif stat.S_ISLNK(st.st_mode):
            target = os.readlink(full).encode()
            buf += newc_entry(ino, stat.S_IFLNK | 0o777, 0, 0, 1, mtime, target, name)
        elif stat.S_ISREG(st.st_mode):
            with open(full, "rb") as f:
                data = f.read()
            buf += newc_entry(ino, stat.S_IFREG | (st.st_mode & 0o7777), 0, 0, 1, mtime, data, name)
        else:
            ino -= 1
        ino += 1

    # Trailer.
    buf += newc_entry(ino, 0, 0, 0, 1, 0, b"", "TRAILER!!!")
    with gzip.open(outpath, "wb", compresslevel=9) as f:
        f.write(buf)
    print("  wrote %s (%d entries, %d bytes compressed)" % (outpath, len(entries) + 4, os.path.getsize(outpath)))


if __name__ == "__main__":
    main()
