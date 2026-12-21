#!/usr/bin/env python3
"""flarium-setup-recap: plain-words "here's what you chose" card.

Reads /etc/flarium/setup.conf (both shapes in the tree: KEY=VALUE from
the installer plan / first-boot wizard, and JSON from
flarium-installer-essentials) and prints a short recap a person can
read before the first desktop, or paste into a support chat.

Paste-safe by construction: only an allow-list of choice keys is ever
shown. User/host names are reported as recorded-or-not, never by
value; unknown keys are counted, never named or echoed; anything
password-shaped is ignored entirely. Read-only: writes nothing.
Stdlib only.
"""
import argparse, json, re, sys

DESKTOPS = {"full": "Full (Plasma)", "light": "Light (Xfce)",
            "minimal": "Minimal (text)", "mobile": "Mobile (Plasma Mobile)"}
RUNTIMES = {"airpacket": "AirPacket (.airp, native, always on)",
            "android": "Android apps (ART, in progress)",
            "windows": "Windows apps (Wine/Proton, works, some apps slow)",
            "macos": "macOS apps (Darling, experimental)"}
PRIVACY = {"location": "apps may use your location",
           "crash_reports": "crash reports are sent",
           "update_checks": "update checks run automatically",
           "usage_stats": "anonymous usage statistics are shared",
           "app_suggestions": "app suggestions are on",
           "online_accounts": "online accounts may connect"}
ACCESSIBILITY = {"narrator": "screen reader", "magnification": "magnification",
                 "high_contrast": "high contrast", "large_text": "large text"}
SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+\-/]{0,63}$")
KNOWN = {"done", "desktop", "desktop_profile", "language", "keyboard",
         "timezone", "motion", "flarium_experimental_glass", "runtimes",
         "privacy", "accessibility", "apps", "app_picks", "username",
         "hostname", "display_name", "license_accepted", "update_check",
         "empty_password_warning_shown", "welcome_tour", "mirror"}


def _safe(value):
    """A recorded choice worth showing, or None. No free-form echo."""
    if isinstance(value, str) and SAFE.match(value.strip()):
        return value.strip()
    return None


