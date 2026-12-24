#!/usr/bin/env python3
"""Offline tests for update-notify honouring Flair Settings quiet choices.

Runs the real shipped binary with real temporary settings.conf files and a
real result file. notify-send and the Software Update opener are fake tools,
as in scripts/test-update-notify.py; no Flair Settings stub is used.

Checks:
  * UPDATE_NUDGES=quiet shows nothing, logs why and exits 0;
  * a quiet window that wraps midnight holds the nudge at 23:30 and shows it
    at 07:00 once the window has ended;
  * a same-day window holds at its start (inclusive) and shows at its end
    (exclusive);
  * a missing settings file and a junk stored value fall back to nudges on
    with no quiet window, and junk is never echoed;
  * QUIET_HOURS=off behaves like the default;
  * the message and click action are unchanged when a nudge is allowed.
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SHIPPED = REPO / "rootfs-kde" / "flarium-update-notify"
SOURCE = REPO / "rootfs-kde" / "flarium-update-notify.rs"
BIN = SHIPPED

passed = 0
failed = 0


def report(ok: bool, name: str, detail: str) -> None:
    global passed, failed
    print(f"{'PASS' if ok else 'FAIL'}  {name:<20} {detail}")
    if ok:
        passed += 1
    else:
        failed += 1


def write_exe(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def make_fake_tools(case_dir: Path) -> tuple[Path, Path, Path, Path]:
    case_dir.mkdir(parents=True, exist_ok=True)
    bindir = case_dir / "bin"
    bindir.mkdir(exist_ok=True)
    notify_log = case_dir / "notify.log"
    notify = bindir / "notify-send"
    write_exe(notify, "#!/bin/sh\n"
              "printf '%s\\n' \"$*\" >> \"$NOTIFY_LOG\"\n"
              "echo default\n")
    open_log = case_dir / "open.log"
    opener = case_dir / "fake-open"
    write_exe(opener, "#!/bin/sh\n"
              f"echo \"$0\" >> \"{open_log}\"\n")
    return bindir, notify_log, open_log, opener


def make_state(case_dir: Path) -> Path:
    state = case_dir / "update.state"
    state.write_text("STATUS=ok\nAPK=0\nAIRCAKE=2\nREASON=\nCHECKED_AT=1\n")
    return state


def env_for(case_dir: Path, bindir: Path, notify_log: Path, opener: Path,
            state: Path, settings: Path, now: str) -> dict[str, str]:
    env = dict(os.environ)
    env.update(
        PATH=f"{bindir}:{os.environ.get('PATH', '')}",
        FLARIUM_UPDATE_NOTIFY_STATE=str(state),
        FLARIUM_UPDATE_NOTIFY_OPEN_CMD=str(opener),
        FLARIUM_SETTINGS_FILE=str(settings),
        FLARIUM_UPDATE_NOTIFY_NOW=now,
        NOTIFY_LOG=str(notify_log),
    )
    return env


def calls_of(notify_log: Path) -> list[str]:
    return notify_log.read_text().splitlines() if notify_log.exists() else []


def run_show(tmp: Path, name: str, settings_text: str | None,
             now: str) -> tuple[subprocess.CompletedProcess, list[str], bool]:
    case = tmp / name
    bindir, notify_log, open_log, opener = make_fake_tools(case)
    state = make_state(case)
    settings = case / "settings.conf"
    if settings_text is not None:
        settings.write_text(settings_text)
    env = env_for(case, bindir, notify_log, opener, state, settings, now)
    result = subprocess.run([str(BIN), "watch"], env=env,
                            capture_output=True, text=True, timeout=10)
    return result, calls_of(notify_log), open_log.exists()


def run_hold(tmp: Path, name: str, settings_text: str,
             now: str) -> tuple[subprocess.CompletedProcess, list[str], bool]:
    case = tmp / name
    bindir, notify_log, _, opener = make_fake_tools(case)
    state = make_state(case)
    settings = case / "settings.conf"
    settings.write_text(settings_text)
    env = env_for(case, bindir, notify_log, opener, state, settings, now)
    proc = subprocess.Popen([str(BIN), "watch"], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True)
    time.sleep(1.5)
    alive = proc.poll() is None
    proc.kill()
    out, _ = proc.communicate(timeout=5)
    result = subprocess.CompletedProcess(proc.args, proc.returncode, out, "")
    return result, calls_of(notify_log), alive


def main() -> int:
    global BIN
    with tempfile.TemporaryDirectory(prefix="flarium-update-notify-quiet-") as d:
        tmp = Path(d)
        rustc = shutil.which("rustc") or "/tmp/rust/cargo/bin/rustc"
        if os.path.exists(rustc):
            built = tmp / "flarium-update-notify"
            build = subprocess.run(
                [rustc, "--edition", "2021", "-O", str(SOURCE), "-o", str(built)],
                capture_output=True, text=True)
            if build.returncode != 0:
                print(build.stderr[-2000:])
                print("FAIL  binary               rustc build failed", file=sys.stderr)
                return 1
            BIN = built
            report(True, "binary", f"built from {SOURCE.name} with rustc")
        elif not SHIPPED.is_file() or not os.access(SHIPPED, os.X_OK):
            print(f"FAIL  binary               {SHIPPED} is missing or not executable",
                  file=sys.stderr)
            return 1
        else:
            report(True, "binary", f"using shipped {SHIPPED.name}; rustc not found")

        # UPDATE_NUDGES=quiet: no notification, clear log, exit 0.
        r, calls, opened = run_show(
            tmp, "nudges-quiet",
            "UPDATE_NUDGES=quiet\nQUIET_HOURS=off\n", "12:00")
        ok = (r.returncode == 0 and not calls and not opened
              and "owner asked for no update nudges" in r.stdout)
        report(ok, "nudges-quiet",
               f"exit={r.returncode} calls={len(calls)} "
               f"log={r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ''}")

        # Wrap window: 22:00-07:00 holds at 23:30 and shows at 07:00.
        wrap = "UPDATE_NUDGES=on\nQUIET_HOURS=22:00-07:00\n"
        r, calls, alive = run_hold(tmp, "wrap-2330", wrap, "23:30")
        ok = (alive and not calls and r.returncode is not None
              and "quiet hours 22:00-07:00" in r.stdout)
        report(ok, "wrap-2330",
               f"alive={alive} calls={len(calls)} "
               f"log={' | '.join(r.stdout.strip().splitlines()[-2:])}")

        r, calls, opened = run_show(tmp, "wrap-0700", wrap, "07:00")
        ok = (r.returncode == 0 and len(calls) == 1 and opened
              and "2 AirCake updates are available." in calls[0])
        report(ok, "wrap-0700",
               f"exit={r.returncode} calls={len(calls)} open={'yes' if opened else 'no'}")

        # Same-day window: start inclusive (09:00), end exclusive (17:00).
        same = "UPDATE_NUDGES=on\nQUIET_HOURS=09:00-17:00\n"
        r, calls, alive = run_hold(tmp, "same-0900", same, "09:00")
        ok = (alive and not calls and "quiet hours 09:00-17:00" in r.stdout)
        report(ok, "same-0900",
               f"alive={alive} calls={len(calls)}")
        r, calls, alive = run_hold(tmp, "same-1659", same, "16:59")
        ok = (alive and not calls and "quiet hours 09:00-17:00" in r.stdout)
        report(ok, "same-1659",
               f"alive={alive} calls={len(calls)}")
        r, calls, opened = run_show(tmp, "same-1700", same, "17:00")
        ok = r.returncode == 0 and len(calls) == 1 and opened
        report(ok, "same-1700",
               f"exit={r.returncode} calls={len(calls)} open={'yes' if opened else 'no'}")
        r, calls, opened = run_show(tmp, "same-0859", same, "08:59")
        ok = r.returncode == 0 and len(calls) == 1 and opened
        report(ok, "same-0859",
               f"exit={r.returncode} calls={len(calls)} open={'yes' if opened else 'no'}")

        # Missing settings file: defaults to nudges on, no quiet window.
        r, calls, opened = run_show(tmp, "missing-file", None, "23:30")
        ok = (r.returncode == 0 and len(calls) == 1 and opened
              and "no settings file" in r.stdout)
        report(ok, "missing-file",
               f"exit={r.returncode} calls={len(calls)} "
               f"log={r.stdout.strip().splitlines()[0] if r.stdout.strip() else ''}")

        # Junk values: fall back to nudges on and no window; never echoed.
        junk = "UPDATE_NUDGES=shout\nQUIET_HOURS=whenever;rm -rf /tmp/leak\n"
        r, calls, opened = run_show(tmp, "junk-value", junk, "23:30")
        ok = (r.returncode == 0 and len(calls) == 1 and opened
              and "unrecognized" in r.stdout
              and "whenever" not in r.stdout
              and "shout" not in r.stdout
              and "/tmp/leak" not in r.stdout)
        report(ok, "junk-value",
               f"exit={r.returncode} calls={len(calls)} "
               f"echoed={'yes' if ('whenever' in r.stdout or 'shout' in r.stdout) else 'no'}")

        # QUIET_HOURS=off behaves like the default: no window at 23:30.
        r, calls, opened = run_show(
            tmp, "quiet-off",
            "UPDATE_NUDGES=on\nQUIET_HOURS=off\n", "23:30")
        ok = (r.returncode == 0 and len(calls) == 1 and opened
              and "QUIET_HOURS=off; no quiet window" in r.stdout)
        report(ok, "quiet-off",
               f"exit={r.returncode} calls={len(calls)} open={'yes' if opened else 'no'}")

        # Message and click action stay exactly as before when allowed.
        r, calls, opened = run_show(
            tmp, "message-action",
            "UPDATE_NUDGES=on\nQUIET_HOURS=off\n", "12:00")
        args = calls[0] if calls else ""
        ok = (r.returncode == 0 and len(calls) == 1 and opened
              and "FlairiumOS updates available" in args
              and "2 AirCake updates are available. Click to open Software Update." in args
              and "--action=default=Open Software Update" in args
              and "--wait" in args
              and "notification action 'default' received" in r.stdout)
        report(ok, "message-action",
               f"args={' '.join(args.split())[:140]}")

    print(f"\n{passed} checks passed, {failed} failed")
    if failed:
        return 1
    print("OK: update notification honours nudges quiet and quiet hours")
    return 0


if __name__ == "__main__":
    sys.exit(main())
