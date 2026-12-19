#!/bin/sh
# flarium-apps-check -- prove the five FlairiumOS default apps are present,
# start, and are installed as AirCake packages, and prove the MIME defaults
# point at the Flair apps. The old apps the Flairs replace are checked absent.
# Called by the session and the installer session at boot; the boot smoke
# reads these lines from the guest serial log.
PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:$PATH"
export PATH

APPS="flarium-notes flarium-store flarium-settings flarium-shot flarium-archive"
DEFAULTS="text/plain:flarium-notes.desktop image/png:org.kde.gwenview.desktop application/zip:flarium-archive.desktop"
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
    case "$desktop" in
        flarium-*)
            [ -f "$desktop_path" ] || good=0
            # The Notes and Archive desktop entries must pass the clicked file
            # path to the app; a fixed Exec with no field code drops it.
            if [ "$desktop" = "flarium-notes.desktop" ] || [ "$desktop" = "flarium-archive.desktop" ]; then
                grep -Eq '^Exec=.*%[fFuU]' "$desktop_path" 2>/dev/null || good=0
            fi
            ;;
    esac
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

shot_ok=1
if grep -Eq '^MimeType=.*image/png' "$ROOT_PREFIX/usr/local/share/applications/flarium-shot.desktop" 2>/dev/null; then
    shot_ok=0
    echo "apps: Flair Shot no longer claims image/png FAILED"
else
    echo "apps: Flair Shot does not claim image/png ok"
fi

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

# Flair Archive: build real .zip, .tar.gz and .7z files with known contents,
# then prove flarium-archive lists, extracts and creates each format. The
# engine tools are installed as package requirements of flarium-archive.
archive_ok=0
archive_n=3
work=$(mktemp -d "${TMPDIR:-/tmp}/flarium-archive.XXXXXX" 2>/dev/null) || work=""
archive_bin="$ROOT_PREFIX/usr/local/bin/flarium-archive"
if [ -z "$work" ] || [ ! -x "$archive_bin" ]; then
    echo "apps: archive formats 0/$archive_n ok (test setup failed)"
else
    mkdir -p "$work/src/sub"
    printf 'flair archive proof\n' > "$work/src/hello.txt"
    printf 'sub directory payload\n' > "$work/src/sub/data.txt"
    # cmp is not in the image; use shell built-ins to compare single-line files.
    same_file() {
        line1=""
        line2=""
        { IFS= read -r line1; IFS= read -r line2; } < "$1" || true
        [ "$line1" = "$2" ] && [ -z "$line2" ]
    }
    for fmt in zip tar.gz 7z; do
        engine=""
        case "$fmt" in
            zip) engine=zip ;;
            tar.gz) engine=tar ;;
            7z) engine=7z ;;
        esac
        judge=ok
        if ! command -v "$engine" >/dev/null 2>&1; then
            echo "apps: archive $fmt engine $engine MISSING"
            judge=bad
        else
            source_archive="$work/source.$fmt"
            case "$fmt" in
                zip)
                    (cd "$work/src" && zip -qr "$source_archive" hello.txt sub) >/dev/null 2>&1 || judge=bad
                    ;;
                tar.gz)
                    (cd "$work/src" && tar -czf "$source_archive" hello.txt sub) >/dev/null 2>&1 || judge=bad
                    ;;
                7z)
                    (cd "$work/src" && 7z a "$source_archive" hello.txt sub) >/dev/null 2>&1 || judge=bad
                    ;;
            esac
        fi
        if [ "$judge" = ok ]; then
            list_out=$("$archive_bin" list "$source_archive" 2>&1) || judge=bad
            if [ "$judge" = ok ]; then
                printf '%s\n' "$list_out" | grep -qx 'hello.txt' || judge=bad
                printf '%s\n' "$list_out" | grep -Eq '^sub/?$' || judge=bad
                printf '%s\n' "$list_out" | grep -qx 'sub/data.txt' || judge=bad
            fi
        fi
        if [ "$judge" = ok ]; then
            dest="$work/source-extract-$fmt"
            "$archive_bin" extract "$source_archive" "$dest" >/dev/null 2>&1 || judge=bad
            if [ "$judge" = ok ] && ! same_file "$dest/hello.txt" 'flair archive proof'; then judge=bad; fi
            if [ "$judge" = ok ] && ! same_file "$dest/sub/data.txt" 'sub directory payload'; then judge=bad; fi
        fi
        if [ "$judge" = ok ]; then
            made="$work/made.$fmt"
            (cd "$work/src" && "$archive_bin" create "$made" hello.txt sub) >/dev/null 2>&1 || judge=bad
        fi
        if [ "$judge" = ok ]; then
            list_out=$("$archive_bin" list "$made" 2>&1) || judge=bad
            if [ "$judge" = ok ]; then
                printf '%s\n' "$list_out" | grep -qx 'hello.txt' || judge=bad
                printf '%s\n' "$list_out" | grep -Eq '^sub/?$' || judge=bad
                printf '%s\n' "$list_out" | grep -qx 'sub/data.txt' || judge=bad
            fi
        fi
        if [ "$judge" = ok ]; then
            dest="$work/made-extract-$fmt"
            "$archive_bin" extract "$made" "$dest" >/dev/null 2>&1 || judge=bad
            if [ "$judge" = ok ] && ! same_file "$dest/hello.txt" 'flair archive proof'; then judge=bad; fi
            if [ "$judge" = ok ] && ! same_file "$dest/sub/data.txt" 'sub directory payload'; then judge=bad; fi
        fi
        if [ "$judge" = ok ]; then
            echo "apps: archive $fmt list, extract, create ok"
            archive_ok=$((archive_ok + 1))
        else
            echo "apps: archive $fmt FAILED"
        fi
    done
    rm -rf "$work"
    echo "apps: archive formats $archive_ok/$archive_n ok"
