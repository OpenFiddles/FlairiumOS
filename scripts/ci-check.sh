#!/usr/bin/env bash
# The checks GitLab CI runs on every push to main (.gitlab-ci.yml calls this).
#
#   bash scripts/ci-check.sh
#
# The first five checks only read the files in this checkout; nothing here
# downloads a source. The sixth installs and boots an installed disk, the
# seventh boots a signed image with Secure Boot enforced when the host has OVMF
# Secure Boot firmware, sbsign and a prepared rootfs, and the eighth proves the
# console login before Plasma. The boot checks print a clear SKIP (exit 0) when
# the host has no image, QEMU or the other tools they need. The first failing
# check is printed with its file name, and the script exits 1, so the pipeline
# fails.
#
# The tests run here too, one suite at a time: a suite that fails prints its last
# lines and fails the job, so a red pipeline means real behaviour is broken, not
# only that a file has a syntax error.
set -euo pipefail

cd "$(cd "$(dirname "$0")/.." && pwd)"

SHELL_FILES=(flarium build build.sh detect-arch.sh scripts/*.sh)

fail=0
FAILED_CHECKS=()
fail_check() {
    FAILED_CHECKS+=("$1")
    fail=1
}
step() { printf '\n== %s ==\n' "$*"; }

step "[1/8] shellcheck"
shellcheck --version | sed -n '2p'
# One call for all files: shellcheck reports every file, and its exit code is
# non-zero when any of them has a finding, whatever the severity.
if shellcheck -f gcc "${SHELL_FILES[@]}"; then
    echo "  clean: ${#SHELL_FILES[@]} files"
else
    echo "  shellcheck found problems (above)" >&2
    fail_check "shellcheck"
fi

step "[2/8] syntax: bash -n, and sh -n for the POSIX one"
for f in "${SHELL_FILES[@]}"; do
    if bash -n "$f"; then
        echo "  bash -n $f: ok"
    else
        echo "  bash -n $f: FAILED" >&2
        fail_check "bash -n $f"
    fi
done
# flarium is POSIX sh and runs on hosts without bash; keep that promise checked.
if sh -n flarium; then
    echo "  sh -n flarium: ok"
else
    echo "  sh -n flarium: FAILED" >&2
    fail_check "sh -n flarium"
fi

step "[3/8] python3 -m py_compile: every Python file in the tree"
# The list comes from the tree, not from this script, so a new tool or test is
# compiled the moment it lands and cannot be forgotten here. Every scripts/*.py
# and aircake.py is in; any other *.py is in when its first line asks for python3.
# py_compile reads the file and writes byte code, it does not import it, so a
# file that needs a package CI does not have still gets its syntax checked.
PY_FILES=()
while IFS= read -r f; do
    PY_FILES+=("$f")
done < <(python3 - <<'PY'
import glob
import os

files = set(glob.glob("scripts/*.py"))
if os.path.exists("aircake.py"):
    files.add("aircake.py")
for path in glob.glob("**/*.py", recursive=True):
    if path in files:
        continue
    try:
        with open(path, "rb") as handle:
            first = handle.readline(200)
    except OSError:
        continue
    if first.startswith(b"#!") and b"python3" in first:
        files.add(path)
for path in sorted(files):
    print(path)
PY
)
if [ "${#PY_FILES[@]}" -eq 0 ]; then
    echo "  no Python files found in the tree" >&2
    fail_check "no Python files found"
fi
for f in "${PY_FILES[@]}"; do
    if PYTHONDONTWRITEBYTECODE=1 python3 -m py_compile "$f"; then
        echo "  py_compile $f: ok"
    else
        echo "  py_compile $f: FAILED" >&2
        fail_check "py_compile $f"
    fi
done
echo "  ${#PY_FILES[@]} Python files compiled"

step "[4/8] test suites"
# Every scripts/test-*.py runs, so a new suite is picked up by its name.
# scripts/test-motion.py renders a video by default (Pillow + ffmpeg, which
# this job does not install), so CI runs its --checks-only mode instead:
# the spring + reduced-motion assertions, no rendering.
TESTS=()
for f in scripts/test-*.py; do
    TESTS+=("$f")
done
if [ "${#TESTS[@]}" -eq 0 ]; then
    echo "  no test suite found: expected scripts/test-*.py" >&2
    fail_check "no test suite found"
fi
for t in "${TESTS[@]}"; do
    log=$(mktemp)
    extra_args=()
    if [ "$t" = "scripts/test-motion.py" ]; then
        extra_args=(--checks-only)
    fi
    if PYTHONDONTWRITEBYTECODE=1 python3 "$t" "${extra_args[@]}" >"$log" 2>&1; then
        code=0
    else
        code=$?
    fi
    echo "  exit $code: $t"
    if [ "$code" -eq 0 ]; then
        # The suite's own summary is on its last lines; show those, not the rest.
        tail -n 4 "$log" | sed 's/^/    /'
    else
        echo "  FAILED $t (exit $code), last 15 lines of its output:" >&2
        tail -n 15 "$log" | sed 's/^/    /' >&2
        fail_check "test suite $t"
    fi
    rm -f "$log"
done
echo "  ${#TESTS[@]} suites run"

