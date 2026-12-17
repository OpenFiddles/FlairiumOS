#!/usr/bin/env python3
"""aircake: the FlairiumOS package manager (Python 3, stdlib only).

Packages live in public repositories: the main mirror is the GitHub repo
OpenFiddles/Flairium-KDE (Flairium's KDE desktop, apps and theme packages),
with the Bitbucket repo openfiddles/flairium-packages supplying converted
Alpine app packages as an enabled source. One folder per package under
packages/, an index.json at the root, and a package.json in each folder. A
package ships a files/ payload tree that mirrors its install root; aircake
never runs package code. See docs/aircake.md for the format, the
sources/mirrors model and the trust model.
"""
import argparse, base64, difflib, hashlib, io, json, os, platform, re, shutil, ssl, stat, time
import subprocess, sys, urllib.error, urllib.parse, urllib.request, zipfile
from pathlib import Path

# AirCake is universal: one Python 3 stdlib-only file, runs anywhere
# python3 does (FlairiumOS, any Linux, macOS, Termux). AirP creates
# .airp packages; AirCake installs/manages them. Separate tools.
VERSION = "0.1.0"

# The main package repository: the public GitHub repo OpenFiddles/Flairium-KDE,
# one folder per package under packages/, .airp releases under releases/ and
# index.json at its root. Converted Alpine app packages come from the enabled
# source in /etc/aircake/sources.json. `aircake change <url-or-spec>` points the
# main mirror elsewhere, and extra sources (disabled by default) are managed
# with `aircake source ...`.
DEFAULT_INDEX = "github:OpenFiddles/Flairium-KDE@main"
PACKAGE_PREFIX = "packages"
# Tokens are optional now that the repository is public; they only matter for
# a private mirror. Tokens are read from the environment only: never written
# to disk or echoed.
TOKEN_VARS = {"bitbucket": "AIRCAKE_BITBUCKET_TOKEN", "github": "AIRCAKE_TOKEN", "gitlab": "AIRCAKE_TOKEN"}
# Unpack safety caps: a package bigger than this is refused, not extracted.
MAX_PACKAGE_BYTES = 512 * 1024 * 1024
MAX_PACKAGE_FILES = 10000
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._+-]*$")

def root_prefix() -> Path:
    """AIRCAKE_ROOT prefixes every system path (tests run unprivileged)."""
    return Path(os.getenv("AIRCAKE_ROOT") or "/")

def paths() -> dict:
    root = root_prefix()
    base = root / "var/lib/aircake"
    install = root / "usr/local"
    return {
        "base": base,
        "db": base / "db.json",
        "manifest": base / "aircake.json",
        "lock": base / "aircake-lock.json",
        "staging": base / "staging",
        "packages": root / "opt/aircake",
        "system": root,
        "install": install,
        "bin": install / "bin",
        "apps": install / "share/applications",
        "icons": install / "share/icons/hicolor/scalable/apps",
        "config": Path(os.getenv("AIRCAKE_CONF") or root / "etc/aircake.conf"),
        "sources": root / "etc/aircake/sources.json",
        "index_cache": base / "index-cache.json",
    }

def read_config(path: Path = None) -> dict:
    config = {}
    try:
        text = (path or paths()["config"]).read_text()
    except OSError:
        return config
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        config[key.strip().lower()] = value.strip().strip("\"'").strip("'")
    return config

def load_json(path: Path, default):
    return json.loads(path.read_text()) if path.exists() else default

