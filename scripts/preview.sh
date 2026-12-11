#!/usr/bin/env bash
# Boot Flarium under QEMU and publish its screen over noVNC on one port.
#
#   guest console -> QEMU -vnc 127.0.0.1:5900 -> websockify :3000 -> browser
#
# The VNC socket stays on loopback and requires a password, set through the QEMU
# monitor after start. noVNC then asks for it in its own connect panel, which
# works inside the preview iframe (a browser HTTP auth dialog does not). An
# unauthenticated console on a shareable preview URL is an open root shell.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

PORT="${FLARIUM_PREVIEW_PORT:-3000}"

[ -f .build/target.env ] || ./detect-arch.sh
# shellcheck disable=SC1091
. .build/target.env

QEMU="toolchain/bin/qemu-system-x86_64"
KERNEL="dist/vmlinuz-${FLARIUM_ARCH}"
INITRD="dist/flarium-${FLARIUM_VERSION_ID}-${FLARIUM_ARCH}-initrd.gz"

[ -x "$QEMU" ] || { echo "host toolchain missing: run scripts/setup-host.sh" >&2; exit 1; }
[ -x .venv/bin/websockify ] || { echo "websockify missing: run scripts/setup-host.sh" >&2; exit 1; }
[ -f third_party/novnc/vnc.html ] || { echo "noVNC missing: run scripts/setup-host.sh" >&2; exit 1; }
if [ ! -s "$KERNEL" ] || [ ! -s "$INITRD" ]; then
    ./build.sh
fi

mkdir -p run

stop_pid() {
    local f="$1"
    [ -f "$f" ] || return 0
    local pid
    pid=$(cat "$f" 2>/dev/null || true)
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
        echo "  stopping $(basename "$f" .pid) (pid $pid)"
        kill "$pid" 2>/dev/null || true
        for _ in $(seq 1 20); do
            kill -0 "$pid" 2>/dev/null || break
            sleep 0.1
        done
        kill -9 "$pid" 2>/dev/null || true
    fi
    rm -f "$f"
}

echo "== [1/4] clearing previous run =="
stop_pid run/qemu.pid
stop_pid run/websockify.pid
rm -f run/monitor.sock

echo "== [2/4] starting QEMU =="
KVM_ARGS=()
if [ -r /dev/kvm ]; then KVM_ARGS=(-enable-kvm -cpu "$FLARIUM_QEMU_CPU"); else echo "  no /dev/kvm: TCG (slow)"; fi

: > run/serial.log
nohup "$QEMU" \
    -name flarium \
    -machine "$FLARIUM_QEMU_MACHINE" "${KVM_ARGS[@]}" \
    -m 512 -smp 2 -no-reboot \
    -kernel "$KERNEL" \
    -initrd "$INITRD" \
    -append "console=${FLARIUM_CONSOLE_VIDEO} console=${FLARIUM_CONSOLE_SERIAL} flarium.autotest=0" \
    -vga "$FLARIUM_VGA" \
    -display none \
    -vnc 127.0.0.1:0,password=on \
    -monitor unix:run/monitor.sock,server,nowait \
    -serial "file:run/serial.log" \
    >run/qemu.log 2>&1 &
echo $! > run/qemu.pid

for _ in $(seq 1 60); do
    ss -ltn 2>/dev/null | grep -q '127.0.0.1:5900' && [ -S run/monitor.sock ] && break
    sleep 0.2
done
ss -ltn 2>/dev/null | grep -q '127.0.0.1:5900' \
    || { echo "FATAL: QEMU did not open VNC on 5900" >&2; tail -20 run/qemu.log >&2; exit 1; }
echo "  VNC on 127.0.0.1:5900 (pid $(cat run/qemu.pid))"

echo "== [3/4] setting the console password =="
if [ ! -s run/vnc.pass ]; then
    python3 -c 'import secrets; print(secrets.token_hex(6))' > run/vnc.pass
    chmod 600 run/vnc.pass
fi
PW=$(cat run/vnc.pass)
python3 - "$PW" <<'PY'
import socket, sys, time
pw = sys.argv[1]
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.connect("run/monitor.sock")
time.sleep(0.3)
s.sendall(f"change vnc password {pw}\n".encode())
time.sleep(0.4)
s.settimeout(1.0)
try:
    reply = s.recv(4096).decode("utf-8", "replace")
except Exception:
    reply = ""
s.close()
print("  monitor:", "qemu >" + reply.strip().replace("\r", "")[-80:] if reply else "(no reply)")
if "Error" in reply or "error" in reply:
    sys.exit(1)
PY

echo "== [4/4] starting noVNC bridge on :$PORT =="
nohup .venv/bin/websockify \
    --web third_party/novnc \
    "0.0.0.0:$PORT" 127.0.0.1:5900 \
    >run/websockify.log 2>&1 &
echo $! > run/websockify.pid

for _ in $(seq 1 50); do
    ss -ltn 2>/dev/null | grep -q "0.0.0.0:$PORT" && break
    sleep 0.2
done
ss -ltn 2>/dev/null | grep -q "0.0.0.0:$PORT" \
    || { echo "FATAL: websockify did not bind $PORT" >&2; tail -20 run/websockify.log >&2; exit 1; }

code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/vnc.html")
# sed, not head: head closes the pipe early and pipefail then kills the script
# before it can report anything.
# A 101 upgrade holds the connection open, so curl always ends in a timeout:
# that is a success here, and must not trip pipefail.
ws=$( { curl -s -i -m 3 -H "Connection: Upgrade" -H "Upgrade: websocket" \
        -H "Sec-WebSocket-Version: 13" -H "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==" \
        "http://127.0.0.1:$PORT/websockify" 2>/dev/null || true; } | sed -n '1p' | tr -d '\r')
echo "  noVNC HTTP $code / socket: $ws"
echo "  websockify pid $(cat run/websockify.pid)"

cat <<EOF

== Flarium is live on port $PORT ==
  console password: $PW
  serial log:       run/serial.log
  stop:             kill \$(cat run/qemu.pid) \$(cat run/websockify.pid)
EOF