step "[5/8] sources.lock format"
# The pins are checked as data, never fetched: a hash that is wrong here is
# reported, not downloaded. scripts/fetch-sources.sh still checks at build time
# that the pin matches the file it downloads.
python3 - <<'PY' || fail_check "sources.lock format"
import re
import sys

try:
    with open("sources.lock", encoding="utf-8") as f:
        lines = f.read().splitlines()
except OSError as exc:
    print(f"sources.lock: cannot read: {exc}", file=sys.stderr)
    raise SystemExit(1)

HEX = re.compile(r"[0-9a-f]{64}")
entries = 0
bad = 0
for number, line in enumerate(lines, 1):
    text = line.strip()
    if not text or text.startswith("#"):
        continue
    entries += 1
    fields = text.split()
    if len(fields) != 2:
        print(f"sources.lock:{number}: expected '<key> <sha256>', got {line!r}",
              file=sys.stderr)
        bad += 1
        continue
    key, pin = fields
    if not HEX.fullmatch(pin):
        print(f"sources.lock:{number}: {key}: the sha256 must be 64 lowercase hex "
              f"characters, got {pin!r} ({len(pin)} characters)", file=sys.stderr)
        bad += 1

if entries == 0:
    print("sources.lock: no pinned entries", file=sys.stderr)
    bad += 1
print(f"  {entries} pinned entries, {bad} bad")
raise SystemExit(1 if bad else 0)
PY

step "[6/8] installed disk boot (flarium-install + two real QEMU boots)"
# This check needs a built image, QEMU and its firmware. GitLab's CI job has
# neither an image nor an emulator, so it skips with a clear line there. On a
# host that has them it runs the real check and fails the job if the installed
# disk does not boot, boots the wrong profile or loses the guest marker.
if [ ! -f dist/flarium-disk.img ]; then
    echo "  SKIP: dist/flarium-disk.img is not built (run ./build, then rerun)"
elif [ ! -x toolchain/bin/qemu-system-x86_64 ] && ! command -v qemu-system-x86_64 >/dev/null 2>&1; then
    echo "  SKIP: qemu-system-x86_64 not found (run scripts/setup-host.sh, then rerun)"
else
    if python3 scripts/boot-installed.py dist/flarium-disk.img; then
        echo "  installed disk: passed twice (logs in artifacts/flarium-boot-installed-*.log)"
    else
        echo "  installed disk: FAILED (see artifacts/flarium-boot-installed-*.log)" >&2
        fail_check "installed disk boot"
    fi
fi
step "[7/8] Secure Boot boot check"
# Builds a signed image with a throwaway MOK and boots it in QEMU with OVMF
# Secure Boot enforced, plus a wrong-key kernel (BAD SIGNATURE) and the
# unsigned image (NO BOOT). The script skips with a clear reason and exit 0
# when the host has no OVMF Secure Boot firmware, sbsign, shim or rootfs, which
# is the case in the GitLab CI job.
sb_log=$(mktemp)
if PYTHONDONTWRITEBYTECODE=1 python3 scripts/boot-secureboot.py --skip-if-missing >"$sb_log" 2>&1; then
    sb_code=0
else
    sb_code=$?
fi
if [ "$sb_code" -eq 0 ]; then
    if grep -q '^SKIP:' "$sb_log"; then
        echo "  skipped:"
        grep -E '^(SKIP|      - )' "$sb_log" | sed 's/^/    /'
    else
        echo "  passed:"
        tail -n 12 "$sb_log" | sed 's/^/    /'
    fi
else
    echo "  FAILED scripts/boot-secureboot.py (exit $sb_code), last 40 lines of its output:" >&2
    tail -n 40 "$sb_log" | sed 's/^/    /' >&2
    fail_check "Secure Boot boot check"
fi
rm -f "$sb_log"

step "[8/8] login boot check (console password before Plasma)"
# Installs two disks with flarium-install (one with a known password, one with
# the user password locked), boots each installed disk in QEMU with no ISO,
# and proves flarium-login refuses wrong passwords, starts Plasma as the user
# after the right password, and still starts the desktop for a locked
# password. Like the installed-disk check, it skips with a clear line when the
# host has no built image or no QEMU.
if [ ! -f dist/flarium-disk.img ]; then
    echo "  SKIP: dist/flarium-disk.img is not built (run ./build, then rerun)"
elif [ ! -x toolchain/bin/qemu-system-x86_64 ] && ! command -v qemu-system-x86_64 >/dev/null 2>&1; then
    echo "  SKIP: qemu-system-x86_64 not found (run scripts/setup-host.sh, then rerun)"
else
    if python3 scripts/boot-login.py dist/flarium-disk.img; then
        echo "  login: passed (logs in artifacts/flarium-boot-login-*.log, screenshots artifacts/flarium-boot-login-*.png)"
    else
        echo "  login: FAILED (see artifacts/flarium-boot-login-*.log)" >&2
        fail_check "login boot check"
    fi
fi

echo
if [ "$fail" -ne 0 ]; then
    echo "== checks failed ==" >&2
    for name in "${FAILED_CHECKS[@]}"; do
        echo "  FAILED: $name" >&2
    done
    exit 1
fi
echo "== all checks passed =="
