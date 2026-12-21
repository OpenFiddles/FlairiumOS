#!/usr/bin/env python3
"""Tests for Flair Shot redact (CI picks this up by name).

Redact pixelates a rectangle into a NEW file and never touches the
original. Fixtures are real compressed PNGs (zlib deflate, mixed
scanline filters, RGB/RGBA/gray) so the std-only decoder is proven
against files Shot did not write itself. Binary checks run when cargo
is available; without it they print SKIP.
"""
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = 0


def check(name, cond):
    global fails
    print(("ok  " if cond else "FAIL"), name)
    if not cond:
        fails += 1


def chunk(kind, data):
    return (struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))


def make_png(path, w, h, color, pixel, filters=None):
    ch = {0: 1, 2: 3, 4: 2, 6: 4}[color]
    rows = []
    prev = bytes(w * ch)
    for y in range(h):
        raw = b"".join(bytes(pixel(x, y)) for x in range(w))
        f = (filters or [0] * h)[y % len(filters or [0])]
        if f == 0:
            enc = raw
        elif f == 1:
            enc = bytes((raw[i] - (raw[i - ch] if i >= ch else 0)) & 0xFF
                        for i in range(len(raw)))
        elif f == 2:
            enc = bytes((raw[i] - prev[i]) & 0xFF for i in range(len(raw)))
        elif f == 3:
            enc = bytes((raw[i] - (((raw[i - ch] if i >= ch else 0) + prev[i]) // 2)) & 0xFF
                        for i in range(len(raw)))
        else:  # Paeth
            def paeth(a, b, c):
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                return a if pa <= pb and pa <= pc else (b if pb <= pc else c)
            enc = bytes((raw[i] - paeth(raw[i - ch] if i >= ch else 0, prev[i],
                                         prev[i - ch] if i >= ch else 0)) & 0xFF
                        for i in range(len(raw)))
        rows.append(bytes([f]) + enc)
        prev = raw
    ihdr = struct.pack(">IIBBBBB", w, h, 8, color, 0, 0, 0)
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
            + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(data)
    return data


def make_palette_png(path, w, h):
    """Real 8-bit palette PNG (colour type 3) with two entries."""
    rows = [bytes([0]) + bytes((x + y) % 2 for x in range(w)) for y in range(h)]
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 3, 0, 0, 0)
    plte = bytes([255, 0, 0, 0, 0, 255])
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"PLTE", plte)
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
            + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(data)
    return data


def read_rgb(path):
    """Decode Shot's own output (8-bit RGB, filter 0 rows)."""
    data = open(path, "rb").read()
    pos, idat, w, h = 8, b"", 0, 0
    while pos + 12 <= len(data):
        ln = struct.unpack(">I", data[pos:pos + 4])[0]
        kind, body = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + ln]
        if kind == b"IHDR":
            w, h = struct.unpack(">II", body[:8])
        elif kind == b"IDAT":
            idat += body
        pos += 12 + ln
    raw = zlib.decompress(idat)
    stride = w * 3
    px = {}
    for y in range(h):
        assert raw[y * (stride + 1)] == 0
        for x in range(w):
            i = y * (stride + 1) + 1 + x * 3
            px[x, y] = tuple(raw[i:i + 3])
    return w, h, px


cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    sys.exit(0)

