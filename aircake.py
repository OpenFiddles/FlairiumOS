#!/usr/bin/env python3
import argparse, base64, hashlib, io, json, os, platform, shutil, ssl, subprocess, sys, urllib.error, urllib.parse, urllib.request, zipfile
from pathlib import Path

BASE_DIR = Path("/var/lib/aircake")
PACKAGES_DIR = Path("/opt/aircake")
BIN_DIR = Path("/usr/local/bin")
APPS_DIR = Path("/usr/local/share/applications")
ICONS_DIR = Path("/usr/local/share/icons/hicolor/scalable/apps")
MANIFEST, LOCKFILE = BASE_DIR / "aircake.json", BASE_DIR / "aircake-lock.json"
# The FlairiumOS package repository: one private Bitbucket repo, one folder per
# package under packages/. index.json at its root lists every package.
DEFAULT_INDEX = "bitbucket:openfiddles/flairium-packages@main"
PACKAGE_PREFIX = "packages"
# Tokens are read from the environment only: never written to disk or echoed.
TOKEN_VARS = {"bitbucket": "AIRCAKE_BITBUCKET_TOKEN", "github": "AIRCAKE_TOKEN", "gitlab": "AIRCAKE_TOKEN"}
# Package sources: /etc/aircake.conf (see packages.conf in this repository).
# It names the index and the token variables; it never holds a token.
CONFIG_FILE = Path(os.getenv("AIRCAKE_CONF", "/etc/aircake.conf"))

def read_config(path: Path = CONFIG_FILE) -> dict:
    config = {}
    try:
        text = path.read_text()
    except OSError:
        return config
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        config[key.strip().lower()] = value.strip().strip("\"'").strip("'")
    return config

class ForgeClient:
    def __init__(self):
        self.config = read_config()
        self.tokens = {host: os.getenv(self.token_var(host)) for host in TOKEN_VARS}
        # Bitbucket API tokens use basic auth (email + token); a bearer header
        # also works, so AIRCAKE_BITBUCKET_USER switches to basic when set.
        self.bb_user = os.getenv(self.config.get("bitbucket_user_env", "AIRCAKE_BITBUCKET_USER"))
        ca = Path("/etc/ssl/certs/ca-certificates.crt")
        self.ssl_ctx = ssl.create_default_context(cafile=str(ca)) if ca.exists() else ssl.create_default_context()

    def token_var(self, host: str) -> str:
        """The environment variable that holds this host's token."""
        return self.config.get(f"{host}_token_env", TOKEN_VARS.get(host, "AIRCAKE_TOKEN"))

    def index_spec(self) -> str:
        """The package index: the environment wins, then the config, then the default."""
        return os.getenv("AIRCAKE_INDEX") or self.config.get("index") or DEFAULT_INDEX

    def _auth(self, host: str) -> dict:
        token = self.tokens.get(host)
        if not token:
            return {}
        if host == "bitbucket" and self.bb_user:
            pair = base64.b64encode(f"{self.bb_user}:{token}".encode()).decode()
            return {"Authorization": f"Basic {pair}"}
        return {"Authorization": f"Bearer {token}"}

    def _get(self, url: str, host: str = "github") -> bytes:
        headers = {"User-Agent": f"AirCake-FlairiumOS/1.0 (musl; {platform.machine()}; Plasma6)"}
        headers.update(self._auth(host))
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), context=self.ssl_ctx, timeout=30) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if host == "bitbucket":
                has_token = bool(self.tokens.get("bitbucket"))
                if e.code in (401, 403) and has_token:
                    raise ValueError(
                        "Bitbucket rejected the token (HTTP %d). Check %s: it must be an Atlassian "
                        "API token with the read:repository:bitbucket scope." % (e.code, self.token_var("bitbucket")))
                if e.code in (401, 403, 404) and not has_token:
                    raise ValueError(
                        "Bitbucket said no (HTTP %d). The flairium-packages repository is private, so "
                        "aircake needs a token: set %s to an Atlassian API token with the "
                        "read:repository:bitbucket scope." % (e.code, self.token_var("bitbucket")))
            raise

    def resolve_alias(self, raw: str) -> str:
        if "/" in raw or ":" in raw:
            return raw
        index = self.read_index()
        if raw not in index:
            raise ValueError(f"Package '{raw}' not found in the FlairiumOS index.")
        entry = index[raw]
        return entry["source"] if isinstance(entry, dict) else entry

    def read_index(self) -> dict:
        data = json.loads(self.fetch_raw(self.index_spec(), "index.json"))
        return data.get("packages", data)

    def parse(self, raw: str) -> tuple:
        raw = self.resolve_alias(raw)
        host, rest = raw.split(":", 1) if ":" in raw else ("github", raw)
        repo_path, ref = rest.split("@", 1) if "@" in rest else (rest, "main")
        parts = [p for p in repo_path.split("/") if p]
        if len(parts) < 2:
            raise ValueError(f"Not a repository path: {raw} (want owner/repo or workspace/repo/package)")
        return host.lower(), parts[0], parts[1], ref, "/".join(parts[2:])

    def prefix(self, host: str, sub: str) -> str:
        """Where the package's own files sit inside the repository."""
        return f"{PACKAGE_PREFIX}/{sub}" if host == "bitbucket" and sub else ""

    def fetch_raw(self, raw_spec: str, filepath: str) -> str:
        host, owner, repo, ref, sub = self.parse(raw_spec)
        path = f"{sub}/{filepath}" if sub else filepath
        if host == "github":
            url = f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/{path}"
        elif host == "bitbucket":
            url = f"https://api.bitbucket.org/2.0/repositories/{owner}/{repo}/src/{ref}/{path}"
        else:
            p, f = urllib.parse.quote(f"{owner}/{repo}", ""), urllib.parse.quote(path, "")
            url = f"https://gitlab.com/{p}/repository/files/{f}/raw?ref={ref}"
        return self._get(url, host).decode("utf-8")

    def get_sha(self, host: str, owner: str, repo: str, ref: str) -> str:
        if host == "github":
            return json.loads(self._get(f"https://api.github.com/repos/{owner}/{repo}/commits/{ref}", host))["sha"]
        if host == "bitbucket":
            return json.loads(self._get(f"https://api.bitbucket.org/2.0/repositories/{owner}/{repo}/commit/{ref}", host))["hash"]
        p = urllib.parse.quote(f"{owner}/{repo}", "")
        return json.loads(self._get(f"https://gitlab.com/{p}/repository/commits/{ref}", host))["id"]

    def fetch_zip(self, host: str, owner: str, repo: str, sha: str) -> bytes:
        if host == "github":
            return self._get(f"https://github.com/{owner}/{repo}/zipball/{sha}", host)
        if host == "bitbucket":
            return self._get(f"https://bitbucket.org/{owner}/{repo}/get/{sha}.zip", host)
        p = urllib.parse.quote(f"{owner}/{repo}", "")
        return self._get(f"https://gitlab.com/{p}/repository/archive.zip?sha={sha}", host)