def save_json(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(path)

# ---------------------------------------------------------------- versions

def version_key(version: str) -> tuple:
    """Comparable key: numeric segments compare as numbers, text after them."""
    parts = re.findall(r"\d+|[a-zA-Z]+", str(version))
    return tuple((0, int(p), "") if p.isdigit() else (1, 0, p.lower()) for p in parts)

def compare_versions(a: str, b: str) -> int:
    ka, kb = version_key(a), version_key(b)
    pad = (0, 0, "")
    ka += (pad,) * (len(kb) - len(ka))
    kb += (pad,) * (len(ka) - len(kb))
    return (ka > kb) - (ka < kb)

def satisfies(version: str, spec: str) -> bool:
    """A range like '>=1.2,<2' (empty means any version)."""
    for clause in str(spec or "").split(","):
        clause = clause.strip()
        if not clause:
            continue
        m = re.match(r"^(>=|<=|==|!=|>|<|=)?\s*(\S+)$", clause)
        if not m:
            raise ValueError(f"Bad version range: {spec!r}")
        op, want = m.group(1) or "==", m.group(2)
        cmp = compare_versions(version, want)
        ok = {">=": cmp >= 0, "<=": cmp <= 0, ">": cmp > 0, "<": cmp < 0,
              "==": cmp == 0, "=": cmp == 0, "!=": cmp != 0}[op]
        if not ok:
            return False
    return True

# ---------------------------------------------------------------- metadata

def normalize_meta(raw: dict, where: str = "package") -> dict:
    """Validate package.json / index-entry metadata (format 2, legacy ok)."""
    if not isinstance(raw, dict):
        raise ValueError(f"{where}: metadata is not an object")
    meta = dict(raw)
    name = str(meta.get("name") or "").strip().lower()
    if not NAME_RE.match(name):
        raise ValueError(f"{where}: bad or missing package name {meta.get('name')!r}")
    meta["name"] = name
    version = str(meta.get("version") or "0.0.0").strip()
    if not re.match(r"^[0-9][0-9A-Za-z.+-]*$", version):
        raise ValueError(f"{where}: bad version {version!r}")
    meta["version"] = version
    meta["format"] = int(meta.get("format") or 1)
    meta["release"] = int(meta.get("release") or 1)
    arch = meta.get("arch") or ["any"]
    meta["arch"] = [str(a) for a in arch] if isinstance(arch, list) else [str(arch)]
    for key in ("license", "maintainer", "homepage", "description", "icon"):
        meta[key] = str(meta.get(key) or "")
    requires = meta.get("requires") or {}
    if isinstance(requires, list):  # legacy: ["libfoo", ...]
        requires = {str(r): "" for r in requires}
    if not isinstance(requires, dict):
        raise ValueError(f"{where}: requires must be an object or a list")
    meta["requires"] = {str(k).lower(): str(v or "") for k, v in requires.items()}
    # Driver packages (.aird, docs/aird.md): kind + hardware match rules
    # ride along so the installer can offer selectable AirDrivers.
    meta["kind"] = str(meta.get("kind") or "app")
    if meta["kind"] not in ("app", "driver", "desktop", "runtime"):
        raise ValueError(f"{where}: unknown package kind {meta['kind']!r}")
    scope = str(meta.get("scope") or "local").strip().lower()
    if scope not in ("local", "system"):
        raise ValueError(f"{where}: unknown package scope {meta.get('scope')!r}")
    meta["scope"] = scope
    hw = meta.get("hardware") or {}
    if not isinstance(hw, dict):
        raise ValueError(f"{where}: hardware must be an object")
    meta["hardware"] = hw
    for key in ("conflicts", "provides"):
        value = meta.get(key) or []
        meta[key] = [str(v).lower() for v in value] if isinstance(value, list) else [str(value).lower()]
    # External .airp artifact (docs/aircake.md): the index entry points at
    # a hosted .airp file (e.g. a GitHub Release asset) instead of a folder
    # in the index repo, so big packages never bloat the index bucket.
    # For url entries sha256 is the .airp FILE hash (folder entries use a
    # tree hash); it is required -- an unverifiable download is refused.
    url = str(meta.get("url") or "")
    if url:
        parsed = urllib.parse.urlparse(url)
        local = parsed.hostname in ("localhost", "127.0.0.1", "::1")
        if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
            raise ValueError(f"{where}: package url must be https:// (got {url!r})")
        if not url.split("?", 1)[0].endswith((".airp", ".aird")):
            raise ValueError(f"{where}: package url must point at a .airp/.aird file (got {url!r})")
        digest = str(meta.get("sha256") or "").lower()
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError(f"{where}: url package needs a sha256 file hash in the index")
        meta["url"], meta["sha256"] = url, digest
        if meta.get("size") is not None:
            meta["size"] = int(meta["size"])
            if meta["size"] <= 0:
                raise ValueError(f"{where}: bad package size {meta['size']}")
    return meta

def check_arch(meta: dict):
    machine = platform.machine()
    if "any" not in meta["arch"] and machine not in meta["arch"]:
        raise ValueError(
            f"{meta['name']} {meta['version']} is for {', '.join(meta['arch'])}, "
            f"this machine is {machine}")

def tree_hash_files(files: dict) -> str:
    """SHA-256 over sorted relpath + NUL + file bytes (the index tree hash)."""
    h = hashlib.sha256()
    for rel in sorted(files):
        h.update(rel.encode())
        h.update(b"\0")
        h.update(files[rel])
    return h.hexdigest()

def tree_hash_dir(folder: Path) -> str:
    files = {}
    for p in sorted(folder.rglob("*")):
        if p.is_file() and not p.is_symlink():
            files[p.relative_to(folder).as_posix()] = p.read_bytes()
    return tree_hash_files(files)

# ------------------------------------------------------------------- forges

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
        """The main mirror: the environment wins, then the config, then default."""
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
        headers = {"User-Agent": f"AirCake-FlairiumOS/2.0 (musl; {platform.machine()}; Plasma6)"}
        headers.update(self._auth(host))
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), context=self.ssl_ctx, timeout=30) as r:
                chunks, got = [], 0
                total = int(r.headers.get("Content-Length") or 0)
                while True:
                    chunk = r.read(65536)
                    if not chunk:
                        break
                    chunks.append(chunk); got += len(chunk)
                    if sys.stderr.isatty() and total > 262144:
                        print(f"\r[AirCake] downloading {got // 1024}/{total // 1024} KiB",
                              end="", file=sys.stderr, flush=True)
                if sys.stderr.isatty() and total > 262144:
                    print(file=sys.stderr)
                return b"".join(chunks)
        except urllib.error.HTTPError as e:
            if host == "bitbucket" and e.code in (401, 403, 404):
                if self.tokens.get("bitbucket"):
                    raise ValueError(
                        "Bitbucket rejected the token (HTTP %d). Check %s: it must be an Atlassian "
                        "API token with the read:repository:bitbucket scope." % (e.code, self.token_var("bitbucket")))
                raise ValueError(
                    "Bitbucket said no (HTTP %d). The openfiddles/flairium-packages repository is "
                    "public, so this mirror may be private or wrong: check the index in "
                    "/etc/aircake.conf, or set %s to an Atlassian API token with the "
                    "read:repository:bitbucket scope." % (e.code, self.token_var("bitbucket")))
            raise

    def parse(self, raw: str) -> tuple:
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

    def read_index_spec(self, spec: str) -> dict:
        """One source's index: a forge spec, or a plain https://.../index.json."""
        if spec.startswith(("https://", "http://")):
            data = json.loads(self._get(spec, "generic").decode("utf-8"))
        else:
            data = json.loads(self.fetch_raw(spec, "index.json"))
        packages = data.get("packages", data)
        if not isinstance(packages, dict):
            raise ValueError(f"Index at {spec} has no packages object")
        return packages

    def fetch_archive(self, entry: dict) -> tuple:
        """(zip bytes, pinned commit, prefix inside the zip) for one package."""
        source = entry.get("source")
        if not source:
            raise ValueError(f"Package {entry.get('name')} has no source to fetch from")
        host, owner, repo, ref, sub = self.parse(source)
        sha = self.get_sha(host, owner, repo, ref)
        return self.fetch_zip(host, owner, repo, sha), sha, self.prefix(host, sub)

    def fetch_url_airp(self, entry: dict) -> bytes:
        """Download an external .airp and verify size + file sha256.

        The index (small, on Bitbucket) is the trust anchor: whatever host
        serves the bytes (GitHub Releases, a mirror, ...), they must match
        the hash the index pinned, or nothing is unpacked.
        """
        url = entry["url"]
        print(f"[AirCake] Fetching {entry['name']} {entry['version']} from {url}")
        data = self._get(url, "generic")
        if len(data) > MAX_PACKAGE_BYTES + 16 * 1024 * 1024:
            raise ValueError(f"{entry['name']}: downloaded .airp is too large")
        if entry.get("size") and len(data) != entry["size"]:
            raise ValueError(
                f"{entry['name']}: size mismatch (index says {entry['size']} bytes, "
                f"downloaded {len(data)}). Refusing to install.")
        actual = hashlib.sha256(data).hexdigest()
        if actual != entry["sha256"]:
            raise ValueError(
                f"{entry['name']}: .airp hash mismatch (index says "
                f"{entry['sha256'][:12]}…, downloaded {actual[:12]}…). "
                "Refusing to install.")
        return data