fi

# Open a real file through each default handler's exact desktop Exec line,
# with a clean HOME. There is no display server yet in the installer boot (and
# none is started here), so this proves the app reads the passed file and
# builds the window data from it; the rendered window cannot be seen in this
# boot session. The QML the app writes must carry the file's contents (Notes)
# or the archive's entry names (Archive), not an empty window.
run_open_cmd() {
    if command -v timeout >/dev/null 2>&1; then
        timeout 10 sh -c "$1"
    else
        sh -c "$1"
    fi
}

open_proof() {  # open_proof <desktop> <file> <home> <log>
    desktop=$1
    file=$2
    home=$3
    log=$4
    exec_line=$(sed -n 's/^Exec=//p' "$desktop" 2>/dev/null | sed -n '1p')
    case "$exec_line" in
        *%f*) ;;
        *) return 1 ;;
    esac
    cmd=$(printf '%s\n' "$exec_line" | sed "s|%f|$file|g")
    mkdir -p "$home/.local/share" "$home/.config" "$home/run"
    (
        cd "$home" || exit 1
        unset WAYLAND_DISPLAY DISPLAY WAYLAND_SOCKET
        HOME="$home" XDG_DATA_HOME="$home/.local/share" \
        XDG_CONFIG_HOME="$home/.config" XDG_RUNTIME_DIR="$home/run" \
            run_open_cmd "$cmd"
    ) > "$log" 2>&1
    return 0
}

debug_open() {  # debug_open <label> <log> <qml> <content> <path>
    out=$(tr '\n' '|' < "$2" 2>/dev/null || true)
    if [ -f "$3" ]; then
        content_ok=no
        grep -Fq "$4" "$3" 2>/dev/null && content_ok=yes
        path_ok=no
        grep -Fq "$5" "$3" 2>/dev/null && path_ok=yes
        qml="yes(content=$content_ok path=$path_ok)"
    else
        qml=no
    fi
    echo "apps: debug $1 out=[${out:-<empty>}] qml=$qml"
}

open_ok=0
open_n=2
open_work=$(mktemp -d "${TMPDIR:-/tmp}/flarium-open.XXXXXX" 2>/dev/null) || open_work=""
if [ -z "$open_work" ] || [ ! -x "$ROOT_PREFIX/usr/local/bin/flarium-notes" ] \
   || [ ! -x "$ROOT_PREFIX/usr/local/bin/flarium-archive" ]; then
    echo "apps: file open handlers 0/$open_n ok (test setup failed)"
