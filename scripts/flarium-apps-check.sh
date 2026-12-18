#!/bin/sh
# flarium-apps-check -- prove the five FlairiumOS default apps are present,
# start, and are installed as AirCake packages, and prove the MIME defaults
# point at the Flair apps. The old apps the Flairs replace are checked absent.
# Called by the session and the installer session at boot; the boot smoke
# reads these lines from the guest serial log.
PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:$PATH"
export PATH

APPS="flarium-notes flarium-store flarium-settings flarium-shot flarium-archive"
DEFAULTS="text/plain:flarium-notes.desktop image/png:flarium-shot.desktop application/zip:flarium-archive.desktop"
OLD_APPS="kate ark spectacle"
ROOT_PREFIX=${AIRCAKE_ROOT:-}

ok=0
n=0
for app in $APPS; do
    n=$((n + 1))
    bin="$ROOT_PREFIX/usr/local/bin/$app"
    if [ ! -x "$bin" ]; then
        echo "apps: $app MISSING ($bin)"
        continue
    fi
    ver=$("$bin" --version 2>/dev/null)
    rc=$?
    if [ "$rc" -eq 0 ] && [ -n "$ver" ]; then
        echo "apps: $app ${ver##* } ok"
        ok=$((ok + 1))
    else
        echo "apps: $app FAILED (exit $rc)"
    fi
done
echo "apps: $ok/$n present and start"

# The five apps must be installed AirCake packages recorded in the package db
# with a source under the local index (127.0.0.1), so Flair Store shows them.
installed=$(aircake installed 2>/dev/null)
pkg_ok=0
n=0
for app in $APPS; do
    n=$((n + 1))
    ver=$(printf '%s\n' "$installed" | awk -v n="$app" '$1 == n { print $2; exit }')
    src=""
    if [ -r "$ROOT_PREFIX/var/lib/aircake/db.json" ]; then
        src=$(python3 - "$ROOT_PREFIX/var/lib/aircake/db.json" "$app" <<'PY' 2>/dev/null
import json
import sys

try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        db = json.load(handle)
    packages = db.get("packages", db) if isinstance(db, dict) else {}
    rec = packages.get(sys.argv[2], {}) if isinstance(packages, dict) else {}
    print(rec.get("source", ""))
except Exception:
    pass
PY
)
    fi
    case "$src" in
        *127.0.0.1*) from_local=1 ;;
        *) from_local=0 ;;
    esac
    if [ -n "$ver" ] && [ "$from_local" = 1 ]; then
        echo "apps: package $app $ver installed from local index ok"
        pkg_ok=$((pkg_ok + 1))
    else
        echo "apps: package $app ${ver:-MISSING} installed from local index FAILED (source=${src:-none})"
    fi
done
echo "apps: aircake $pkg_ok/$n installed packages"

# Default handlers: system-wide /etc/xdg/mimeapps.list and the skel copy new
# users get. A user's own ~/.config/mimeapps.list is never rewritten.
defaults_ok=0
n=0
for pair in $DEFAULTS; do
    n=$((n + 1))
    mime=${pair%%:*}
    desktop=${pair#*:}
    desktop_path="$ROOT_PREFIX/usr/local/share/applications/$desktop"
    good=1
    [ -f "$desktop_path" ] || good=0
    for f in "$ROOT_PREFIX/etc/xdg/mimeapps.list" "$ROOT_PREFIX/etc/skel/.config/mimeapps.list"; do
        [ -f "$f" ] || { good=0; continue; }
        grep -Eq "^${mime}=${desktop}(;|$)" "$f" || good=0
    done
    if [ "$good" = 1 ]; then
        echo "apps: default $mime $desktop ok"
        defaults_ok=$((defaults_ok + 1))
    else
        echo "apps: default $mime $desktop FAILED"
    fi
done
echo "apps: defaults $defaults_ok/$n set"

# The apps the Flairs replace must not be shipped in the image.
absent_ok=0
n=0
for old in $OLD_APPS; do
    n=$((n + 1))
    found=""
    for p in "$ROOT_PREFIX/usr/bin/$old" "$ROOT_PREFIX/usr/local/bin/$old"; do
        [ -e "$p" ] && found=$p
    done
    if [ -z "$found" ] && command -v "$old" >/dev/null 2>&1; then
        found=$(command -v "$old")
    fi
    if [ -z "$found" ]; then
        echo "apps: absent $old ok"
        absent_ok=$((absent_ok + 1))
    else
        echo "apps: absent $old FAILED (still installed at $found)"
    fi
done
echo "apps: old apps $absent_ok/$n absent"

[ "$ok" -eq 5 ] && [ "$pkg_ok" -eq 5 ] && [ "$defaults_ok" -eq 3 ] && [ "$absent_ok" -eq 3 ]
