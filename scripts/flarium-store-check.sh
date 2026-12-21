#!/bin/sh
# flarium-store-check -- prove Flair Store works as a non-root desktop user.
#
# Runs real Store actions through the same elevation path the window uses:
# doas (wheel, real password check) -> flarium-store --privileged -> aircake.
# It refuses a wrong password, refreshes the index cache, installs the real
# `hello` package (aircake installed gains it and /usr/local/bin/hello is on
# disk), removes it again (both are gone), and, when plasmawindowed and a
# display are available, opens the real window, asks it to install a package
# that does not exist, and checks that the error text is shown while the
# window stays open. With FLARIUM_STORE_REQUIRE_WINDOW=1 (the Full profile
# boot smoke sets it), a missing display or plasmawindowed is a plain failure,
# not a skip.
#
# Password input: --password-file FILE, --password PASSWORD,
# FLARIUM_STORE_PASSWORD_FILE, or FLARIUM_STORE_PASSWORD_STDIN=1 (one line on
# stdin). The password is copied to a private temporary file for the Store
# process and removed on exit; it is never printed.
set -u

PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:${PATH:-}"

STORE_BIN="${FLARIUM_STORE_BIN:-/usr/local/bin/flarium-store}"
AIRCAKE_BIN="${FLARIUM_AIRCAKE_BIN:-aircake}"
AIRCAKE_DIR="${FLARIUM_AIRCAKE_DIR:-/var/lib/aircake}"
TEST_PKG="${FLARIUM_STORE_PROOF_PACKAGE:-hello}"
TEST_FILE="/usr/local/bin/hello"

say() {
    printf '%s\n' "$*"
    if [ -n "${FLARIUM_STORE_PROOF_SERIAL:-}" ]; then
        printf '%s\n' "$*" >> /dev/ttyS0 2>/dev/null || true
    fi
}

if [ "$(id -u)" = 0 ]; then
    say "apps: store FAILED (run flarium-store-check as a non-root desktop user)"
    exit 2
fi
if [ ! -x "$STORE_BIN" ]; then
    say "apps: store FAILED ($STORE_BIN is missing)"
    exit 1
fi
if ! command -v "$AIRCAKE_BIN" >/dev/null 2>&1; then
    say "apps: store FAILED ($AIRCAKE_BIN is missing)"
    exit 1
fi

PW_VALUE=""
PW_FILE_ARG=""
PW_STDIN=0
[ "${FLARIUM_STORE_PASSWORD_STDIN:-0}" = 1 ] && PW_STDIN=1
while [ $# -gt 0 ]; do
    case "$1" in
        --password-file)
            [ $# -ge 2 ] || { say "apps: store FAILED (--password-file needs a file)"; exit 2; }
            PW_FILE_ARG=$2; shift 2 ;;
        --password)
            [ $# -ge 2 ] || { say "apps: store FAILED (--password needs a value)"; exit 2; }
            PW_VALUE=$2; shift 2 ;;
        --password-stdin)
            PW_STDIN=1; shift ;;
        *)
            say "apps: store FAILED (unknown argument: $1)"; exit 2 ;;
    esac
done

WORK=$(mktemp -d "${TMPDIR:-/tmp}/flarium-store-check.XXXXXX" 2>/dev/null) || {
    say "apps: store FAILED (cannot create a temporary directory)"
    exit 1
}
chmod 700 "$WORK"
WPID=""
cleanup() {
    if [ -n "$WPID" ]; then
        children=$(cat "/proc/$WPID/task/$WPID/children" 2>/dev/null || true)
        kill "$WPID" 2>/dev/null || true
        # shellcheck disable=SC2086  # child pid list, split on purpose
        if [ -n "$children" ]; then
            kill $children 2>/dev/null || true
        fi
        wait "$WPID" 2>/dev/null || true
        WPID=""
    fi
    if [ -n "$WORK" ]; then
        rm -rf "$WORK"
        WORK=""
    fi
}
trap 'cleanup' EXIT INT TERM

