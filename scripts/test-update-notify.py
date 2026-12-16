#!/usr/bin/env python3
"""Offline tests for rootfs-kde/flarium-update-notify (issue #43).

Runs the shipped static binary on the host with a fake updater, a fake
notify-send and a fake Software Update opener. No root, no network, no QEMU.
The real boots are proved separately (see docs/update-system.md).

Checks:
  * check parses both counts and writes the result file;
  * up-to-date parses as ok apk=0 aircake=0;
  * offline and permission failures parse as STATUS=error;
  * watch shows one notification naming both counts, with the default action,
    and opens Software Update when the action is returned;
  * watch stays quiet for zero updates and for a failed check (no notify-send);
  * daemon writes the result file on start and refuses a second instance.
"""
from __future__ import annotations

import os
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BIN = REPO / "rootfs-kde" / "flarium-update-notify"

passed = 0
failed = 0


def report(ok: bool, name: str, detail: str) -> None:
    global passed, failed
    print(f"{'PASS' if ok else 'FAIL'}  {name:<14} {detail}")
    if ok:
        passed += 1
    else:
        failed += 1


def write_exe(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


UPDATER_UPDATES = """#!/bin/sh
cat <<'OUT'
FlairiumOS 0.1 (Ember)
  build commit: abc1234
  desktop profile: full

Alpine base system (apk):
  8 package(s) can be upgraded:
    Installed:                                Available:
    apk-tools-2.14.13-r0                    < 2.14.14-r0

FlairiumOS packages (AirCake):
  flarium-theme      1.0.0 -> 1.1.0
  desktop-xfce       1.0.0 -> 1.0.1
  profile/setup packages installed:
    flarium-setup 1.0.0
OUT
"""

UPDATER_UPTODATE = """#!/bin/sh
cat <<'OUT'
FlairiumOS 0.1 (Ember)
  desktop profile: full

Alpine base system (apk):
  up to date

FlairiumOS packages (AirCake):
  Everything is up to date.
OUT
"""

UPDATER_OFFLINE = """#!/bin/sh
cat <<'OUT'
FlairiumOS 0.1 (Ember)
  desktop profile: full

Alpine base system (apk):
  could not reach the Alpine repositories (offline?) -- skipped

FlairiumOS packages (AirCake):
  Everything is up to date.
OUT
"""

UPDATER_PERMISSION = """#!/bin/sh
cat <<'OUT'
FlairiumOS 0.1 (Ember)
  desktop profile: full

Alpine base system (apk):
  not checked: this user cannot write the apk indexes and database.

FlairiumOS packages (AirCake):
  Everything is up to date.
OUT
"""


def read_state(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for line in path.read_text().splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            out[key] = value
    return out


def env_for(tmp: Path, **extra: str) -> dict[str, str]:
    env = dict(os.environ)
    env.update(extra)
    return env


def run_check(tmp: Path, updater: Path, state: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(BIN), "check"],
        env=env_for(tmp, FLARIUM_UPDATE_CMD=str(updater),
                    FLARIUM_UPDATE_NOTIFY_STATE=str(state)),
        capture_output=True, text=True, timeout=20,
    )


def test_checks(tmp: Path, updater: Path) -> None:
    updates = tmp / "updates.sh"
    write_exe(updates, UPDATER_UPDATES)
    state = tmp / "updates.state"
    result = run_check(tmp, updates, state)
    data = read_state(state)
    ok = (result.returncode == 0
          and data.get("STATUS") == "ok"
          and data.get("APK") == "8"
          and data.get("AIRCAKE") == "2"
          and "check: status=ok apk=8 aircake=2" in result.stdout
          and stat.S_IMODE(state.stat().st_mode) == 0o644)
    report(ok, "check-updates",
           f"status={data.get('STATUS')} apk={data.get('APK')} "
           f"aircake={data.get('AIRCAKE')} mode={oct(stat.S_IMODE(state.stat().st_mode))}")

    uptodate = tmp / "uptodate.sh"
    write_exe(uptodate, UPDATER_UPTODATE)
    state = tmp / "uptodate.state"
    result = run_check(tmp, uptodate, state)
    data = read_state(state)
    ok = (result.returncode == 0
          and data.get("STATUS") == "ok"
          and data.get("APK") == "0"
          and data.get("AIRCAKE") == "0")
    report(ok, "check-uptodate",
           f"status={data.get('STATUS')} apk={data.get('APK')} "
           f"aircake={data.get('AIRCAKE')}")

    offline = tmp / "offline.sh"
    write_exe(offline, UPDATER_OFFLINE)
    state = tmp / "offline.state"
    result = run_check(tmp, offline, state)
    data = read_state(state)
    ok = (result.returncode == 0
          and data.get("STATUS") == "error"
          and data.get("APK") == "0"
          and data.get("AIRCAKE") == "0"
          and "offline" in data.get("REASON", ""))
    report(ok, "check-offline",
           f"status={data.get('STATUS')} reason={data.get('REASON', '')[:60]}")

    permission = tmp / "permission.sh"
    write_exe(permission, UPDATER_PERMISSION)
    state = tmp / "permission.state"
    result = run_check(tmp, permission, state)
    data = read_state(state)
    ok = (result.returncode == 0
          and data.get("STATUS") == "error"
          and "not checked" in data.get("REASON", ""))
    report(ok, "check-perm",
           f"status={data.get('STATUS')} reason={data.get('REASON', '')[:60]}")

    failing = tmp / "failing.sh"
    write_exe(failing, "#!/bin/sh\necho boom >&2\nexit 1\n")
    state = tmp / "failing.state"
    result = run_check(tmp, failing, state)
    data = read_state(state)
    ok = result.returncode == 0 and data.get("STATUS") == "error"
    report(ok, "check-fail",
           f"status={data.get('STATUS')} reason={data.get('REASON', '')[:60]}")


def make_fake_tools(tmp: Path, action: str, name: str) -> tuple[Path, Path, Path, Path]:
    case = tmp / name
    case.mkdir(parents=True, exist_ok=True)
    bindir = case / "bin"
    bindir.mkdir(exist_ok=True)
    notify_log = case / "notify.log"
    notify = bindir / "notify-send"
    # Fake notify-send writes its argv once, then prints the action name the
    # real notify-send prints when the default action is invoked.
    write_exe(notify, "#!/bin/sh\n"
              "printf '%s\\n' \"$*\" >> \"$NOTIFY_LOG\"\n"
              f"echo {action}\n")
    open_log = case / "open.log"
    opener = case / "fake-open"
    write_exe(opener, "#!/bin/sh\n"
              f"echo \"$0\" >> \"{open_log}\"\n")
    return bindir, notify_log, open_log, opener


def test_watch_updates(tmp: Path) -> None:
    bindir, notify_log, open_log, opener = make_fake_tools(tmp, "default", "updates")
    state = tmp / "watch-updates.state"
    state.write_text("STATUS=ok\nAPK=8\nAIRCAKE=2\nREASON=\nCHECKED_AT=1\n")
    env = env_for(tmp, PATH=f"{bindir}:{os.environ.get('PATH', '')}",
                  FLARIUM_UPDATE_NOTIFY_STATE=str(state),
                  FLARIUM_UPDATE_NOTIFY_OPEN_CMD=str(opener),
                  NOTIFY_LOG=str(notify_log))
    result = subprocess.run([str(BIN), "watch"], env=env,
                            capture_output=True, text=True, timeout=10)
    calls = notify_log.read_text().splitlines() if notify_log.exists() else []
    args = calls[0] if calls else ""
    ok = (result.returncode == 0
          and len(calls) == 1
          and "--wait" in args
          and "--action=default=Open Software Update" in args
          and "8 apk updates" in args
          and "2 AirCake updates" in args
          and "notification action 'default' received" in result.stdout
          and open_log.exists())
    report(ok, "watch-updates",
           f"notify calls={len(calls)} open={'yes' if open_log.exists() else 'no'} "
           f"args={' '.join(args.split())[:120]}")


def test_watch_quiet(tmp: Path, state_name: str, content: str,
                     needle: str) -> None:
    bindir, notify_log, _, opener = make_fake_tools(tmp, "default", state_name + "-d")
    state = tmp / state_name
    state.write_text(content)
    env = env_for(tmp, PATH=f"{bindir}:{os.environ.get('PATH', '')}",
                  FLARIUM_UPDATE_NOTIFY_STATE=str(state),
                  FLARIUM_UPDATE_NOTIFY_OPEN_CMD=str(opener),
                  NOTIFY_LOG=str(notify_log))
    proc = subprocess.Popen([str(BIN), "watch"], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True)
    deadline = time.monotonic() + 5
    output = ""
    while time.monotonic() < deadline:
        time.sleep(0.2)
        if proc.poll() is not None:
            break
        # Non-blocking read through the file is awkward with pipes; the state
        # was already read, so a short wait is enough.
        if time.monotonic() > deadline - 4:
            break
    proc.kill()
    out, _ = proc.communicate(timeout=5)
    calls = notify_log.read_text().splitlines() if notify_log.exists() else []
    ok = len(calls) == 0 and needle in out
    report(ok, state_name.replace(".state", "") + "-watch",
           f"notify calls={len(calls)} log={out.strip().splitlines()[-1] if out.strip() else ''}")


def test_daemon(tmp: Path) -> None:
    updater = tmp / "daemon-updater.sh"
    write_exe(updater, UPDATER_UPTODATE)
    state = tmp / "daemon.state"
    pidfile = tmp / "daemon.pid"
    env = env_for(tmp, FLARIUM_UPDATE_CMD=str(updater),
                  FLARIUM_UPDATE_NOTIFY_STATE=str(state),
                  FLARIUM_UPDATE_NOTIFY_PIDFILE=str(pidfile),
                  FLARIUM_UPDATE_NOTIFY_INTERVAL="3600")
    proc = subprocess.Popen([str(BIN), "daemon"], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not state.exists():
        time.sleep(0.1)
    first = read_state(state)
    second = subprocess.run([str(BIN), "daemon"], env=env,
                            capture_output=True, text=True, timeout=10)
    proc.kill()
    out, _ = proc.communicate(timeout=5)
    ok = (state.exists() and first.get("STATUS") == "ok"
          and "daemon: started" in out
          and "already running" in second.stdout
          and proc.returncode is not None)
    report(ok, "daemon",
           f"state={'ok' if state.exists() else 'missing'} "
           f"second={second.stdout.strip()[:70]}")


def main() -> int:
    if not BIN.is_file() or not os.access(BIN, os.X_OK):
        print(f"FAIL  binary        {BIN} is missing or not executable", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory(prefix="flarium-update-notify-test-") as d:
        tmp = Path(d)
        test_checks(tmp, BIN)
        test_watch_updates(tmp)
        test_watch_quiet(tmp, "watch-zero.state",
                         "STATUS=ok\nAPK=0\nAIRCAKE=0\nREASON=\nCHECKED_AT=1\n",
                         "no updates (apk=0 aircake=0); nothing shown")
        test_watch_quiet(tmp, "watch-error.state",
                         "STATUS=error\nAPK=0\nAIRCAKE=0\nREASON=offline\nCHECKED_AT=1\n",
                         "staying quiet")
        test_daemon(tmp)
    print(f"\n{passed} checks passed, {failed} failed")
    if failed:
        return 1
    print("OK: update notification check, quiet states and click action")
    return 0


if __name__ == "__main__":
    sys.exit(main())