# ------------------------------------------------------------------ sources

def load_sources() -> list:
    data = load_json(paths()["sources"], {"sources": []})
    return data.get("sources", []) if isinstance(data, dict) else []

def save_sources(sources: list):
    save_json(paths()["sources"], {"sources": sources})

CACHE_TTL = 24 * 3600

def _index_specs(client: ForgeClient) -> list:
    specs = [("main", client.index_spec())]
    specs += [(s["name"], s["spec"]) for s in load_sources() if s.get("enabled")]
    return specs

def merged_index(client: ForgeClient, refresh: bool = False) -> dict:
    """Main mirror first (it wins name clashes), then enabled extra sources.

    Extra sources are disabled by default and contribute nothing until the
    user enables them. Every entry remembers which source it came from.
    The merged index is cached for 24h (`aircake update` refreshes it);
    offline, a stale cache is used with a warning instead of failing.
    """
    specs = _index_specs(client)
    cache_path = paths()["index_cache"]
    cached = load_json(cache_path, None)
    if cached and cached.get("specs") == [list(x) for x in specs] and not refresh:
        if time.time() - cached.get("fetched_at", 0) < CACHE_TTL:
            return cached["packages"]
    try:
        merged = _fetch_merged_index(client, specs)
    except Exception:
        if cached and cached.get("specs") == [list(x) for x in specs]:
            print("[AirCake] WARNING: could not refresh the index; "
                  "using the cached copy.", file=sys.stderr)
            return cached["packages"]
        raise
    save_json(cache_path, {"fetched_at": time.time(),
                           "specs": [list(x) for x in specs],
                           "packages": merged})
    return merged

def _fetch_merged_index(client: ForgeClient, specs: list) -> dict:
    merged = {}
    for source_name, spec in specs:
        for name, entry in client.read_index_spec(spec).items():
            if name in merged:
                continue
            if not isinstance(entry, dict):
                entry = {"name": name, "source": entry}
            entry = normalize_meta({**entry, "name": entry.get("name") or name},
                                   where=f"index entry {name}")
            entry["_source"] = spec
            entry["_source_name"] = source_name
            merged[entry["name"]] = entry
    return merged

def change_main_mirror(spec: str):
    """`aircake change <url-or-spec>`: rewrite index= in the config file."""
    if not (spec.startswith(("https://", "http://")) or (":" in spec and "/" in spec)):
        raise ValueError(f"Not an index URL or repository spec: {spec}")
    config_path = paths()["config"]
    lines = config_path.read_text().splitlines() if config_path.exists() else []
    out, done = [], False
    for line in lines:
        if re.match(r"^\s*index\s*=", line):
            if not done:
                out.append(f"index = {spec}")
                done = True
            continue
        out.append(line)
    if not done:
        out.append(f"index = {spec}")
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text("\n".join(out) + "\n")
    print(f"[AirCake] Main mirror is now {spec}")
    if os.getenv("AIRCAKE_INDEX"):
        print("[AirCake] Note: AIRCAKE_INDEX is set and overrides the config file.")

