#!/usr/bin/env python3
"""flarium-aird: AirDrivers (.aird) detect, match, select, install.

An .aird is the driver kind of AirPacket: a zip container with
package.json (format 2, kind="driver") plus a files/ payload tree,
exactly like an .airp, so AirCake installs it and AirP creates it.
The extra metadata is "hardware": match rules against detected
PCI/USB vendor:device IDs and modalias globs. See docs/aird.md.

Stdlib only, universal Python. Commands:
  detect [--sysfs DIR]                 detected hardware as JSON
  list --packages DIR [--sysfs DIR]    available .aird + match state
  match --packages DIR [--sysfs DIR]   only drivers matching hardware
  install --root TARGET PKG.aird...    hash-verified install to target
  build SRC_DIR OUT.aird               build .aird from package folder
"""
import argparse, fnmatch, hashlib, io, json, os, sys, zipfile

FORMAT = 2

def sha256(data): return hashlib.sha256(data).hexdigest()

# ---------- detection ----------
def detect(sysfs="/sys"):
    """Read PCI/USB devices from sysfs. Graceful: missing dirs -> []."""
    devices = []
    for bus in ("pci", "usb"):
        base = os.path.join(sysfs, "bus", bus, "devices")
        try: names = sorted(os.listdir(base))
        except OSError: continue
        for name in names:
            d = os.path.join(base, name)
            def read(f):
                try:
                    with open(os.path.join(d, f)) as fh: return fh.read().strip()
                except OSError: return None
            vendor = read("vendor") or read("idVendor")
            device = read("device") or read("idProduct")
            if not vendor or not device: continue
            vendor = vendor.lower().replace("0x", "").zfill(4)
            device = device.lower().replace("0x", "").zfill(4)
            devices.append({
                "bus": bus, "address": name,
                "vendor": vendor, "device": device,
                "id": f"{vendor}:{device}",
                "class": (read("class") or "").lower().replace("0x", ""),
                "modalias": read("modalias") or "",
                "driver": os.path.basename(os.readlink(os.path.join(d, "driver")))
                          if os.path.islink(os.path.join(d, "driver")) else None,
            })
    return devices

# ---------- package reading ----------
def read_aird(path):
    """Return (meta, {arcname: bytes}) after verifying payload hashes."""
    with zipfile.ZipFile(path) as zf:
        meta = json.loads(zf.read("package.json"))
        if meta.get("kind") != "driver":
            raise ValueError(f"{path}: kind is {meta.get('kind')!r}, not 'driver'")
        files = {}
        for name in zf.namelist():
            if name.startswith("files/") and not name.endswith("/"):
                files[name[6:]] = zf.read(name)
    for rel, want in (meta.get("file_hashes") or {}).items():
        if rel not in files: raise ValueError(f"{path}: missing payload {rel}")
        if sha256(files[rel]) != want:
            raise ValueError(f"{path}: hash mismatch for {rel}")
    return meta, files

def build_aird(src, out):
    with open(os.path.join(src, "package.json")) as fh: meta = json.load(fh)
    if meta.get("kind") != "driver":
        raise ValueError("package.json kind must be 'driver' for .aird")
    meta["format"] = FORMAT
    payload = {}
    root = os.path.join(src, "files")
    for dirpath, _dirs, names in os.walk(root):
        for n in sorted(names):
            full = os.path.join(dirpath, n)
            rel = os.path.relpath(full, root)
            with open(full, "rb") as fh: payload[rel] = fh.read()
    meta["file_hashes"] = {rel: sha256(data) for rel, data in sorted(payload.items())}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("package.json", json.dumps(meta, indent=2) + "\n")
        for rel, data in sorted(payload.items()):
            zf.writestr("files/" + rel, data)
    return meta