local_only=0
[ "${FLARIUM_STORE_CHECK_LOCAL_ONLY:-0}" = 1 ] && local_only=1
ok_count=0
total=0
window_skipped=0
PW="$WORK/password"
PW_WRONG="$WORK/wrong-password"
if [ "$local_only" = 0 ]; then
    umask 077
    if [ -n "$PW_FILE_ARG" ]; then
        if ! cp "$PW_FILE_ARG" "$PW" 2>/dev/null; then
            say "apps: store FAILED (cannot read password file $PW_FILE_ARG)"
            exit 1
        fi
    elif [ -n "$PW_VALUE" ]; then
        printf '%s\n' "$PW_VALUE" > "$PW"
    elif [ -n "${FLARIUM_STORE_PASSWORD_FILE:-}" ]; then
        if ! cp "$FLARIUM_STORE_PASSWORD_FILE" "$PW" 2>/dev/null; then
            say "apps: store FAILED (cannot read FLARIUM_STORE_PASSWORD_FILE)"
            exit 1
        fi
    elif [ "$PW_STDIN" = 1 ]; then
        IFS= read -r pw_line || true
        if [ -n "$pw_line" ]; then
            printf '%s\n' "$pw_line" > "$PW"
        else
            say "apps: store FAILED (no password on stdin)"
            exit 2
        fi
    else
        say "apps: store FAILED (no password supplied; use --password-file or --password-stdin)"
        exit 2
    fi
    chmod 600 "$PW"
    umask 022
    [ -s "$PW" ] || { say "apps: store FAILED (password is empty)"; exit 2; }
    export FLARIUM_STORE_PASSWORD_FILE="$PW"

    printf 'not-the-flairium-password-62\n' > "$PW_WRONG"
    chmod 600 "$PW_WRONG"
fi

installed_has() {  # installed_has <package>
    "$AIRCAKE_BIN" installed 2>/dev/null | awk -v p="$1" '$1 == p { found = 1 } END { exit(found ? 0 : 1) }'
}

# Scratch-root checks: real AirCake fixture installed under AIRCAKE_ROOT.
# They need no root and no doas, so they run in the boot proof and in CI-like
# local checks. Details and the install plan are read-only.
scratch_root="$WORK/aircake-scratch"
scratch_airp="$WORK/hellodemo-1.4.2.airp"
mkdir -p "$scratch_root/etc/aircake/trusted-keys"
python3 - "$scratch_airp" <<'PY'
import hashlib, json, sys, zipfile
from pathlib import Path
path = Path(sys.argv[1])
files = {
    "bin/hellodemo": b"#!/bin/sh\necho hellodemo\n",
    "share/doc/hellodemo/readme.txt": b"hello demo fixture\n",
}
meta = {"format": 2, "name": "hellodemo", "version": "1.4.2", "release": 1,
        "arch": ["any"], "license": "MIT", "description": "hello demo fixture",
        "requires": {}, "conflicts": [], "provides": []}
h = hashlib.sha256()
for rel in sorted(files):
    h.update(rel.encode()); h.update(b"\0"); h.update(files[rel])
meta["sha256"] = h.hexdigest()
with zipfile.ZipFile(path, "w") as zf:
    zf.writestr("package.json", json.dumps(meta, indent=2) + "\n")
    for rel, data in files.items():
        info = zipfile.ZipInfo("files/" + rel)
        info.external_attr = 0o755 << 16
        zf.writestr(info, data)
PY

run_scratch_aircake() {
    AIRCAKE_ROOT="$scratch_root" AIRCAKE_CONF="$scratch_root/etc/aircake.conf" \
        AIRCAKE_INDEX="github:OpenFiddles/Flairium-KDE@main" \
        "$AIRCAKE_BIN" "$@"
}

run_scratch_store() {
    AIRCAKE_ROOT="$scratch_root" AIRCAKE_CONF="$scratch_root/etc/aircake.conf" \
        AIRCAKE_INDEX="github:OpenFiddles/Flairium-KDE@main" \
        FLARIUM_AIRCAKE_DIR="$scratch_root/var/lib/aircake" \
        FLARIUM_AIRCAKE_BIN="$AIRCAKE_BIN" \
        "$STORE_BIN" "$@"
}

# 1. Install the real fixture into the scratch root through AIRCAKE_ROOT.
run_scratch_aircake init >/dev/null 2>&1
run_scratch_aircake install "$scratch_airp" >/dev/null 2>&1
# Give the scratch root a real trusted key and a valid cache header so AirCake
# can read the fixture entries offline. The installed fixture is described from
# its real db record and installed commands; the other entry is not installed.
run_scratch_aircake keygen --secret "$WORK/fixture.key" --public "$WORK/fixture.pub" >/dev/null 2>&1
if [ -f "$WORK/fixture.pub" ]; then
    cp "$WORK/fixture.pub" "$scratch_root/etc/aircake/trusted-keys/fixture.pub"
    python3 - "$scratch_root" "$WORK/fixture.pub" "$scratch_airp" <<'PY'
