#!/usr/bin/env python3
"""Convert an XWD dump (`xwd -root`) to PNG.

The emulated Flarium desktop renders into Xvfb, which has no framebuffer device
and no VNC client to look at it from, so the guest keeps a dump at /root/shot.xwd
and this turns it into something viewable.

    scripts/xwd2png.py base/kde-rootfs/root/shot.xwd artifacts/flarium.png
"""
import struct
import sys
import zlib


def chunk(tag, data):
    payload = tag + data
    return struct.pack(">I", len(data)) + payload + struct.pack(">I", zlib.crc32(payload) & 0xFFFFFFFF)


def png(w, h, rgb_rows):
    raw = b"".join(b"\x00" + row for row in rgb_rows)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 6))
        + chunk(b"IEND", b"")
    )


def convert(src, dst):
    d = open(src, "rb").read()
    header, version, pixmap_format, depth, w, h = struct.unpack(">6I", d[:24])
    byte_order = struct.unpack(">I", d[28:32])[0]          # 0 = LSB first
    bpp = struct.unpack(">I", d[44:48])[0]
    bytes_per_line = struct.unpack(">I", d[48:52])[0]
    visual_class = struct.unpack(">I", d[52:56])[0]
    ncolors = struct.unpack(">I", d[76:80])[0]

    if version != 7:
        raise SystemExit(f"unexpected XWD version {version}")
    if visual_class != 4:  # TrueColor
        raise SystemExit(f"unsupported visual class {visual_class} (need TrueColor)")

    step = bpp // 8
    if step not in (3, 4):
        raise SystemExit(f"unsupported bits-per-pixel {bpp}")

    base = header + ncolors * 12
    rows = []
    for y in range(h):
        off = base + y * bytes_per_line
        line = d[off:off + w * step]
        rgb = bytearray()
        for x in range(0, len(line), step):
            b, g, r = line[x], line[x + 1], line[x + 2]
            rgb += bytes((r, g, b))
        rows.append(bytes(rgb))

    open(dst, "wb").write(png(w, h, rows))
    return w, h


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    print("%dx%d -> %s" % (*convert(sys.argv[1], sys.argv[2]), sys.argv[2]))