def list_packages(packages_dir):
    """Available drivers from a folder of .aird files and/or package folders."""
    out = []
    for name in sorted(os.listdir(packages_dir)):
        path = os.path.join(packages_dir, name)
        try:
            if name.endswith(".aird"):
                meta, _ = read_aird(path); out.append((meta, path))
            elif os.path.isdir(path) and os.path.exists(os.path.join(path, "package.json")):
                with open(os.path.join(path, "package.json")) as fh: meta = json.load(fh)
                if meta.get("kind") == "driver": out.append((meta, path))
        except (ValueError, KeyError, json.JSONDecodeError, zipfile.BadZipFile) as e:
            print(f"warning: skipping {name}: {e}", file=sys.stderr)
    return out

# ---------- matching ----------
def match(meta, devices):
    """Return list of detected devices this driver matches (may be [])."""
    hw = meta.get("hardware") or {}
    ids = {i.lower() for i in hw.get("ids", [])}
    vendors = {v.lower() for v in hw.get("vendors", [])}
    classes = [c.lower() for c in hw.get("classes", [])]
    globs = hw.get("modalias", [])
    hits = []
    for dev in devices:
        if dev["id"] in ids or dev["vendor"] in vendors \
           or any(dev["class"].startswith(c) for c in classes) \
           or any(fnmatch.fnmatch(dev["modalias"].lower(), g.lower()) for g in globs):
            hits.append(dev)
    return hits

def catalog(packages_dir, devices):
    rows = []
    for meta, path in list_packages(packages_dir):
        hits = match(meta, devices)
        rows.append({
            "name": meta["name"], "version": meta.get("version"),
            "description": meta.get("description", ""),
            "category": (meta.get("hardware") or {}).get("category", "other"),
            "matched": bool(hits),
            "matched_devices": [h["id"] for h in hits],
            "recommended": bool(hits) and meta.get("recommended", True),
            "path": path,
        })
    return rows

# ---------- install ----------
def install(root, paths):
    """Install selected .aird payloads into target root, hash-verified,
    path-safe. Records selection in etc/flarium/drivers.json."""
    installed = []
    for path in paths:
        meta, files = read_aird(path)
        for rel, data in files.items():
            dest = os.path.normpath(os.path.join(root, rel))
            if not dest.startswith(os.path.normpath(root) + os.sep):
                raise ValueError(f"{path}: unsafe payload path {rel}")
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as fh: fh.write(data)
        installed.append({"name": meta["name"], "version": meta.get("version"),
                          "files": sorted(files)})
    rec_dir = os.path.join(root, "etc", "flarium")
    os.makedirs(rec_dir, exist_ok=True)
    rec_path = os.path.join(rec_dir, "drivers.json")
    prior = []
    if os.path.exists(rec_path):
        with open(rec_path) as fh: prior = json.load(fh).get("drivers", [])
    names = {d["name"] for d in installed}
    merged = [d for d in prior if d["name"] not in names] + installed
    with open(rec_path, "w") as fh:
        json.dump({"format": 1, "drivers": merged}, fh, indent=2)
    return installed

def main(argv=None):
    ap = argparse.ArgumentParser(prog="flarium-aird")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("detect"); p.add_argument("--sysfs", default="/sys")
    for name in ("list", "match"):
        p = sub.add_parser(name); p.add_argument("--packages", required=True)
        p.add_argument("--sysfs", default="/sys")
    p = sub.add_parser("install"); p.add_argument("--root", required=True)
    p.add_argument("packages", nargs="+")
    p = sub.add_parser("build"); p.add_argument("src"); p.add_argument("out")
    a = ap.parse_args(argv)
    if a.cmd == "detect":
        print(json.dumps(detect(a.sysfs), indent=2))
    elif a.cmd in ("list", "match"):
        rows = catalog(a.packages, detect(a.sysfs))
        if a.cmd == "match": rows = [r for r in rows if r["matched"]]
        print(json.dumps(rows, indent=2))
    elif a.cmd == "install":
        print(json.dumps(install(a.root, a.packages), indent=2))
    elif a.cmd == "build":
        meta = build_aird(a.src, a.out)
        print(f"built {a.out}: {meta['name']} {meta.get('version')} "
              f"({len(meta['file_hashes'])} files, hashes recorded)")
    return 0

if __name__ == "__main__":
    sys.exit(main())