def extract_zip(data: bytes, dest: Path, prefix: str = "") -> str:
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    base = dest.resolve()
    want = Path(prefix).parts if prefix else ()
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        root = zf.namelist()[0].split("/")[0]
        for item in zf.infolist():
            if item.is_dir():
                continue
            parts = Path(item.filename).parts
            if len(parts) < 2 or parts[0] != root:
                continue
            rel = parts[1:]
            if want:
                if tuple(rel[:len(want)]) != want:
                    continue
                rel = rel[len(want):]
            if not rel:
                continue
            out = base.joinpath(*rel)
            # Zip-slip guard: an entry called ../../etc/x must not leave dest.
            try:
                out.resolve().relative_to(base)
            except ValueError:
                raise ValueError(f"Unsafe path in archive: {item.filename}")
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(zf.read(item))
    return hashlib.sha256(data).hexdigest()

def _rewrite_exec(dest: Path, value: str) -> str:
    """Point the first token of Exec=/TryExec= at the file this package installed."""
    parts = value.split()
    if not parts:
        return value
    name = Path(parts[0]).name
    for cand in (dest / name, BIN_DIR / name):
        if name and cand.is_file():
            parts[0] = str(cand)
            break
    return " ".join(parts)

def integrate_plasma(dest: Path, name: str):
    APPS_DIR.mkdir(parents=True, exist_ok=True)
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    wanted = {name}
    for desktop in sorted(dest.glob("*.desktop")):
        out, icon = APPS_DIR / f"aircake-{desktop.name}", None
        lines = []
        for line in desktop.read_text(errors="replace").splitlines():
            key, sep, value = line.partition("=")
            if sep and key in ("Exec", "TryExec"):
                lines.append(f"{key}={_rewrite_exec(dest, value.strip())}")
            else:
                if sep and key == "Icon":
                    icon = Path(value.strip()).stem
                lines.append(line)
        out.write_text("\n".join(lines) + "\n")
        if icon:
            wanted.add(icon)
    # Icons copied under the name the launcher asks for, so Icon= resolves.
    for icon in list(dest.glob("*.svg")) + list(dest.glob("*.png")):
        if icon.stem in wanted:
            shutil.copy2(icon, ICONS_DIR / icon.name)
    refresh_sycoca()

