#!/usr/bin/env bash
# The checks GitLab CI runs on every push to main (.gitlab-ci.yml calls this).
#
#   bash scripts/ci-check.sh
#
# Nothing here builds an image, mounts a rootfs or downloads a source: every
# check reads the files in this checkout. The first failing check is printed with
# its file name, and the script exits 1, so the pipeline fails.
set -euo pipefail

cd "$(cd "$(dirname "$0")/.." && pwd)"

SHELL_FILES=(flarium build build.sh detect-arch.sh scripts/*.sh)
PY_FILES=(aircake.py scripts/boot-theme.py scripts/grub-theme-assets.py scripts/check-image.py scripts/fetch-debs.py scripts/make-payloads.py scripts/mkgpt.py scripts/shot.py scripts/smoke.py scripts/test-aircake.py scripts/xwd2png.py)

fail=0
step() { printf '\n== %s ==\n' "$*"; }

step "[1/4] shellcheck"
shellcheck --version | sed -n '2p'
# One call for all files: shellcheck reports every file, and its exit code is
# non-zero when any of them has a finding, whatever the severity.
if shellcheck -f gcc "${SHELL_FILES[@]}"; then
    echo "  clean: ${#SHELL_FILES[@]} files"
else
    echo "  shellcheck found problems (above)" >&2
    fail=1
fi

step "[2/4] syntax: bash -n, and sh -n for the POSIX one"
for f in "${SHELL_FILES[@]}"; do
    if bash -n "$f"; then
        echo "  bash -n $f: ok"
    else
        echo "  bash -n $f: FAILED" >&2
        fail=1
    fi
done
# flarium is POSIX sh and runs on hosts without bash; keep that promise checked.
if sh -n flarium; then
    echo "  sh -n flarium: ok"
else
    echo "  sh -n flarium: FAILED" >&2
    fail=1
fi

step "[3/4] python3 -m py_compile"
for f in "${PY_FILES[@]}"; do
    if python3 -m py_compile "$f"; then
        echo "  py_compile $f: ok"
    else
        echo "  py_compile $f: FAILED" >&2
        fail=1
    fi
done

step "[4/4] sources.lock format"
# The pins are checked as data, never fetched: a hash that is wrong here is
# reported, not downloaded. scripts/fetch-sources.sh still checks at build time
# that the pin matches the file it downloads.
python3 - <<'PY' || fail=1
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

echo
if [ "$fail" -ne 0 ]; then
    echo "== checks failed ==" >&2
    exit 1
fi
echo "== all checks passed =="
