#!/usr/bin/env python3
"""Guard the Rust apps' launcher (.desktop) entries.

The menu entry is the promise a person clicks: name, icon and the command
that runs. This checks, read-only, that every apps/*/share/*.desktop:

* is a well-formed [Desktop Entry] with the keys FlairiumOS relies on
  (Type/Name/GenericName/Comment/Exec/Icon/Terminal/Categories/Keywords),
  no duplicate keys;
* runs exactly /usr/local/bin/<app> --window (the binary the .airp
  installs), with no shell metacharacters or home-directory paths;
* passes a clicked file (%f/%F/%u/%U, at most one) exactly when it claims
  MimeTypes, and never claims image/png (Gwenview views images — Flair
  Shot takes them, docs/flarium-apps.md);
* names an icon that exists beside it as a parseable SVG with a viewBox,
  and matches the Cargo package name;
* keeps Name/GenericName/Icon/Exec distinct across apps, so no two Flair
  apps can masquerade as each other in the menu.

It does not launch anything — the boot smoke proves the windows open.
"""
import glob
import os
import re
import sys
import xml.etree.ElementTree as ET

REQUIRED = ["Type", "Name", "GenericName", "Comment", "Exec", "Icon",
            "Terminal", "Categories", "Keywords"]
# Freedesktop main + additional categories the Flair apps use; adding a
# category is a deliberate edit here, like a new palette colour.
CATEGORIES = {"Archiving", "Graphics", "Office", "PackageManager",
              "Settings", "System", "TextEditor", "Utility"}
FIELD_CODES = {"%f", "%F", "%u", "%U"}
MIME = re.compile(r"^[a-z0-9][a-z0-9.+-]*/[a-z0-9][a-z0-9.+-]*$")


def parse_desktop(path):
    """Return (entries dict, problems). Strict enough to catch drift."""
    entries, problems, section = {}, [], None
    with open(path, encoding="utf-8") as fh:
        for n, raw in enumerate(fh, 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("[") and line.endswith("]"):
                section = line[1:-1]
                continue
            if "=" not in line:
                problems.append(f"{path}:{n}: not a key=value line: {line!r}")
                continue
            key, value = line.split("=", 1)
            if section != "Desktop Entry":
                problems.append(
                    f"{path}:{n}: {key} is outside [Desktop Entry]")
            if key in entries:
                problems.append(f"{path}:{n}: duplicate key {key}")
            entries[key] = value
    return entries, problems


def _list(value):
    """Semicolon list -> (items, trailing-semicolon-ok)."""
    return [v for v in value.split(";") if v], value.endswith(";")


def check_one(path):
    problems = []
    app = os.path.basename(os.path.dirname(os.path.dirname(path)))
    stem = os.path.splitext(os.path.basename(path))[0]
    entries, parse_problems = parse_desktop(path)
    problems += parse_problems
    for key in REQUIRED:
        if not entries.get(key):
            problems.append(f"{path}: missing or empty {key}")
    if problems and not entries:
        return problems, entries
    if entries.get("Type") != "Application":
        problems.append(f"{path}: Type must be Application")
    if entries.get("Terminal") != "false":
        problems.append(f"{path}: Terminal must be false (window app)")
    if stem != app:
        problems.append(f"{path}: file name {stem} != app directory {app}")

    exec_line = entries.get("Exec", "")
    tokens = exec_line.split()
    if not tokens or tokens[0] != f"/usr/local/bin/{app}":
        problems.append(
            f"{path}: Exec must run /usr/local/bin/{app}, got {exec_line!r}")
    if "--window" not in tokens[1:]:
        problems.append(f"{path}: Exec must open the window (--window)")
    if any(c in exec_line for c in ";|&$`<>") or "/home/" in exec_line:
        problems.append(
            f"{path}: Exec has shell syntax or a home path: {exec_line!r}")
    codes = [t for t in tokens if t.startswith("%")]
    if len(codes) > 1 or (codes and codes[0] not in FIELD_CODES):
        problems.append(f"{path}: bad Exec field code(s) {codes}")

    mimes, mime_semi = _list(entries.get("MimeType", ""))
    if "MimeType" in entries:
        if not mime_semi:
            problems.append(f"{path}: MimeType must end with ';'")
        for mime in mimes:
            if not MIME.match(mime):
                problems.append(f"{path}: bad MimeType {mime!r}")
        if len(mimes) != len(set(mimes)):
            problems.append(f"{path}: duplicate MimeType")
        if "image/png" in mimes:
            problems.append(
                f"{path}: claims image/png — Gwenview views images, "
                "Flair Shot only takes them")
        if not codes:
            problems.append(
                f"{path}: claims MimeTypes but Exec passes no file (%f)")
    elif codes:
        problems.append(
            f"{path}: Exec passes {codes[0]} but no MimeType is claimed")

    cats, cat_semi = _list(entries.get("Categories", ""))
    if not cat_semi:
        problems.append(f"{path}: Categories must end with ';'")
    for cat in cats:
        if cat not in CATEGORIES:
            problems.append(
                f"{path}: unknown category {cat!r} — add it to "
                "scripts/flarium-launcher-check.py deliberately")
    keywords, kw_semi = _list(entries.get("Keywords", ""))
    if not kw_semi:
        problems.append(f"{path}: Keywords must end with ';'")
    if len(keywords) != len(set(keywords)):
        problems.append(f"{path}: duplicate keyword")

    icon = entries.get("Icon", "")
    if icon != stem:
        problems.append(f"{path}: Icon {icon!r} != {stem!r}")
    svg = os.path.join(os.path.dirname(path), f"{icon}.svg")
    if not os.path.isfile(svg):
        problems.append(f"{path}: icon file {svg} does not exist")
    else:
        try:
            root_el = ET.parse(svg).getroot()
            if not root_el.tag.endswith("svg") or "viewBox" not in root_el.attrib:
                problems.append(f"{svg}: not an <svg> with a viewBox")
        except ET.ParseError as exc:
            problems.append(f"{svg}: unparseable SVG ({exc})")

    cargo = os.path.join(os.path.dirname(os.path.dirname(path)), "Cargo.toml")
    if os.path.isfile(cargo):
        with open(cargo, encoding="utf-8") as fh:
            match = re.search(r'^name\s*=\s*"([^"]+)"', fh.read(), re.M)
        if not match or match.group(1) != app:
            problems.append(f"{cargo}: package name != app directory {app}")
    return problems, entries


def check(root="."):
    problems, apps = [], {}
    paths = sorted(glob.glob(os.path.join(root, "apps/*/share/*.desktop")))
    if not paths:
        problems.append("no .desktop entries under apps/*/share/ — wrong root?")
    for path in paths:
        found, entries = check_one(path)
        problems += found
        apps[path] = entries
    for key in ("Name", "GenericName", "Icon", "Exec"):
        seen = {}
        for path, entries in apps.items():
            value = entries.get(key)
            if value and value in seen:
                problems.append(
                    f"{path}: {key} {value!r} already used by {seen[value]}")
            elif value:
                seen[value] = path
    return problems, apps


def main(argv):
    root = argv[1] if len(argv) > 1 else "."
    problems, apps = check(root)
    for path in sorted(apps):
        print(f"  {apps[path].get('Name', '?')}: {apps[path].get('Exec', '?')}")
    print(f"launcher: {len(apps)} app entries, {len(problems)} problem(s)")
    for problem in problems:
        print(f"  FAIL {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
