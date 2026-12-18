#!/bin/sh
# flarium-apps-check -- prove the five FlairiumOS default apps are present and
# start. Called by the session and the installer session at boot; the boot
# smoke reads these lines from the guest serial log.
APPS="flarium-notes flarium-store flarium-settings flarium-shot flarium-archive"
ok=0
n=0
for app in $APPS; do
    n=$((n + 1))
    bin="/usr/local/bin/$app"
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
[ "$ok" -eq "$n" ]
