#!/usr/bin/env python3
"""One-shot patch: add the Flair apps boot-smoke proof to scripts/smoke.py."""
from pathlib import Path

p = Path("scripts/smoke.py")
s = p.read_text()

old1 = '''AUDIO_DAEMONS = ("pipewire", "wireplumber", "pipewire-pulse")

# What the guest says when it gets further.'''
new1 = '''AUDIO_DAEMONS = ("pipewire", "wireplumber", "pipewire-pulse")

# FlairiumOS's own default apps. The guest's flarium-apps-check prints one line
# per app after running `--version` (the binary really starts); the run requires
# all five lines and the 5/5 summary line from the guest serial log.
FLARIUM_APPS = ("flarium-notes", "flarium-store", "flarium-settings",
                "flarium-shot", "flarium-archive")
APPS_DONE = "apps: 5/5 present and start"

# What the guest says when it gets further.'''
assert s.count(old1) == 1, "anchor 1 not found once"
s = s.replace(old1, new1)

old2 = '''                  f"and speaker-test and paplay exited 0; saved {audio_path}")


def find_release_iso() -> str | None:'''
new2 = '''                  f"and speaker-test and paplay exited 0; saved {audio_path}")


def prove_apps(log_path: str) -> tuple[bool, str]:
    """Check the five FlairiumOS app binaries were present and started."""
    text = read_log(log_path)
    if APPS_DONE not in text:
        return False, (f"the serial log has no '{APPS_DONE}' line from the guest's "
                       "flarium-apps-check")
    found = []
    missing = []
    for app in FLARIUM_APPS:
        match = re.search(rf"^(?:installer: )?apps: {re.escape(app)} (\\S+) ok$", text, re.MULTILINE)
        if match:
            found.append(f"{app} {match.group(1)}")
        else:
            missing.append(app)
    if missing:
        return False, "the guest did not report these apps starting: " + ", ".join(missing)
    return True, "the guest reported all five Flarium apps present and starting: " + ", ".join(found)


def find_release_iso() -> str | None:'''
assert s.count(old2) == 1, "anchor 2 not found once"
s = s.replace(old2, new2)

old3 = '''        else:
            # Every marker was seen. What is checked next belongs to the
            # profile: every graphical/text profile saves the guest audio
            # block and checks it, gets its own screenshot, and Plasma also
            # takes the keyboard.
            ok = True
            if profile in AUDIO_PROFILES:'''
new3 = '''        else:
            # Every marker was seen. First prove the five FlairiumOS default
            # apps are in the image and start, for every profile including the
            # installer ISO. Then check the profile's own desktop proof.
            ok = True
            stage = "apps"
            apps_ok, detail = prove_apps(log_path)
            if apps_ok:
                report("PASS", "apps", detail)
            else:
                report("FAIL", "apps", detail, f"see {log_path}")
                ok = False
            if profile in AUDIO_PROFILES:'''
assert s.count(old3) == 1, "anchor 3 not found once"
s = s.replace(old3, new3)

p.write_text(s)
print("smoke.py patched")