def _truthy(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return False


def parse(text):
    """setup.conf text -> dict with lower-case keys. Raises ValueError
    on malformed JSON (content is never echoed in the error)."""
    stripped = text.strip()
    if stripped.startswith("{"):
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError:
            raise ValueError("setup.conf looks like JSON but does not parse")
        if not isinstance(data, dict):
            raise ValueError("setup.conf JSON is not an object")
        return {str(k).lower(): v for k, v in data.items()}
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        out[key.strip().lower()] = value
    return out


def _split(value):
    if isinstance(value, list):
        return [v for v in value if isinstance(v, str)]
    if isinstance(value, str):
        return [v.strip() for v in re.split(r"[,\s]+", value) if v.strip()]
    return []


def _on_off(value, labels):
    """Known toggles only, split on/off. Dict or list-of-on shapes."""
    on, off = [], []
    if isinstance(value, dict):
        for key, label in labels.items():
            (on if _truthy(value.get(key)) else off).append(label)
    elif value is not None:
        chosen = {v.lower() for v in _split(value)}
        for key, label in labels.items():
            (on if key in chosen else off).append(label)
    return on, off


def recap(conf):
    """Allow-listed recap dict from a parsed setup.conf (or None)."""
    if conf is None:
        return {"recorded": False,
                "warnings": ["No setup choices recorded yet — first-boot "
                             "setup has not run, or this is a fresh image."]}
    desktop_raw = _safe(conf.get("desktop") or conf.get("desktop_profile"))
    runtimes_on, runtimes_off = _on_off(conf.get("runtimes"), RUNTIMES)
    # AirPacket is locked on by design; never report it as off.
    if RUNTIMES["airpacket"] in runtimes_off:
        runtimes_off.remove(RUNTIMES["airpacket"])
        runtimes_on.insert(0, RUNTIMES["airpacket"])
    privacy_on, privacy_off = _on_off(conf.get("privacy"), PRIVACY)
    access = [ACCESSIBILITY[a.lower()] for a in _split(conf.get("accessibility"))
              if a.lower() in ACCESSIBILITY]
    apps = [a for a in (_safe(x) for x in
                        _split(conf.get("apps") or conf.get("app_picks"))) if a]
    glass = _truthy(conf.get("flarium_experimental_glass"))
    warnings = []
    if glass:
        warnings.append("Experimental glass is ON (off by default; solid "
                        "Ember is the normal look).")
    if _truthy(conf.get("empty_password_warning_shown")):
        warnings.append("Setup warned about an empty password — set one "
                        "in Settings if you have not yet.")
    done = conf.get("done")
    finished = None if done is None else _truthy(done)
    if finished is False:
        warnings.append("Setup is not finished yet (DONE is not 1); the "
                        "wizard will ask the rest on next boot.")
    return {
        "recorded": True,
        "setup_finished": finished,
        "desktop": DESKTOPS.get((desktop_raw or "").lower(), desktop_raw),
        "language": _safe(conf.get("language")),
        "keyboard": _safe(conf.get("keyboard")),
        "timezone": _safe(conf.get("timezone")),
        "motion": ("reduced (gentle crossfades, no travel)"
                   if _safe(conf.get("motion")) == "reduced" else None),
        "experimental_glass": glass,
        "runtimes_on": runtimes_on, "runtimes_off": runtimes_off,
        "privacy_on": privacy_on, "privacy_off": privacy_off,
        "accessibility": access, "apps_picked": apps,
        "identity_recorded": bool(conf.get("username") or conf.get("hostname")),
        "unknown_keys": sum(1 for k in conf if k not in KNOWN),
        "warnings": warnings,
    }


def card(report):
    lines = ["FlairiumOS setup recap — here's what you chose", ""]
    if not report["recorded"]:
        lines += report["warnings"]
        return "\n".join(lines)
    def row(label, value):
        lines.append(f"  {label}: {value if value else 'not recorded'}")
    row("Setup finished", {True: "yes", False: "not yet",
                           None: "not recorded"}[report["setup_finished"]])
    row("Desktop", report["desktop"])
    row("Language / keyboard / time zone",
        " / ".join(v or "?" for v in (report["language"], report["keyboard"],
                                      report["timezone"])))
    if report["motion"]:
        row("Motion", report["motion"])
    if report["runtimes_on"] or report["runtimes_off"]:
        row("App runtimes on", ", ".join(report["runtimes_on"]) or "none")
        if report["runtimes_off"]:
            row("App runtimes off", ", ".join(report["runtimes_off"]))
    if report["privacy_on"] or report["privacy_off"]:
        row("Privacy on", "; ".join(report["privacy_on"]) or "nothing shared")
        if report["privacy_off"]:
            row("Privacy off", "; ".join(report["privacy_off"]))
    if report["accessibility"]:
        row("Accessibility", ", ".join(report["accessibility"]))
    if report["apps_picked"]:
        row("Apps picked", ", ".join(report["apps_picked"]))
    row("Account / machine name",
        "recorded (not shown — safe to paste)" if report["identity_recorded"]
        else "not recorded")
    if report["unknown_keys"]:
        lines.append(f"  ({report['unknown_keys']} other recorded setting(s) "
                     "not shown here)")
    for warning in report["warnings"]:
        lines.append(f"  ! {warning}")
    lines += ["", "Change any of this later in Settings; nothing here is "
                  "locked in. This card shows choices only — no passwords, "
                  "no account names."]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="flarium-setup-recap")
    ap.add_argument("--conf", default="/etc/flarium/setup.conf",
                    help="setup.conf to read (default %(default)s)")
    ap.add_argument("--json", action="store_true", help="machine-readable recap")
    a = ap.parse_args(argv)
    try:
        with open(a.conf) as fh:
            conf = parse(fh.read())
    except FileNotFoundError:
        conf = None
    except (OSError, ValueError) as exc:
        print(f"flarium-setup-recap: {exc}", file=sys.stderr)
        return 2
    report = recap(conf)
    print(json.dumps(report, indent=2) if a.json else card(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