import base64, json, sys, time
from pathlib import Path
root = Path(sys.argv[1])
pub = Path(sys.argv[2]).read_text().splitlines()
airp = sys.argv[3]
encoded = next(line.strip() for line in pub if line.strip() and not line.startswith("untrusted comment:"))
raw = base64.b64decode(encoded)
kid = f"{int.from_bytes(raw[2:10], 'little'):016X}"
spec = "github:OpenFiddles/Flairium-KDE@main"

def entry(name, version, license_name, description, source):
    return {
        "format": 2, "name": name, "version": version, "release": 1,
        "arch": ["any"], "license": license_name, "maintainer": "",
        "homepage": "", "description": description, "icon": "",
        "requires": {}, "conflicts": [], "provides": [], "kind": "app",
        "scope": "local", "hardware": {}, "source": source,
        "url": f"http://127.0.0.1:1/{name}-{version}.airp",
        "sha256": "0" * 64,
    }

cache = {
    "fetched_at": time.time(),
    "specs": [["main", spec]],
    "trust": [["main", spec, [kid]]],
    "packages": {
        "hellodemo": entry("hellodemo", "1.4.2", "MIT", "hello demo fixture", f"airp:{airp}"),
        "otherdemo": entry("otherdemo", "2.1.0", "Apache-2.0", "not installed fixture",
                             "airp:/nowhere/otherdemo-2.1.0.airp"),
    },
}
(root / "var/lib/aircake/index-cache.json").write_text(json.dumps(cache))
PY
fi

# 1. flarium-store info --json must show the fixture's real version, size,
#    license, source and files from the scratch root.
total=$((total + 1))
scratch_size=$(run_scratch_aircake size hellodemo --json 2>/dev/null)
info_installed=$(run_scratch_store info hellodemo --json 2>"$WORK/info-installed.err")
info_installed_rc=$?
if [ "$info_installed_rc" -eq 0 ] && python3 - "$info_installed" "$scratch_size" <<'PY'
import json, os, sys
info = json.loads(sys.argv[1])
size = json.loads(sys.argv[2])
assert info["name"] == "hellodemo", info
assert info["version"] == "1.4.2", info
assert info["license"] == "MIT", info
assert info["description"] == "hello demo fixture", info
assert info["installed"] is True, info
assert isinstance(info["installedSize"], int) and info["installedSize"] == size["bytes"], info
assert isinstance(info["files"], list) and len(info["files"]) == 2, info
assert any(p.endswith("/usr/local/bin/hellodemo") and os.path.exists(p) for p in info["files"]), info
assert info["source"], info
PY
then
    say "apps: store info installed ok (scratch root: version, size, license, source and files are real)"
    ok_count=$((ok_count + 1))
else
    say "apps: store info installed FAILED (rc=$info_installed_rc: $(tr '\n' ' ' < "$WORK/info-installed.err" 2>/dev/null))"
fi

# 2. A package in the trusted index cache that is not installed shows false.
total=$((total + 1))
info_missing=$(run_scratch_store info otherdemo --json 2>"$WORK/info-missing.err")
info_missing_rc=$?
if [ "$info_missing_rc" -eq 0 ] && python3 - "$info_missing" <<'PY'
import json, sys
info = json.loads(sys.argv[1])
assert info["name"] == "otherdemo", info
assert info["version"] == "2.1.0", info
assert info["installed"] is False, info
assert info["license"] == "Apache-2.0", info
PY
then
    say "apps: store info not-installed ok (installed: false, real index fields)"
    ok_count=$((ok_count + 1))
else
    say "apps: store info not-installed FAILED (rc=$info_missing_rc: $(tr '\n' ' ' < "$WORK/info-missing.err" 2>/dev/null))"
fi

# 3. An unknown package exits non-zero with a clear message.
total=$((total + 1))
unknown_err=$(run_scratch_store info no-such-package-xyz --json 2>&1)
unknown_rc=$?
if [ "$unknown_rc" -ne 0 ] && printf '%s\n' "$unknown_err" | grep -qi 'no-such-package-xyz' \
   && printf '%s\n' "$unknown_err" | grep -qi 'not found'; then
    say "apps: store info unknown package ok (exit $unknown_rc with a clear message)"
    ok_count=$((ok_count + 1))
else
    say "apps: store info unknown package FAILED (rc=$unknown_rc: $(printf '%s' "$unknown_err" | tr '\n' ' '))"
fi

