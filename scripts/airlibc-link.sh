#!/usr/bin/env bash
# Link a Rust program against AirLibc instead of glibc or musl.
set -euo pipefail

AIRLIBC_DIR="${AIRLIBC_DIR:?set AIRLIBC_DIR to the AirLibc checkout}"
LIB="$AIRLIBC_DIR/out/libairlibc.a"
CRT="$AIRLIBC_DIR/out/crt1.o"
if [ ! -f "$LIB" ] || [ ! -f "$CRT" ]; then
    echo "airlibc-link: missing $LIB or $CRT" >&2
    exit 1
fi

# Cargo build scripts run on the build host, not in the target image.
out=""
prev=""
for a in "$@"; do
    [ "$prev" = "-o" ] && out="$a"
    prev="$a"
done
case "$out" in
    */build/*|*build-script*|*/build_script*)
        exec gcc "$@"
        ;;
esac

args=()
for a in "$@"; do
    case "$a" in
        -lc|-lgcc_s|-lgcc|-lm|-ldl|-lpthread|-lrt|-lutil|-l:libgcc_s.so.1|-static-pie)
            ;;
        *)
            args+=("$a")
            ;;
    esac
done

exec gcc -nostdlib -static -no-pie -Wl,--allow-multiple-definition \
    "${args[@]}" "$CRT" -Wl,--start-group "$LIB" -Wl,--end-group
