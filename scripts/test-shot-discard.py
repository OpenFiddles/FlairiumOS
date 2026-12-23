#!/usr/bin/env python3
"""Tests for Flair Shot discard (CI picks this up by name).

Discard moves a shot to the freedesktop trash under XDG_DATA_HOME:
files/<name> plus info/<name>.trashinfo with Path and DeletionDate.
It never deletes permanently, refuses non-PNGs and files outside the
shot folder, handles name collisions with a free name, and leaves no
half state when the trash write fails. The window action uses the same
backend path. No Qt window is opened here; QML controls are pinned by
source checks. Binary checks run when cargo is available; without it
they print SKIP.
"""
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.parse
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


def make_png(path, w, h, rgb):
    rows = (bytes([0]) + bytes(rgb) * w) * h
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(data)
    return data


def main():
    qml = open(os.path.join(ROOT, "apps/flarium-shot/qml/main.qml")).read()
    check("camera face has DISCARD beside REDACT and SHEET",
          '"DISCARD"' in qml and '"REDACT"' in qml and '"SHEET"' in qml
          and "root.discardSelected()" in qml)
    check("DISCARD asks once with CONFIRM DISCARD and BACK cancel",
          '"CONFIRM DISCARD"' in qml and '"BACK"' in qml
          and "root.discardArmed" in qml
          and "root.discardArmed = false" in qml)
    check("DISCARD uses the shared backend action",
          'action: "discard"' in qml and 'input: path' in qml)

    cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
    if not os.path.exists(cargo):
        print("SKIP binary checks: cargo not found")
        print("FAILURES:", fails) if fails else print("all shot-discard checks pass")
        return 1 if fails else 0

    with tempfile.TemporaryDirectory() as tmp:
        build_env = dict(os.environ, CARGO_TARGET_DIR=os.path.join(tmp, "target"))
        build = subprocess.run(
            [cargo, "build", "--offline", "--manifest-path",
             os.path.join(ROOT, "apps/flarium-shot/Cargo.toml")],
            capture_output=True, text=True, env=build_env)
        check("flarium-shot builds", build.returncode == 0)
        if build.returncode != 0:
            print(build.stderr[-2000:])
            return 1
        exe = os.path.join(tmp, "target/debug/flarium-shot")

        shotdir = os.path.join(tmp, "shots")
        xdg = os.path.join(tmp, "xdg")
        home = os.path.join(tmp, "home")
        os.makedirs(shotdir)
        os.makedirs(os.path.join(home, "Pictures", "Screenshots"))
        env = dict(os.environ, FLARIUM_SHOT_DIR=shotdir,
                   XDG_DATA_HOME=xdg, HOME=home)
        env.pop("FLARIUM_SHOT_OPENED", None)

        def run(*args):
            return subprocess.run([exe, *args], capture_output=True,
                                  text=True, env=env)

        # Real temp PNGs in the shot folder.
        shot_a = os.path.join(shotdir, "shot-100.png")
        shot_b = os.path.join(shotdir, "shot-200.png")
        bytes_a = make_png(shot_a, 16, 16, (255, 0, 0))
        make_png(shot_b, 8, 8, (0, 255, 0))

        r = run("discard", shot_a, "--json")
        try:
            info = json.loads(r.stdout.strip())
        except Exception:
            info = {}
        trashed = os.path.join(xdg, "Trash", "files", "shot-100.png")
        trashinfo = os.path.join(xdg, "Trash", "info", "shot-100.png.trashinfo")
        check("discard --json exits 0 with honest fields",
              r.returncode == 0 and info.get("ok") is True
              and info.get("source") == os.path.realpath(shot_a)
              and info.get("trashed") == trashed
              and info.get("trashinfo") == trashinfo)
        check("file moved into trash files and bytes kept",
              os.path.exists(trashed) and open(trashed, "rb").read() == bytes_a)
        check("original is gone from the shot folder", not os.path.exists(shot_a))
        ti = open(trashinfo).read() if os.path.exists(trashinfo) else ""
        path_field = ""
        for line in ti.splitlines():
            if line.startswith("Path="):
                path_field = line[len("Path="):]
        check("trashinfo has [Trash Info], Path and DeletionDate",
              ti.startswith("[Trash Info]")
              and urllib.parse.unquote(path_field) == os.path.realpath(shot_a)
              and re.search(r"^DeletionDate=\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$",
                            ti, re.M) is not None)

        # list hides the discarded shot and says what it shows.
        r = run("list")
        check("list no longer shows the discarded shot",
              r.returncode == 0 and shot_a not in r.stdout
              and "shot-100.png" not in r.stdout and shot_b in r.stdout)
        check("list says it shows only shots still in the folder",
              "still in the folder" in r.stdout)

        # Plain one-line report on stdout.
        shot_plain = os.path.join(shotdir, "shot-300.png")
        make_png(shot_plain, 8, 8, (0, 0, 255))
        r = run("discard", shot_plain)
        check("plain discard prints one line saying where it went",
              r.returncode == 0 and len(r.stdout.strip().splitlines()) == 1
              and "trash" in r.stdout and "shot-300.png" in r.stdout
              and not os.path.exists(shot_plain))

        # Name collision picks a free name instead of overwriting.
        col = os.path.join(shotdir, "same.png")
        first = make_png(col, 8, 8, (10, 20, 30))
        r1 = run("discard", col)
        second = make_png(col, 8, 8, (40, 50, 60))
        r2 = run("discard", col)
        free = os.path.join(xdg, "Trash", "files", "same.1.png")
        free_info = os.path.join(xdg, "Trash", "info", "same.1.png.trashinfo")
        check("collision lands as a free name, both copies kept",
              r1.returncode == 0 and r2.returncode == 0
              and open(os.path.join(xdg, "Trash", "files", "same.png"), "rb").read() == first
              and os.path.exists(free) and open(free, "rb").read() == second
              and os.path.exists(free_info))

        # Refusals: outside the shot folder, non-PNG, and a directory.
        outside = os.path.join(tmp, "outside.png")
        make_png(outside, 8, 8, (1, 2, 3))
        r = run("discard", outside)
        check("file outside the shot folder refused non-zero and kept",
              r.returncode != 0 and os.path.exists(outside)
              and "shot folder" in r.stderr and r.stderr.strip() != "")
        r = run("discard", outside, "--json")
        try:
            j = json.loads(r.stdout.strip())
        except Exception:
            j = {}
        check("refusal with --json reports ok false and stays nonzero",
              r.returncode != 0 and j.get("ok") is False and os.path.exists(outside))

        txt = os.path.join(shotdir, "notes.txt")
        with open(txt, "w") as fh:
            fh.write("not a shot")
        r = run("discard", txt)
        check("non-PNG inside the shot folder refused non-zero and kept",
              r.returncode != 0 and os.path.exists(txt)
              and ".png" in r.stderr)

        misext = os.path.join(shotdir, "fake.txt")
        make_png(misext, 8, 8, (9, 9, 9))
        r = run("discard", misext)
        check("PNG bytes with a non-.png name are refused",
              r.returncode != 0 and os.path.exists(misext))

        sub = os.path.join(shotdir, "nested")
        os.makedirs(sub)
        nested = os.path.join(sub, "nested.png")
        make_png(nested, 8, 8, (9, 9, 9))
        r = run("discard", nested)
        check("PNG in a subfolder is refused", r.returncode != 0 and os.path.exists(nested))

        # Failed trash write leaves the original and no half state.
        bad_xdg = os.path.join(tmp, "badxdg")
        os.makedirs(os.path.join(bad_xdg, "Trash"))
        with open(os.path.join(bad_xdg, "Trash", "info"), "w") as fh:
            fh.write("blocker")
        keep = os.path.join(shotdir, "keep.png")
        keep_bytes = make_png(keep, 8, 8, (7, 7, 7))
        bad_env = dict(env, XDG_DATA_HOME=bad_xdg)
        r = subprocess.run([exe, "discard", keep], capture_output=True,
                           text=True, env=bad_env)
        bad_files = os.path.join(bad_xdg, "Trash", "files")
        half = (os.path.exists(bad_files)
                and any(n.startswith("keep") for n in os.listdir(bad_files)))
        check("failed trash write leaves original in place, no half state",
              r.returncode != 0 and os.path.exists(keep)
              and open(keep, "rb").read() == keep_bytes
              and not half and r.stderr.strip() != "")

        # Window action uses the same discard path.
        win = os.path.join(shotdir, "win.png")
        make_png(win, 8, 8, (11, 22, 33))
        p = subprocess.run([exe, "--action",
                            json.dumps({"action": "discard", "input": win})],
                           capture_output=True, text=True, env=env)
        try:
            reply = json.loads(p.stdout.strip())
        except Exception:
            reply = {}
        win_trash = os.path.join(xdg, "Trash", "files", "win.png")
        check("window discard action moves the shot and reports where",
              p.returncode == 0 and reply.get("ok") is True
              and reply.get("trashed") == win_trash
              and os.path.exists(win_trash) and not os.path.exists(win)
              and win_trash in reply.get("message", "")
              and os.path.exists(os.path.join(xdg, "Trash", "info",
                                              "win.png.trashinfo")))
        check("window discard reply drops the shot from the filmstrip list",
              all(s.get("name") != "win.png" for s in reply.get("shots", [])))
        p = subprocess.run([exe, "--action",
                            json.dumps({"action": "discard", "input": outside})],
                           capture_output=True, text=True, env=env)
        try:
            reply = json.loads(p.stdout.strip())
        except Exception:
            reply = {}
        check("window discard refuses outside files like the CLI",
              p.returncode != 0 and reply.get("ok") is False
              and os.path.exists(outside))

    print("FAILURES:", fails) if fails else print("all shot-discard checks pass")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
