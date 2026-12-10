#!/usr/bin/env python3
"""Grab the QEMU console through the monitor socket and save it as a PNG.

    python3 /tmp/shot.py artifacts/flarium.png

QEMU's `screendump` only writes PPM, and this host has no ImageMagick, so the
PPM is re-encoded here with zlib.
"""
import socket
import struct
import sys
import time
import zlib

SOCK = "run/monitor.sock"
PPM = "/tmp/flarium-shot.ppm"


def chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: shot.py out.png", file=sys.stderr)
        return 2
    out = sys.argv[1]

    s = socket.socket(socket.AF_UNIX)
    s.connect(SOCK)
    time.sleep(0.2)
    s.recv(65536)
    s.sendall(b"screendump " + PPM.encode() + b"\n")
    time.sleep(0.8)
    s.close()

    data = open(PPM, "rb").read()
    if not data.startswith(b"P6"):
        print("unexpected screendump format", file=sys.stderr)
        return 1
    # P6 <width> <height> <maxval>\n<pixels>
    fields, pix = data, b""
    header = b""
    for _ in range(3):
        nl = fields.index(b"\n")
        header += fields[: nl + 1]
        fields = fields[nl + 1 :]
    parts = header.split()
    w, h, maxval = int(parts[1]), int(parts[2]), int(parts[3])
    pix = fields
    if maxval != 255:
        print(f"unexpected maxval {maxval}", file=sys.stderr)
        return 1
    stride = w * 3
    if len(pix) < stride * h:
        print(f"short pixel data: {len(pix)} < {stride * h}", file=sys.stderr)
        return 1

    raw = bytearray()
    for y in range(h):
        raw.append(0)
        raw += pix[y * stride : (y + 1) * stride]

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 6))
    png += chunk(b"IEND", b"")
    open(out, "wb").write(png)
    print(f"wrote {out} {w} {h}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
