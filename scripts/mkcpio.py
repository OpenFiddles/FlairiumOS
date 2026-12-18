#!/usr/bin/env python3
"""Write a newc cpio archive of a directory tree to stdout.

The pinned static BusyBox (busybox.net 1.35.0) has no cpio applet, so the
initramfs cannot be packed with `busybox cpio`. This does the same job with
the host python3: every entry under the given directory, sorted, with real
modes, symlinks stored as symlinks, uid/gid 0.
"""
import os
import stat
import sys


def pad4(n):
    return b"\0" * ((4 - n % 4) % 4)


def entry(out, name, mode, data=b"", ino=1):
    name_b = name.encode() + b"\0"
    fields = [ino, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(name_b), 0]
    header = b"070701" + b"".join(b"%08x" % f for f in fields)
    out.write(header + name_b + pad4(110 + len(name_b)))
    out.write(data + pad4(len(data)))


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    out = sys.stdout.buffer
    ino = 1
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(dirnames + filenames):
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root)
            st = os.lstat(path)
            if stat.S_ISLNK(st.st_mode):
                entry(out, rel, st.st_mode, os.readlink(path).encode(), ino)
            elif stat.S_ISDIR(st.st_mode):
                entry(out, rel, st.st_mode, b"", ino)
            elif stat.S_ISREG(st.st_mode):
                with open(path, "rb") as f:
                    entry(out, rel, st.st_mode, f.read(), ino)
            else:
                continue
            ino += 1
    entry(out, "TRAILER!!!", 0, b"", ino)
    out.flush()


if __name__ == "__main__":
    main()