with tempfile.TemporaryDirectory() as tmp:
    env = dict(os.environ, CARGO_TARGET_DIR=os.path.join(tmp, "target"))
    build = subprocess.run(
        [cargo, "build", "--offline", "--manifest-path",
         os.path.join(ROOT, "apps/flarium-shot/Cargo.toml")],
        capture_output=True, text=True, env=env)
    check("flarium-shot builds", build.returncode == 0)
    if build.returncode != 0:
        print(build.stderr[-2000:])
        sys.exit(1)
    exe = os.path.join(tmp, "target/debug/flarium-shot")

    def run(*args):
        return subprocess.run([exe, *args], capture_output=True, text=True)

    # Checkerboard secret in a compressed RGB PNG, all filters exercised.
    src = os.path.join(tmp, "shot.png")
    original = make_png(src, 48, 36, 2,
                        lambda x, y: (255, 255, 255) if (x + y) % 2 else (0, 0, 0),
                        filters=[0, 1, 2, 3, 4])
    r = run("redact", src, "12,12,24,12")
    out = os.path.join(tmp, "shot-redacted.png")
    check("redact succeeds, default -redacted name", r.returncode == 0 and os.path.exists(out))
    check("original untouched", open(src, "rb").read() == original)
    w, h, px = read_rgb(out)
    check("size preserved", (w, h) == (48, 36))
    inside = {px[x, y] for x in range(12, 36) for y in range(12, 24)}
    check("region pixelated to flat block average", inside == {(127, 127, 127)})
    check("outside region unchanged",
          px[0, 0] == (0, 0, 0) and px[1, 0] == (255, 255, 255)
          and px[46, 35] == (255, 255, 255) and px[47, 35] == (0, 0, 0))

    # RGBA + gray inputs decode too.
    rgba = os.path.join(tmp, "rgba.png")
    make_png(rgba, 24, 24, 6, lambda x, y: (200, 30, 30, 128))
    r = run("redact", rgba, "0,0,24,24", os.path.join(tmp, "rgba-out.png"))
    check("RGBA redacts", r.returncode == 0)
    _, _, px = read_rgb(os.path.join(tmp, "rgba-out.png"))
    check("RGBA colour kept, alpha dropped", px[5, 5] == (200, 30, 30))
    gray = os.path.join(tmp, "gray.png")
    make_png(gray, 24, 24, 0, lambda x, y: (90,))
    r = run("redact", gray, "0,0,12,12")
    check("gray redacts", r.returncode == 0)

    # Clamping + refusals.
    r = run("redact", src, "40,30,100,100", os.path.join(tmp, "clamp.png"))
    check("region clamped to image", r.returncode == 0 and "40,30,8,6" in r.stdout)
    r = run("redact", src, "100,100,5,5")
    check("non-overlapping region refused", r.returncode == 2)
    r = run("redact", src, "0,0,10,10", src)
    check("overwriting original refused", r.returncode == 2
          and open(src, "rb").read() == original)
    r = run("redact", src, "banana")
    check("bad region refused", r.returncode == 2)
    r = run("redact", src, "0,0,0,5")
    check("zero-size region refused", r.returncode == 2)
    notpng = os.path.join(tmp, "nope.png")
    open(notpng, "wb").write(b"not a png at all")
    r = run("redact", notpng, "0,0,5,5")
    check("non-PNG refused honestly", r.returncode == 1 and "not a PNG" in r.stderr)

    # ---- Window action (the same handler the QML bridge calls) -----------
    shotdir = os.path.join(tmp, "shots")
    os.makedirs(shotdir)
    shot_env = dict(os.environ, FLARIUM_SHOT_DIR=shotdir)

    def action(obj, opened=None):
        e = dict(shot_env)
        if opened is not None:
            e["FLARIUM_SHOT_OPENED"] = opened
        p = subprocess.run([exe, "--action", json.dumps(obj)],
                           capture_output=True, text=True, env=e)
        try:
            reply = json.loads(p.stdout.strip())
        except Exception:
            reply = {}
        return p, reply

    pattern = lambda x, y: (255, 255, 255) if (x + y) % 2 else (0, 0, 0)

    # One box: window action gives the same pixels as the CLI.
    wsrc = os.path.join(shotdir, "winshot.png")
    worig = make_png(wsrc, 48, 36, 2, pattern, filters=[0, 1, 2, 3, 4])
    cli_out = os.path.join(tmp, "cli-one.png")
    r_cli = run("redact", wsrc, "12,12,24,12", cli_out)
    p, reply = action({"action": "redact", "input": wsrc,
                       "boxes": [[12, 12, 24, 12]]})
    wout = os.path.join(shotdir, "winshot-redacted.png")
    check("window action one box writes -redacted.png and reports it",
          r_cli.returncode == 0 and p.returncode == 0
          and reply.get("ok") is True and os.path.exists(wout)
          and reply.get("output") == wout and wout in reply.get("message", ""))
    _, _, cli_px = read_rgb(cli_out)
    _, _, win_px = read_rgb(wout)
    check("window action one box gives same pixels as CLI", cli_px == win_px)
    check("original byte-identical after window redact",
          open(wsrc, "rb").read() == worig)

    # Three boxes in one pass.
    tsrc = os.path.join(shotdir, "three.png")
    torig = make_png(tsrc, 48, 36, 2, pattern)
    boxes3 = [[0, 0, 12, 12], [12, 12, 12, 12], [24, 24, 12, 12]]
    p, reply = action({"action": "redact", "input": tsrc, "boxes": boxes3})
    tout = os.path.join(shotdir, "three-redacted.png")
    check("window action three boxes succeeds",
          p.returncode == 0 and reply.get("ok") is True and os.path.exists(tout))
    if os.path.exists(tout):
        _, _, tpx = read_rgb(tout)
        flat = [all(tpx[x, y] == (127, 127, 127)
                    for x in range(bx, bx + bw) for y in range(by, by + bh))
                for bx, by, bw, bh in boxes3]
        check("all three boxes pixelated in one file", all(flat))
        check("pixels outside the three boxes unchanged",
              tpx[0, 20] == (0, 0, 0) and tpx[1, 20] == (255, 255, 255))
    check("original byte-identical after three-box redact",
          open(tsrc, "rb").read() == torig)

    # Box partly outside the image is refused; nothing is written.
    osrc = os.path.join(shotdir, "oob.png")
    make_png(osrc, 48, 36, 2, pattern)
    p, reply = action({"action": "redact", "input": osrc,
                       "boxes": [[40, 30, 20, 20]]})
    oil = os.path.join(shotdir, "oob-redacted.png")
    check("out-of-image box refused, nothing written",
          p.returncode != 0 and reply.get("ok") is False
          and "outside" in reply.get("message", "") and not os.path.exists(oil))

    # Empty box is refused; nothing is written.
    esrc = os.path.join(shotdir, "empty.png")
    make_png(esrc, 48, 36, 2, pattern)
    p, reply = action({"action": "redact", "input": esrc,
                       "boxes": [[0, 0, 0, 5]]})
    eil = os.path.join(shotdir, "empty-redacted.png")
    check("empty box refused, nothing written",
          p.returncode != 0 and reply.get("ok") is False
          and "empty" in reply.get("message", "") and not os.path.exists(eil))

    # Input path guard: outside shots dir refused unless the window opened it.
    outside = os.path.join(tmp, "outside.png")
    make_png(outside, 48, 36, 2, pattern)
    p, reply = action({"action": "redact", "input": outside,
                       "boxes": [[0, 0, 12, 12]]})
    check("input outside shots directory refused",
          p.returncode != 0 and reply.get("ok") is False
          and not os.path.exists(os.path.join(tmp, "outside-redacted.png")))
    p, reply = action({"action": "redact", "input": outside,
                       "boxes": [[0, 0, 12, 12]]}, opened=outside)
    check("input opened with the window allowed",
          p.returncode == 0 and reply.get("ok") is True
          and os.path.exists(os.path.join(tmp, "outside-redacted.png")))

    # Palette PNG: window action refuses with the same words as the CLI.
    pal = os.path.join(shotdir, "palette.png")
    make_palette_png(pal, 16, 16)
    r_cli = run("redact", pal, "0,0,4,4")
    p, reply = action({"action": "redact", "input": pal,
                       "boxes": [[0, 0, 4, 4]]})
    check("palette PNG refused by name in CLI and window",
          r_cli.returncode == 1
          and "palette PNGs cannot be redacted yet" in r_cli.stderr
          and p.returncode != 0 and reply.get("ok") is False
          and "palette PNGs cannot be redacted yet" in reply.get("message", ""))
    check("palette refusal uses the same words as the CLI",
          reply.get("message") == r_cli.stderr.strip())
    check("palette refusal writes nothing",
          not os.path.exists(os.path.join(shotdir, "palette-redacted.png")))

    # QML carries the redact stage controls; the live window needs Qt.
    qml = open(os.path.join(ROOT, "apps/flarium-shot/qml/main.qml")).read()
    check("QML has REDACT, PIXELATE, REMOVE and the redact action",
          all(token in qml for token in
              ('"REDACT"', '"PIXELATE"', '"REMOVE"', 'action: "redact"')))
    qt = (shutil.which("qmlscene") or shutil.which("qml6")
          or shutil.which("plasmawindowed"))
    if not qt:
        print("SKIP window UI check: Qt (qmlscene/qml6/plasmawindowed) not found; "
              "window action tested through the real backend")
    else:
        print("SKIP window UI drag check: Qt found at", qt,
              "but no interactive display script; window action tested through the real backend")

print("FAILURES:", fails)
sys.exit(1 if fails else 0)
