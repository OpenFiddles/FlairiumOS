#!/usr/bin/env python3
"""Installer engine tests: dry-run, file-target install, verify, refusals.
No real disk is ever touched. Run: python3 scripts/test-installer.py
Set FLARIUM_INSTALL_BIN to test the Rust binary instead of the Python one.
"""
import json, os, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN = os.environ.get("FLARIUM_INSTALL_BIN")
CMD = [BIN] if BIN else [sys.executable, str(ROOT / "rootfs-kde/flarium-install")]
checks = 0

def run(args, expect=0):
    global checks; checks += 1
    env = dict(os.environ, TMPDIR=tempfile.gettempdir())
    r = subprocess.run(CMD + args, capture_output=True, text=True, env=env)
    assert (r.returncode == 0) == (expect == 0), \
        f"{args}: exit {r.returncode}\n{r.stdout}\n{r.stderr}"
    return r.stdout + r.stderr

with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    src = td / "src"; (src / "etc").mkdir(parents=True)
    (src / "usr/bin").mkdir(parents=True); (src / "boot").mkdir()
    (src / "etc/passwd").write_text("root:x:0:0:root:/root:/bin/sh\n")
    (src / "etc/group").write_text("root:x:0:\nwheel:x:10:\n")
    (src / "etc/shadow").write_text("root:!:20000::::::\n")
    (src / "usr/bin/aircake").write_text("fake\n")
    (src / "boot/vmlinuz-ember").write_text("kernel\n")
    choices = td / "choices.json"
    choices.write_text(json.dumps({
        "username": "alyshia", "display_name": "Alyshia", "password": "",
        "desktop": "mobile", "runtimes": {"android": True},
        "language": "en_US.UTF-8", "keyboard": "us", "hostname": "emberbox",
        "timezone": "America/Chicago", "software": ["firefox"]}))
    img = td / "disk.img"

    out = run(["plan", "--choices", str(choices),
               "--target-file", str(img), "--size", "2G"])
    assert "NO PASSWORD" in out and "emberbox" in out and "dry-run" in out
    assert not img.exists(), "plan must write nothing"

    out = run(["install", "--choices", str(choices), "--target-file",
               str(img), "--size", "2G", "--source", str(src)])
    assert "verify: OK" in out and "desktop-mobile" in out
    assert img.stat().st_size == 2 * 1024**3

    out = run(["verify", "--choices", str(choices),
               "--target-file", str(img)])
    assert "alyshia:x:1000" in out or "GPT partitions" in out

    # refusals
    bad = td / "bad.json"
    bad.write_text(json.dumps({"username": "Root!", "desktop": "mobile"}))
    run(["plan", "--choices", str(bad), "--target-file", str(img)], expect=1)
    bad.write_text(json.dumps({"username": "ok", "desktop": "nope"}))
    run(["plan", "--choices", str(bad), "--target-file", str(img)], expect=1)
    run(["install", "--choices", str(choices),
         "--target", "/dev/definitely-not-a-disk"], expect=1)

print(f"test-installer: {checks} checks passed ({'rust' if BIN else 'python'})")