def source_name_for(spec: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", spec.lower()).strip("-")
    return slug[-40:].strip("-") or "source"

TRUST_WARNING = ("[AirCake] WARNING: you are trusting this source's packages. "
                 "aircake verifies hashes and never runs install scripts, but "
                 "the programs themselves come from that source.")

def cmd_source(args):
    sources = load_sources()
    if args.action == "list":
        if not sources:
            print("No extra sources. The main mirror is the only source.")
        for s in sources:
            print(f"{s['name']:<24} {'enabled' if s.get('enabled') else 'disabled':<9} {s['spec']}")
        return
    if args.action == "add":
        name = (args.name or source_name_for(args.spec)).lower()
        if any(s["name"] == name for s in sources):
            raise ValueError(f"A source named {name} already exists")
        if any(s["spec"] == args.spec for s in sources):
            raise ValueError(f"That source is already added")
        sources.append({"name": name, "spec": args.spec, "enabled": bool(args.enable)})
        save_sources(sources)
        print(f"[AirCake] Added source {name} ({'enabled' if args.enable else 'disabled by default'})")
        if args.enable:
            print(TRUST_WARNING)
        return
    match = [s for s in sources if s["name"] == args.name.lower()]
    if not match:
        raise ValueError(f"No extra source named {args.name}")
    if args.action == "remove":
        save_sources([s for s in sources if s is not match[0]])
        print(f"[AirCake] Removed source {args.name}")
    elif args.action in ("enable", "disable"):
        match[0]["enabled"] = args.action == "enable"
        save_sources(sources)
        print(f"[AirCake] Source {args.name} {args.action}d")
        if args.action == "enable":
            print(TRUST_WARNING)

# ----------------------------------------------------------------- resolver

def not_found(name: str, index: dict) -> ValueError:
    close = difflib.get_close_matches(name, sorted(index), n=3, cutoff=0.6)
    hint = f" Did you mean: {', '.join(close)}?" if close else ""
    return ValueError(f"Package '{name}' not found in any enabled source.{hint}")

def resolve(names: list, index: dict, installed: dict) -> list:
    """Dependency order (deps first) for names, against the merged index.

    Checks arch, version ranges, conflicts and cycles. A dependency that is
    already installed at a satisfying version is left out of the plan.
    """
    providers = {}
    for entry in index.values():
        for virtual in entry["provides"]:
            providers.setdefault(virtual, entry)
    plan, selected, visiting = [], {}, []

    def entry_for(name: str) -> dict:
        if name in index:
            return index[name]
        if name in providers:
            return providers[name]
        raise not_found(name, index)

    def visit(name: str, spec: str, explicit: bool):
        entry = entry_for(name)
        real = entry["name"]
        if real in visiting:
            cycle = " -> ".join(visiting[visiting.index(real):] + [real])
            raise ValueError(f"Dependency cycle: {cycle}")
        if not satisfies(entry["version"], spec):
            raise ValueError(
                f"{name} {entry['version']} does not satisfy {spec!r} "
                f"(required by {visiting[-1] if visiting else 'you'})")
        if real in selected:
            return
        if not explicit and real in installed and satisfies(installed[real]["version"], spec):
            return
        check_arch(entry)
        visiting.append(real)
        for dep, dep_spec in entry["requires"].items():
            visit(dep, dep_spec, explicit=False)
        visiting.pop()
        for clash in entry["conflicts"]:
            other = entry_for(clash)["name"] if clash in index or clash in providers else clash
            if other in selected or (other in installed and other != real):
                raise ValueError(f"{real} conflicts with {other}")
        selected[real] = entry
        plan.append(entry)

    for name in names:
        visit(name.lower(), "", explicit=True)
    return plan

# -------------------------------------------------------------- safe unpack

def extract_zip(data: bytes, dest: Path, prefix: str = "", strip_root: bool = True) -> str:
    """Extract a package archive into staging, refusing anything unsafe.

    Rejects absolute/.. paths, symlinks, hardlinks, devices and fifos, and
    caps file count and total uncompressed size. Returns the archive digest.
    """
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    want = tuple(Path(prefix).parts) if prefix else ()
    total = count = 0
    seen = set()
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for item in zf.infolist():
            name = item.filename
            parts = tuple(p for p in name.split("/") if p not in ("", "."))
            if name.startswith(("/", "\\")) or ".." in parts or re.match(r"^[a-zA-Z]:", name):
                raise ValueError(f"Unsafe path in archive: {name}")
            mode = item.external_attr >> 16
            kind = stat.S_IFMT(mode) if mode else 0
            if kind and kind not in (stat.S_IFREG, stat.S_IFDIR):
                raise ValueError(f"Refusing non-regular file in archive: {name} "
                                 "(symlinks, devices and fifos are not allowed)")
            if item.is_dir() or not parts:
                continue
            # Forge zipballs wrap everything in a root folder; a .airp
            # package keeps package.json at the archive root instead.
            rel = parts[1:] if strip_root and len(parts) > 1 else parts
            if want:
                if rel[:len(want)] == want:
                    rel = rel[len(want):]
                elif parts[:len(want)] == want:
                    rel = parts[len(want):]
                else:
                    continue
            if not rel:
                continue
            rel_posix = "/".join(rel)
            if rel_posix in seen:
                raise ValueError(f"Duplicate file in archive: {rel_posix}")
            seen.add(rel_posix)
            count += 1
            total += item.file_size
            if count > MAX_PACKAGE_FILES or total > MAX_PACKAGE_BYTES:
                raise ValueError("Package archive is too large to unpack safely")
            out = dest.joinpath(*rel)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(zf.read(item))
            out.chmod((mode & 0o777) or 0o644)
    return hashlib.sha256(data).hexdigest()

# ------------------------------------------------------------------ payload

def _rewrite_exec(value: str, bin_names: set, bin_dir: Path = None) -> str:
    """Point the first token of Exec=/TryExec= at the installed binary."""
    parts = value.split()
    if parts and Path(parts[0]).name in bin_names:
        parts[0] = str((bin_dir or paths()["bin"]) / Path(parts[0]).name)
    return " ".join(parts)

def payload_files(tree: Path, meta: dict) -> list:
    """[(staged file, install-root-relative path, mode)] for one package.

    Preferred layout: files/ mirrors the install root (meaning / for scope
    system, /usr/local otherwise). Legacy layout (the original hello): a
    binary named like the package, *.desktop launchers and an icon at the
    package root. aircake.sh is never run.
    """
    p = paths()
    scope = str(meta.get("scope") or "local").lower()
    install_root = p["system"] if scope == "system" else p["install"]
    files_dir = tree / "files"
    payload = []
    if files_dir.is_dir():
        for staged in sorted(files_dir.rglob("*")):
            if staged.is_symlink():
                raise ValueError(f"Refusing symlink in payload: {staged.name}")
            if staged.is_file():
                rel = staged.relative_to(files_dir)
                mode = staged.stat().st_mode & 0o777
                if rel.parts[0] == "bin" or (scope == "system" and
                        ("bin" in rel.parts[:-1] or "sbin" in rel.parts[:-1])):
                    mode |= 0o111
                payload.append((staged, rel, mode or 0o644))
    if not payload and scope == "system":
        raise ValueError(
            f"{meta['name']}: system-scope package must ship a files/ payload "
            "tree that mirrors /")
    if not payload:
        name = meta["name"]
        binary = tree / name
        if binary.is_file():
            payload.append((binary, Path("bin") / name, 0o755))
        wanted_icons = {name, Path(meta["icon"]).stem if meta["icon"] else ""}
        for desktop in sorted(tree.glob("*.desktop")):
            payload.append((desktop, Path("share/applications") / f"aircake-{desktop.name}", 0o644))
            for line in desktop.read_text(errors="replace").splitlines():
                key, sep, value = line.partition("=")
                if sep and key == "Icon":
                    wanted_icons.add(Path(value.strip()).stem)
        for icon in sorted(tree.glob("*.svg")) + sorted(tree.glob("*.png")):
            if icon.stem in wanted_icons:
                payload.append((icon, Path("share/icons/hicolor/scalable/apps") / icon.name, 0o644))
    if not payload:
        if (tree / "aircake.sh").exists():
            raise ValueError(
                f"{meta['name']} only ships an aircake.sh install script, and aircake "
                "no longer runs package code. Ship a files/ payload tree instead "
                "(see docs/aircake.md).")
        raise ValueError(f"{meta['name']} has no installable payload (no files/ tree)")
    # Launcher Exec= lines point at the binary this package installs.
    bin_names = {rel.name for _, rel, _ in payload
                 if "bin" in rel.parts[:-1] or "sbin" in rel.parts[:-1]}
    bin_dir = install_root / "bin"
    rewritten = []
    for staged, rel, mode in payload:
        if rel.suffix == ".desktop" and bin_names:
            text = "\n".join(
                f"{k}={_rewrite_exec(v.strip(), bin_names, bin_dir)}" if sep and k in ("Exec", "TryExec") else line
                for line in staged.read_text(errors="replace").splitlines()
                for k, sep, v in [line.partition("=")]) + "\n"
            fixed = staged.with_name(staged.name + ".aircake-fixed")
            fixed.write_text(text)
            staged = fixed
        rewritten.append((staged, rel, mode))
    return rewritten

def _prune_empty_parents(parent: Path, stop: Path):
    """Remove empty directories left by a package, stopping at its root."""
    while parent != stop and stop in parent.parents:
        try:
            parent.rmdir()
        except OSError:
            break
        parent = parent.parent

def refresh_sycoca():
    # A build chroot without /dev/null (unprivileged mknod is refused) cannot
    # open DEVNULL; the desktop rebuilds the cache when the session starts.
    if (shutil.which("kbuildsycoca6") and not os.getenv("AIRCAKE_ROOT")
            and os.path.exists("/dev/null")):
        try:
            subprocess.run(["kbuildsycoca6", "--noincremental"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass

# ------------------------------------------------------------- ownership DB

def _migrate_v1_lock() -> dict:
    """Adopt packages aircake v1 installed, recorded only in the lockfile.

    v1 kept no db.json: aircake-lock.json maps a source key
    (``bitbucket:owner/repo/name``) to ref/commit/archive hash/files.
    Without this, upgrading aircake orphans every v1 package — its files
    stay on disk while ``installed``/``verify``/``remove`` see nothing.
    Name/version come from the lock when present, else from the package
    folder v1 left under /opt/aircake, else the key's last component.
    """
    p = paths()
    lock = load_json(p["lock"], {"packages": {}}).get("packages", {})
    packages = {}
    for key, record in lock.items():
        if not isinstance(record, dict):
            continue
        name = record.get("name") or key.rstrip("/").rsplit("/", 1)[-1]
        version = record.get("version") or ""
        if not version:
            # bitbucket:openfiddles/flairium-packages/hello ->
            # /opt/aircake/openfiddles/flairium-packages/hello/package.json
            rel = key.split(":", 1)[-1]
            meta = load_json(p["packages"] / rel / "package.json", {})
            version = meta.get("version") or "0"
            name = meta.get("name") or name
        files = []
        for raw in record.get("files", []):
            dest = Path(raw)
            if not dest.is_absolute() or ".." in dest.parts:
                continue
            on_disk = root_prefix() / str(dest).lstrip("/")
            digest, mode = "", "0644"
            if on_disk.is_file():
                digest = hashlib.sha256(on_disk.read_bytes()).hexdigest()
                mode = oct(on_disk.stat().st_mode & 0o777)
            # v2 records carry the AIRCAKE_ROOT prefix; match that shape.
            files.append({"path": str(on_disk), "sha256": digest, "mode": mode})
        ref = record.get("ref") or "main"
        packages[name] = {
            "name": name, "version": version, "release": 1,
            "source": f"{key}@{ref}", "commit": record.get("commit", ""),
            "archive_sha256": record.get("sha256", ""),
            "reason": "explicit", "requires": {}, "conflicts": [],
            "provides": [], "files": files, "migrated_from": "v1-lock",
        }
    if packages:
        save_db(packages)
    return packages

def load_db() -> dict:
    packages = load_json(paths()["db"], {"packages": {}}).get("packages", {})
    # sync_compat_files clears the lock when the last package is removed,
    # so an empty db beside a non-empty lock can only mean a v1 install.
    return packages or _migrate_v1_lock()

def save_db(packages: dict):
    save_json(paths()["db"], {"format": 2, "packages": packages})

def sync_compat_files(packages: dict):
    """Keep the old manifest/lockfile shapes updated alongside db.json."""
    p = paths()
    manifest = load_json(p["manifest"], {"os": "FlairiumOS", "de": "Plasma6",
                                         "libc": "musl", "arch": platform.machine(),
                                         "dependencies": {}})
    lock = {"packages": {}}
    manifest["dependencies"] = {}
    for record in packages.values():
        source = record.get("source") or record["name"]
        key, _, ref = source.rpartition("@")
        key = key or source
        manifest["dependencies"][key] = ref or "main"
        lock["packages"][key] = {
            "name": record["name"], "version": record["version"],
            "ref": ref or "main", "commit": record.get("commit", ""),
            "sha256": record.get("archive_sha256", ""),
            "files": [f["path"] for f in record["files"]],
        }
    save_json(p["manifest"], manifest)
    save_json(p["lock"], lock)

def install_entry(client: ForgeClient, entry: dict, reason: str, index: dict,
                  depth: int = 0) -> dict:
    """Stage, verify, then place one package; roll back on any failure."""
    p = paths()
    name = entry["name"]
    airp_path = entry.get("_airp_path")
    url_airp = bool(entry.get("url")) and not airp_path
    if url_airp:
        # External .airp (index url + file sha256): fetch, verify the file
        # hash, then the exact same safe unpack / payload-hash / ownership
        # path as a local .airp. No forge zipball, no folder tree hash.
        data = client.fetch_url_airp(entry)
        commit = entry["sha256"]
        prefix = ""
    elif airp_path:
        # A local .airp file (docs/airp.md): zip with package.json at the
        # root and a files/ payload. Same safe unpack, hash and ownership
        # rules as a fetched package; no forge, no network.
        data = Path(airp_path).read_bytes()
        commit = hashlib.sha256(data).hexdigest()
        prefix = ""
    else:
        data, commit, prefix = client.fetch_archive(entry)
    stage = p["staging"] / name
    try:
        archive_digest = extract_zip(data, stage, prefix, strip_root=not (airp_path or url_airp))
        if entry.get("sha256") and not airp_path and not url_airp:
            actual = tree_hash_dir(stage)
            if actual != entry["sha256"]:
                raise ValueError(
                    f"{name}: package tree hash mismatch (index says "
                    f"{entry['sha256'][:12]}…, downloaded {actual[:12]}…). "
                    "Refusing to install.")
        meta_file = stage / "package.json"
        inner_meta = None
        if meta_file.exists():
            inner_meta = normalize_meta(json.loads(meta_file.read_text()),
                                        where=f"{name} package.json")
            if inner_meta["name"] != name:
                raise ValueError(f"Package folder says {inner_meta['name']}, index says {name}")
            meta = {**entry, **inner_meta, "_source": entry.get("_source"),
                    "_source_name": entry.get("_source_name")}
        else:
            meta = entry
        scope = str(meta.get("scope") or "local").strip().lower()
        if scope not in ("local", "system"):
            raise ValueError(f"{name}: unknown package scope {scope!r}")
        if scope == "system":
            # Trust rule (docs/replacing-apk.md): system-scope packages never
            # install without a pinned hash. For folder and URL index entries
            # that hash is in the index; a local .airp must carry its payload
            # hash in package.json. No pinned hash means unsigned: refuse.
            if airp_path:
                if not (inner_meta and inner_meta.get("sha256")):
                    raise ValueError(
                        f"{name}: system-scope .airp is unsigned (package.json "
                        "has no sha256 payload hash); refusing to install.")
            elif not entry.get("sha256"):
                raise ValueError(
                    f"{name}: system-scope package is unsigned (index entry has "
                    "no sha256 hash); refusing to install.")
        check_arch(meta)
        if (airp_path or url_airp) and inner_meta and inner_meta.get("sha256"):
            payload_dir = stage / "files"
            actual = tree_hash_dir(payload_dir) if payload_dir.is_dir() else ""
            if actual != inner_meta["sha256"]:
                raise ValueError(
                    f"{name}: .airp payload hash mismatch (package.json says "
                    f"{str(inner_meta['sha256'])[:12]}…, archive holds {actual[:12]}…). "
                    "Refusing to install.")
        if depth == 0 and meta["requires"]:
            # Direct-spec installs learn their dependencies from the tree.
            for dep_entry in resolve(list(meta["requires"]), index, load_db()):
                if dep_entry["name"] != name:
                    install_entry(client, dep_entry, "dependency", index, depth + 1)
        payload = payload_files(stage, meta)
        packages = load_db()
        owners = {f["path"]: pkg for pkg, rec in packages.items() for f in rec["files"]}
        install_root = p["system"] if scope == "system" else p["install"]
        dests = [(staged, install_root / rel, mode) for staged, rel, mode in payload]
        for _, dest, _ in dests:
            owner = owners.get(str(dest))
            if owner and owner != name:
                raise ValueError(f"{dest} is already owned by {owner}; refusing to overwrite")
            if dest.exists() and not owner:
                raise ValueError(f"{dest} exists and no package owns it; refusing to overwrite")
        journal, created_dirs = [], []
        try:
            for staged, dest, mode in dests:
                parent = dest.parent
                while not parent.exists():
                    created_dirs.append(parent)
                    parent = parent.parent
                dest.parent.mkdir(parents=True, exist_ok=True)
                backup = None
                if dest.exists():
                    backup = stage / ".backup" / str(len(journal))
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dest, backup)
                shutil.copy2(staged, dest)
                dest.chmod(mode)
                journal.append((dest, backup))
        except BaseException:
            for dest, backup in reversed(journal):
                if backup:
                    shutil.copy2(backup, dest)
                else:
                    dest.unlink(missing_ok=True)
            raise
        old = packages.get(name, {})
        new_paths = {str(dest) for _, dest, _ in dests}
        old_scope = old.get("scope", "local")
        old_root = p["system"] if old_scope == "system" else p["install"]
        for old_file in old.get("files", []):  # upgrade: drop stale owned files
            if old_file["path"] not in new_paths:
                old_dest = Path(old_file["path"])
                old_dest.unlink(missing_ok=True)
                _prune_empty_parents(old_dest.parent, old_root)
        record = {
            "name": name, "version": meta["version"], "release": meta["release"],
            "scope": scope,
            "source": entry.get("source") or entry.get("url", ""), "url": entry.get("url", ""),
            "source_name": entry.get("_source_name", "main"),
            "commit": commit, "archive_sha256": archive_digest,
            "requires": meta["requires"], "provides": meta["provides"],
            "reason": old.get("reason", reason) if reason == "dependency" else reason,
            "files": [{"path": str(dest), "mode": mode,
                       "sha256": hashlib.sha256(dest.read_bytes()).hexdigest()}
                      for _, dest, mode in dests],
        }
        packages[name] = record
        save_db(packages)
        sync_compat_files(packages)
        keep = p["packages"] / name
        keep.mkdir(parents=True, exist_ok=True)
        if meta_file.exists():
            shutil.copy2(meta_file, keep / "package.json")
        refresh_sycoca()
        print(f"[AirCake] Installed {name} {meta['version']} "
              f"({len(dests)} file{'s' if len(dests) != 1 else ''}, {commit[:7]})")
        return record
    finally:
        shutil.rmtree(stage, ignore_errors=True)

def read_airp_meta(path: Path) -> dict:
    """Validated package.json from a local .airp file (docs/airp.md)."""
    try:
        with zipfile.ZipFile(path) as zf:
            raw = json.loads(zf.read("package.json").decode("utf-8"))
    except (zipfile.BadZipFile, KeyError) as e:
        raise ValueError(f"{path} is not a .airp package (no package.json at its root)") from e
    return normalize_meta(raw, where=f"{path} package.json")

def install_names(client: ForgeClient, names: list, index: dict, force: set = ()):
    installed = load_db()
    for entry in resolve(names, index, installed):
        reason = "explicit" if entry["name"] in names or entry["name"] in force else "dependency"
        install_entry(client, entry, reason, index)

def remove_package(name: str):
    packages = load_db()
    name = name.lower().rsplit("/", 1)[-1].split("@")[0]
    if name not in packages:
        # Accept a full source spec for a package installed under its name.
        match = [n for n, rec in packages.items() if rec.get("source", "").split("@")[0].endswith("/" + name)]
        if not match:
            raise ValueError(f"{name} is not installed")
        name = match[0]
    record = packages[name]
    provided = {name, *record.get("provides", [])}
    dependents = [n for n, rec in packages.items()
                  if n != name and provided & set(rec.get("requires", {}))]
    if dependents:
        raise ValueError(f"Cannot remove {name}: {', '.join(sorted(dependents))} "
                         f"{'requires' if len(dependents) == 1 else 'require'} it")
    scope = record.get("scope", "local")
    install_root = paths()["system"] if scope == "system" else paths()["install"]
    for f in record["files"]:
        dest = Path(f["path"])
        dest.unlink(missing_ok=True)
        _prune_empty_parents(dest.parent, install_root)
    del packages[name]
    save_db(packages)
    sync_compat_files(packages)
    shutil.rmtree(paths()["packages"] / name, ignore_errors=True)
    refresh_sycoca()
    print(f"[AirCake] Removed {name}")

# ------------------------------------------------------------ index builder

def build_index(root: Path) -> dict:
    """Read packages/*/package.json; emit a format 2 index with tree hashes."""
    spec = os.getenv("AIRCAKE_INDEX") or read_config().get("index") or DEFAULT_INDEX
    base = spec.split("@", 1)[0]
    packages = {}
    folder_root = root / PACKAGE_PREFIX
    for folder in sorted(folder_root.iterdir()) if folder_root.is_dir() else []:
        if not folder.is_dir():
            continue
        raw = load_json(folder / "package.json", None)
        if not isinstance(raw, dict) or not raw.get("name"):
            print(f"[AirCake] skip {folder.name}: no package.json with a name", file=sys.stderr)
            continue
        meta = normalize_meta(raw, where=f"{folder.name}/package.json")
        entry = {k: meta[k] for k in ("format", "name", "version", "release", "arch",
                                      "license", "maintainer", "homepage", "description",
                                      "icon", "requires", "conflicts", "provides",
                                      "kind", "scope", "hardware")}
        entry["format"] = 2
        if meta.get("url"):
            # External artifact stub: packages/<name>/package.json carries
            # url + file sha256 (+size); the .airp itself is hosted
            # elsewhere (GitHub Releases), never in this repo.
            entry["url"] = meta["url"]
            entry["sha256"] = meta["sha256"]
            if meta.get("size"):
                entry["size"] = meta["size"]
        else:
            entry["source"] = f"{base}/{folder.name}@main"
            entry["path"] = f"{PACKAGE_PREFIX}/{folder.name}"
            entry["sha256"] = tree_hash_dir(folder)
        packages[meta["name"]] = entry
    return {"format": 2, "generated_by": "aircake index", "packages": packages}

def print_index(packages: dict, needle: str = ""):
    shown = 0
    for name in sorted(packages):
        entry = packages[name]
        if needle and needle not in f"{name} {entry.get('description', '')}".lower():
            continue
        origin = "" if entry.get("_source_name") in (None, "main") else f"  [{entry['_source_name']}]"
        print(f"{name:<18} {entry.get('version', '?'):<9} {entry.get('description', '')}{origin}")
        shown += 1
    if not shown:
        print("No package matches." if needle else "The index is empty.")

def autoremove(dry_run: bool = False) -> list:
    """Dependency-reason packages nothing installed requires anymore."""
    packages = load_db()
    needed = set()
    for name, rec in packages.items():
        if rec.get("reason") == "explicit":
            needed.add(name)
        needed.update(rec.get("requires", {}))
    # provides: a needed virtual name keeps its provider
    for name, rec in packages.items():
        if needed & set(rec.get("provides", [])):
            needed.add(name)
    orphans = sorted(n for n, rec in packages.items()
                     if rec.get("reason") == "dependency" and n not in needed)
    if not orphans:
        print("Nothing to autoremove.")
        return []
    print("[AirCake] Orphaned dependencies: " + ", ".join(orphans))
    if dry_run:
        print("[AirCake] Dry run: nothing removed.")
        return orphans
    for name in orphans:
        remove_package(name)
    return orphans

COMMANDS = ["init", "update", "install", "remove", "upgrade", "outdated",
            "autoremove", "info", "installed", "verify", "list", "search",
            "change", "source", "fetch", "index", "completion"]

def completion_script(shell: str) -> str:
    cmds = " ".join(COMMANDS)
    if shell == "bash":
        return (f"_aircake() {{ local cur=${{COMP_WORDS[COMP_CWORD]}}; "
                "COMPREPLY=( $(compgen -W '" + cmds + " --yes --refresh' -- \"$cur\") ); }\n"
                "complete -F _aircake aircake\n")
    if shell == "zsh":
        return (f"#compdef aircake\n_arguments '1:command:({cmds})' "
                "'*:package:_files'\n")
    if shell == "fish":
        lines = [f"complete -c aircake -n '__fish_use_subcommand' -a {c}"
                 for c in COMMANDS]
        return "\n".join(lines) + "\n"
    raise ValueError(f"Unknown shell {shell!r} (want bash, zsh or fish)")

# --------------------------------------------------------------------- main

def main(argv=None, client: ForgeClient = None):
    p = argparse.ArgumentParser(prog="aircake", description="AirCake: the FlairiumOS package manager (universal, Python 3 stdlib only)")
    p.add_argument("--version", "-V", action="version", version=f"aircake {VERSION}")
    p.add_argument("-y", "--yes", action="store_true", help="answer yes to prompts")
    p.add_argument("--refresh", action="store_true", help="ignore the index cache")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("init")
    sub.add_parser("install").add_argument("pkg", nargs="*")
    sub.add_parser("remove").add_argument("pkg")
    sub.add_parser("upgrade").add_argument("pkg", nargs="?")
    sub.add_parser("info").add_argument("pkg")
    sub.add_parser("installed")
    sub.add_parser("verify").add_argument("pkg", nargs="?")
    sub.add_parser("change").add_argument("spec", help="new main mirror URL or repository spec")
    src = sub.add_parser("source")
    src.add_argument("action", choices=["add", "list", "enable", "disable", "remove"])
    src.add_argument("spec", nargs="?", help="source spec for add, name for enable/disable/remove")
    src.add_argument("--name")
    src.add_argument("--enable", action="store_true", help="enable immediately (default: disabled)")
    f = sub.add_parser("fetch")
    f.add_argument("pkg")
    f.add_argument("file")
    s = sub.add_parser("search")
    s.add_argument("query", nargs="*")
    sub.add_parser("list")
    sub.add_parser("update")
    sub.add_parser("outdated")
    ar = sub.add_parser("autoremove")
    ar.add_argument("--dry-run", action="store_true")
    sub.add_parser("completion").add_argument("shell", choices=["bash", "zsh", "fish"])
    i = sub.add_parser("index")
    i.add_argument("--root", default=".", help="checkout of flairium-packages")

    args = p.parse_args(argv)
    client = client or ForgeClient()
    if not args.cmd:
        installed = load_db()
        sources = load_sources()
        enabled = sum(1 for s in sources if s.get("enabled"))
        print("aircake — the FlairiumOS package manager")
        print(f"  {len(installed)} package(s) installed; main mirror "
              f"{client.index_spec()}; {enabled}/{len(sources)} extra source(s) enabled")
        print("  commands: " + " ".join(COMMANDS))
        print("  try: aircake update && aircake list")
        return
    paths_ = paths()
    try:
        if args.cmd == "init":
            paths_["base"].mkdir(parents=True, exist_ok=True)
            if not paths_["db"].exists():
                save_db({})
            if not paths_["manifest"].exists():
                sync_compat_files(load_db())
            print(f"Initialized AirCake ({platform.machine()}-musl / Plasma 6) at {paths_['base']}")
        elif args.cmd == "change":
            change_main_mirror(args.spec)
        elif args.cmd == "source":
            if args.action == "add" and not args.spec:
                raise ValueError("source add needs a URL or repository spec")
            if args.action in ("enable", "disable", "remove"):
                args.name = args.spec
                if not args.name:
                    raise ValueError(f"source {args.action} needs a source name")
            cmd_source(args)
        elif args.cmd == "fetch":
            print(client.fetch_raw(args.pkg, args.file))
        elif args.cmd in ("list", "search"):
            needle = " ".join(args.query).lower() if args.cmd == "search" else ""
            print_index(merged_index(client, refresh=args.refresh), needle)
        elif args.cmd == "index":
            root = Path(args.root).resolve()
            if not (root / PACKAGE_PREFIX).is_dir():
                raise ValueError(f"{root} has no {PACKAGE_PREFIX}/ directory.")
            index = build_index(root)
            save_json(root / "index.json", index)
            print(f"Wrote {root / 'index.json'} with {len(index['packages'])} package(s): "
                  f"{', '.join(sorted(index['packages'])) or 'none'}")
        elif args.cmd == "update":
            index = merged_index(client, refresh=True)
            print(f"[AirCake] Index updated: {len(index)} package(s) from "
                  f"{len(_index_specs(client))} source(s).")
        elif args.cmd == "outdated":
            index = merged_index(client, refresh=args.refresh)
            packages = load_db()
            stale = 0
            for name in sorted(packages):
                entry = index.get(name)
                if entry and (compare_versions(entry["version"], packages[name]["version"]) > 0
                              or (entry["version"] == packages[name]["version"]
                                  and entry["release"] > packages[name].get("release", 1))):
                    print(f"{name:<18} {packages[name]['version']} -> {entry['version']}")
                    stale += 1
            if not stale:
                print("Everything is up to date.")
        elif args.cmd == "autoremove":
            autoremove(dry_run=args.dry_run)
        elif args.cmd == "completion":
            print(completion_script(args.shell), end="")
        elif args.cmd == "installed":
            packages = load_db()
            if not packages:
                print("No packages installed.")
            for name in sorted(packages):
                rec = packages[name]
                print(f"{name:<18} {rec['version']:<9} {rec.get('reason', '')}")
        elif args.cmd == "info":
            index = merged_index(client, refresh=args.refresh)
            entry = index.get(args.pkg.lower())
            installed = load_db().get(args.pkg.lower())
            if not entry and not installed:
                raise not_found(args.pkg.lower(), index)
            shown = entry or installed
            for key in ("name", "version", "release", "arch", "license", "maintainer",
                        "homepage", "description", "scope", "requires", "conflicts", "provides",
                        "source", "url", "sha256", "size"):
                if shown.get(key) not in (None, "", [], {}):
                    print(f"{key:<12} {shown[key]}")
            print(f"{'installed':<12} {installed['version'] if installed else 'no'}")
        elif args.cmd == "verify":
            packages = load_db()
            names = [args.pkg.lower()] if args.pkg else sorted(packages)
            bad = 0
            for name in names:
                if name not in packages:
                    raise ValueError(f"{name} is not installed")
                problems = []
                for f in packages[name]["files"]:
                    dest = Path(f["path"])
                    if not dest.exists():
                        problems.append(f"missing {f['path']}")
                    elif hashlib.sha256(dest.read_bytes()).hexdigest() != f["sha256"]:
                        problems.append(f"changed {f['path']}")
                print(f"{name}: {'ok' if not problems else '; '.join(problems)}")
                bad += bool(problems)
            if bad:
                raise ValueError(f"{bad} package(s) failed verification")
        elif args.cmd == "install":
            if not args.pkg:  # reinstall everything the manifest names
                manifest = load_json(paths_["manifest"], {"dependencies": {}})
                args.pkg = [k.rsplit("/", 1)[-1] for k in manifest["dependencies"]]
                if not args.pkg:
                    print("Nothing to install.")
                    return
            # Local .airp files install without touching the index (their
            # dependencies, if any, still resolve from it).
            airps = [r for r in args.pkg if r.endswith(".airp")]
            rest = [r for r in args.pkg if not r.endswith(".airp")]
            index = merged_index(client, refresh=args.refresh) if rest else {}
            names, direct = [], []
            for raw in rest:
                if raw.lower() in index or (":" not in raw and "/" not in raw):
                    names.append(raw.lower())
                else:
                    direct.append(raw)
            if names:
                install_names(client, names, index)
            for raw in airps:
                path = Path(raw)
                if not path.is_file():
                    raise ValueError(f"{raw}: no such .airp file")
                meta = read_airp_meta(path)
                if meta.get("requires") and not index:
                    index = merged_index(client, refresh=args.refresh)
                entry = {**meta, "source": f"airp:{path}",
                         "_source": f"airp:{path}", "_source_name": "airp",
                         "_airp_path": str(path)}
                install_entry(client, entry, "explicit", index)
            for raw in direct:
                sub_name = raw.split("@")[0].rsplit("/", 1)[-1].lower()
                entry = normalize_meta({"name": sub_name, "source": raw})
                entry.update({"source": raw, "_source": raw, "_source_name": "direct"})
                install_entry(client, entry, "explicit", index)
        elif args.cmd == "upgrade":
            index = merged_index(client, refresh=args.refresh)
            packages = load_db()
            targets = [args.pkg.lower()] if args.pkg else sorted(packages)
            upgraded = 0
            for name in targets:
                if name not in packages:
                    raise ValueError(f"{name} is not installed")
                entry = index.get(name)
                if not entry:
                    print(f"{name}: not in any enabled source, skipping")
                    continue
                newer = compare_versions(entry["version"], packages[name]["version"]) > 0 or (
                    entry["version"] == packages[name]["version"]
                    and entry["release"] > packages[name].get("release", 1))
                if not newer:
                    print(f"{name} {packages[name]['version']} is up to date")
                    continue
                install_names(client, [name], index, force={name})
                upgraded += 1
            if targets and not upgraded:
                print("Everything is up to date.")
        elif args.cmd == "remove":
            remove_package(args.pkg)
    except PermissionError:
        sys.exit("Error: Run as root (or doas/sudo) to modify FlairiumOS system directories.")
    except Exception as e:
        sys.exit(f"Error: {e}")

if __name__ == "__main__":
    main()