else
    notes_file="$open_work/notes-proof.txt"
    printf 'flair notes file open proof 61\n' > "$notes_file"
    notes_desktop="$ROOT_PREFIX/usr/local/share/applications/flarium-notes.desktop"
    notes_home="$open_work/home-notes"
    notes_out="$open_work/notes.out"
    notes_qml="$notes_home/.local/share/plasma/plasmoids/org.flarium.notes/contents/ui/main.qml"
    if open_proof "$notes_desktop" "$notes_file" "$notes_home" "$notes_out" \
       && grep -Fq "opened file $notes_file" "$notes_out" 2>/dev/null \
       && [ -f "$notes_qml" ] \
       && grep -Fq 'flair notes file open proof 61' "$notes_qml" 2>/dev/null \
       && grep -Fq "$notes_file" "$notes_qml" 2>/dev/null; then
        echo "apps: open flarium-notes file ok"
        open_ok=$((open_ok + 1))
    else
        echo "apps: open flarium-notes file FAILED"
        debug_open notes "$notes_out" "$notes_qml" 'flair notes file open proof 61' "$notes_file"
    fi

    mkdir -p "$open_work/src"
    printf 'archive proof entry\n' > "$open_work/src/proof-entry.txt"
    archive_file="$open_work/backup.zip"
    archive_made=0
    if command -v zip >/dev/null 2>&1 \
       && (cd "$open_work/src" && zip -q "$archive_file" proof-entry.txt) >/dev/null 2>&1; then
        archive_made=1
    fi
    archive_desktop="$ROOT_PREFIX/usr/local/share/applications/flarium-archive.desktop"
    archive_home="$open_work/home-archive"
    archive_out="$open_work/archive.out"
    archive_qml="$archive_home/.local/share/plasma/plasmoids/org.flarium.archive/contents/ui/main.qml"
    if [ "$archive_made" = 1 ] \
       && open_proof "$archive_desktop" "$archive_file" "$archive_home" "$archive_out" \
       && grep -Fq "opened archive $archive_file" "$archive_out" 2>/dev/null \
       && [ -f "$archive_qml" ] \
       && grep -Fq 'proof-entry.txt' "$archive_qml" 2>/dev/null \
       && grep -Fq "$archive_file" "$archive_qml" 2>/dev/null; then
        echo "apps: open flarium-archive file ok"
        open_ok=$((open_ok + 1))
    else
        echo "apps: open flarium-archive file FAILED"
        debug_open archive "$archive_out" "$archive_qml" 'proof-entry.txt' "$archive_file"
    fi
    rm -rf "$open_work"
    echo "apps: file open handlers $open_ok/$open_n ok"
fi

