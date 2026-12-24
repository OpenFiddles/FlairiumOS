#!/usr/bin/env python3
"""Tests for `flarium-settings tpm` (CI picks this up by name).

Read-only TPM honesty over a fake /dev + fake sysfs (FLARIUM_DEV_DIR /
FLARIUM_TPM_DIR): tpmN/tpmrmN list, lookalikes skipped, a
non-character-device entry is named not usable, version_major comes
from sysfs with junk reading null, empty tree is honest, missing tree
exits 1, extra words exit 2, and nothing is ever opened (no TPM
commands are sent). Fixtures are regular files, so usable stays 0
here -- that is the honesty being tested, not a bug.
Binary checks run when cargo is available.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = 0


def check(name, cond):
    global fails
    print(("ok  " if cond else "FAIL"), name)
    if not cond:
        fails += 1


cargo = shutil.which("cargo") or os.path.expanduser("~/.cargo/bin/cargo")
if not os.path.exists(cargo):
    print("SKIP binary checks: cargo not found")
    print("test-settings-tpm:", "FAIL" if fails else "ok (skipped)")
    sys.exit(1 if fails else 0)

with tempfile.TemporaryDirectory() as tmp:
    target = os.path.join(tmp, "target")
    build = subprocess.run(
        [cargo, "build", "--offline", "--manifest-path",
         os.path.join(ROOT, "apps/flarium-settings/Cargo.toml")],
        capture_output=True, text=True, env=dict(os.environ, CARGO_TARGET_DIR=target))
    check("flarium-settings builds", build.returncode == 0)
    if build.returncode != 0:
        print(build.stderr[-2000:])
        sys.exit(1)
    binary = os.path.join(target, "debug", "flarium-settings")
    dev = os.path.join(tmp, "dev")
    sysdir = os.path.join(tmp, "sys-tpm")
    os.makedirs(dev)
    os.makedirs(sysdir)

    def run(*args, tree=dev):
        return subprocess.run([binary, "tpm", *args], capture_output=True, text=True,
                              env=dict(os.environ, HOME=tmp, FLARIUM_DEV_DIR=tree,
                                       FLARIUM_TPM_DIR=sysdir))

    empty = run()
    check("empty tree honest, exit 0", empty.returncode == 0
          and "none found" in empty.stdout and "passphrase alone" in empty.stdout)
    empty_j = json.loads(run("--json").stdout)
    check("empty json", empty_j == {"tpms": [], "count": 0, "usable": 0, "opened": False})

    for name in ["tpm0", "tpmrm0", "tpm1",
                 "tpm", "tpmx", "tpm0.bak", "tpmrm", "tpm-1"]:
        open(os.path.join(dev, name), "w").write("fixture\n")
    # sysfs version for tpm0 (tpmrm0 pairs the same chip) + junk for 1
    for num, version in [(0, "2\n"), (1, "evil<script>\n")]:
        d = os.path.join(sysdir, f"tpm{num}")
        os.makedirs(d)
        open(os.path.join(d, "tpm_version_major"), "w").write(version)

    out = run()
    check("only real tpm names", out.returncode == 0
          and "3 found, 0 usable" in out.stdout
          and "tpmx" not in out.stdout and "tpm-1" not in out.stdout)
    check("regular files named not usable", "not a character device" in out.stdout)
    check("never-opened honesty", "nothing was opened" in out.stdout
          and "no TPM commands were sent" in out.stdout
          and "passphrase/recovery path" in out.stdout)

    data = json.loads(run("--json").stdout)
    rows = {r["name"]: r for r in data["tpms"]}
    check("json shape + order", data["count"] == 3 and data["usable"] == 0
          and data["opened"] is False
          and [r["name"] for r in data["tpms"]] == ["tpm0", "tpmrm0", "tpm1"])
    check("sysfs version read (rm pairs same chip)",
          rows["tpm0"]["version_major"] == 2
          and rows["tpm0"]["kind"] == "device"
          and rows["tpmrm0"]["version_major"] == 2
          and rows["tpmrm0"]["kind"] == "resource-manager"
          and rows["tpm0"]["character_device"] is False)
    check("junk sysfs reads null, never echoed",
          rows["tpm1"]["version_major"] is None
          and "evil" not in run("--json").stdout)

    missing = run(tree=os.path.join(tmp, "nope"))
    check("missing tree exits 1", missing.returncode == 1 and "cannot read" in missing.stderr)
    missing_j = run("--json", tree=os.path.join(tmp, "nope"))
    check("missing tree json exits 1", missing_j.returncode == 1
          and json.loads(missing_j.stdout)["error"] == "cannot read device directory")
    check("extra words exit 2", run("seal").returncode == 2)
    check("fixture bytes untouched",
          open(os.path.join(dev, "tpm0")).read() == "fixture\n")

print("test-settings-tpm:", "FAIL" if fails else "ok")
sys.exit(1 if fails else 0)