# 4. The dry-run plan JSON passes through unchanged (AirCake's free space
#    number can move between two reads; every other byte of the plan matches).
total=$((total + 1))
run_scratch_aircake install "$scratch_airp" --dry-run --json > "$WORK/plan-expected.json" 2>/dev/null
run_scratch_store plan "$scratch_airp" --json > "$WORK/plan-got.json" 2>"$WORK/plan.err"
plan_rc=$?
if [ "$plan_rc" -eq 0 ] && python3 - "$WORK/plan-expected.json" "$WORK/plan-got.json" <<'PY'
import json, sys
expected = json.load(open(sys.argv[1]))
got = json.load(open(sys.argv[2]))
assert list(expected.keys()) == list(got.keys()), (expected.keys(), got.keys())
e2 = {k: v for k, v in expected.items() if k != "free_space"}
g2 = {k: v for k, v in got.items() if k != "free_space"}
assert e2 == g2, (e2, g2)
assert list(expected["free_space"].keys()) == list(got["free_space"].keys())
assert all(isinstance(v, int) and v >= 0 for v in got["free_space"].values())
raw = open(sys.argv[2]).read()
assert raw.startswith('{\n  "dry_run": true'), raw[:40]
PY
then
    say "apps: store plan passthrough ok (aircake --dry-run --json unchanged)"
    ok_count=$((ok_count + 1))
else
    say "apps: store plan passthrough FAILED (rc=$plan_rc: $(tr '\n' ' ' < "$WORK/plan.err" 2>/dev/null))"
fi

if [ "$local_only" = 0 ]; then
# 1. Real password check: doas must refuse a wrong password.
total=$((total + 1))
wrong_out=$(timeout -k 5 60 env FLARIUM_STORE_PASSWORD_FILE="$PW_WRONG" "$STORE_BIN" update 2>&1)
wrong_rc=$?
if [ "$wrong_rc" -ne 0 ] && [ "$wrong_rc" -ne 124 ] \
   && printf '%s\n' "$wrong_out" | grep -Eiq 'auth|password|permit|denied|incorrect'; then
    say "apps: store password check ok (doas refused the wrong password)"
    ok_count=$((ok_count + 1))
else
    say "apps: store password check FAILED (rc=$wrong_rc: $(printf '%s' "$wrong_out" | tr '\n' ' '))"
fi

# 2. Fetch the index and show the cache exists.
total=$((total + 1))
fetch_out=$(timeout -k 5 240 env FLARIUM_STORE_PASSWORD_FILE="$PW" "$STORE_BIN" update 2>&1)
fetch_rc=$?
cache="$AIRCAKE_DIR/index-cache.json"
if [ "$fetch_rc" -eq 0 ] && [ -s "$cache" ] && printf '%s\n' "$fetch_out" | grep -q 'Index updated'; then
    listed=$("$STORE_BIN" list 2>/dev/null | wc -l | tr -d ' ')
    if [ "${listed:-0}" -gt 5 ]; then
        say "apps: store fetch index ok (cache exists, $listed packages in the shopfront)"
        ok_count=$((ok_count + 1))
    else
        say "apps: store fetch index FAILED (cache exists but only ${listed:-0} packages)"
    fi
else
    say "apps: store fetch index FAILED (rc=$fetch_rc: $(printf '%s' "$fetch_out" | tr '\n' ' '))"
fi

# 3. Install a real package and show aircake installed gained it and the file
#    is on disk.
total=$((total + 1))
if installed_has "$TEST_PKG"; then
    FLARIUM_STORE_PASSWORD_FILE="$PW" "$STORE_BIN" remove "$TEST_PKG" >/dev/null 2>&1 || true
fi
install_out=$(timeout -k 5 240 env FLARIUM_STORE_PASSWORD_FILE="$PW" "$STORE_BIN" install "$TEST_PKG" 2>&1)
install_rc=$?
if [ "$install_rc" -eq 0 ] && installed_has "$TEST_PKG" && [ -x "$TEST_FILE" ]; then
    say "apps: store install $TEST_PKG ok (aircake installed gained it, $TEST_FILE on disk)"
    ok_count=$((ok_count + 1))
else
    say "apps: store install $TEST_PKG FAILED (rc=$install_rc: $(printf '%s' "$install_out" | tr '\n' ' '))"
fi

# 4. Remove it again and show aircake installed and the file are gone.
total=$((total + 1))
remove_out=$(timeout -k 5 240 env FLARIUM_STORE_PASSWORD_FILE="$PW" "$STORE_BIN" remove "$TEST_PKG" 2>&1)
remove_rc=$?
if [ "$remove_rc" -eq 0 ] && ! installed_has "$TEST_PKG" && [ ! -e "$TEST_FILE" ]; then
    say "apps: store remove $TEST_PKG ok (aircake installed no longer lists it, $TEST_FILE gone)"
    ok_count=$((ok_count + 1))