PLASMA_DIRS = (BIN_DIR, APPS_DIR, ICONS_DIR)

def refresh_sycoca():
    if shutil.which("kbuildsycoca6"):
        subprocess.run(["kbuildsycoca6", "--noincremental"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def snapshot() -> dict:
    """What /usr/local holds now, so an install can record and undo its own files."""
    state = {}
    for d in PLASMA_DIRS:
        if not d.is_dir():
            continue
        for p in d.iterdir():
            try:
                state[str(p)] = p.lstat().st_mtime_ns
            except OSError:
                pass
    return state

def new_files(before: dict) -> list:
    return sorted(p for p, m in snapshot().items() if before.get(p) != m)

def drop_files(paths):
    """Remove installed files. missing_ok keeps this safe to run twice."""
    for path in paths or []:
        Path(path).unlink(missing_ok=True)

def legacy_files(name: str, dest: Path) -> list:
    """Files an older aircake left behind, found by where they point."""
    paths = [str(BIN_DIR / name)]
    if APPS_DIR.is_dir():
        for f in APPS_DIR.glob("aircake-*.desktop"):
            if str(dest) in f.read_text(errors="replace"):
                paths.append(str(f))
    if dest.is_dir():
        for icon in list(dest.glob("*.svg")) + list(dest.glob("*.png")):
            paths.append(str(ICONS_DIR / icon.name))
    return paths

def load_json(path: Path, default):
    return json.loads(path.read_text()) if path.exists() else default

def save_json(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")

def rollback(key: str, dest: Path, files, manifest: dict, lock: dict):
    """Undo a failed install: no manifest entry, no bin, no launcher, no tree."""
    print(f"[AirCake] Install of {key} failed, rolling back.", file=sys.stderr, flush=True)
    drop_files(files)
    manifest["dependencies"].pop(key, None)
    lock["packages"].pop(key, None)
    save_json(MANIFEST, manifest)
    save_json(LOCKFILE, lock)
    shutil.rmtree(dest, ignore_errors=True)
    refresh_sycoca()

def build_index(root: Path) -> dict:
    """Read packages/*/package.json and return the index that aircake search reads."""
    spec = os.getenv("AIRCAKE_INDEX") or read_config().get("index") or DEFAULT_INDEX
    base = spec.split("@", 1)[0]
    packages = {}
    folder_root = root / PACKAGE_PREFIX
    for folder in sorted(folder_root.iterdir()) if folder_root.is_dir() else []:
        if not folder.is_dir():
            continue
        meta = load_json(folder / "package.json", None)
        if not isinstance(meta, dict) or not meta.get("name"):
            print(f"[AirCake] skip {folder.name}: no package.json with a name", file=sys.stderr)
            continue
        packages[meta["name"]] = {
            "name": meta["name"],
            "version": meta.get("version", "0.0.0"),
            "description": meta.get("description", ""),
            "icon": meta.get("icon", ""),
            "requires": meta.get("requires", []),
            "source": f"{base}/{folder.name}@main",
            "path": f"{PACKAGE_PREFIX}/{folder.name}",
        }
    return {"generated_by": "aircake index", "packages": packages}

def print_index(packages: dict, needle: str = ""):
    shown = 0
    for name in sorted(packages):
        entry = packages[name] if isinstance(packages[name], dict) else {"description": packages[name]}
        text = f"{name} {entry.get('description', '')}".lower()
        if needle and needle not in text:
            continue
        print(f"{name:<18} {entry.get('version', '?'):<9} {entry.get('description', '')}")
        shown += 1
    if not shown:
        print("No package matches." if needle else "The index is empty.")

def main():
    p = argparse.ArgumentParser(prog="aircake", description="FlairiumOS Package Manager (musl + Plasma 6)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    sub.add_parser("install").add_argument("pkg", nargs="?")
    sub.add_parser("remove").add_argument("pkg")
    f = sub.add_parser("fetch")
    f.add_argument("pkg")
    f.add_argument("file")
    s = sub.add_parser("search")
    s.add_argument("query", nargs="*")
    sub.add_parser("list")
    i = sub.add_parser("index")
    i.add_argument("--root", default=".", help="checkout of flairium-packages")

    args, client = p.parse_args(), ForgeClient()
    try:
        if args.cmd == "init":
            if not MANIFEST.exists():
                save_json(MANIFEST, {"os": "FlairiumOS", "de": "Plasma6", "libc": "musl", "arch": platform.machine(), "dependencies": {}})
                print(f"Initialized AirCake ({platform.machine()}-musl / Plasma 6) at {BASE_DIR}")
        elif args.cmd == "fetch":
            print(client.fetch_raw(args.pkg, args.file))
        elif args.cmd == "list":
            print_index(client.read_index())
        elif args.cmd == "search":
            print_index(client.read_index(), " ".join(args.query).lower())
        elif args.cmd == "index":
            root = Path(args.root).resolve()
            if not (root / PACKAGE_PREFIX).is_dir():
                sys.exit(f"Error: {root} has no {PACKAGE_PREFIX}/ directory.")
            index = build_index(root)
            save_json(root / "index.json", index)
            print(f"Wrote {root / 'index.json'} with {len(index['packages'])} package(s): {', '.join(sorted(index['packages'])) or 'none'}")
        elif args.cmd == "install":
            manifest = load_json(MANIFEST, {"os": "FlairiumOS", "dependencies": {}})
            lock = load_json(LOCKFILE, {"packages": {}})
            if args.pkg:
                h, o, r, ref, sub = client.parse(args.pkg)
                targets = [(f"{h}:{o}/{r}" + (f"/{sub}" if sub else ""), ref)]
            else:
                targets = list(manifest["dependencies"].items())
            for key, ref in targets:
                h, o, r, _, sub = client.parse(f"{key}@{ref}")
                name = sub.rsplit("/", 1)[-1] if sub else r
                dest = PACKAGES_DIR / o / r / sub if sub else PACKAGES_DIR / o / r
                before = snapshot()
                try:
                    sha = client.get_sha(h, o, r, ref)
                    print(f"[AirCake] Installing {key} ({sha[:7]})...", flush=True)
                    digest = extract_zip(client.fetch_zip(h, o, r, sha), dest, client.prefix(h, sub))
                    if (dest / "aircake.sh").exists():
                        env = {**os.environ, "AIRCAKE_DEST": str(dest), "AIRCAKE_BIN": str(BIN_DIR), "AIRCAKE_APPS": str(APPS_DIR), "AIRCAKE_ARCH": platform.machine()}
                        subprocess.run(["/bin/sh", str(dest / "aircake.sh")], cwd=dest, env=env, check=True)
                    elif (dest / name).is_file():
                        (dest / name).chmod(0o755)
                        (BIN_DIR / name).unlink(missing_ok=True)
                        (BIN_DIR / name).symlink_to(dest / name)
                    integrate_plasma(dest, name)
                except BaseException:
                    rollback(key, dest, new_files(before), manifest, lock)
                    raise
                manifest["dependencies"][key] = ref
                lock["packages"][key] = {"ref": ref, "commit": sha, "sha256": digest, "files": new_files(before)}
                save_json(MANIFEST, manifest)
                save_json(LOCKFILE, lock)
        elif args.cmd == "remove":
            h, o, r, _, sub = client.parse(args.pkg)
            name = sub.rsplit("/", 1)[-1] if sub else r
            key = f"{h}:{o}/{r}" + (f"/{sub}" if sub else "")
            dest = PACKAGES_DIR / o / r / sub if sub else PACKAGES_DIR / o / r
            lock = load_json(LOCKFILE, {"packages": {}})
            manifest = load_json(MANIFEST, {"dependencies": {}})
            files = lock["packages"].get(key, {}).get("files")
            drop_files(files if files is not None else legacy_files(name, dest))
            manifest["dependencies"].pop(key, None)
            lock["packages"].pop(key, None)
            save_json(MANIFEST, manifest)
            save_json(LOCKFILE, lock)
            shutil.rmtree(dest, ignore_errors=True)
            refresh_sycoca()
            print(f"[AirCake] Removed {key}")
    except PermissionError:
        sys.exit("Error: Run as root (or doas/sudo) to modify FlairiumOS system directories.")
    except Exception as e:
        sys.exit(f"Error: {e}")

if __name__ == "__main__":
    main()
