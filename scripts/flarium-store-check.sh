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

PW="$WORK/password"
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

PW_WRONG="$WORK/wrong-password"
printf 'not-the-flairium-password-62\n' > "$PW_WRONG"
chmod 600 "$PW_WRONG"

ok_count=0
total=4
window_skipped=0

installed_has() {  # installed_has <package>
    "$AIRCAKE_BIN" installed 2>/dev/null | awk -v p="$1" '$1 == p { found = 1 } END { exit(found ? 0 : 1) }'
}

# 1. Real password check: doas must refuse a wrong password.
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
    total=5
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
else
    if [ "${FLARIUM_STORE_REQUIRE_WINDOW:-0}" = 1 ]; then
        total=5
        say "apps: store window FAILED (plasmawindowed, a display, or flarium-window-proof is missing in this boot; the Full profile window proof cannot be skipped)"
    else
        window_skipped=1
        say "apps: store window skipped (plasmawindowed or a display is not available in this boot)"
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