else
    say "apps: store remove $TEST_PKG FAILED (rc=$remove_rc: $(printf '%s' "$remove_out" | tr '\n' ' '))"
fi

# 5. Window proof: open the real Store window through its desktop entry with
#    the boot-proof helper (X11 window listed, autotest installs a package that
#    does not exist, error state is logged, window stays open and is closed
#    again).  The Full host smoke also screendumps this same window and judges
#    the red error banner on the glass.
if command -v plasmawindowed >/dev/null 2>&1 \
   && { [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; } \
   && [ -x /usr/local/bin/flarium-window-proof ]; then
    total=$((total + 2))
    win_log="$WORK/window.log"
    FLARIUM_STORE_PASSWORD="$(cat "$PW")" \
        timeout -k 5 60 /usr/local/bin/flarium-window-proof --store-only \
        > "$win_log" 2>&1
    win_rc=$?
    if [ "$win_rc" -eq 0 ] \
       && grep -F 'apps: window flarium-store error-up' "$win_log" >/dev/null 2>&1 \
       && grep -F 'apps: window flarium-store error-still-open ok' "$win_log" >/dev/null 2>&1; then
        say "apps: store window error ok (real Store window showed the missing-package error and stayed open)"
        ok_count=$((ok_count + 1))
    else
        tail_log=$(tail -n 3 "$win_log" 2>/dev/null | tr '\n' ' ')
        log_size=$(wc -c < "$win_log" 2>/dev/null | tr -d ' ')
        say "apps: store window error FAILED (helper rc=$win_rc log=${log_size:-0}b: $tail_log)"
    fi

    # Details view reachable: open the real window with autotest on the detail
    # action and check the Store logs the loaded details page for a package.
    detail_log="$WORK/window-detail.log"
    FLARIUM_STORE_AUTOTEST=1 \
        FLARIUM_STORE_AUTOTEST_ACTION=detail \
        FLARIUM_STORE_AUTOTEST_PACKAGE="$TEST_PKG" \
        FLARIUM_STORE_AUTOTEST_DELAY_MS=1200 \
        "$STORE_BIN" > "$detail_log" 2>&1 &
    detail_pid=$!
    detail_wait=0
    while [ "$detail_wait" -lt 40 ]; do
        if grep -F 'FLARIUM_STORE_DETAIL' "$detail_log" >/dev/null 2>&1 \
           && grep -F '"detailPage":true' "$detail_log" >/dev/null 2>&1; then
            break
        fi
        sleep 0.5
        detail_wait=$((detail_wait + 1))
    done
    detail_children=$(cat "/proc/$detail_pid/task/$detail_pid/children" 2>/dev/null || true)
    kill "$detail_pid" 2>/dev/null || true
    # shellcheck disable=SC2086  # child pid list, split on purpose
    if [ -n "$detail_children" ]; then kill $detail_children 2>/dev/null || true; fi
    wait "$detail_pid" 2>/dev/null || true
    if grep -F 'FLARIUM_STORE_DETAIL' "$detail_log" >/dev/null 2>&1 \
       && grep -F '"detailPage":true' "$detail_log" >/dev/null 2>&1; then
        say "apps: store window details ok (real Store window opened package details and logged the page)"
        ok_count=$((ok_count + 1))
    else
        tail_log=$(tail -n 3 "$detail_log" 2>/dev/null | tr '\n' ' ')
        say "apps: store window details FAILED ($tail_log)"
    fi
else
    if [ "${FLARIUM_STORE_REQUIRE_WINDOW:-0}" = 1 ]; then
        total=$((total + 2))
        say "apps: store window FAILED (plasmawindowed, a display, or flarium-window-proof is missing in this boot; the Full profile window proof cannot be skipped)"
    else
        window_skipped=1
        say "apps: store window skipped (plasmawindowed or a display is not available in this boot)"
    fi
fi
fi

if [ "$ok_count" = "$total" ]; then
    if [ "$window_skipped" = 1 ]; then
        say "apps: store proof $ok_count/$total ok (window skipped)"
    else
        say "apps: store proof $ok_count/$total ok"
    fi
    if [ -n "${FLARIUM_STORE_PROOF_SERIAL:-}" ]; then
        say "apps: store proof done"
    fi
    exit 0
fi
say "apps: store proof $ok_count/$total FAILED"
# Call cleanup here explicitly as well: the EXIT trap still runs it on every
# earlier exit and signal, and this path makes the cleanup code plainly reachable.
cleanup
exit 1