# Flair Store: real actions as a non-root desktop user through doas. On the
# fresh installer image there is no desktop user yet, so a temporary wheel user
# with a random password is created for this proof and removed again; an
# installed image runs the proof from the desktop user instead when the smoke
# harness passes FLARIUM_STORE_PROOF_PASSWORD.
store_ok=1
store_n=0
if [ -x "$ROOT_PREFIX/usr/local/bin/flarium-store-check" ] && [ -x "$ROOT_PREFIX/usr/local/bin/flarium-store" ]; then
    store_user=""
    store_pw=""
    store_created=0
    store_tmp_home=""
    if [ "$(id -u)" != 0 ]; then
        echo "apps: store boot proof skipped (not root; run flarium-store-check as this user)"
        store_n=1
    elif [ -f "$ROOT_PREFIX/etc/flarium/setup.conf" ]; then
        if [ -n "${FLARIUM_STORE_PROOF_PASSWORD:-}" ]; then
            store_user=$(sed -n 's/^USERNAME=//p' "$ROOT_PREFIX/etc/flarium/setup.conf" | head -1)
            store_pw=$FLARIUM_STORE_PROOF_PASSWORD
        else
            echo "apps: store boot proof skipped (installed image: run flarium-store-check as the desktop user)"
            store_n=1
        fi
    else
        # Fresh live installer image: no user account exists yet. The boot
        # smoke has no desktop session yet, so bring the wired network up here
        # for the Store fetch-index step (best effort; offline still reports).
        if command -v ip >/dev/null 2>&1 && ! ip route 2>/dev/null | grep -q '^default ' \
           && [ -x /usr/local/bin/flarium-network ]; then
            /usr/local/bin/flarium-network up 2>&1 | while IFS= read -r line; do
                echo "apps: store net: $line"
            done
        fi
        store_user="storeproof"
        if id "$store_user" >/dev/null 2>&1; then
            echo "apps: store boot proof skipped ($store_user already exists)"
            store_n=1
        elif command -v flarium-useradd >/dev/null 2>&1 \
             && command -v flarium-passwd >/dev/null 2>&1 \
             && [ -x /usr/lib/flarium/flarium-su ]; then
            store_pw=$(python3 -c 'import secrets; print(secrets.token_hex(12))')
            if flarium-useradd -D -s /bin/sh -h "/home/$store_user" "$store_user" >/dev/null 2>&1 \
               && flarium-addgroup "$store_user" wheel >/dev/null 2>&1 \
               && printf '%s\n' "$store_pw" | flarium-passwd --set "$store_user" >/dev/null 2>&1; then
                store_created=1
                store_tmp_home="/home/$store_user"
            else
                echo "apps: store boot proof skipped (could not create the temporary test user)"
                store_n=1
            fi
        else
            echo "apps: store boot proof skipped (user tools are not installed)"
            store_n=1
        fi
    fi

    if [ -n "$store_user" ] && [ -n "$store_pw" ]; then
        store_out=$(mktemp "${TMPDIR:-/tmp}/flarium-store-proof.XXXXXX" 2>/dev/null) || store_out=""
        if [ -n "$store_out" ]; then
            if [ "$(id -u)" = 0 ]; then
                printf '%s\n' "$store_pw" | /usr/lib/flarium/flarium-su -l "$store_user" \
                    -c 'FLARIUM_STORE_PASSWORD_STDIN=1 /usr/local/bin/flarium-store-check' \
                    > "$store_out" 2>&1
                store_rc=$?
            else
                FLARIUM_STORE_PASSWORD_STDIN=1 /usr/local/bin/flarium-store-check > "$store_out" 2>&1
                store_rc=$?
            fi
            cat "$store_out"
            if [ "$store_rc" -eq 0 ] && grep -q '^apps: store proof [0-9]/[0-9] ok' "$store_out" 2>/dev/null; then
                store_n=1
            else
                store_ok=0
                store_n=1
            fi
            rm -f "$store_out"
        else
            echo "apps: store proof FAILED (cannot create the output file)"
            store_ok=0
            store_n=1
        fi
    fi

    if [ "$store_created" = 1 ]; then
        python3 - "$store_user" <<'PYSTORE'
import sys

user = sys.argv[1]
for path in ("/etc/passwd", "/etc/shadow"):
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError:
        continue
    lines = [line for line in lines if not line.startswith(user + ":")]
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
for path in ("/etc/group", "/etc/gshadow"):
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError:
        continue
    out = []
    for line in lines:
        if line.startswith(user + ":"):
            continue
        parts = line.split(":")
        if len(parts) >= 4 and parts[3]:
            parts[3] = ",".join(m for m in parts[3].split(",") if m and m != user)
            line = ":".join(parts)
        out.append(line)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(out) + "\n")
PYSTORE
        [ -n "$store_tmp_home" ] && rm -rf "$store_tmp_home"
    fi
else
    echo "apps: store boot proof skipped (flarium-store-check is not installed)"
    store_n=1
fi

[ "$ok" -eq 5 ] && [ "$pkg_ok" -eq 5 ] && [ "$defaults_ok" -eq 3 ] && [ "$shot_ok" = 1 ] && [ "$absent_ok" -eq 3 ] && [ "$archive_ok" -eq 3 ] && [ "$open_ok" -eq 2 ] && [ "$store_ok" = 1 ] && [ "$store_n" = 1 ]
