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
import argparse, base64, contextlib, difflib, fnmatch, hashlib, io, json, os, platform, re, shutil, ssl, stat, time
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
# A writer lock older than this is stale even if its PID is still alive.
LOCK_STALE_SECONDS = 6 * 60 * 60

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
        "writer_lock": base / "writer.lock",
        "journal": base / "transaction.json",
        "transaction_dir": base / "transaction",
        "staging": base / "staging",
        "packages": root / "opt/aircake",
        "system": root,
        "install": install,
        "bin": install / "bin",
        "apps": install / "share/applications",
        "icons": install / "share/icons/hicolor/scalable/apps",
        "config": Path(os.getenv("AIRCAKE_CONF") or root / "etc/aircake.conf"),
        "sources": root / "etc/aircake/sources.json",
        "aircake_dir": root / "etc/aircake",
        "trusted_keys": root / "etc/aircake/trusted-keys",
        "index_cache": base / "index-cache.json",
        "index_history": base / "index-history",
        "receipts": base / "receipts.jsonl",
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
        key = key.strip().lower()
        value = value.strip().strip("\"'").strip("'")
        # trusted_key may be repeated to trust more than one key.
        if key == "trusted_key" and config.get(key):
            config[key] = config[key] + "," + value
        else:
            config[key] = value
    return config

def load_json(path: Path, default):
    return json.loads(path.read_text()) if path.exists() else default

def save_json(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    # db.json and index-cache.json are read by the non-root Store window too;
    # keep them readable whatever umask the root action inherited.
    try:
        os.chmod(tmp, 0o644)
    except OSError:
        pass
    tmp.replace(path)

def _fsync_dir(path: Path):
    try:
        fd = os.open(str(path), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass

def _fsync_path(path: Path):
    if path.is_symlink():
        return
    try:
        if path.is_dir():
            _fsync_dir(path)
        elif path.exists():
            fd = os.open(str(path), os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    except OSError:
        pass

def _write_json_durable(path: Path, data: dict):
    """Write JSON atomically and flush it to disk before replacing the old file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w") as f:
        f.write(json.dumps(data, indent=2) + "\n")
        f.flush()
        os.fsync(f.fileno())
    try:
        os.chmod(tmp, 0o644)
    except OSError:
        pass
    os.replace(tmp, path)
    _fsync_dir(path.parent)

# ------------------------------------------------------------- writer lock

class WriterLockError(RuntimeError):
    """Another live AirCake process holds the writer lock."""

def _pid_alive(pid) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True

def _read_lock_file(path: Path) -> tuple:
    try:
        raw = path.read_text()
        info = json.loads(raw)
        if not isinstance(info, dict):
            info = {}
    except (OSError, ValueError, TypeError):
        raw = ""
        info = {}
    return raw, info

def _lock_is_stale(path: Path, info: dict) -> bool:
    started = info.get("started_at")
    if not isinstance(started, (int, float)):
        try:
            started = path.stat().st_mtime
        except OSError:
            return True
    if time.time() - float(started) > LOCK_STALE_SECONDS:
        return True
    pid = info.get("pid")
    if isinstance(pid, int) and pid > 0 and not _pid_alive(pid):
        return True
    return False

def acquire_writer_lock() -> dict:
    """Take the single-writer lock, recovering a stale lock safely."""
    p = paths()
    lock_path = p["writer_lock"]
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    token = os.urandom(16).hex()
    info = {"pid": os.getpid(), "started_at": time.time(), "token": token}
    payload = json.dumps(info) + "\n"
    for _ in range(10):
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            raw, existing = _read_lock_file(lock_path)
            if not os.path.lexists(lock_path):
                continue
            if not _lock_is_stale(lock_path, existing):
                pid = existing.get("pid")
                who = f"PID {pid}" if isinstance(pid, int) else "an unknown process"
                raise WriterLockError(
                    f"AirCake is busy: {who} holds the writer lock {lock_path}. "
                    "Wait for that process to finish. If no AirCake process is "
                    f"running, remove {lock_path} and try again.")
            # Remove the stale lock only if its content did not change while checked.
            raw_again, _ = _read_lock_file(lock_path)
            if raw_again != raw:
                continue
            try:
                lock_path.unlink()
            except FileNotFoundError:
                pass
            old_pid = existing.get("pid")
            print(f"[AirCake] Recovered stale writer lock "
                  f"(PID {old_pid if isinstance(old_pid, int) else 'unknown'}).")
            continue
        else:
            with os.fdopen(fd, "w") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            _fsync_dir(lock_path.parent)
            return info
    raise WriterLockError(f"Could not acquire writer lock {lock_path} after several attempts")

def release_writer_lock(info: dict):
    if not info:
        return
    lock_path = paths()["writer_lock"]
    _, current = _read_lock_file(lock_path)
    if current.get("token") == info.get("token"):
        try:
            lock_path.unlink()
        except FileNotFoundError:
            pass
        _fsync_dir(lock_path.parent)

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

# ------------------------------------------------------------------ minisign
# Index signatures use the minisign file format with Ed25519 keys
# (docs/aircake.md): a .minisig beside index.json, public keys under
# /etc/aircake/trusted-keys/ or pinned with trusted_key=. This is a small
# stdlib-only Ed25519 implementation so aircake stays one Python file.

_P = 2**255 - 19
_L = 2**252 + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)

class IndexSignatureError(ValueError):
    """An index signature is missing, bad, or not from a trusted key."""

def _ed_recover_x(y: int, sign: int):
    if y >= _P:
        return None
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    if x2 == 0:
        return 0 if sign == 0 else None
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P != 0:
        x = x * _SQRT_M1 % _P
    if (x * x - x2) % _P != 0:
        return None
    if (x & 1) != sign:
        x = _P - x
    return x

_BY = 4 * pow(5, _P - 2, _P) % _P
_BX = _ed_recover_x(_BY, 0)
_B = (_BX, _BY, 1, _BX * _BY % _P)
_ED_ID = (0, 1, 1, 0)

def _ed_add(p1, p2):
    x1, y1, z1, t1 = p1
    x2, y2, z2, t2 = p2
    a = (y1 - x1) * (y2 - x2) % _P
    b = (y1 + x1) * (y2 + x2) % _P
    c = t1 * 2 * _D * t2 % _P
    d = z1 * 2 * z2 % _P
    e, f, g, h = (b - a) % _P, (d - c) % _P, (d + c) % _P, (b + a) % _P
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)

def _ed_scalarmult(scalar: int, point):
    result = _ED_ID
    addend = point
    while scalar > 0:
        if scalar & 1:
            result = _ed_add(result, addend)
        addend = _ed_add(addend, addend)
        scalar >>= 1
    return result

def _ed_encode(point) -> bytes:
    x, y, z, _ = point
    zinv = pow(z, _P - 2, _P)
    x, y = x * zinv % _P, y * zinv % _P
    return (y | ((x & 1) << 255)).to_bytes(32, "little")

def _ed_decode(data: bytes):
    if len(data) != 32:
        return None
    n = int.from_bytes(data, "little")
    sign = n >> 255
    y = n & ((1 << 255) - 1)
    x = _ed_recover_x(y, sign)
    if x is None:
        return None
    return (x, y, 1, x * y % _P)

def ed25519_public_key(seed: bytes) -> bytes:
    if len(seed) != 32:
        raise ValueError("Ed25519 seed must be 32 bytes")
    digest = hashlib.sha512(seed).digest()
    scalar = int.from_bytes(digest[:32], "little")
    scalar &= (1 << 254) - 8
    scalar |= 1 << 254
    return _ed_encode(_ed_scalarmult(scalar, _B))

def ed25519_sign(seed: bytes, message: bytes) -> bytes:
    if len(seed) != 32:
        raise ValueError("Ed25519 seed must be 32 bytes")
    digest = hashlib.sha512(seed).digest()
    scalar = int.from_bytes(digest[:32], "little")
    scalar &= (1 << 254) - 8
    scalar |= 1 << 254
    prefix = digest[32:]
    public = ed25519_public_key(seed)
    r = int.from_bytes(hashlib.sha512(prefix + message).digest(), "little") % _L
    r_bytes = _ed_encode(_ed_scalarmult(r, _B))
    k = int.from_bytes(hashlib.sha512(r_bytes + public + message).digest(), "little") % _L
    s = (r + k * scalar) % _L
    return r_bytes + s.to_bytes(32, "little")

def ed25519_verify(public: bytes, message: bytes, signature: bytes) -> bool:
    if len(public) != 32 or len(signature) != 64:
        return False
    point = _ed_decode(public)
    r_bytes, s_bytes = signature[:32], signature[32:]
    s = int.from_bytes(s_bytes, "little")
    if point is None or s >= _L:
        return False
    r_point = _ed_decode(r_bytes)
    if r_point is None:
        return False
    k = int.from_bytes(hashlib.sha512(r_bytes + public + message).digest(), "little") % _L
    lhs = _ed_scalarmult(s, _B)
    rhs = _ed_add(r_point, _ed_scalarmult(k, point))
    return _ed_encode(lhs) == _ed_encode(rhs)

def _key_id_hex(key_id: bytes) -> str:
    return f"{int.from_bytes(key_id, 'little'):016X}"

def _b64_decode(value: str, where: str) -> bytes:
    try:
        return base64.b64decode(value.strip(), validate=True)
    except Exception as exc:
        raise ValueError(f"{where}: invalid base64") from exc

def parse_minisign_public_key(text: str, where: str = "public key") -> dict:
    """Parse a minisign public key file: comment line + 42-byte base64 blob."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        raise ValueError(f"{where}: empty public key file")
    if lines[0].startswith("untrusted comment:"):
        if len(lines) < 2:
            raise ValueError(f"{where}: missing base64 public key")
        encoded = lines[1]
    else:
        encoded = lines[0]
    raw = _b64_decode(encoded, where)
    if len(raw) != 42:
        raise ValueError(f"{where}: bad minisign public key length ({len(raw)} bytes, want 42)")
    if raw[:2] != b"Ed":
        raise ValueError(f"{where}: unsupported minisign key algorithm {raw[:2]!r}")
    return {"key_id": raw[2:10], "key_id_hex": _key_id_hex(raw[2:10]),
            "pubkey": raw[10:42], "path": None}

def load_trusted_key_file(path: Path) -> dict:
    try:
        text = path.read_text()
    except OSError as exc:
        raise ValueError(f"cannot read trusted key {path}: {exc}") from exc
    key = parse_minisign_public_key(text, where=f"trusted key {path}")
    key["path"] = str(path)
    return key

def parse_minisign_signature(text: str, where: str = "signature") -> dict:
    """Parse a minisign .minisig file (4 lines, prehashed ED or legacy Ed)."""
    lines = [line.rstrip("\r") for line in text.splitlines()]
    while lines and not lines[-1].strip():
        lines.pop()
    if len(lines) < 4:
        raise ValueError(f"{where}: not a minisign signature file (need 4 lines)")
    if len(lines) > 4 and any(line.strip() for line in lines[4:]):
        raise ValueError(f"{where}: unexpected data after the minisign signature")
    if not lines[0].startswith("untrusted comment:"):
        raise ValueError(f"{where}: first line is not an untrusted comment")
    if not lines[2].startswith("trusted comment:"):
        raise ValueError(f"{where}: third line is not a trusted comment")
    trusted_comment = lines[2][len("trusted comment:"):]
    if trusted_comment.startswith(" "):
        trusted_comment = trusted_comment[1:]
    raw = _b64_decode(lines[1], where)
    if len(raw) != 74:
        raise ValueError(f"{where}: bad signature length ({len(raw)} bytes, want 74)")
    alg, key_id, sig = raw[:2], raw[2:10], raw[10:]
    if alg not in (b"ED", b"Ed"):
        raise ValueError(f"{where}: unsupported signature algorithm {alg!r}")
    global_sig = _b64_decode(lines[3], where)
    if len(global_sig) != 64:
        raise ValueError(f"{where}: bad global signature length ({len(global_sig)} bytes, want 64)")
    return {"alg": alg, "key_id": key_id, "key_id_hex": _key_id_hex(key_id),
            "sig": sig, "trusted_comment": trusted_comment, "global_sig": global_sig}

def verify_minisign(data: bytes, signature_text: str, keys: list) -> None:
    """Verify data against a minisign signature and trusted public key(s)."""
    if not keys:
        raise ValueError("no trusted keys configured")
    sig = parse_minisign_signature(signature_text)
    trusted = sorted({key["key_id_hex"] for key in keys})
    matches = [key for key in keys if key["key_id"] == sig["key_id"]]
    if not matches:
        raise ValueError(
            f"signature is from key {sig['key_id_hex']}, which is not trusted "
            f"(trusted keys: {', '.join(trusted) or 'none'})")
    message = hashlib.blake2b(data, digest_size=64).digest() if sig["alg"] == b"ED" else data
    failures = []
    for key in matches:
        if not ed25519_verify(key["pubkey"], message, sig["sig"]):
            failures.append("bad Ed25519 signature (the index or signature was changed)")
            continue
        comment = sig["trusted_comment"].encode("utf-8")
        if not ed25519_verify(key["pubkey"], sig["sig"] + comment, sig["global_sig"]):
            failures.append("bad trusted-comment signature (the signature file was changed)")
            continue
        return
    raise ValueError(f"signature from key {sig['key_id_hex']} is invalid: {failures[0]}")

def load_minisign_secret_key(path: Path) -> dict:
    """Load an unencrypted (minisign -G -W) Ed25519 secret key."""
    try:
        text = path.read_text()
    except OSError as exc:
        raise ValueError(f"cannot read minisign secret key {path}: {exc}") from exc
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        raise ValueError(f"{path}: empty secret key file")
    encoded = lines[1] if lines[0].startswith("untrusted comment:") and len(lines) > 1 else lines[0]
    raw = _b64_decode(encoded, f"secret key {path}")
    if len(raw) != 158:
        raise ValueError(f"{path}: bad minisign secret key length ({len(raw)} bytes, want 158)")
    alg, kdf, chk_alg = raw[0:2], raw[2:4], raw[4:6]
    if alg != b"Ed":
        raise ValueError(f"{path}: unsupported minisign key algorithm {alg!r}")
    if chk_alg != b"B2":
        raise ValueError(f"{path}: unsupported minisign checksum algorithm {chk_alg!r}")
    if kdf != b"\0\0":
        raise ValueError(
            f"{path}: passphrase-protected minisign secret keys are not supported; "
            "make an unencrypted key with `minisign -G -W` or `aircake keygen`")
    key_id, sk, checksum = raw[54:62], raw[62:126], raw[126:158]
    seed, public = sk[:32], sk[32:64]
    if ed25519_public_key(seed) != public:
        raise ValueError(f"{path}: secret key seed and public key do not match")
    expected = hashlib.blake2b(alg + key_id + sk, digest_size=32).digest()
    if checksum not in (b"\0" * 32, expected):
        raise ValueError(f"{path}: secret key checksum mismatch (wrong or corrupt key)")
    return {"key_id": key_id, "key_id_hex": _key_id_hex(key_id),
            "seed": seed, "pubkey": public, "path": str(path)}

def generate_minisign_keypair() -> tuple:
    """Make a throwaway Ed25519 key pair in the minisign file format."""
    seed = os.urandom(32)
    key_id = os.urandom(8)
    public = ed25519_public_key(seed)
    sk = seed + public
    checksum = hashlib.blake2b(b"Ed" + key_id + sk, digest_size=32).digest()
    raw = (b"Ed" + b"\0\0" + b"B2" + b"\0" * 32 +
           (0).to_bytes(8, "little") + (0).to_bytes(8, "little") +
           key_id + sk + checksum)
    secret_text = ("untrusted comment: minisign unencrypted secret key\n" +
                   base64.b64encode(raw).decode() + "\n")
    public_text = (f"untrusted comment: minisign public key {_key_id_hex(key_id)}\n" +
                   base64.b64encode(b"Ed" + key_id + public).decode() + "\n")
    info = {"key_id": key_id, "key_id_hex": _key_id_hex(key_id), "pubkey": public}
    return secret_text, public_text, info

def sign_index_bytes(data: bytes, secret: dict, file_name: str = "index.json",
                     trusted_comment: str = None,
                     untrusted_comment: str = "signature from aircake") -> str:
    """Return minisign signature text (prehashed ED) for data."""
    if trusted_comment is None:
        trusted_comment = f"timestamp:{int(time.time())}\tfile:{file_name}\thashed"
    if "\n" in trusted_comment or "\r" in trusted_comment:
        raise ValueError("trusted comment must be one line")
    digest = hashlib.blake2b(data, digest_size=64).digest()
    signature = ed25519_sign(secret["seed"], digest)
    payload = b"ED" + secret["key_id"] + signature
    global_sig = ed25519_sign(secret["seed"], signature + trusted_comment.encode("utf-8"))
    return (f"untrusted comment: {untrusted_comment}\n"
            f"{base64.b64encode(payload).decode()}\n"
            f"trusted comment: {trusted_comment}\n"
            f"{base64.b64encode(global_sig).decode()}\n")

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

    def _get(self, url: str, host: str = "github", missing_not_found: bool = False) -> bytes:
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
            if missing_not_found and e.code == 404:
                raise FileNotFoundError(url) from e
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

    def fetch_raw(self, raw_spec: str, filepath: str, missing_not_found: bool = False) -> str:
        host, owner, repo, ref, sub = self.parse(raw_spec)
        path = f"{sub}/{filepath}" if sub else filepath
        if host == "github":
            url = f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/{path}"
        elif host == "bitbucket":
            url = f"https://api.bitbucket.org/2.0/repositories/{owner}/{repo}/src/{ref}/{path}"
        else:
            p, f = urllib.parse.quote(f"{owner}/{repo}", ""), urllib.parse.quote(path, "")
            url = f"https://gitlab.com/{p}/repository/files/{f}/raw?ref={ref}"
        return self._get(url, host, missing_not_found=missing_not_found).decode("utf-8")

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

    def fetch_index_bytes(self, spec: str) -> bytes:
        """Raw index.json bytes for a forge spec or a plain URL."""
        if spec.startswith(("https://", "http://")):
            return self._get(spec, "generic")
        return self.fetch_raw(spec, "index.json").encode("utf-8")

    def fetch_index_signature(self, spec: str) -> bytes:
        """Raw index.json.minisig bytes beside the index."""
        if spec.startswith(("https://", "http://")):
            return self._get(spec + ".minisig", "generic", missing_not_found=True)
        return self.fetch_raw(spec, "index.json.minisig",
                              missing_not_found=True).encode("utf-8")

    def read_index_spec(self, spec: str, source_name: str = "main",
                        trusted_keys: list = None) -> dict:
        """Fetch, verify the minisign signature, then parse one source's index.

        Never returns an unsigned index: missing, bad or untrusted signatures
        raise IndexSignatureError naming the source and the reason.
        """
        def fail(reason: str) -> IndexSignatureError:
            return IndexSignatureError(f"source '{source_name}' ({spec}): {reason}; refusing the index")

        index_bytes = self.fetch_index_bytes(spec)
        try:
            signature_bytes = self.fetch_index_signature(spec)
        except (FileNotFoundError, urllib.error.HTTPError) as exc:
            if isinstance(exc, urllib.error.HTTPError) and exc.code != 404:
                raise
            raise fail("index signature is missing (expected index.json.minisig); "
                        "refusing the unsigned index") from exc
        if not signature_bytes or not signature_bytes.strip():
            raise fail("index signature is missing (expected index.json.minisig); "
                        "refusing the unsigned index")
        keys = trusted_keys
        if keys is None:
            keys = load_trusted_keys_for_source(source_name, spec)
        try:
            signature_text = signature_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise fail(f"index signature is not valid UTF-8: {exc}") from exc
        try:
            verify_minisign(index_bytes, signature_text, keys)
        except ValueError as exc:
            raise fail(str(exc)) from exc
        try:
            data = json.loads(index_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Index at {spec} is not valid JSON: {exc}") from exc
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

def _split_key_pins(value) -> list:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return [p.strip() for p in str(value or "").split(",") if p.strip()]

def _resolve_key_path(value: str, base: Path = None) -> Path:
    """Resolve a key file setting; /etc paths follow AIRCAKE_ROOT in tests."""
    p = Path(os.path.expanduser(str(value).strip().strip("\"'")))
    if not p.is_absolute():
        p = (base or paths()["config"].parent) / p
    elif str(root_prefix()) != "/":
        rooted = root_prefix() / str(p).lstrip("/")
        if rooted.exists():
            p = rooted
    return p

def default_trusted_key_paths() -> list:
    """Every *.pub under /etc/aircake/trusted-keys/ (and /etc/aircake/)."""
    p = paths()
    found = []
    for folder in (p["trusted_keys"], p["aircake_dir"]):
        if folder.is_dir():
            for path in sorted(folder.glob("*.pub")):
                if path.is_file() and path not in found:
                    found.append(path)
    return found

def source_trusted_key_pin(source_name: str, config: dict = None):
    """The trusted_key= setting for a source: config for main, sources.json otherwise."""
    config = config if config is not None else read_config()
    if source_name == "main":
        return config.get("trusted_key"), paths()["config"].parent
    for source in load_sources():
        if source.get("name") == source_name:
            return source.get("trusted_key"), paths()["sources"].parent
    return None, paths()["sources"].parent

def load_trusted_keys_for_source(source_name: str, spec: str,
                                 config: dict = None) -> list:
    """Trusted public keys for one source (pin wins, else the trusted dir)."""
    def fail(reason: str) -> IndexSignatureError:
        return IndexSignatureError(f"source '{source_name}' ({spec}): {reason}; refusing the index")

    pin, base = source_trusted_key_pin(source_name, config)
    paths_to_load = []
    if pin:
        for value in _split_key_pins(pin):
            path = _resolve_key_path(value, base)
            if not path.is_file():
                raise fail(f"trusted_key file not found: {path}")
            paths_to_load.append(path)
    else:
        paths_to_load = default_trusted_key_paths()
    if not paths_to_load:
        raise fail(
            "no trusted keys configured (add a .pub key under "
            f"{paths()['trusted_keys']} or set trusted_key= in /etc/aircake.conf "
            "or the source)")
    keys = []
    for path in paths_to_load:
        try:
            keys.append(load_trusted_key_file(path))
        except ValueError as exc:
            raise fail(str(exc)) from exc
    return keys

def _index_specs(client: ForgeClient) -> list:
    specs = [("main", client.index_spec())]
    specs += [(s["name"], s["spec"]) for s in load_sources() if s.get("enabled")]
    return specs

INDEX_HISTORY_KEEP = 10

def _index_history_sidecar(path: Path) -> Path:
    return path.with_suffix(".sha256")

def save_index_history(packages: dict, specs: list = None, trust: list = None) -> Path:
    """Save a verified merged index under index-history/ and keep the newest 10.

    Only called after every index signature check passed (`aircake update`).
    The bytes are written with mode 0644 and a `.sha256` sidecar is written
    beside them so a later read can refuse a changed copy.
    """
    folder = paths()["index_history"]
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%S%fZ", time.gmtime())
    path = folder / f"{stamp}.json"
    n = 1
    while path.exists():
        path = folder / f"{stamp}-{n}.json"
        n += 1
    data = {"fetched_at": time.time(), "specs": specs or [],
            "trust": trust or [], "packages": packages}
    payload = (json.dumps(data, indent=2) + "\n").encode("utf-8")
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(payload)
    os.chmod(tmp, 0o644)
    tmp.replace(path)
    sidecar = _index_history_sidecar(path)
    sidecar.write_text(f"{hashlib.sha256(payload).hexdigest()}  {path.name}\n")
    os.chmod(sidecar, 0o644)
    history = sorted(p for p in folder.glob("*.json") if p.is_file())
    if len(history) > INDEX_HISTORY_KEEP:
        for old in history[:-INDEX_HISTORY_KEEP]:
            old.unlink(missing_ok=True)
            _index_history_sidecar(old).unlink(missing_ok=True)
    return path

def _index_history_files() -> list:
    folder = paths()["index_history"]
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.glob("*.json") if p.is_file())

def _read_index_history(path: Path):
    """Packages from one history file, or None when its sidecar does not match."""
    sidecar = _index_history_sidecar(path)
    try:
        raw = path.read_bytes()
        side_text = sidecar.read_text().strip()
    except OSError as exc:
        print(f"[AirCake] WARNING: ignoring index history {path.name}: {exc}",
              file=sys.stderr)
        return None
    fields = side_text.split()
    want = fields[0].lower() if fields else ""
    actual = hashlib.sha256(raw).hexdigest()
    if want != actual:
        print(f"[AirCake] WARNING: ignoring index history {path.name}: "
              "its sha256 sidecar does not match", file=sys.stderr)
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        print(f"[AirCake] WARNING: ignoring index history {path.name}: {exc}",
              file=sys.stderr)
        return None
    packages = data.get("packages") if isinstance(data, dict) else None
    if not isinstance(packages, dict):
        print(f"[AirCake] WARNING: ignoring index history {path.name}: "
              "no packages object", file=sys.stderr)
        return None
    return packages

def load_index_history() -> list:
    """Verified index history snapshots, newest file first."""
    snapshots = []
    for path in reversed(_index_history_files()):
        packages = _read_index_history(path)
        if packages is not None:
            snapshots.append((path, packages))
    return snapshots

def merged_index(client: ForgeClient, refresh: bool = False, write: bool = True,
                 history: bool = False) -> dict:
    """Main mirror first (it wins name clashes), then enabled extra sources.

    Extra sources are disabled by default and contribute nothing until the
    user enables them. Every entry remembers which source it came from.
    Every index must pass its minisign signature check before it is used.
    The merged index is cached for 24h (`aircake update` refreshes it);
    offline, a stale verified cache is used with a warning instead of failing.
    A bad or missing signature is never hidden by the cache.
    """
    specs = _index_specs(client)
    spec_list = [list(x) for x in specs]
    plan = [(name, spec, load_trusted_keys_for_source(name, spec))
            for name, spec in specs]
    trust = [[name, spec, sorted(key["key_id_hex"] for key in keys)]
             for name, spec, keys in plan]
    cache_path = paths()["index_cache"]
    cached = load_json(cache_path, None)
    cache_matches = (cached and cached.get("specs") == spec_list
                     and cached.get("trust") == trust)
    if cache_matches and not refresh:
        if time.time() - cached.get("fetched_at", 0) < CACHE_TTL:
            return cached["packages"]
    try:
        merged = _fetch_merged_index(client, specs, plan)
    except IndexSignatureError:
        raise
    except Exception:
        if cache_matches:
            print("[AirCake] WARNING: could not refresh the index; "
                  "using the cached copy.", file=sys.stderr)
            return cached["packages"]
        raise
    if write:
        save_json(cache_path, {"fetched_at": time.time(), "specs": spec_list,
                               "trust": trust, "packages": merged})
        if history:
            save_index_history(merged, spec_list, trust)
    return merged

def _fetch_merged_index(client: ForgeClient, specs: list, plan: list = None) -> dict:
    merged = {}
    if plan is None:
        plan = [(name, spec, load_trusted_keys_for_source(name, spec))
                for name, spec in specs]
    for (source_name, spec), (_, _, keys) in zip(specs, plan):
        for name, entry in client.read_index_spec(
                spec, source_name=source_name, trusted_keys=keys).items():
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
                 "aircake checks the index signature against its trusted keys, "
                 "verifies hashes and never runs install scripts, but "
                 "the programs themselves come from that source.")

def cmd_keys():
    """Show which minisign public keys AirCake trusts for index signatures."""
    print("Trusted index signing keys:")
    default_paths = default_trusted_key_paths()
    if not default_paths:
        print(f"  (no default keys in {paths()['trusted_keys']})")
    for path in default_paths:
        try:
            key = load_trusted_key_file(path)
            print(f"  {key['key_id_hex']}  {path}  (default)")
        except ValueError as exc:
            print(f"  INVALID  {path}: {exc}")
    config = read_config()
    main_pin = config.get("trusted_key")
    if main_pin:
        spec = os.getenv("AIRCAKE_INDEX") or config.get("index") or DEFAULT_INDEX
        print(f"  main mirror ({spec}):")
        for value in _split_key_pins(main_pin):
            path = _resolve_key_path(value, paths()["config"].parent)
            try:
                key = load_trusted_key_file(path)
                print(f"  {key['key_id_hex']}  {path}  (main trusted_key=)")
            except ValueError as exc:
                print(f"  INVALID  {path}: {exc}")
    else:
        print("  main mirror: uses the default keys")
    for s in load_sources():
        state = "enabled" if s.get("enabled") else "disabled"
        pin = s.get("trusted_key")
        if not pin:
            print(f"  source {s['name']} ({state}): uses the default keys")
            continue
        for value in _split_key_pins(pin):
            path = _resolve_key_path(value, paths()["sources"].parent)
            try:
                key = load_trusted_key_file(path)
                print(f"  {key['key_id_hex']}  {path}  (source {s['name']}, {state})")
            except ValueError as exc:
                print(f"  INVALID  {path}: {exc}")

def cmd_keygen(args):
    secret_path, public_path = Path(args.secret), Path(args.public)
    if not args.force and (secret_path.exists() or public_path.exists()):
        raise ValueError("refusing to overwrite an existing key file (use --force)")
    secret_text, public_text, info = generate_minisign_keypair()
    secret_path.parent.mkdir(parents=True, exist_ok=True)
    public_path.parent.mkdir(parents=True, exist_ok=True)
    old_umask = os.umask(0o077)
    try:
        secret_path.write_text(secret_text)
        secret_path.chmod(0o600)
    finally:
        os.umask(old_umask)
    public_path.write_text(public_text)
    public_path.chmod(0o644)
    print(f"[AirCake] Wrote minisign secret key {secret_path} (mode 0600)")
    print(f"[AirCake] Wrote minisign public key {public_path} (key {info['key_id_hex']})")
    print(f"[AirCake] Put the public key under /etc/aircake/trusted-keys/ or pin it "
          "with trusted_key=; never commit the secret key.")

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
        entry = {"name": name, "spec": args.spec, "enabled": bool(args.enable)}
        if getattr(args, "trusted_key", None):
            pin_path = _resolve_key_path(args.trusted_key, Path.cwd())
            if not pin_path.is_file():
                raise ValueError(f"trusted key file not found: {pin_path}")
            load_trusted_key_file(pin_path)  # fail early on a bad key file
            entry["trusted_key"] = str(pin_path.resolve())
        sources.append(entry)
        save_sources(sources)
        print(f"[AirCake] Added source {name} ({'enabled' if args.enable else 'disabled by default'})")
        if entry.get("trusted_key"):
            print(f"[AirCake] Pinned trusted key: {entry['trusted_key']}")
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

def resolve(names: list, index: dict, installed: dict, top_explicit: bool = True) -> list:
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
        visit(name.lower(), "", explicit=top_explicit)
    return plan

# -------------------------------------------------------------- safe unpack

def validate_symlink_target(rel: Path, target: str, scope: str = "local"):
    """Refuse a symlink target that escapes the package's install root.

    Relative targets resolve from the link's parent; absolute targets resolve
    against the target system's root. Targets are only checked lexically and
    are never followed.
    """
    if not target or "\x00" in target:
        raise ValueError(f"Refusing symlink {rel}: empty or invalid target")
    root_parts = () if (scope or "local") == "system" else ("usr", "local")
    if target.startswith("/"):
        current = []
        for part in target.split("/"):
            if part in ("", "."):
                continue
            if part == "..":
                if not current:
                    raise ValueError(f"Refusing symlink {rel}: target {target!r} escapes install root")
                current.pop()
            else:
                current.append(part)
        if current[:len(root_parts)] != list(root_parts):
            raise ValueError(f"Refusing symlink {rel}: target {target!r} escapes install root")
        return
    current = list(root_parts) + list(rel.parts[:-1])
    for part in target.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if len(current) <= len(root_parts):
                raise ValueError(f"Refusing symlink {rel}: target {target!r} escapes install root")
            current.pop()
        else:
            current.append(part)

def _refuse_archive_symlink_parents(base: Path, out: Path):
    cur = base
    for part in out.relative_to(base).parts[:-1]:
        cur = cur / part
        if cur.is_symlink():
            raise ValueError(f"Refusing to write through symlink in archive: {out.relative_to(base).as_posix()}")

def _zip_owner(item) -> tuple:
    """(uid, gid) from ZIP Unix extra fields, or None when not recorded."""
    extra = item.extra or b""
    pos = 0
    while pos + 4 <= len(extra):
        header = int.from_bytes(extra[pos:pos + 2], "little")
        size = int.from_bytes(extra[pos + 2:pos + 4], "little")
        data = extra[pos + 4:pos + 4 + size]
        if len(data) != size:
            return None
        if header == 0x7875 and len(data) >= 3 and data[0] == 1:
            p = 1
            ulen = data[p]; p += 1
            if p + ulen >= len(data):
                return None
            uid = int.from_bytes(data[p:p + ulen], "little"); p += ulen
            glen = data[p]; p += 1
            if p + glen > len(data):
                return None
            gid = int.from_bytes(data[p:p + glen], "little")
            return uid, gid
        if header == 0x000d and len(data) >= 12:
            return (int.from_bytes(data[8:10], "little"),
                    int.from_bytes(data[10:12], "little"))
        pos += 4 + size
    return None

def extract_zip(data: bytes, dest: Path, prefix: str = "", strip_root: bool = True) -> str:
    """Extract a package archive into staging, refusing anything unsafe.

    Allows symlinks and materializes them as real symlinks, never following
    them when writing. Rejects absolute/.. paths, hardlinks, devices and
    fifos, and caps file count and total uncompressed size. Returns the
    archive digest.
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
            is_link = kind == stat.S_IFLNK
            if kind and kind not in (stat.S_IFREG, stat.S_IFDIR, stat.S_IFLNK):
                raise ValueError(f"Refusing non-regular file in archive: {name} "
                                 "(devices, fifos and hardlinks are not allowed)")
            if (item.is_dir() and not is_link) or not parts:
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
            _refuse_archive_symlink_parents(dest, out)
            if os.path.lexists(out):
                raise ValueError(f"Duplicate path in archive: {rel_posix}")
            out.parent.mkdir(parents=True, exist_ok=True)
            if is_link:
                try:
                    target = zf.read(item).decode("utf-8")
                except UnicodeDecodeError as e:
                    raise ValueError(f"Bad symlink target in archive: {rel_posix}") from e
                if not target or "\x00" in target:
                    raise ValueError(f"Refusing symlink in archive with invalid target: {rel_posix}")
                os.symlink(target, out)
            else:
                out.write_bytes(zf.read(item))
                owner = _zip_owner(item)
                if owner is not None:
                    os.chown(out, owner[0], owner[1])
                out.chmod((mode & 0o7777) or 0o644)
    return hashlib.sha256(data).hexdigest()

# ------------------------------------------------------------------ payload

def _rewrite_exec(value: str, bin_paths: dict) -> str:
    """Point the first token of Exec=/TryExec= at the installed binary."""
    parts = value.split()
    if parts and Path(parts[0]).name in bin_paths:
        parts[0] = bin_paths[Path(parts[0]).name]
    return " ".join(parts)

def payload_files(tree: Path, meta: dict) -> list:
    """[(staged item, install-root-relative path, mode, link target, uid, gid)].

    Preferred layout: files/ mirrors the install root (meaning / for scope
    system, /usr/local otherwise) and may contain symlinks. Regular files have
    target None; symlink items carry their recorded target and are validated
    against the scope root. Mode keeps setuid/setgid/sticky bits and owner
    comes from the staged file. Legacy layout (the original hello): a binary
    named like the package, *.desktop launchers and an icon at the package
    root. aircake.sh is never run.
    """
    p = paths()
    scope = str(meta.get("scope") or "local").lower()
    install_root = p["system"] if scope == "system" else p["install"]
    files_dir = tree / "files"
    payload = []
    if files_dir.is_dir():
        entries = []
        for dirpath, dirnames, filenames in os.walk(files_dir, followlinks=False):
            dirnames.sort()
            filenames.sort()
            base = Path(dirpath)
            entries.extend(base / name for name in dirnames + filenames)
        for staged in sorted(entries):
            rel = staged.relative_to(files_dir)
            if staged.is_symlink():
                st = staged.lstat()
                target = os.readlink(staged)
                validate_symlink_target(rel, target, scope)
                payload.append((staged, rel, 0o777, target, st.st_uid, st.st_gid))
            elif staged.is_file():
                st = staged.stat()
                mode = st.st_mode & 0o7777
                # Some package archives carry 0600 modes from their build tree.
                # System files (Qt QML, libraries, terminfo) must be readable
                # by the desktop user, not just root.
                if (mode & 0o400) and not (mode & 0o044):
                    mode |= 0o444
                if rel.parts[0] == "bin" or (scope == "system" and
                        ("bin" in rel.parts[:-1] or "sbin" in rel.parts[:-1])):
                    mode |= 0o111
                payload.append((staged, rel, mode or 0o644, None, st.st_uid, st.st_gid))
    if not payload and scope == "system":
        raise ValueError(
            f"{meta['name']}: system-scope package must ship a files/ payload "
            "tree that mirrors /")
    if not payload:
        name = meta["name"]
        binary = tree / name
        if binary.is_file() and not binary.is_symlink():
            st = binary.stat()
            payload.append((binary, Path("bin") / name, 0o755, None, st.st_uid, st.st_gid))
        wanted_icons = {name, Path(meta["icon"]).stem if meta["icon"] else ""}
        for desktop in sorted(tree.glob("*.desktop")):
            if desktop.is_symlink():
                continue
            st = desktop.stat()
            payload.append((desktop, Path("share/applications") / f"aircake-{desktop.name}",
                            0o644, None, st.st_uid, st.st_gid))
            for line in desktop.read_text(errors="replace").splitlines():
                key, sep, value = line.partition("=")
                if sep and key == "Icon":
                    wanted_icons.add(Path(value.strip()).stem)
        for icon in sorted(tree.glob("*.svg")) + sorted(tree.glob("*.png")):
            if icon.is_symlink():
                continue
            if icon.stem in wanted_icons:
                st = icon.stat()
                payload.append((icon, Path("share/icons/hicolor/scalable/apps") / icon.name,
                                0o644, None, st.st_uid, st.st_gid))
    if not payload:
        if (tree / "aircake.sh").exists():
            raise ValueError(
                f"{meta['name']} only ships an aircake.sh install script, and aircake "
                "no longer runs package code. Ship a files/ payload tree instead "
                "(see docs/aircake.md).")
        raise ValueError(f"{meta['name']} has no installable payload (no files/ tree)")
    # Launcher Exec= lines point at the binary this package installs.
    bin_paths = {rel.name: str(install_root / rel) for _, rel, _, target, _, _ in payload
                 if target is None and ("bin" in rel.parts[:-1] or "sbin" in rel.parts[:-1])}
    rewritten = []
    for staged, rel, mode, target, uid, gid in payload:
        if target is not None:
            rewritten.append((staged, rel, mode, target, uid, gid))
            continue
        if rel.suffix == ".desktop" and bin_paths:
            text = "\n".join(
                f"{k}={_rewrite_exec(v.strip(), bin_paths)}" if sep and k in ("Exec", "TryExec") else line
                for line in staged.read_text(errors="replace").splitlines()
                for k, sep, v in [line.partition("=")]) + "\n"
            fixed = staged.with_name(staged.name + ".aircake-fixed")
            fixed.write_text(text)
            fixed.chmod(mode)
            staged = fixed
        rewritten.append((staged, rel, mode, None, uid, gid))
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

def package_paths(record: dict):
    """Every path owned by a package, regular files and symlinks alike."""
    for entry in list(record.get("files", [])) + list(record.get("links", [])):
        yield entry["path"]

def _refuse_symlink_parents(dest: Path):
    """Never write through a symlink directory below AIRCAKE_ROOT."""
    root = paths()["system"]
    try:
        rel = dest.parent.relative_to(root)
    except ValueError as e:
        raise ValueError(f"Refusing to write outside AIRCAKE_ROOT: {dest}") from e
    cur = root
    if cur.is_symlink():
        raise ValueError(f"Refusing to write through symlink: {cur}")
    for part in rel.parts:
        cur = cur / part
        if cur.is_symlink():
            raise ValueError(f"Refusing to write through symlink: {cur}")

def _migrate_v1_lock(save: bool = True) -> dict:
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
            uid = gid = None
            if on_disk.is_file():
                st = on_disk.stat()
                digest = hashlib.sha256(on_disk.read_bytes()).hexdigest()
                mode = oct(st.st_mode & 0o7777)
                uid, gid = st.st_uid, st.st_gid
            # v2 records carry the AIRCAKE_ROOT prefix; match that shape.
            entry = {"path": str(on_disk), "sha256": digest, "mode": mode}
            if uid is not None:
                entry["uid"], entry["gid"] = uid, gid
            files.append(entry)
        ref = record.get("ref") or "main"
        packages[name] = {
            "name": name, "version": version, "release": 1,
            "source": f"{key}@{ref}", "commit": record.get("commit", ""),
            "archive_sha256": record.get("sha256", ""),
            "reason": "explicit", "requires": {}, "conflicts": [],
            "provides": [], "files": files, "migrated_from": "v1-lock",
        }
    if packages and save:
        save_db(packages)
    return packages

def load_db(read_only: bool = False) -> dict:
    packages = load_json(paths()["db"], {"packages": {}}).get("packages", {})
    # sync_compat_files clears the lock when the last package is removed,
    # so an empty db beside a non-empty lock can only mean a v1 install.
    return packages or _migrate_v1_lock(save=not read_only)

def save_db(packages: dict):
    save_json(paths()["db"], {"format": 2, "packages": packages})

# ------------------------------------------------------------ Ember Receipts
# Every committed install/remove appends one hash-chained line to
# receipts.jsonl: seq, time, action, package, from/to version, reason, the
# previous receipt's hash, and this receipt's hash over all of that. Editing
# or deleting an old line breaks every hash after it, so `aircake receipt
# --verify` can prove the history was not quietly rewritten. Receipts are a
# record, not a rollback mechanism: they name what changed and when.

def _receipt_hash(entry: dict) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

def load_receipts() -> list:
    path = paths()["receipts"]
    if not path.exists():
        return []
    receipts = []
    for number, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError as e:
            raise ValueError(f"receipts.jsonl:{number}: not JSON ({e})") from e
        if not isinstance(entry, dict):
            raise ValueError(f"receipts.jsonl:{number}: not an object")
        receipts.append(entry)
    return receipts

def verify_receipts(receipts: list = None) -> list:
    """Problems with the receipt chain; empty list means it verifies."""
    if receipts is None:
        receipts = load_receipts()
    problems = []
    prev = ""
    for index, entry in enumerate(receipts, 1):
        if entry.get("seq") != index:
            problems.append(f"receipt {index}: seq is {entry.get('seq')!r}")
        if entry.get("prev") != prev:
            problems.append(f"receipt {index}: prev hash does not match receipt {index - 1}")
        if entry.get("hash") != _receipt_hash(entry):
            problems.append(f"receipt {index}: hash mismatch (edited after the fact?)")
        prev = entry.get("hash", "")
    return problems

def record_receipt(action: str, name: str, from_version, to_version,
                   reason: str = "") -> dict:
    receipts = load_receipts()
    problems = verify_receipts(receipts)
    if problems:
        raise ValueError("refusing to extend a broken receipt chain: "
                         + "; ".join(problems))
    entry = {
        "seq": len(receipts) + 1,
        "time": int(time.time()),
        "action": action,
        "package": name,
        "from": from_version or None,
        "to": to_version or None,
        "reason": reason or None,
        "prev": receipts[-1]["hash"] if receipts else "",
    }
    entry["hash"] = _receipt_hash(entry)
    path = paths()["receipts"]
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.chmod(path, 0o644)  # the non-root Store window reads receipts too
    except OSError:
        pass
    return entry

def _record_receipt_quietly(action, name, from_version, to_version, reason=""):
    """A receipt failure must never fail a committed install/remove."""
    try:
        record_receipt(action, name, from_version, to_version, reason)
    except Exception as e:
        print(f"[AirCake] warning: could not write Ember Receipt: {e}",
              file=sys.stderr)

def cmd_receipt(args):
    receipts = load_receipts()
    if args.verify:
        problems = verify_receipts(receipts)
        if problems:
            raise ValueError("receipt chain broken: " + "; ".join(problems))
        print(f"Ember Receipts: {len(receipts)} receipt(s), chain ok")
        return
    shown = receipts[-args.limit:] if args.limit > 0 else receipts
    if args.json:
        print(json.dumps(shown, indent=2))
        return
    if not shown:
        print("No Ember Receipts yet. Install or remove a package and one is written.")
        return
    for entry in shown:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(entry.get("time", 0)))
        change = f"{entry.get('from') or '—'} -> {entry.get('to') or '—'}"
        print(f"#{entry.get('seq')} {when}  {entry.get('action')} "
              f"{entry.get('package')}  {change}  [{str(entry.get('hash', ''))[:12]}]")

def explain_why(name: str, packages: dict = None) -> dict:
    """Why an installed package is here: explicit, required-by chains, orphan.

    Read-only and honest: chains walk installed `requires` (including
    virtual names a package `provides`) up to packages installed explicitly.
    A dependency nothing requires anymore is flagged as an autoremove
    candidate instead of pretending something still needs it.
    """
    if packages is None:
        packages = load_db()
    wanted = name.lower()
    real = wanted
    if real not in packages:
        providers = sorted(n for n, rec in packages.items()
                           if wanted in rec.get("provides", []))
        if not providers:
            raise ValueError(f"{wanted} is not installed")
        real = providers[0]
    rec = packages[real]
    names_it_answers_to = {real} | set(rec.get("provides", []))

    def required_by(target: str) -> list:
        answers = {target} | set(packages[target].get("provides", []))
        return sorted(n for n, other in packages.items()
                      if n != target and answers & set(other.get("requires", {})))

    direct = required_by(real)
    chains = []

    def walk(current: str, trail: list):
        if len(chains) >= 20:  # plenty to explain; never hang on a web of deps
            return
        parents = [p for p in required_by(current) if p not in trail]
        if packages[current].get("reason") == "explicit" and current != real:
            chains.append(list(reversed(trail)))
            return
        if not parents:
            if current != real:
                chains.append(list(reversed(trail)))
            return
        for parent in parents:
            walk(parent, trail + [parent])

    for parent in direct:
        walk(parent, [real, parent])
    reason = rec.get("reason") or "unknown"
    return {
        "package": real,
        "asked": wanted,
        "version": rec.get("version"),
        "reason": reason,
        "provides": sorted(rec.get("provides", [])),
        "required_by": direct,
        "chains": chains,
        "orphan": reason == "dependency" and not direct,
    }

def cmd_why(args):
    info = explain_why(args.pkg)
    if args.json:
        print(json.dumps(info, indent=2))
        return
    alias = "" if info["asked"] == info["package"] else f" (provided by {info['package']})"
    print(f"{info['package']} {info['version']}{alias}")
    if info["reason"] == "explicit":
        print("  You installed this one yourself (explicit).")
    elif info["orphan"]:
        print("  Nothing installed requires it anymore — "
              "`aircake autoremove --dry-run` would offer to remove it.")
    else:
        print(f"  Installed as a dependency ({info['reason']}).")
    if info["required_by"]:
        print("  Required by: " + ", ".join(info["required_by"]))
    for chain in info["chains"]:
        print("  " + " -> ".join(chain))

def doctor_report(packages: dict = None) -> dict:
    """Read-only health check; reports, never fixes or deletes anything.

    Each finding is ok/warn/error. Orphans and a leftover writer lock are
    warnings (a human decides); a broken receipt chain, missing files and
    unsatisfied requires are errors. `healthy` means no errors.
    """
    if packages is None:
        packages = load_db()
    findings = []

    def add(check, severity, detail):
        findings.append({"check": check, "severity": severity, "detail": detail})

    add("database", "ok", f"{len(packages)} package(s) installed")
    try:
        receipts = load_receipts()
        problems = verify_receipts(receipts)
        if problems:
            add("receipts", "error", "; ".join(problems))
        else:
            add("receipts", "ok", f"{len(receipts)} Ember Receipt(s), chain ok")
    except ValueError as e:
        add("receipts", "error", str(e))
    missing = []
    for name in sorted(packages):
        for owned in list(packages[name].get("files", [])) + list(packages[name].get("links", [])):
            if not os.path.lexists(owned.get("path", "")):
                missing.append(f"{name}: {owned.get('path')}")
    if missing:
        shown = "; ".join(missing[:10])
        more = f" (+{len(missing) - 10} more)" if len(missing) > 10 else ""
        add("files", "error", f"{len(missing)} missing: {shown}{more}")
    else:
        add("files", "ok", "every recorded file/link is present")
    provided = set(packages)
    for rec in packages.values():
        provided.update(rec.get("provides", []))
    broken = sorted(f"{name} requires {dep}"
                    for name, rec in packages.items()
                    for dep in rec.get("requires", {}) if dep not in provided)
    if broken:
        add("dependencies", "error", "unsatisfied: " + "; ".join(broken))
    else:
        add("dependencies", "ok", "every requirement is installed or provided")
    orphans = sorted(name for name, rec in packages.items()
                     if rec.get("reason") == "dependency"
                     and not explain_why(name, packages)["required_by"])
    if orphans:
        add("orphans", "warn", "nothing requires: " + ", ".join(orphans)
            + " (`aircake autoremove --dry-run` to preview)")
    else:
        add("orphans", "ok", "no orphaned dependencies")
    p = paths()
    if p["journal"].exists():
        add("transaction", "warn",
            "a transaction journal is left over (interrupted install/remove?)")
    if p["writer_lock"].exists():
        add("writer-lock", "warn", "a writer lock file is present")
    errors = sum(1 for f in findings if f["severity"] == "error")
    warnings = sum(1 for f in findings if f["severity"] == "warn")
    return {"healthy": errors == 0, "errors": errors, "warnings": warnings,
            "packages": len(packages), "findings": findings}

def cmd_doctor(args):
    report = doctor_report()
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        marks = {"ok": "ok  ", "warn": "warn", "error": "FAIL"}
        for finding in report["findings"]:
            print(f"[{marks[finding['severity']]}] {finding['check']}: {finding['detail']}")
        print("AirCake doctor: " + ("healthy" if report["healthy"] else "problems found")
              + f" ({report['errors']} error(s), {report['warnings']} warning(s)). "
              "Doctor only reports; it changed nothing.")
    if not report["healthy"]:
        raise ValueError(f"doctor found {report['errors']} error(s)")

def snapshot_report(packages: dict = None) -> dict:
    """A reproducible picture of what is installed, for sharing/comparing.

    Read-only. Packages are name -> version/reason only (no file paths, no
    machine details), plus the Ember Receipt head so two snapshots can be
    tied to the install history that produced them. Save it with
    `aircake snapshot > mine.json`; compare later (or on another machine)
    with `aircake snapshot --check mine.json`.
    """
    if packages is None:
        packages = load_db()
    try:
        receipts = load_receipts()
        head = receipts[-1].get("hash", "") if receipts else ""
        count = len(receipts)
    except ValueError:
        head, count = "", -1  # unreadable chain: say so, never fake a head
    return {
        "format": "aircake-snapshot-1",
        "packages": {name: {"version": rec.get("version"),
                            "reason": rec.get("reason") or "unknown"}
                     for name, rec in sorted(packages.items())},
        "receipt_head": head,
        "receipt_count": count,
    }

def snapshot_diff(saved: dict, current: dict) -> dict:
    """Added/removed/changed packages between a saved snapshot and now."""
    if not isinstance(saved, dict) or saved.get("format") != "aircake-snapshot-1" \
            or not isinstance(saved.get("packages"), dict):
        raise ValueError("not an aircake snapshot (want format aircake-snapshot-1)")
    old, new = saved["packages"], current["packages"]
    return {
        "added": sorted(set(new) - set(old)),
        "removed": sorted(set(old) - set(new)),
        "changed": sorted(name for name in set(old) & set(new)
                          if old[name].get("version") != new[name].get("version")),
        "same": not (set(new) ^ set(old)) and all(
            old[n].get("version") == new[n].get("version") for n in old),
    }

def cmd_snapshot(args):
    current = snapshot_report()
    if args.check:
        try:
            saved = json.loads(Path(args.check).read_text())
        except (OSError, ValueError) as e:
            raise ValueError(f"cannot read snapshot {args.check}: {e}") from e
        diff = snapshot_diff(saved, current)
        if args.json:
            print(json.dumps(diff, indent=2))
        elif diff["same"]:
            print(f"Snapshot matches: {len(current['packages'])} package(s), "
                  "nothing added, removed or changed.")
        else:
            for name in diff["added"]:
                print(f"+ {name} {current['packages'][name]['version']}")
            for name in diff["removed"]:
                print(f"- {name} {saved['packages'][name].get('version')}")
            for name in diff["changed"]:
                print(f"~ {name} {saved['packages'][name].get('version')} -> "
                      f"{current['packages'][name]['version']}")
        if not diff["same"]:
            raise ValueError("snapshot differs from what is installed now")
        return
    if args.json:
        print(json.dumps(current, indent=2))
        return
    for name, rec in current["packages"].items():
        print(f"{name:<18} {rec['version']:<9} {rec['reason']}")
    head = current["receipt_head"][:12] or "none"
    print(f"{len(current['packages'])} package(s); Ember Receipt head {head} "
          f"({current['receipt_count']} receipt(s)). "
          "Save a copy: aircake snapshot --json > mine.json")

def held_packages(packages: dict = None) -> dict:
    """Packages the owner pinned against upgrades: name -> hold record."""
    if packages is None:
        packages = load_db()
    return {name: rec["hold"] for name, rec in sorted(packages.items())
            if isinstance(rec.get("hold"), dict)}

def cmd_hold(args):
    """Pin/unpin a package against upgrades, or list current holds.

    A hold is the owner's word: `upgrade` skips held packages (even when
    named) and `outdated` marks them, until `aircake hold <pkg> --release`.
    The optional reason is stored so future-you knows why it was pinned.
    """
    packages = load_db()
    if not args.pkg:
        holds = held_packages(packages)
        if args.json:
            print(json.dumps(holds, indent=2))
        elif not holds:
            print("No packages are held. Pin one: aircake hold <pkg> --reason \"why\"")
        else:
            for name, hold in holds.items():
                reason = f" — {hold['reason']}" if hold.get("reason") else ""
                print(f"{name:<18} {packages[name].get('version')} held{reason}")
        return
    name = args.pkg.lower()
    if name not in packages:
        raise ValueError(f"{name} is not installed")
    if args.release:
        if not isinstance(packages[name].get("hold"), dict):
            print(f"{name} was not held.")
            return
        del packages[name]["hold"]
        save_db(packages)
        print(f"{name} released — upgrades may touch it again.")
        return
    packages[name]["hold"] = {"reason": args.reason or None,
                              "time": int(time.time()),
                              "version": packages[name].get("version")}
    save_db(packages)
    reason = f" ({args.reason})" if args.reason else ""
    print(f"{name} {packages[name].get('version')} held{reason}. "
          f"Release it with: aircake hold {name} --release")

def dependency_tree(name: str = None, packages: dict = None,
                    max_depth: int = None) -> dict:
    """What a package pulls in: its requires, recursively. Read-only.

    The flip side of `why`. Virtual names resolve through `provides`,
    missing requirements are marked (never silently dropped), cycles are
    cut and labelled instead of looping, and held packages say so.
    With no name, the roots are the packages installed explicitly.
    """
    if packages is None:
        packages = load_db()
    if max_depth is not None and max_depth < 0:
        raise ValueError("--depth must be 0 or more")

    def resolve(wanted: str):
        if wanted in packages:
            return wanted
        providers = sorted(n for n, rec in packages.items()
                           if wanted in rec.get("provides", []))
        return providers[0] if providers else None

    def node(wanted: str, trail: list, depth: int) -> dict:
        real = resolve(wanted)
        if real is None:
            return {"name": wanted, "package": None, "missing": True,
                    "children": []}
        rec = packages[real]
        out = {"name": wanted, "package": real,
               "version": rec.get("version"),
               "reason": rec.get("reason") or "unknown",
               "held": isinstance(rec.get("hold"), dict),
               "missing": False, "cycle": real in trail, "children": []}
        if out["cycle"]:
            return out
        if max_depth is not None and depth >= max_depth:
            out["truncated"] = bool(rec.get("requires"))
            return out
        for dep in sorted(rec.get("requires", {})):
            out["children"].append(node(dep, trail + [real], depth + 1))
        return out

    if name:
        wanted = name.lower()
        if resolve(wanted) is None:
            raise ValueError(f"{wanted} is not installed")
        return {"roots": [node(wanted, [], 0)]}
    roots = sorted(n for n, rec in packages.items()
                   if rec.get("reason") == "explicit")
    return {"roots": [node(n, [], 0) for n in roots]}

def cmd_tree(args):
    tree = dependency_tree(args.pkg, max_depth=args.depth)
    if args.json:
        print(json.dumps(tree, indent=2))
        return
    if not tree["roots"]:
        print("Nothing installed explicitly yet — no tree to show.")
        return

    def label(entry):
        if entry["missing"]:
            return f"{entry['name']} (missing — not installed)"
        text = f"{entry['package']} {entry['version']}"
        if entry["name"] != entry["package"]:
            text += f" (provides {entry['name']})"
        if entry.get("held"):
            text += " (held)"
        if entry.get("cycle"):
            text += " (cycle — already above)"
        if entry.get("truncated"):
            text += " …"
        return text

    def show(entry, prefix, last, is_root):
        if is_root:
            print(label(entry))
            child_prefix = ""
        else:
            print(prefix + ("└─ " if last else "├─ ") + label(entry))
            child_prefix = prefix + ("   " if last else "│  ")
        for i, child in enumerate(entry["children"]):
            show(child, child_prefix, i == len(entry["children"]) - 1, False)

    for root in tree["roots"]:
        show(root, "", True, True)


def files_report(name: str, packages: dict = None) -> dict:
    """Every path a package owns, from the ownership DB. Read-only.

    The plain answer to "what did this put on my system?": regular files
    and symlinks (with targets), sorted, each marked present or missing
    on disk right now. A virtual name resolves through `provides`.
    Nothing is hashed here — that is `aircake verify`'s job.
    """
    if packages is None:
        packages = load_db()
    wanted = name.lower()
    real = wanted if wanted in packages else None
    if real is None:
        providers = sorted(n for n, rec in packages.items()
                           if wanted in rec.get("provides", []))
        real = providers[0] if providers else None
    if real is None:
        raise ValueError(f"{wanted} is not installed")
    rec = packages[real]
    entries = []
    for entry in rec.get("files", []):
        entries.append({"path": entry["path"], "kind": "file",
                        "present": os.path.lexists(entry["path"])})
    for entry in rec.get("links", []):
        entries.append({"path": entry["path"], "kind": "link",
                        "target": entry.get("target"),
                        "present": os.path.lexists(entry["path"])})
    entries.sort(key=lambda e: e["path"])
    return {"package": real, "version": rec.get("version"),
            "count": len(entries), "files": entries}

def cmd_files(args):
    report = files_report(args.pkg)
    if args.json:
        print(json.dumps(report, indent=2))
        return
    if not report["files"]:
        print(f"{report['package']} {report['version']} owns no recorded files.")
        return
    print(f"{report['package']} {report['version']} — {report['count']} path(s):")
    for entry in report["files"]:
        line = entry["path"]
        if entry["kind"] == "link":
            line += f" -> {entry['target']}"
        if not entry["present"]:
            line += " (missing)"
        print(line)

SIZE_LARGEST = 5

def _size_on_disk(path: str):
    """Bytes on disk via lstat, or None when the path is missing."""
    try:
        return os.lstat(path).st_size
    except OSError:
        return None

def _package_size(name: str, rec: dict) -> dict:
    """Real sizes on disk for one package's owned files and links."""
    total = count = missing = 0
    largest = []
    owned = [e["path"] for e in rec.get("files", [])]
    owned += [e["path"] for e in rec.get("links", [])]
    for path in owned:
        size = _size_on_disk(path)
        if size is None:
            missing += 1
            continue
        total += size
        count += 1
        largest.append({"path": path, "bytes": size})
    largest.sort(key=lambda e: (-e["bytes"], e["path"]))
    return {"package": name, "version": rec.get("version"),
            "bytes": total, "files": count, "missing": missing,
            "largest": largest[:SIZE_LARGEST]}

def size_report(name: str = None, packages: dict = None) -> dict:
    """Disk usage of installed packages, read from the filesystem now.

    Read-only and never hashes anything (`aircake verify` owns hashes).
    Missing owned paths are counted separately and do not add to the
    total. With no name every installed package is listed biggest first;
    with a name only that package is reported, plus its largest files.
    """
    if packages is None:
        packages = load_db()
    if name is None:
        rows = [_package_size(pkg, packages[pkg]) for pkg in sorted(packages)]
        rows.sort(key=lambda r: (-r["bytes"], r["package"]))
        return {"packages": rows,
                "total_bytes": sum(r["bytes"] for r in rows),
                "total_files": sum(r["files"] for r in rows),
                "missing": sum(r["missing"] for r in rows)}
    wanted = name.lower()
    real = wanted if wanted in packages else None
    if real is None:
        providers = sorted(n for n, rec in packages.items()
                           if wanted in rec.get("provides", []))
        real = providers[0] if providers else None
    if real is None:
        raise ValueError(f"{wanted} is not installed")
    report = _package_size(real, packages[real])
    report["asked"] = wanted
    return report

def cmd_size(args):
    report = size_report(args.pkg)
    if args.json:
        print(json.dumps(report, indent=2))
        return
    if args.pkg is None:
        if not report["packages"]:
            print("No packages installed.")
            return
        for row in report["packages"]:
            line = (f"{row['package']} {row['version']} — {row['bytes']} bytes, "
                    f"{row['files']} file(s)")
            if row["missing"]:
                line += f", {row['missing']} missing"
            print(line)
        print(f"Total: {report['total_bytes']} bytes in {report['total_files']} file(s)")
        if report["missing"]:
            print(f"Missing files: {report['missing']} (not counted in the total)")
        return
    print(f"{report['package']} {report['version']} — {report['bytes']} bytes in "
          f"{report['files']} file(s)")
    if report["missing"]:
        print(f"Missing files: {report['missing']} (not counted in the total)")
    if not report["largest"]:
        print("No files present on disk.")
        return
    print("Largest files:")
    for entry in report["largest"]:
        print(f"  {entry['bytes']} bytes  {entry['path']}")

def rdepends_report(name: str, packages: dict = None) -> dict:
    """Who needs this package, directly and transitively. Read-only.

    The removal-preview flip side of `tree`: if you removed this, what
    would break? Virtual names resolve through `provides` (a requirer of
    any provided name counts), cycles cannot loop the walk, and
    `removable` is honest — true only when nothing installed requires it.
    Explicit requirers are named separately: those are the apps a human
    actually chose, so they are the real blockers.
    """
    if packages is None:
        packages = load_db()
    wanted = name.lower()
    real = wanted if wanted in packages else None
    if real is None:
        providers = sorted(n for n, rec in packages.items()
                           if wanted in rec.get("provides", []))
        real = providers[0] if providers else None
    if real is None:
        raise ValueError(f"{wanted} is not installed")

    def direct_requirers(target: str) -> list:
        answers = {target} | set(packages[target].get("provides", []))
        return sorted(n for n, other in packages.items()
                      if n != target and answers & set(other.get("requires", {})))

    direct = direct_requirers(real)
    seen, frontier = set(direct), list(direct)
    while frontier:
        nxt = []
        for cur in frontier:
            for parent in direct_requirers(cur):
                if parent != real and parent not in seen:
                    seen.add(parent); nxt.append(parent)
        frontier = nxt
    transitive = sorted(seen - set(direct))
    explicit = sorted(n for n in seen
                      if packages[n].get("reason") == "explicit")
    return {"package": real, "asked": wanted,
            "version": packages[real].get("version"),
            "direct": direct, "transitive": transitive,
            "explicit_blockers": explicit,
            "removable": not direct}

def cmd_rdepends(args):
    report = rdepends_report(args.pkg)
    if args.json:
        print(json.dumps(report, indent=2))
        return
    alias = "" if report["asked"] == report["package"] else f" (provided by {report['package']})"
    print(f"{report['package']} {report['version']}{alias}")
    if report["removable"]:
        print("  Nothing installed requires it — safe to remove "
              "(as far as dependencies go).")
        return
    print("  Required by: " + ", ".join(report["direct"]))
    if report["transitive"]:
        print("  Also breaks (through them): " + ", ".join(report["transitive"]))
    if report["explicit_blockers"]:
        print("  Apps you chose that need it: "
              + ", ".join(report["explicit_blockers"]))


def twins_report(packages: dict = None) -> dict:
    """Paths claimed by more than one installed package. Read-only.

    Two packages owning one path means the last install silently won and
    removing either may delete the other's file — exactly the kind of
    quiet overwrite a little-hardware OS should surface, not hide.
    Files and links both count; a package listing its own path twice
    is sloppy but not a twin, so owners are distinct packages.
    """
    if packages is None:
        packages = load_db()
    owners = {}
    for name in sorted(packages):
        rec = packages[name]
        claimed = [("file", e) for e in rec.get("files", [])]
        claimed += [("link", e) for e in rec.get("links", [])]
        seen = set()
        for kind, entry in claimed:
            path = entry.get("path")
            if not path or (kind, path) in seen:
                continue
            seen.add((kind, path))
            owner = {"package": name, "kind": kind}
            if kind == "link":
                owner["target"] = entry.get("target")
            owners.setdefault(path, []).append(owner)
    twins = [{"path": path, "owners": sorted(o, key=lambda x: x["package"])}
             for path, o in sorted(owners.items())
             if len({x["package"] for x in o}) > 1]
    return {"clean": not twins, "count": len(twins),
            "packages": sorted({o["package"] for t in twins
                                for o in t["owners"]}),
            "twins": twins}

def cmd_twins(args):
    report = twins_report()
    if args.json:
        print(json.dumps(report, indent=2))
        return
    if report["clean"]:
        print("No twins: every recorded path has exactly one owner.")
        return
    print(f"{report['count']} path(s) claimed by more than one package:")
    for twin in report["twins"]:
        who = ", ".join(
            o["package"] + (f" (link -> {o['target']})"
                            if o["kind"] == "link" else "")
            for o in twin["owners"])
        print(f"  {twin['path']}  —  {who}")
    print("Removing any of these may delete a file another package "
          "still expects. Twins only reports; it changed nothing.")


def history_report(name: str, receipts: list = None,
                   packages: dict = None) -> dict:
    """One package's life story from the Ember Receipts. Read-only.

    `aircake receipt` shows everything; history answers "what happened to
    THIS app?" — installed, upgraded, removed, reinstalled — including
    after it is gone, which is exactly when you want the story. The whole
    chain is verified and the verdict travels with the report, so a
    tampered history never presents itself as fact.
    """
    if receipts is None:
        receipts = load_receipts()
    if packages is None:
        packages = load_db()
    wanted = name.lower()
    events = [e for e in receipts if e.get("package") == wanted]
    installed = packages.get(wanted)
    if not events and installed is None:
        raise ValueError(f"no Ember Receipts for {wanted} "
                         "and it is not installed")
    problems = verify_receipts(receipts)
    return {"package": wanted,
            "installed": installed is not None,
            "version": installed.get("version") if installed else None,
            "count": len(events),
            "chain_ok": not problems,
            "chain_problems": problems,
            "events": events}

def cmd_history(args):
    report = history_report(args.pkg)
    if args.json:
        print(json.dumps(report, indent=2))
        return
    now = (f"installed {report['version']}" if report["installed"]
           else "not installed now")
    print(f"{report['package']}: {report['count']} receipt(s), {now}")
    if not report["events"]:
        print("  No receipts yet — it predates Ember Receipts, or was "
              "seeded into the image.")
    for entry in report["events"]:
        when = time.strftime("%Y-%m-%d %H:%M",
                             time.localtime(entry.get("time", 0)))
        change = f"{entry.get('from') or '—'} -> {entry.get('to') or '—'}"
        reason = f"  ({entry['reason']})" if entry.get("reason") else ""
        print(f"  #{entry.get('seq')} {when}  {entry.get('action')}  "
              f"{change}{reason}")
    if not report["chain_ok"]:
        print("  WARNING: receipt chain broken: "
              + "; ".join(report["chain_problems"]))


def licenses_report(packages: dict = None) -> dict:
    """License census of installed packages. Read-only.

    OpenFiddles' promise is open and free, code always public — this is
    the receipt: every installed package grouped by its declared
    license. A package with no license recorded is listed as unknown,
    never quietly assumed free.
    """
    if packages is None:
        packages = load_db()
    groups = {}
    for name in sorted(packages):
        lic = str(packages[name].get("license") or "").strip()
        groups.setdefault(lic or "unknown", []).append(name)
    ordered = [{"license": lic, "count": len(names), "packages": names}
               for lic, names in sorted(groups.items(),
                                        key=lambda kv: (-len(kv[1]), kv[0]))]
    return {"total": len(packages), "licenses": ordered,
            "unknown": groups.get("unknown", [])}

def cmd_licenses(args):
    report = licenses_report()
    if args.json:
        print(json.dumps(report, indent=2))
        return
    if not report["total"]:
        print("No packages installed — nothing to census.")
        return
    print(f"{report['total']} installed package(s), "
          f"{len(report['licenses'])} license(s):")
    for group in report["licenses"]:
        print(f"  {group['license']}: {group['count']} "
              f"({', '.join(group['packages'])})")
    if report["unknown"]:
        print("Unknown means no license was recorded — not assumed free. "
              "Licenses only reports; it changed nothing.")


def owns_report(path: str, packages: dict = None) -> dict:
    """Which installed package(s) own a path? Read-only reverse of `files`.

    Exact recorded-path match (the query is made absolute first, symlinks
    are not resolved — a link is owned as itself). More than one owner is
    the `twins` problem, named here too. No owner is an honest answer:
    the path is yours, the system's, or left behind — AirCake never
    guesses.
    """
    if packages is None:
        packages = load_db()
    wanted = os.path.abspath(path)
    owners = []
    for name in sorted(packages):
        rec = packages[name]
        for kind, key in (("file", "files"), ("link", "links")):
            for entry in rec.get(key, []):
                if os.path.abspath(entry.get("path", "")) == wanted:
                    owner = {"package": name, "version": rec.get("version"),
                             "kind": kind,
                             "present": os.path.lexists(wanted)}
                    if kind == "link":
                        owner["target"] = entry.get("target")
                    owners.append(owner)
    return {"path": wanted, "owners": owners, "count": len(owners)}

def cmd_owns(args):
    report = owns_report(args.path)
    if args.json:
        print(json.dumps(report, indent=2))
    elif not report["owners"]:
        print(f"No installed package owns {report['path']} — it is yours, "
              "the system's, or left behind. Owns only reports; it "
              "changed nothing.")
    else:
        for owner in report["owners"]:
            line = (f"{report['path']} is owned by {owner['package']} "
                    f"{owner['version']} ({owner['kind']}")
            if owner["kind"] == "link":
                line += f" -> {owner.get('target')}"
            line += ")"
            if not owner["present"]:
                line += " (missing on disk)"
            print(line)
        if report["count"] > 1:
            print("More than one owner — see `aircake twins`.")
    if not report["owners"]:
        raise ValueError(f"no installed package owns {report['path']}")


FIND_DEFAULT_LIMIT = 200

def find_report(query: str, missing: bool = False, packages: dict = None) -> dict:
    """Search installed paths (files and links) for a name. Read-only.

    The query matches a path case-insensitively: a plain substring, or a
    glob when it contains * ? or [. With missing=True only paths gone from
    disk are returned. Nothing is hashed and nothing is changed here.
    """
    if packages is None:
        packages = load_db(read_only=True)
    if not query or not query.strip():
        raise ValueError("find needs non-empty search text")
    needle = query.lower()
    if any(ch in needle for ch in "*?["):
        matcher = lambda path: fnmatch.fnmatchcase(path.lower(), needle)
    else:
        matcher = lambda path: needle in path.lower()
    if not packages:
        raise ValueError("The ownership database is empty — no installed packages to search. "
                         "Install a package first.")
    total = 0
    matches = []
    for name in sorted(packages):
        rec = packages[name]
        for kind, key in (("file", "files"), ("link", "links")):
            for entry in rec.get(key, []):
                total += 1
                path = entry.get("path") or ""
                if not path or not matcher(path):
                    continue
                present = os.path.lexists(path)
                if missing and present:
                    continue
                matches.append({"path": path, "kind": kind,
                                "package": name, "version": rec.get("version"),
                                "present": present})
    if total == 0:
        raise ValueError("The ownership database is empty — no installed files to search. "
                         "Install a package first.")
    matches.sort(key=lambda m: (m["path"], m["package"], m["kind"]))
    return {"query": query, "count": len(matches), "matches": matches}

def cmd_find(args):
    if args.limit is not None and args.limit < 1:
        raise ValueError("--limit must be 1 or more")
    report = find_report(args.query, missing=args.missing)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        limit = args.limit if args.limit is not None else FIND_DEFAULT_LIMIT
        for match in report["matches"][:limit]:
            state = "present" if match["present"] else "missing"
            print(f"{match['path']}  {match['package']} {match['version']}  "
                  f"{match['kind']}  {state}")
        shown = min(report["count"], limit)
        more = report["count"] - shown
        if more:
            print(f"... and {more} more match(es) not shown "
                  f"(use --limit {report['count']} or --json to see all)")
    if not report["matches"]:
        if args.missing:
            raise ValueError(f"no missing installed paths match {args.query!r}")
        raise ValueError(f"no installed path matches {args.query!r}")


def mark_package(name: str, reason: str, packages: dict = None) -> dict:
    """Change why a package counts as installed: explicit or dependency.

    The owner's word, like hold: marking explicit protects a package from
    autoremove even if it first arrived as a dependency; marking dependency
    hands it back to autoremove once nothing requires it. Virtual names
    resolve through provides. Returns old/new reason; saves only on change
    when operating on the real db (packages=None).
    """
    if reason not in ("explicit", "dependency"):
        raise ValueError(f"mark must be explicit or dependency, not {reason!r}")
    own = packages is None
    if own:
        packages = load_db()
    wanted = name.lower()
    real = wanted
    if real not in packages:
        providers = sorted(n for n, rec in packages.items()
                           if wanted in rec.get("provides", []))
        if not providers:
            raise ValueError(f"{wanted} is not installed")
        real = providers[0]
    old = packages[real].get("reason") or "unknown"
    changed = old != reason
    if changed:
        packages[real]["reason"] = reason
        if own:
            save_db(packages)
    required_by = sorted(
        n for n, other in packages.items() if n != real and
        ({real} | set(packages[real].get("provides", [])))
        & set(other.get("requires", {})))
    return {"package": real, "asked": wanted,
            "version": packages[real].get("version"),
            "old_reason": old, "reason": reason, "changed": changed,
            "required_by": required_by,
            "orphan": reason == "dependency" and not required_by}

def cmd_mark(args):
    reason = "explicit" if args.explicit else "dependency"
    report = mark_package(args.pkg, reason)
    if args.json:
        print(json.dumps(report, indent=2))
        return
    alias = "" if report["asked"] == report["package"] else f" (provided by {report['package']})"
    if not report["changed"]:
        print(f"{report['package']} {report['version']}{alias} is already marked {reason}.")
    elif reason == "explicit":
        print(f"{report['package']} {report['version']}{alias} marked explicit — "
              "you meant to keep it, so autoremove will leave it alone.")
    else:
        print(f"{report['package']} {report['version']}{alias} marked dependency.")
        if report["orphan"]:
            print("  Nothing installed requires it — `aircake autoremove --dry-run` "
                  "would now offer to remove it.")
        else:
            print("  Required by: " + ", ".join(report["required_by"]))


def export_report(packages: dict = None) -> dict:
    """Travel Kit: the explicit packages needed to rebuild this install.

    Read-only and shareable: name/version/held only — no file paths, no
    source URLs, no machine details. Dependencies are left out on purpose;
    installing the explicit list on a fresh FlairiumOS pulls them back in.
    Unknown-reason packages are counted, never silently included or dropped.
    """
    if packages is None:
        packages = load_db()
    explicit = []
    for name, rec in sorted(packages.items()):
        if rec.get("reason") == "explicit":
            hold = rec.get("hold") if isinstance(rec.get("hold"), dict) else None
            explicit.append({"name": name, "version": rec.get("version"),
                             "held": hold is not None,
                             "hold_reason": hold.get("reason") if hold else None})
    return {"format": "aircake-travel-kit-1",
            "packages": explicit,
            "explicit_count": len(explicit),
            "dependency_count": sum(1 for r in packages.values()
                                    if r.get("reason") == "dependency"),
            "unknown_count": sum(1 for r in packages.values()
                                 if r.get("reason") not in ("explicit", "dependency"))}

def cmd_export(args):
    report = export_report()
    if args.json:
        print(json.dumps(report, indent=2))
        return
    print("# FlairiumOS Travel Kit — apps you meant to keep.")
    print("# Rebuild a fresh install with: aircake install <names below>")
    print("# Dependencies are not listed; AirCake pulls them back in.")
    for pkg in report["packages"]:
        held = " (held)" if pkg["held"] else ""
        print(f"# {pkg['name']} {pkg['version']}{held}")
        print(pkg["name"])
    if not report["packages"]:
        print("# (nothing marked explicit yet — see: aircake mark <pkg> --explicit)")
    print(f"# {report['explicit_count']} explicit, "
          f"{report['dependency_count']} dependencies left to AirCake"
          + (f", {report['unknown_count']} unknown-reason (not included; "
             "check with aircake installed)" if report["unknown_count"] else "")
          + ". Save a copy: aircake export --json > travel-kit.json")


def parse_travel_kit(text: str) -> list:
    """Parse a Travel Kit from `aircake export` (JSON or plain names).

    Names are validated and de-duplicated; anything else is refused
    plainly rather than guessed at, since the result feeds an install
    command line the owner may copy.
    """
    stripped = text.strip()
    entries = []
    if stripped.startswith("{"):
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ValueError(f"travel kit is not valid JSON: {exc.msg}") from exc
        if not isinstance(data, dict) or data.get("format") != "aircake-travel-kit-1":
            raise ValueError("not an aircake-travel-kit-1 file "
                             "(make one with: aircake export --json > travel-kit.json)")
        raw = data.get("packages")
        if not isinstance(raw, list):
            raise ValueError("travel kit has no packages list")
        for item in raw:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                raise ValueError("travel kit package entry has no name")
            entries.append({"name": item["name"].lower(),
                            "version": item.get("version"),
                            "held": bool(item.get("held")),
                            "hold_reason": item.get("hold_reason")})
    else:
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            entries.append({"name": line.split()[0].lower(), "version": None,
                            "held": False, "hold_reason": None})
    seen, kit = set(), []
    for entry in entries:
        if not NAME_RE.match(entry["name"]):
            raise ValueError(f"travel kit has an unsafe package name: {entry['name']!r}")
        if entry["name"] not in seen:
            seen.add(entry["name"])
            kit.append(entry)
    return kit

def import_report(kit: list, packages: dict = None) -> dict:
    """Rebuild plan for a Travel Kit against what is installed here.

    Read-only: installs nothing, marks nothing, holds nothing. It sorts
    the kit into already-here (and whether as explicit), missing, and
    version/hold differences, and names the exact commands that would
    close each gap. Virtual names resolve through provides.
    """
    if packages is None:
        packages = load_db()
    rows = []
    for entry in kit:
        wanted = entry["name"]
        real = wanted if wanted in packages else next(
            (n for n in sorted(packages)
             if wanted in packages[n].get("provides", [])), None)
        if real is None:
            rows.append({**entry, "status": "missing", "installed_name": None,
                         "installed_version": None, "reason": None,
                         "version_differs": False, "held_here": False})
            continue
        rec = packages[real]
        reason = rec.get("reason") if rec.get("reason") in ("explicit", "dependency") else "unknown"
        rows.append({**entry, "status": f"present-{reason}",
                     "installed_name": real,
                     "installed_version": rec.get("version"),
                     "reason": reason,
                     "version_differs": bool(entry.get("version"))
                     and entry["version"] != rec.get("version"),
                     "held_here": isinstance(rec.get("hold"), dict)})
    return {"format": "aircake-travel-kit-plan-1", "packages": rows,
            "kit_count": len(rows),
            "to_install": [r["name"] for r in rows if r["status"] == "missing"],
            "to_mark_explicit": [r["installed_name"] for r in rows
                                 if r["status"] in ("present-dependency", "present-unknown")],
            "version_differs": [r["name"] for r in rows if r["version_differs"]],
            "hold_mismatch": [r["name"] for r in rows
                              if r["status"] != "missing" and r["held"] != r["held_here"]]}

def cmd_import(args):
    try:
        text = Path(args.file).read_text()
    except OSError as exc:
        raise ValueError(f"cannot read travel kit {args.file}: {exc.strerror or exc}") from exc
    report = import_report(parse_travel_kit(text))
    if args.json:
        print(json.dumps(report, indent=2))
        return
    if not report["packages"]:
        print("That travel kit is empty — nothing to rebuild.")
        return
    for row in report["packages"]:
        alias = "" if row["installed_name"] in (None, row["name"]) else f" (provided by {row['installed_name']})"
        if row["status"] == "missing":
            print(f"  missing    {row['name']}"
                  + (f" (kit had {row['version']})" if row["version"] else ""))
        else:
            diff = f", kit had {row['version']}" if row["version_differs"] else ""
            print(f"  {row['status']:<10} {row['name']} {row['installed_version']}{alias}{diff}")
    if report["to_install"]:
        print("Install the missing ones with:")
        print("  aircake install " + " ".join(report["to_install"]))
    for name in report["to_mark_explicit"]:
        print(f"Here but not marked explicit (autoremove could take it): "
              f"aircake mark {name} --explicit")
    for name in report["hold_mismatch"]:
        print(f"Hold differs from the kit for {name} — see: aircake hold {name}")
    if not (report["to_install"] or report["to_mark_explicit"] or report["hold_mismatch"]):
        print("This install already matches the kit. 🎒")
    print("Read-only plan: nothing was installed or changed.")


def provides_report(name: str = None, packages: dict = None) -> dict:
    """Who answers to which virtual name? Read-only provides census.

    A package may `provides` a virtual name (say `mail-reader`) that
    other packages require; this is the plain map of those aliases.
    With no name every virtual name is listed with its provider(s);
    names with more than one provider are flagged ambiguous (AirCake
    resolves to the first, so the owner should know), and a virtual
    name that also is a real installed package is flagged as shadowing
    it. With a name, just that name is answered: real package, virtual
    provider(s), or an honest error when nobody answers to it. A
    package providing its own name is not counted as its own provider.
    """
    if packages is None:
        packages = load_db()
    virtual = {}
    for pkg in sorted(packages):
        rec = packages[pkg]
        provided = rec.get("provides") if isinstance(rec.get("provides"), list) else []
        for alias in provided:
            if not isinstance(alias, str):
                continue
            alias = alias.lower()
            if alias == pkg:
                continue
            reason = rec.get("reason") if rec.get("reason") in ("explicit", "dependency") else "unknown"
            virtual.setdefault(alias, []).append(
                {"package": pkg, "version": rec.get("version"), "reason": reason})
    def row(alias):
        providers = virtual.get(alias, [])
        return {"name": alias, "providers": providers,
                "ambiguous": len(providers) > 1,
                "shadows_real_package": alias in packages}
    if name is None:
        rows = [row(alias) for alias in sorted(virtual)]
        return {"virtual_names": rows, "count": len(rows),
                "ambiguous": [r["name"] for r in rows if r["ambiguous"]],
                "shadowing": [r["name"] for r in rows if r["shadows_real_package"]]}
    wanted = name.lower()
    if wanted not in packages and wanted not in virtual:
        raise ValueError(f"nothing installed answers to {wanted} "
                         "(not a real package, and no package provides it)")
    report = row(wanted)
    report["is_real_package"] = wanted in packages
    report["real_version"] = packages[wanted].get("version") if wanted in packages else None
    return report

def cmd_provides(args):
    report = provides_report(args.name)
    if args.json:
        print(json.dumps(report, indent=2))
        return
    def provider_text(providers):
        return ", ".join(f"{p['package']} {p['version']} ({p['reason']})"
                         for p in providers)
    if args.name is not None:
        if report["is_real_package"]:
            print(f"{report['name']} {report['real_version']} is a real installed package.")
            if report["providers"]:
                print(f"  Also provided by: {provider_text(report['providers'])} "
                      "(the real package wins).")
        else:
            print(f"{report['name']} is a virtual name, provided by: "
                  f"{provider_text(report['providers'])}.")
            if report["ambiguous"]:
                print("  More than one provider — AirCake resolves to the first; "
                      "removing it would hand the name to the next.")
        return
    if not report["virtual_names"]:
        print("No virtual names here — every installed package answers "
              "only to its own name.")
        return
    for row in report["virtual_names"]:
        flags = ""
        if row["ambiguous"]:
            flags += " (ambiguous: more than one provider)"
        if row["shadows_real_package"]:
            flags += " (also a real package — the real one wins)"
        print(f"{row['name']} <- {provider_text(row['providers'])}{flags}")
    print(f"{report['count']} virtual name(s)"
          + (f", {len(report['ambiguous'])} ambiguous" if report["ambiguous"] else "")
          + (f", {len(report['shadowing'])} shadowing a real package"
             if report["shadowing"] else "") + ".")


def conflicts_report(name: str = None, packages: dict = None) -> dict:
    """Installed packages that declare they cannot coexist. Read-only.

    Install-time resolution refuses a declared conflict, but a database
    can still end up holding one (older AirCake, a hand-restored backup,
    a virtual name whose provider changed). This census names every
    declared conflict and flags the ones that are actually present:
    the named package installed, or an installed package providing
    that virtual name. A package conflicting only with itself (or a
    virtual name only it provides) is flagged separately, never as a
    clash with a neighbour. With a name, only rows involving that
    package (or its providers) are shown. Reports only; removes nothing.
    """
    if packages is None:
        packages = load_db()
    providers = {}
    for pkg in sorted(packages):
        provided = packages[pkg].get("provides")
        for alias in provided if isinstance(provided, list) else []:
            if isinstance(alias, str) and alias.lower() != pkg:
                providers.setdefault(alias.lower(), []).append(pkg)
    focus = None
    if name is not None:
        wanted = name.lower()
        focus = ({wanted} if wanted in packages else set()) | set(providers.get(wanted, []))
        if not focus:
            raise ValueError(f"nothing installed answers to {wanted} "
                             "(not a real package, and no package provides it)")
    declared, active, self_conflicts = [], [], []
    seen_active = set()
    for pkg in sorted(packages):
        rec = packages[pkg]
        raw = rec.get("conflicts")
        names = sorted({c.lower() for c in raw if isinstance(c, str) and c.strip()}) \
            if isinstance(raw, list) else []
        if names and (focus is None or pkg in focus):
            declared.append({"package": pkg, "version": rec.get("version"),
                             "conflicts": names})
        for clash in names:
            targets = []
            if clash in packages and clash != pkg:
                targets.append((clash, "package"))
            for provider in providers.get(clash, []):
                if provider != pkg and provider not in [t for t, _ in targets]:
                    targets.append((provider, f"provides:{clash}"))
            if clash == pkg or (clash not in packages and providers.get(clash)
                                and all(p == pkg for p in providers[clash])):
                if focus is None or pkg in focus:
                    self_conflicts.append({"package": pkg, "declared_name": clash})
            for target, via in targets:
                if focus is not None and pkg not in focus and target not in focus:
                    continue
                key = (pkg, target, clash)
                if key in seen_active:
                    continue
                seen_active.add(key)
                other_raw = packages[target].get("conflicts")
                other = {c.lower() for c in other_raw if isinstance(c, str)} \
                    if isinstance(other_raw, list) else set()
                mutual = pkg in other or bool(other & {
                    a.lower() for a in (packages[pkg].get("provides") or [])
                    if isinstance(a, str)})
                active.append({"package": pkg, "conflicts_with": target,
                               "declared_name": clash, "via": via,
                               "mutual": mutual})
    active.sort(key=lambda r: (r["package"], r["conflicts_with"], r["declared_name"]))
    return {"clean": not active, "active_count": len(active),
            "declared": declared, "active": active,
            "self_conflicts": self_conflicts,
            "packages": sorted({r["package"] for r in active}
                               | {r["conflicts_with"] for r in active})}

def cmd_conflicts(args):
    report = conflicts_report(args.name)
    if args.json:
        print(json.dumps(report, indent=2))
        return
    for row in report["active"]:
        via = "" if row["via"] == "package" else f" (via virtual name {row['declared_name']})"
        mutual = " — both declare it" if row["mutual"] else ""
        print(f"  {row['package']} conflicts with {row['conflicts_with']}{via}{mutual}")
    for row in report["self_conflicts"]:
        print(f"  {row['package']} declares a conflict with itself "
              f"({row['declared_name']}) — sloppy metadata, no neighbour involved")
    if report["clean"] and not report["self_conflicts"]:
        print("No conflicts: no installed package declares a clash with "
              "anything else installed.")
    elif report["clean"]:
        print("No installed neighbour clashes; only the self-conflict(s) above.")
    else:
        print(f"{report['active_count']} active conflict(s) installed. "
              "Conflicts only reports; it changed nothing. "
              "Remove one side with: aircake remove <pkg>")


def cycles_report(name: str = None, packages: dict = None) -> dict:
    """Installed packages whose requirements loop back on themselves.

    Read-only. Install-time resolution refuses a dependency cycle, but
    a database can still hold one (older AirCake, a hand-restored
    backup, a virtual name whose provider changed). Requirements
    resolve the way AirCake resolves them: a real package wins, else
    the first provider of the virtual name. Each loop is reported as
    one concrete path (alpha -> beta -> alpha) with the virtual name
    named where an edge goes through one. A package requiring only
    itself is flagged separately, like a self-conflict. Requirements
    nothing installed answers to are doctor's job, not a cycle.
    With a name, only loops involving that package (virtual names
    work) are shown. Reports only; removes nothing.
    """
    if packages is None:
        packages = load_db()
    providers = {}
    for pkg in sorted(packages):
        provided = packages[pkg].get("provides")
        for alias in provided if isinstance(provided, list) else []:
            if isinstance(alias, str) and alias.lower() != pkg:
                providers.setdefault(alias.lower(), []).append(pkg)
    focus = None
    if name is not None:
        wanted = name.lower()
        focus = ({wanted} if wanted in packages else set()) | set(providers.get(wanted, []))
        if not focus:
            raise ValueError(f"nothing installed answers to {wanted} "
                             "(not a real package, and no package provides it)")
    edges, self_loops = {}, []
    for pkg in sorted(packages):
        raw = packages[pkg].get("requires")
        wanted_names = sorted({r.lower() for r in raw if isinstance(r, str) and r.strip()}) \
            if isinstance(raw, dict) else []
        resolved = {}
        for req in wanted_names:
            if req in packages:
                target, via = req, "package"
            elif providers.get(req):
                target, via = providers[req][0], f"provides:{req}"
            else:
                continue
            if target == pkg:
                self_loops.append({"package": pkg, "declared_name": req})
            elif target not in resolved:
                resolved[target] = via
        edges[pkg] = resolved
    # Strongly connected groups (Kosaraju): a group of 2+ is a loop.
    visited, order = set(), []
    for start in sorted(edges):
        if start in visited:
            continue
        stack = [(start, iter(sorted(edges[start])))]
        visited.add(start)
        while stack:
            node, neighbours = stack[-1]
            nxt = next((n for n in neighbours if n not in visited), None)
            if nxt is None:
                order.append(node)
                stack.pop()
            else:
                visited.add(nxt)
                stack.append((nxt, iter(sorted(edges[nxt]))))
    reverse = {pkg: [] for pkg in edges}
    for pkg, targets in edges.items():
        for target in targets:
            reverse[target].append(pkg)
    groups, assigned = [], set()
    for start in reversed(order):
        if start in assigned:
            continue
        group, stack = [], [start]
        assigned.add(start)
        while stack:
            node = stack.pop()
            group.append(node)
            for parent in reverse[node]:
                if parent not in assigned:
                    assigned.add(parent)
                    stack.append(parent)
        if len(group) > 1:
            groups.append(sorted(group))
    def cycle_path(group):
        members = set(group)
        start = group[0]
        stack = [(start, [start])]
        seen = {start}
        while stack:
            node, path = stack.pop()
            for target in sorted(edges[node], reverse=True):
                if target == start and len(path) > 1:
                    return path + [start]
                if target in members and target not in seen:
                    seen.add(target)
                    stack.append((target, path + [target]))
        return group + [group[0]]  # unreachable in a real loop; stay honest
    loops = []
    for group in sorted(groups):
        if focus is not None and not focus & set(group):
            continue
        path = cycle_path(group)
        loops.append({
            "packages": group,
            "path": path,
            "edges": [{"from": a, "to": b, "via": edges[a][b]}
                      for a, b in zip(path, path[1:])],
        })
    shown_self = [s for s in self_loops if focus is None or s["package"] in focus]
    return {"clean": not loops, "loop_count": len(loops),
            "loops": loops, "self_loops": shown_self,
            "packages": sorted({p for loop in loops for p in loop["packages"]})}

def cmd_cycles(args):
    report = cycles_report(args.name)
    if args.json:
        print(json.dumps(report, indent=2))
        return
    for loop in report["loops"]:
        steps = []
        for edge in loop["edges"]:
            via = "" if edge["via"] == "package" else f" (via {edge['via'].split(':', 1)[1]})"
            steps.append(f"{edge['from']} ->{via} {edge['to']}")
        print("  loop: " + "; ".join(steps))
        extra = sorted(set(loop["packages"]) - set(loop["path"]))
        if extra:
            print(f"    also in this loop: {', '.join(extra)}")
    for row in report["self_loops"]:
        print(f"  {row['package']} requires itself ({row['declared_name']}) "
              "— sloppy metadata, no neighbour involved")
    if report["clean"] and not report["self_loops"]:
        print("No dependency loops: every installed package's requirements "
              "end somewhere instead of circling back.")
    elif report["clean"]:
        print("No neighbour loops; only the self-requirement(s) above.")
    else:
        print(f"{report['loop_count']} dependency loop(s) installed. "
              "Cycles only reports; it changed nothing. "
              "Breaking one means fixing a package's requires, "
              "not removing packages at random.")


def leaves_report(packages: dict = None) -> dict:
    """Installed packages nothing else needs, split by why they stay.

    Read-only. A package is "needed" when another installed package
    requires it, resolved the way AirCake resolves requirements: a
    real package wins, else the first provider of the virtual name.
    Requiring only itself does not make a package needed. Leaves are
    split into chosen roots (installed explicitly — the owner's
    picks, exactly what `aircake export` packs) and orphans
    (dependency-marked but needed by nobody — what `aircake
    autoremove` would sweep). Held packages are marked, never
    hidden. Reports only; removes nothing.
    """
    if packages is None:
        packages = load_db()
    providers = {}
    for pkg in sorted(packages):
        provided = packages[pkg].get("provides")
        for alias in provided if isinstance(provided, list) else []:
            if isinstance(alias, str) and alias.lower() != pkg:
                providers.setdefault(alias.lower(), []).append(pkg)
    needed = set()
    for pkg in sorted(packages):
        raw = packages[pkg].get("requires")
        wanted = sorted({r.lower() for r in raw
                         if isinstance(r, str) and r.strip()}) \
            if isinstance(raw, dict) else []
        for req in wanted:
            if req in packages:
                target = req
            elif providers.get(req):
                target = providers[req][0]
            else:
                continue
            if target != pkg:
                needed.add(target)
    held = held_packages(packages)
    roots, orphans = [], []
    for pkg in sorted(packages):
        if pkg in needed:
            continue
        rec = packages[pkg]
        row = {"package": pkg, "version": rec.get("version") or "unknown",
               "reason": rec.get("reason") or "unknown",
               "held": pkg in held}
        (roots if row["reason"] == "explicit" else orphans).append(row)
    return {"installed": len(packages), "needed": len(needed),
            "roots": roots, "orphans": orphans,
            "leaf_count": len(roots) + len(orphans)}

def cmd_leaves(args):
    report = leaves_report()
    if args.json:
        print(json.dumps(report, indent=2))
        return
    def show(title, rows):
        if rows:
            print(title)
            for row in rows:
                held = " (held)" if row["held"] else ""
                print(f"  {row['package']} {row['version']}{held}")
    show("Chosen roots — installed explicitly, needed by nobody "
         "(your picks; `aircake export` packs these):", report["roots"])
    show("Orphans — dependency-marked, needed by nobody "
         "(`aircake autoremove` would sweep these):", report["orphans"])
    if not report["leaf_count"]:
        print("No leaves: every installed package is needed by another. "
              "(A requirement loop can cause that — see `aircake cycles`.)")
    else:
        print(f"{report['leaf_count']} leaf package(s) of "
              f"{report['installed']} installed; {report['needed']} "
              "needed by something else. Leaves only reports; "
              "it removed nothing.")


def age_report(packages: dict = None, receipts: list = None,
               now: int = None, min_days: int = None) -> dict:
    """How long since each installed package last changed, oldest first.

    Read-only. The last Ember Receipt naming a package with an
    install/upgrade/repair action is its last-change time; a package
    with no such receipt predates Ember Receipts (or arrived another
    way) and is reported as unknown age, never guessed. A receipt
    timestamped in the future is flagged as clock skew, not hidden.
    ``min_days`` keeps only packages at least that old, plus the
    unknowns (their age cannot be proven younger). Held packages are
    marked, never hidden. Reports only; upgrades nothing — for what
    *could* update, see ``aircake outdated``.
    """
    if packages is None:
        packages = load_db()
    if receipts is None:
        receipts = load_receipts()
    if now is None:
        now = int(time.time())
    if min_days is not None and min_days < 0:
        raise ValueError("--days must be 0 or more")
    last = {}
    for entry in receipts:
        name = entry.get("package")
        if name in packages and entry.get("action") in (
                "install", "upgrade", "repair"):
            when = entry.get("time")
            if isinstance(when, (int, float)) and not isinstance(when, bool):
                last[name] = entry  # later receipts win: the newest story
    held = held_packages(packages)
    rows = []
    for pkg in sorted(packages):
        entry = last.get(pkg)
        row = {"package": pkg,
               "version": packages[pkg].get("version") or "unknown",
               "held": pkg in held,
               "last_change": None, "last_action": None,
               "age_days": None, "future": False}
        if entry is not None:
            when = int(entry["time"])
            row["last_change"] = when
            row["last_action"] = entry.get("action")
            row["future"] = when > now
            row["age_days"] = max(0, (now - when) // 86400)
        rows.append(row)
    # Oldest first; unknowns lead (unprovable age), future-dated last.
    rows.sort(key=lambda r: (r["age_days"] is not None, r["future"],
                             -(r["age_days"] or 0), r["package"]))
    shown = rows if min_days is None else [
        r for r in rows
        if r["age_days"] is None or r["age_days"] >= min_days]
    return {"installed": len(packages), "now": now,
            "min_days": min_days, "packages": shown,
            "unknown": sum(1 for r in rows if r["age_days"] is None),
            "future": sum(1 for r in rows if r["future"])}

def cmd_age(args):
    report = age_report(min_days=args.days)
    if args.json:
        print(json.dumps(report, indent=2))
        return
    if not report["installed"]:
        print("No packages installed, so nothing has an age yet.")
        return
    for row in report["packages"]:
        held = " (held)" if row["held"] else ""
        if row["age_days"] is None:
            print(f"  {row['package']} {row['version']}{held} — "
                  "age unknown (no Ember Receipt; predates receipts?)")
        elif row["future"]:
            when = time.strftime("%Y-%m-%d",
                                 time.localtime(row["last_change"]))
            print(f"  {row['package']} {row['version']}{held} — "
                  f"last {row['last_action']} dated {when}, in the "
                  "future (clock skew?); age not trusted")
        else:
            days = row["age_days"]
            span = "today" if days == 0 else \
                "1 day ago" if days == 1 else f"{days} days ago"
            print(f"  {row['package']} {row['version']}{held} — "
                  f"last {row['last_action']} {span}")
    scope = f" at least {args.days} day(s) old (plus unknowns)" \
        if args.days is not None else ""
    print(f"{len(report['packages'])} of {report['installed']} "
          f"installed package(s){scope}, oldest first; "
          f"{report['unknown']} unknown age. Age only reports; "
          "it upgraded nothing (`aircake outdated` shows updates).")


def stats_report(packages: dict = None, receipts: list = None) -> dict:
    """One-glance census of this install. Read-only.

    Counts only — no file paths, source URLs, or machine details, so
    the JSON is safe to paste into a support thread. Explicit vs
    dependency, held, chosen roots vs orphans (same split as
    `aircake leaves`), recorded files/links, virtual names answered,
    license honesty (unknown is never assumed free), system-scope
    packages, and the Ember Receipt tally by action. Reports only;
    changes nothing.
    """
    if packages is None:
        packages = load_db()
    if receipts is None:
        receipts = load_receipts()
    leaves = leaves_report(packages)
    licenses = licenses_report(packages)
    reasons = {"explicit": 0, "dependency": 0, "other": 0}
    files = links = system_scope = 0
    virtual = set()
    for name, rec in packages.items():
        reason = rec.get("reason")
        reasons[reason if reason in ("explicit", "dependency")
                else "other"] += 1
        files += len(rec.get("files") or [])
        links += len(rec.get("links") or [])
        if rec.get("scope") == "system":
            system_scope += 1
        provided = rec.get("provides")
        for alias in provided if isinstance(provided, list) else []:
            if isinstance(alias, str) and alias.lower() != name:
                virtual.add(alias.lower())
    actions = {}
    for entry in receipts:
        action = entry.get("action")
        if isinstance(action, str) and action:
            actions[action] = actions.get(action, 0) + 1
    return {"installed": len(packages),
            "explicit": reasons["explicit"],
            "dependency": reasons["dependency"],
            "other_reason": reasons["other"],
            "held": len(held_packages(packages)),
            "needed": leaves["needed"],
            "roots": len(leaves["roots"]),
            "orphans": len(leaves["orphans"]),
            "files": files, "links": links,
            "virtual_names": len(virtual),
            "system_scope": system_scope,
            "licenses": len([g for g in licenses["licenses"]
                             if g["license"] != "unknown"]),
            "unknown_license": len(licenses["unknown"]),
            "receipts": len(receipts),
            "receipt_actions": dict(sorted(actions.items()))}

def cmd_stats(args):
    report = stats_report()
    if args.json:
        print(json.dumps(report, indent=2))
        return
    if not report["installed"]:
        print("No packages installed yet — nothing to census. "
              "Stats only reports; it changed nothing.")
        return
    print(f"{report['installed']} package(s) installed: "
          f"{report['explicit']} explicit, "
          f"{report['dependency']} dependency"
          + (f", {report['other_reason']} other-reason"
             if report["other_reason"] else "")
          + f"; {report['held']} held against upgrades.")
    print(f"  {report['needed']} needed by something else; "
          f"{report['roots']} chosen root(s), "
          f"{report['orphans']} orphan(s) autoremove would sweep.")
    print(f"  {report['files']} recorded file(s), "
          f"{report['links']} link(s), "
          f"{report['virtual_names']} virtual name(s) answered, "
          f"{report['system_scope']} system-scope.")
    print(f"  {report['licenses']} license(s) declared, "
          f"{report['unknown_license']} package(s) with no license "
          "recorded (never assumed free).")
    tally = ", ".join(f"{a} {n}" for a, n in
                      report["receipt_actions"].items())
    print(f"  {report['receipts']} Ember Receipt(s)"
          + (f" ({tally})" if tally else "") + ".")
    print("Stats only reports; it changed nothing.")

def origins_report(packages: dict = None) -> dict:
    """Where each installed package came from, grouped by origin.

    Read-only trust census: the main mirror, a named extra source, a
    local .airp file, or a direct repository/URL spec, as recorded in
    ``source_name`` at install time. A missing or blank origin is
    ``unknown`` — never assumed to be the main mirror. Source URLs and
    file paths are deliberately left out, so the report is safe to
    paste into a support thread. Reports only; changes nothing — for
    configured sources (not installed origins) see ``aircake source
    list``.
    """
    if packages is None:
        packages = load_db()
    groups = {}
    for name in sorted(packages):
        rec = packages[name]
        raw = rec.get("source_name")
        origin = raw.strip().lower() if isinstance(raw, str) else ""
        origin = origin or "unknown"
        group = groups.setdefault(
            origin, {"origin": origin, "packages": [], "explicit": 0})
        group["packages"].append(name)
        if rec.get("reason") == "explicit":
            group["explicit"] += 1
    rows = [{"origin": g["origin"], "count": len(g["packages"]),
             "explicit": g["explicit"], "packages": g["packages"]}
            for g in groups.values()]
    rows.sort(key=lambda r: (-r["count"], r["origin"]))
    return {"installed": len(packages),
            "origins": len([r for r in rows if r["origin"] != "unknown"]),
            "unknown": sum(r["count"] for r in rows
                           if r["origin"] == "unknown"),
            "groups": rows}

def cmd_origins(args):
    report = origins_report()
    if args.json:
        print(json.dumps(report, indent=2))
        return
    if not report["installed"]:
        print("No packages installed yet — no origins to census. "
              "Origins only reports; it changed nothing.")
        return
    labels = {"main": "main mirror", "airp": "local .airp file",
              "direct": "direct spec",
              "unknown": "no origin recorded (never assumed main)"}
    for row in report["groups"]:
        label = labels.get(row["origin"], f"extra source '{row['origin']}'")
        print(f"  {label}: {row['count']} package(s), "
              f"{row['explicit']} explicit — "
              + ", ".join(row["packages"]))
    print(f"{report['installed']} installed package(s) from "
          f"{report['origins']} named origin(s); "
          f"{report['unknown']} unknown. Origins only reports; "
          "it changed nothing.")

def arches_report(packages: dict = None, machine: str = None) -> dict:
    """Architecture census of installed packages. Read-only.

    Groups packages by each architecture they declare support for
    (a multi-arch package counts under each), and names the three
    honesty buckets: ``any`` (runs anywhere), native (this machine
    is listed), and foreign (recorded, but neither ``any`` nor this
    machine — it should not have installed here, so it is named,
    never hidden). A missing/blank/non-string arch is ``unknown``,
    never assumed ``any``: installs before this census recorded no
    arch, and guessing would fake portability. Reports only.
    """
    if packages is None:
        packages = load_db()
    machine = (machine or platform.machine() or "").strip().lower()
    groups, any_pkgs, native, foreign, unknown = {}, [], [], [], []
    for name in sorted(packages):
        rec = packages[name]
        raw = rec.get("arch")
        values = raw if isinstance(raw, list) else [raw]
        arches = sorted({v.strip().lower() for v in values
                         if isinstance(v, str) and v.strip()})
        if not arches:
            unknown.append(name)
            continue
        for arch in arches:
            group = groups.setdefault(
                arch, {"arch": arch, "packages": [], "explicit": 0})
            group["packages"].append(name)
            if rec.get("reason") == "explicit":
                group["explicit"] += 1
        if "any" in arches:
            any_pkgs.append(name)
        elif machine and machine in arches:
            native.append(name)
        else:
            foreign.append(name)
    rows = [{"arch": g["arch"], "count": len(g["packages"]),
             "explicit": g["explicit"], "packages": g["packages"]}
            for g in groups.values()]
    rows.sort(key=lambda r: (-r["count"], r["arch"]))
    return {"installed": len(packages), "machine": machine,
            "groups": rows, "any": any_pkgs, "native": native,
            "foreign": foreign, "unknown": unknown}

def cmd_arches(args):
    report = arches_report()
    if args.json:
        print(json.dumps(report, indent=2))
        return
    if not report["installed"]:
        print("No packages installed yet — no architectures to census. "
              "Arches only reports; it changed nothing.")
        return
    for row in report["groups"]:
        label = "any (runs anywhere)" if row["arch"] == "any" else row["arch"]
        print(f"  {label}: {row['count']} package(s), "
              f"{row['explicit']} explicit — "
              + ", ".join(row["packages"]))
    if report["foreign"]:
        print(f"  foreign to this machine ({report['machine'] or 'unknown'}): "
              + ", ".join(report["foreign"])
              + " — recorded for another architecture, named not hidden.")
    if report["unknown"]:
        print("  no architecture recorded (never assumed 'any'): "
              + ", ".join(report["unknown"]))
    print(f"{report['installed']} installed package(s) on "
          f"{report['machine'] or 'an unknown machine'}: "
          f"{len(report['any'])} any-arch, {len(report['native'])} native, "
          f"{len(report['foreign'])} foreign, "
          f"{len(report['unknown'])} unknown. Arches only reports; "
          "it changed nothing.")


def rescue_card_report(packages: dict = None, receipts: list = None) -> dict:
    """Rescue Card: one paste-safe page for when the screen won't help.

    Read-only. The card an owner can print or save before trouble:
    what they meant to keep (explicit packages + versions), what is
    held, the Ember Receipt head with its chain verdict, and the
    first plain-words steps back (LiveCD to look, BootCD to install,
    doctor/receipt/export to check and rebuild). Deliberately no
    file paths, source URLs, passwords, or machine details. Honest
    gaps stay gaps: AirCake does not record a rollback slot, so the
    card says so instead of inventing one, and a card is a record,
    not a backup. Reports only; changes nothing.
    """
    if packages is None:
        packages = load_db()
    if receipts is None:
        try:
            receipts = load_receipts()
            problems = verify_receipts(receipts)
        except ValueError as e:
            receipts, problems = [], [f"receipts unreadable: {e}"]
    else:
        problems = verify_receipts(receipts)
    kit = export_report(packages)
    stats = stats_report(packages, receipts)
    return {"format": "aircake-rescue-card-1",
            "installed": stats["installed"],
            "explicit": kit["packages"],
            "dependency_count": kit["dependency_count"],
            "unknown_count": kit["unknown_count"],
            "held": [pkg["name"] for pkg in kit["packages"] if pkg["held"]],
            "orphans": stats["orphans"],
            "receipt_count": len(receipts),
            "receipt_head": receipts[-1].get("hash", "") if receipts else "",
            "chain_ok": not problems,
            "chain_problems": problems,
            "rollback_slot": None}

def rescue_card_text(report: dict) -> str:
    """The Rescue Card as plain text, safe to print or paste."""
    lines = ["FlairiumOS Rescue Card",
             "======================",
             f"Packages installed: {report['installed']} "
             f"({len(report['explicit'])} you meant to keep, "
             f"{report['dependency_count']} pulled in for them"
             + (f", {report['unknown_count']} unknown-reason"
                if report["unknown_count"] else "") + ")",
             "Apps you meant to keep:"]
    if report["explicit"]:
        for pkg in report["explicit"]:
            held = " (held against upgrades)" if pkg["held"] else ""
            lines.append(f"  {pkg['name']} {pkg['version']}{held}")
    else:
        lines.append("  (none recorded yet)")
    head = report["receipt_head"][:12] or "none yet"
    verdict = "chain ok" if report["chain_ok"] else "CHAIN BROKEN — see below"
    lines.append(f"Ember Receipts: {report['receipt_count']}, "
                 f"head {head}, {verdict}.")
    for problem in report["chain_problems"]:
        lines.append(f"  ! {problem}")
    lines.append("Rollback slot: not recorded by AirCake — this card "
                 "does not guess one.")
    if report["orphans"]:
        lines.append(f"Orphans autoremove would sweep: {report['orphans']} "
                     "(see `aircake leaves`).")
    lines += ["",
              "If this machine will not start:",
              "  1. Boot the LiveCD (try-from-USB) to look without "
              "installing; the BootCD is the installer.",
              "  2. Check health: `aircake doctor` and "
              "`aircake receipt --verify`.",
              "  3. Rebuild your apps on a fresh install: save "
              "`aircake export` now, then `aircake import` there.",
              "",
              "This card is a record, not a backup: it holds no "
              "passwords, file paths, or source URLs. Rescue Card "
              "only reports; it changed nothing."]
    return "\n".join(lines)

def cmd_rescue_card(args):
    report = rescue_card_report()
    if args.json:
        print(json.dumps(report, indent=2))
        return
    print(rescue_card_text(report))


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

def _backup_for_transaction(target: Path, backup_path: Path) -> dict:
    if os.path.lexists(target):
        if target.is_symlink():
            return {"kind": "symlink", "target": os.readlink(target)}
        st = target.stat()
        shutil.copy2(target, backup_path, follow_symlinks=False)
        _fsync_path(backup_path)
        return {"kind": "file", "path": str(backup_path),
                "uid": st.st_uid, "gid": st.st_gid,
                "mode": stat.S_IMODE(st.st_mode)}
    return {"kind": "none"}

def _cleanup_transaction(journal_path: Path = None, txn_dir: Path = None):
    journal_path = Path(journal_path or paths()["journal"])
    txn_dir = Path(txn_dir or paths()["transaction_dir"])
    # Remove the journal first: leftovers without a journal are safe to sweep.
    try:
        journal_path.unlink()
    except FileNotFoundError:
        pass
    except OSError:
        pass
    shutil.rmtree(txn_dir, ignore_errors=True)
    _fsync_dir(journal_path.parent)

def _restore_db_file(entry: dict):
    path = Path(entry["path"])
    backup = entry.get("backup")
    if backup:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".aircake-restore")
        shutil.copy2(Path(backup), tmp, follow_symlinks=False)
        os.replace(tmp, path)
        _fsync_path(path)
    else:
        try:
            path.unlink()
        except FileNotFoundError:
            pass

def _rollback_transaction(journal: dict, journal_path: Path = None):
    """Restore every target and database file from a journal's backups."""
    journal_path = Path(journal_path or paths()["journal"])
    errors = []
    for action in reversed(journal.get("actions", [])):
        target = Path(action["target"])
        backup = action.get("backup") or {"kind": "none"}
        try:
            kind = backup.get("kind")
            if kind == "symlink":
                if os.path.lexists(target):
                    target.unlink()
                target.parent.mkdir(parents=True, exist_ok=True)
                os.symlink(backup["target"], target)
            elif kind == "file":
                if os.path.lexists(target):
                    target.unlink()
                target.parent.mkdir(parents=True, exist_ok=True)
                tmp = target.with_name(target.name + ".aircake-restore")
                shutil.copy2(backup["path"], tmp, follow_symlinks=False)
                if backup.get("uid") is not None and backup.get("gid") is not None:
                    try:
                        os.chown(tmp, backup["uid"], backup["gid"])
                    except PermissionError:
                        pass
                if backup.get("mode") is not None:
                    os.chmod(tmp, backup["mode"])
                os.replace(tmp, target)
                _fsync_path(target)
            else:
                if action.get("kind") != "remove" and os.path.lexists(target):
                    target.unlink()
        except Exception as exc:
            errors.append(f"{target}: {exc}")
    for entry in reversed(journal.get("db_backups", [])):
        try:
            _restore_db_file(entry)
        except Exception as exc:
            errors.append(f"{entry.get('path')}: {exc}")
    package_dir = journal.get("package_dir")
    if package_dir and package_dir.get("created"):
        try:
            Path(package_dir["path"]).rmdir()
        except OSError:
            pass
    for d in sorted(journal.get("created_dirs", []),
                    key=lambda s: len(Path(s).parts), reverse=True):
        try:
            Path(d).rmdir()
        except OSError:
            pass
    if errors:
        raise RuntimeError("Could not roll back interrupted transaction: " + errors[0])
    _cleanup_transaction(journal_path)

def recover_pending_transaction() -> bool:
    """Roll back or finish an interrupted transaction left on disk."""
    p = paths()
    journal_path = p["journal"]
    if not journal_path.exists():
        if p["transaction_dir"].exists():
            shutil.rmtree(p["transaction_dir"], ignore_errors=True)
        return False
    try:
        journal = json.loads(journal_path.read_text())
        if not isinstance(journal, dict):
            raise ValueError("journal is not a JSON object")
    except Exception as exc:
        raise ValueError(
            f"Transaction journal {journal_path} is unreadable ({exc}); "
            "refusing to continue until it is fixed or removed") from exc
    name = journal.get("package") or "unknown package"
    if journal.get("phase") == "committed":
        _cleanup_transaction(journal_path, p["transaction_dir"])
        print(f"[AirCake] Recovered interrupted transaction: kept committed install of {name}.")
    else:
        _rollback_transaction(journal, journal_path)
        print(f"[AirCake] Recovered interrupted transaction: rolled back incomplete install of {name}.")
    return True

def _recover_if_needed():
    """Recover a leftover journal for a read-only command when no writer is live."""
    if not paths()["journal"].exists():
        return
    try:
        lock = acquire_writer_lock()
    except WriterLockError:
        return
    try:
        recover_pending_transaction()
    finally:
        release_writer_lock(lock)

def _filesystem_free_bytes(path: Path) -> int:
    """Free bytes on the filesystem that holds path (honours AIRCAKE_ROOT).

    AIRCAKE_FREE_SPACE_BYTES overrides the figure, so tests (and a
    cautious admin) can force a small limit without filling a disk.
    """
    override = os.getenv("AIRCAKE_FREE_SPACE_BYTES")
    if override not in (None, ""):
        try:
            return int(override)
        except ValueError as e:
            raise ValueError("AIRCAKE_FREE_SPACE_BYTES must be an integer") from e
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    return shutil.disk_usage(probe).free

def estimate_install_bytes(data: bytes, entry: dict) -> int:
    """Room needed: archive/file metadata bytes plus the unpacked payload."""
    archive = max(len(data), int(entry.get("size") or 0))
    unpacked = 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            unpacked = sum(item.file_size for item in zf.infolist()
                           if not item.is_dir())
    except (zipfile.BadZipFile, OSError):
        unpacked = 0
    return archive + unpacked

def check_free_space(name: str, needed: int, target_root: Path) -> None:
    """Refuse an install when the target root cannot hold needed bytes."""
    free = _filesystem_free_bytes(target_root)
    if needed > free:
        raise ValueError(
            f"{name}: not enough free disk space — needs {needed} bytes, "
            f"only {free} bytes free at {target_root}. Nothing was installed.")

def install_entry(client: ForgeClient, entry: dict, reason: str, index: dict,
                  depth: int = 0, repair: bool = False, downgrade: bool = False,
                  hold_reason: str = None) -> dict:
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
    # Free-space check before any file is written (staging or target).
    scope_hint = str(entry.get("scope") or "local").strip().lower()
    target_root = p["system"] if scope_hint == "system" else p["install"]
    check_free_space(name, estimate_install_bytes(data, entry), target_root)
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
        if meta_file.is_symlink():
            raise ValueError(f"{name}: package.json in the archive is a symlink")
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
        if depth == 0 and meta["requires"] and not repair:
            # Direct-spec installs learn their dependencies from the tree.
            for dep_entry in resolve(list(meta["requires"]), index, load_db(), top_explicit=False):
                if dep_entry["name"] != name:
                    install_entry(client, dep_entry, "dependency", index, depth + 1)
        payload = payload_files(stage, meta)
        packages = load_db()
        owners = {path: pkg for pkg, rec in packages.items()
                  for path in package_paths(rec)}
        install_root = p["system"] if scope == "system" else p["install"]
        actions = []
        for staged, rel, mode, target, uid, gid in payload:
            dest = install_root / rel
            kind = "symlink" if target is not None else "file"
            actions.append((staged, dest, mode, kind, target, uid, gid))
        old = packages.get(name, {})
        own_old_paths = set(package_paths(old)) if repair else set()
        for _, dest, *_ in actions:
            owner = owners.get(str(dest))
            if owner and owner != name and str(dest) not in own_old_paths:
                raise ValueError(f"{dest} is already owned by {owner}; refusing to overwrite")
            if os.path.lexists(dest) and not owner:
                raise ValueError(f"{dest} exists and no package owns it; refusing to overwrite")
            _refuse_symlink_parents(dest)
        new_paths = {str(action[1]) for action in actions}
        old_scope = old.get("scope", "local")
        old_root = p["system"] if old_scope == "system" else p["install"]
        stale_paths = [old_path for old_path in package_paths(old)
                       if old_path not in new_paths]
        if repair:
            # A twin is owned by another package too: never delete it.
            other_owned = {path for pkg, rec in packages.items() if pkg != name
                           for path in package_paths(rec)}
            stale_paths = [path for path in stale_paths if path not in other_owned]
        record = {
            "name": name, "version": meta["version"], "release": meta["release"],
            "scope": scope,
            "source": entry.get("source") or entry.get("url", ""), "url": entry.get("url", ""),
            "source_name": entry.get("_source_name", "main"),
            "commit": commit, "archive_sha256": archive_digest,
            "requires": meta["requires"], "provides": meta["provides"],
            "arch": meta.get("arch") or ["any"],
            "license": str(meta.get("license") or ""),
            "kind": str(meta.get("kind") or "app"),
            "reason": (old.get("reason", reason) if (repair or downgrade or reason == "dependency") else reason),
            "files": [{"path": str(dest), "mode": mode, "uid": uid, "gid": gid,
                       "sha256": hashlib.sha256(Path(staged).read_bytes()).hexdigest()}
                      for staged, dest, mode, kind, _, uid, gid in actions if kind == "file"],
            "links": [{"path": str(dest), "kind": "symlink", "target": target}
                      for _, dest, _, kind, target, _, _ in actions if kind == "symlink"],
        }
        if (repair or downgrade) and isinstance(old.get("hold"), dict):
            record["hold"] = old["hold"]
        elif downgrade and hold_reason:
            record["hold"] = {"reason": hold_reason, "time": int(time.time()),
                              "version": meta["version"]}
        txn_actions = []
        for staged, dest, mode, kind, target, uid, gid in actions:
            txn_actions.append({
                "target": str(dest), "kind": kind,
                "staged": str(staged) if kind == "file" else None,
                "mode": mode if kind == "file" else None,
                "uid": uid if kind == "file" else None,
                "gid": gid if kind == "file" else None,
                "link": target if kind == "symlink" else None,
                "prune_stop": None,
            })
        for old_path in stale_paths:  # upgrade: drop stale owned files/links
            txn_actions.append({
                "target": old_path, "kind": "remove",
                "staged": None, "mode": None, "uid": None, "gid": None,
                "link": None, "prune_stop": str(old_root),
            })
        created_dirs, seen_dirs = [], set()
        for action in actions:
            dest = action[1]
            parent = dest.parent
            missing = []
            while not parent.exists() and parent != parent.parent:
                missing.append(parent)
                parent = parent.parent
            for d in reversed(missing):
                text = str(d)
                if text not in seen_dirs:
                    seen_dirs.add(text)
                    created_dirs.append(text)
        created_dirs.sort(key=lambda s: len(Path(s).parts))
        keep = p["packages"] / name
        journal_path = p["journal"]
        txn_dir = p["transaction_dir"]
        if journal_path.exists():
            raise ValueError(f"An unrecovered transaction journal exists at {journal_path}")
        shutil.rmtree(txn_dir, ignore_errors=True)
        txn_dir.mkdir(parents=True, exist_ok=True)
        journal = None
        try:
            for i, item in enumerate(txn_actions):
                item["backup"] = _backup_for_transaction(
                    Path(item["target"]), txn_dir / f"backup-{i}")
            db_backups = []
            for i, (label, db_path) in enumerate((
                    ("db", p["db"]), ("manifest", p["manifest"]),
                    ("compat_lock", p["lock"]),
                    ("package_meta", keep / "package.json"))):
                if os.path.lexists(db_path):
                    backup_path = txn_dir / f"db-backup-{i}-{label}"
                    shutil.copy2(db_path, backup_path, follow_symlinks=False)
                    _fsync_path(backup_path)
                    db_backups.append({"path": str(db_path), "backup": str(backup_path)})
                else:
                    db_backups.append({"path": str(db_path), "backup": None})
            journal = {
                "format": 1, "id": os.urandom(8).hex(), "pid": os.getpid(),
                "started_at": time.time(), "phase": "prepared",
                "package": name,
                "actions": txn_actions,
                "created_dirs": created_dirs,
                "db_change": {
                    "file": str(p["db"]), "package": name,
                    "old_version": old.get("version"),
                    "new_version": meta["version"], "record": record,
                },
                "db_backups": db_backups,
                "package_dir": {"path": str(keep), "created": not keep.exists()},
            }
            # The journal is durable before any destination file is touched.
            _write_json_durable(journal_path, journal)
        except BaseException:
            if journal is not None and journal_path.exists():
                try:
                    _rollback_transaction(journal, journal_path)
                except Exception:
                    pass
            else:
                shutil.rmtree(txn_dir, ignore_errors=True)
            raise
        try:
            for d in created_dirs:
                Path(d).mkdir(exist_ok=True)
            for item in txn_actions:
                target = Path(item["target"])
                backup = item["backup"]
                if backup.get("kind") != "none" and os.path.lexists(target):
                    target.unlink()
                if item["kind"] == "remove":
                    if os.path.lexists(target):
                        target.unlink()
                    stop = Path(item["prune_stop"]) if item.get("prune_stop") else old_root
                    _prune_empty_parents(target.parent, stop)
                elif item["kind"] == "file":
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item["staged"], target, follow_symlinks=False)
                    os.chown(target, item["uid"], item["gid"])
                    target.chmod(item["mode"])
                    _fsync_path(target)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.symlink(item["link"], target)
                _fsync_dir(target.parent)
            packages[name] = record
            save_db(packages)
            sync_compat_files(packages)
            keep.mkdir(parents=True, exist_ok=True)
            if meta_file.exists():
                shutil.copy2(meta_file, keep / "package.json")
            for key in ("db", "manifest", "lock"):
                _fsync_path(p[key])
            journal["phase"] = "committed"
            _write_json_durable(journal_path, journal)
        except BaseException as exc:
            try:
                _rollback_transaction(journal, journal_path)
            except Exception as rollback_error:
                raise RuntimeError(
                    f"Install of {name} failed ({exc}) and rollback failed: "
                    f"{rollback_error}") from exc
            raise
        else:
            _cleanup_transaction(journal_path, txn_dir)
        refresh_sycoca()
        if repair:
            _record_receipt_quietly("repair", name, old.get("version"),
                                    meta["version"], old.get("reason", reason))
            print(f"[AirCake] Repaired {name} {meta['version']} "
                  f"({len(actions)} file{'s' if len(actions) != 1 else ''}, {commit[:7]})")
        elif downgrade:
            _record_receipt_quietly("downgrade", name, old.get("version"),
                                    meta["version"], old.get("reason") or reason)
            print(f"[AirCake] Downgraded {name} {old.get('version')} -> "
                  f"{meta['version']} "
                  f"({len(actions)} file{'s' if len(actions) != 1 else ''}, {commit[:7]})")
        else:
            _record_receipt_quietly("upgrade" if old.get("version") else "install",
                                    name, old.get("version"), meta["version"], reason)
            print(f"[AirCake] Installed {name} {meta['version']} "
                  f"({len(actions)} file{'s' if len(actions) != 1 else ''}, {commit[:7]})")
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
    for owned in list(record.get("files", [])) + list(record.get("links", [])):
        dest = Path(owned["path"])
        dest.unlink(missing_ok=True)
        _prune_empty_parents(dest.parent, install_root)
    del packages[name]
    save_db(packages)
    sync_compat_files(packages)
    shutil.rmtree(paths()["packages"] / name, ignore_errors=True)
    refresh_sycoca()
    _record_receipt_quietly("remove", name, record.get("version"), None,
                            record.get("reason", ""))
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

def _orphans(packages: dict) -> list:
    """Dependency-reason packages nothing installed requires anymore."""
    needed = set()
    for name, rec in packages.items():
        if rec.get("reason") == "explicit":
            needed.add(name)
        needed.update(rec.get("requires", {}))
    # provides: a needed virtual name keeps its provider
    for name, rec in packages.items():
        if needed & set(rec.get("provides", [])):
            needed.add(name)
    return sorted(n for n, rec in packages.items()
                  if rec.get("reason") == "dependency" and n not in needed)

def autoremove(dry_run: bool = False) -> list:
    """Dependency-reason packages nothing installed requires anymore."""
    packages = load_db()
    orphans = _orphans(packages)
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

# ------------------------------------------------------------- dry-run plan

def _unpacked_bytes(data: bytes):
    """Sum of unpacked file sizes from a zip, or None when unreadable."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            return sum(item.file_size for item in zf.infolist()
                       if not item.is_dir())
    except (zipfile.BadZipFile, OSError):
        return None


def _plan_sizes(client: ForgeClient, entry: dict) -> tuple:
    """(download, unpacked, needed) bytes, None where it cannot be known."""
    entry_size = entry.get("size")
    known_size = int(entry_size) if entry_size is not None else None
    airp_path = entry.get("_airp_path")
    if airp_path:
        try:
            data = Path(airp_path).read_bytes()
        except OSError:
            return known_size, None, None
        unpacked = _unpacked_bytes(data)
        if unpacked is None:
            return len(data), None, None
        return len(data), unpacked, estimate_install_bytes(data, entry)
    data = None
    try:
        if entry.get("url"):
            # fetch_url_airp announces the download; keep --json clean.
            with contextlib.redirect_stdout(io.StringIO()):
                data = client.fetch_url_airp(entry)
        elif entry.get("source"):
            data, _commit, _prefix = client.fetch_archive(entry)
    except Exception:
        data = None
    if data is not None:
        unpacked = _unpacked_bytes(data)
        archive = max(len(data), int(entry_size or 0))
        download = known_size if known_size is not None else len(data)
        needed = archive + unpacked if unpacked is not None else None
        return download, unpacked, needed
    return known_size, None, None


def _plan_row(client: ForgeClient, entry: dict, reason: str,
              old_version=None) -> dict:
    download, unpacked, needed = _plan_sizes(client, entry)
    return {
        "name": entry.get("name"),
        "version": entry.get("version"),
        "release": entry.get("release") or 1,
        "reason": reason,
        "scope": str(entry.get("scope") or "local").strip().lower(),
        "download_bytes": download,
        "unpacked_bytes": unpacked,
        "needed_bytes": needed,
        "old_version": old_version,
    }


def _sum_known(rows: list, key: str):
    values = [row.get(key) for row in rows]
    if not values:
        return 0
    if any(value is None for value in values):
        return None
    return sum(values)


def _fmt_bytes(value) -> str:
    return "unknown" if value is None else f"{value} bytes"


def _target_root(row: dict) -> str:
    return str(paths()["system"] if row.get("scope") == "system"
               else paths()["install"])


def _build_fit(rows: list, issues: list, nothing: str = "installed") -> tuple:
    """Same refusals the real install would hit, plus free space."""
    issues = list(issues)
    free_space = {}
    needed_by_root = {}
    unknown = []
    for row in rows:
        root = _target_root(row)
        free_space[root] = _filesystem_free_bytes(Path(root))
        if row.get("needed_bytes") is None:
            unknown.append(row["name"])
        else:
            needed_by_root[root] = needed_by_root.get(root, 0) + row["needed_bytes"]
    if not free_space:
        root = str(paths()["install"])
        free_space[root] = _filesystem_free_bytes(Path(root))
    for root, needed in needed_by_root.items():
        free = free_space[root]
        if needed > free:
            names = ", ".join(row["name"] for row in rows
                              if _target_root(row) == root)
            issues.append(
                f"{names}: not enough free disk space — needs {needed} bytes, "
                f"only {free} bytes free at {root}. Nothing was {nothing}.")
    fit = {"ok": not issues, "issues": issues, "unknown_sizes": unknown,
           "complete": not unknown}
    return fit, free_space


def _plan_resolve(names: list, index: dict, installed: dict,
                  top_explicit: bool = True) -> tuple:
    """resolve() for a plan: keeps arch/conflict refusals as issues."""
    providers = {}
    for entry in index.values():
        for virtual in entry["provides"]:
            providers.setdefault(virtual, entry)
    plan, selected, visiting = [], set(), []
    issues = []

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
        try:
            check_arch(entry)
        except ValueError as exc:
            issues.append(str(exc))
        visiting.append(real)
        for dep, dep_spec in entry["requires"].items():
            visit(dep, dep_spec, explicit=False)
        visiting.pop()
        for clash in entry["conflicts"]:
            other = entry_for(clash)["name"] if clash in index or clash in providers else clash
            if other in selected or (other in installed and other != real):
                issues.append(f"{real} conflicts with {other}")
        selected.add(real)
        plan.append(entry)

    for name in names:
        visit(name.lower(), "", explicit=top_explicit)
    return plan, issues


def _remember(simulated: dict, entry: dict, reason: str) -> None:
    simulated[entry["name"]] = {
        "version": entry.get("version"),
        "release": entry.get("release") or 1,
        "reason": reason,
        "requires": entry.get("requires", {}),
        "provides": entry.get("provides", []),
        "scope": entry.get("scope", "local"),
    }


def _version_offers(name: str, version: str, index: dict, history: list) -> list:
    """Versions AirCake could offer instead of the one that was asked for."""
    offers, seen = [], set()
    entry = index.get(name)
    if isinstance(entry, dict) and entry.get("version"):
        offers.append(f"{entry['version']} in the current index")
        seen.add(entry["version"])
    for path, packages in history:
        entry = packages.get(name)
        if isinstance(entry, dict) and entry.get("version") \
                and entry["version"] not in seen:
            offers.append(f"{entry['version']} in index history {path.name}")
            seen.add(entry["version"])
        if len(offers) >= 3:
            break
    return offers

def _select_version_entries(names: list, version: str, index: dict) -> tuple:
    """Pick the exact version for each name: current index first, then history.

    Returns (chosen, sources, refusals). chosen maps name -> entry, sources
    maps name -> {"origin": "current"|"history", "history_file": path}.
    Any refusal names the package and the versions it can offer instead.
    """
    history = load_index_history()
    chosen, sources, refusals = {}, {}, []
    for name in names:
        entry = index.get(name)
        if isinstance(entry, dict) and str(entry.get("version")) == version:
            chosen[name] = entry
            sources[name] = {"origin": "current", "history_file": None}
            continue
        found = None
        for path, packages in history:
            item = packages.get(name)
            if isinstance(item, dict) and str(item.get("version")) == version:
                found = (item, path)
                break
        if found is not None:
            chosen[name] = found[0]
            sources[name] = {"origin": "history", "history_file": str(found[1])}
            continue
        offers = _version_offers(name, version, index, history)
        if offers:
            refusals.append(
                f"{name}: no version {version} in the current index or index "
                f"history (can offer {', '.join(offers)})")
        else:
            refusals.append(
                f"{name}: no version {version} in the current index or index "
                "history (nothing to offer)")
    return chosen, sources, refusals

def _artifact_problem(client: ForgeClient, entry: dict):
    """Why the entry's artifact cannot be fetched right now, or None."""
    name, version = entry.get("name"), entry.get("version")
    try:
        if entry.get("url"):
            with contextlib.redirect_stdout(io.StringIO()):
                client.fetch_url_airp(entry)
        elif entry.get("source"):
            client.fetch_archive(entry)
        else:
            raise ValueError("index entry has no source or url")
    except Exception as exc:
        return (f"{name}: cannot install version {version} — its artifact is "
                f"unavailable ({exc})")
    return None

def cmd_install_version_plan(args, client: ForgeClient):
    """Read-only `aircake install <pkg> --version <ver> --dry-run` plan."""
    version = args.target_version
    names = [p.lower() for p in args.pkg]
    index = merged_index(client, refresh=args.refresh, write=False)
    installed = load_db(read_only=True)
    chosen, sources, refusals = _select_version_entries(names, version, index)
    if refusals:
        raise ValueError("; ".join(refusals) + ". System unchanged.")
    install_index = dict(index)
    install_index.update(chosen)
    simulated = {k: dict(v) for k, v in installed.items()}
    rows, issues = [], []
    for name in names:
        old = installed.get(name, {})
        reason = old.get("reason") or "explicit"
        planned, res_issues = _plan_resolve([name], install_index, simulated)
        issues += res_issues
        for pe in planned:
            row_reason = reason if pe["name"] == name else "dependency"
            row_old = (simulated[pe["name"]].get("version")
                       if pe["name"] in simulated else None)
            row = _plan_row(client, pe, row_reason, old_version=row_old)
            row["from_version"] = row_old
            row["to_version"] = pe.get("version")
            if pe["name"] == name:
                info = sources[name]
                row["index_source"] = info["origin"]
                row["history_file"] = info["history_file"]
            else:
                row["index_source"] = "current"
                row["history_file"] = None
            rows.append(row)
            _remember(simulated, pe, row_reason)
        problem = _artifact_problem(client, chosen[name])
        if problem:
            issues.append(problem + ". Nothing would be installed.")
    fit, free_space = _build_fit(rows, issues)
    total_download = _sum_known(rows, "download_bytes")
    total_unpacked = _sum_known(rows, "unpacked_bytes")
    plan = {
        "dry_run": True, "command": "install", "version": version,
        "packages": rows,
        "total_download_bytes": total_download,
        "total_unpacked_bytes": total_unpacked,
        "free_space": free_space, "fit": fit,
    }
    if args.json:
        print(json.dumps(plan, indent=2))
        return
    print("[AirCake] Dry run plan: install")
    for row in rows:
        old = row.get("old_version")
        change = f"{old} -> {row['version']}" if old else str(row["version"])
        if row.get("history_file"):
            origin = f", from index history {row['history_file']}"
        else:
            origin = ", from current index"
        print(f"  {row['name']} {change} ({row['reason']}{origin})"
              f"  download {_fmt_bytes(row['download_bytes'])},"
              f" unpacked {_fmt_bytes(row['unpacked_bytes'])}")
    print(f"[AirCake] Total download: {_fmt_bytes(total_download)}")
    print(f"[AirCake] Estimated unpacked: {_fmt_bytes(total_unpacked)}")
    for root, free in free_space.items():
        print(f"[AirCake] Free space at {root}: {free} bytes")
    if fit["ok"]:
        if fit["unknown_sizes"]:
            print("[AirCake] Fit: sizes unknown for "
                  f"{', '.join(fit['unknown_sizes'])}; space not fully checked")
        else:
            print("[AirCake] Fit: ok")
    else:
        print("[AirCake] Fit: would be refused — " + "; ".join(fit["issues"]))
    print("[AirCake] Dry run: nothing installed.")

def install_version(client: ForgeClient, args):
    """`aircake install <pkg> --version <ver>`: install exactly that version."""
    version = args.target_version
    raw_names = list(args.pkg)
    for raw in raw_names:
        if raw.endswith(".airp") or ":" in raw or "/" in raw:
            raise ValueError("--version takes package names only; .airp files "
                             "and direct source specs cannot ask for a version")
    names = [raw.lower() for raw in raw_names]
    index = merged_index(client, refresh=args.refresh)
    installed = load_db()
    chosen, _sources, refusals = _select_version_entries(names, version, index)
    if refusals:
        raise ValueError("; ".join(refusals) + ". System unchanged.")
    problems = []
    for name in names:
        problem = _artifact_problem(client, chosen[name])
        if problem:
            problems.append(problem)
    if problems:
        raise ValueError("; ".join(problems) + ". System unchanged.")
    install_index = dict(index)
    install_index.update(chosen)
    try:
        resolve(names, install_index, installed)
    except ValueError as exc:
        raise ValueError(f"{exc}. System unchanged.") from exc
    for name in names:
        entry = chosen[name]
        old = installed.get(name) or {}
        old_version = old.get("version")
        downgrade = bool(old_version) and \
            compare_versions(entry["version"], old_version) < 0
        reason = old.get("reason") or "explicit"
        hold_reason = None
        if downgrade and not args.no_hold:
            hold_reason = f"downgraded to {entry['version']}"
        install_entry(client, entry, reason, install_index, downgrade=downgrade,
                      hold_reason=hold_reason)

def cmd_install_plan(args, client: ForgeClient):
    """Read-only `aircake install ... --dry-run` plan (text or --json)."""
    airps = [r for r in args.pkg if r.endswith(".airp")]
    rest = [r for r in args.pkg if not r.endswith(".airp")]
    index = merged_index(client, refresh=args.refresh, write=False) if rest else {}
    names, direct = [], []
    for raw in rest:
        if raw.lower() in index or (":" not in raw and "/" not in raw):
            names.append(raw.lower())
        else:
            direct.append(raw)
    installed = load_db(read_only=True)
    simulated = {k: dict(v) for k, v in installed.items()}
    rows, issues = [], []
    if names:
        plan_entries, res_issues = _plan_resolve(names, index, simulated)
        issues += res_issues
        explicit_names = {n.lower() for n in names}
        for entry in plan_entries:
            reason = "explicit" if entry["name"] in explicit_names else "dependency"
            rows.append(_plan_row(client, entry, reason))
            _remember(simulated, entry, reason)
    for raw in airps:
        path = Path(raw)
        if not path.is_file():
            raise ValueError(f"{raw}: no such .airp file")
        meta = read_airp_meta(path)
        if meta.get("requires") and not index:
            index = merged_index(client, refresh=args.refresh, write=False)
        if meta.get("requires"):
            deps, dep_issues = _plan_resolve(list(meta["requires"]), index,
                                             simulated, top_explicit=False)
            issues += dep_issues
            for dep in deps:
                rows.append(_plan_row(client, dep, "dependency"))
                _remember(simulated, dep, "dependency")
        entry = {**meta, "source": f"airp:{path}",
                 "_source": f"airp:{path}", "_source_name": "airp",
                 "_airp_path": str(path)}
        rows.append(_plan_row(client, entry, "explicit"))
        _remember(simulated, entry, "explicit")
    for raw in direct:
        sub_name = raw.split("@")[0].rsplit("/", 1)[-1].lower()
        entry = normalize_meta({"name": sub_name, "source": raw})
        entry.update({"source": raw, "_source": raw, "_source_name": "direct"})
        entry["version"] = None
        rows.append(_plan_row(client, entry, "explicit"))
    fit, free_space = _build_fit(rows, issues)
    total_download = _sum_known(rows, "download_bytes")
    total_unpacked = _sum_known(rows, "unpacked_bytes")
    plan = {
        "dry_run": True, "command": "install", "packages": rows,
        "total_download_bytes": total_download,
        "total_unpacked_bytes": total_unpacked,
        "free_space": free_space, "fit": fit,
    }
    if args.json:
        print(json.dumps(plan, indent=2))
        return
    print("[AirCake] Dry run plan: install")
    if not rows:
        print("Nothing to install.")
    for row in rows:
        print(f"  {row['name']} {row['version'] or 'unknown'} ({row['reason']})"
              f"  download {_fmt_bytes(row['download_bytes'])},"
              f" unpacked {_fmt_bytes(row['unpacked_bytes'])}")
    print(f"[AirCake] Total download: {_fmt_bytes(total_download)}")
    print(f"[AirCake] Estimated unpacked: {_fmt_bytes(total_unpacked)}")
    for root, free in free_space.items():
        print(f"[AirCake] Free space at {root}: {free} bytes")
    if fit["ok"]:
        if fit["unknown_sizes"]:
            print("[AirCake] Fit: sizes unknown for "
                  f"{', '.join(fit['unknown_sizes'])}; space not fully checked")
        else:
            print("[AirCake] Fit: ok")
    else:
        print("[AirCake] Fit: would be refused — " + "; ".join(fit["issues"]))
    print("[AirCake] Dry run: nothing installed.")


def cmd_remove_plan(args, client: ForgeClient):
    """Read-only `aircake remove ... --dry-run` plan (text or --json)."""
    packages = load_db(read_only=True)
    name = args.pkg.lower().rsplit("/", 1)[-1].split("@")[0]
    if name not in packages:
        match = [n for n, rec in packages.items()
                 if rec.get("source", "").split("@")[0].endswith("/" + name)]
        if not match:
            raise ValueError(f"{name} is not installed")
        name = match[0]
    record = packages[name]
    provided = {name, *record.get("provides", [])}
    dependents = sorted(n for n, rec in packages.items()
                        if n != name and provided & set(rec.get("requires", {})))
    remaining = {k: v for k, v in packages.items() if k != name}
    orphans = _orphans(remaining)
    owned = list(record.get("files", [])) + list(record.get("links", []))
    freed = 0
    for item in owned:
        dest = Path(item["path"])
        if os.path.lexists(dest):
            try:
                freed += dest.lstat().st_size
            except OSError:
                pass
    plan = {
        "dry_run": True, "command": "remove",
        "package": {"name": name, "version": record.get("version"),
                    "scope": record.get("scope", "local"),
                    "paths": len(owned), "bytes_freed": freed},
        "removable": not dependents,
        "dependents": dependents,
        "orphans": orphans,
    }
    if args.json:
        print(json.dumps(plan, indent=2))
        return
    print(f"[AirCake] Dry run plan: remove {name} "
          f"{record.get('version') or 'unknown'}")
    print(f"  would remove {len(owned)} path(s), freeing {freed} bytes")
    if dependents:
        print("  would be refused: dependents left broken: "
              + ", ".join(dependents))
    else:
        print("  dependents left broken: none")
    print("  orphaned dependencies autoremove would then offer: "
          + (", ".join(orphans) if orphans else "none"))
    print("[AirCake] Dry run: nothing removed.")


def cmd_upgrade_plan(args, client: ForgeClient):
    """Read-only `aircake upgrade [pkg] --dry-run` plan (text or --json)."""
    index = merged_index(client, refresh=args.refresh, write=False)
    packages = load_db(read_only=True)
    simulated = {k: dict(v) for k, v in packages.items()}
    targets = [args.pkg.lower()] if args.pkg else sorted(packages)
    rows, issues, upgrades = [], [], []
    held, missing, uptodate, messages = [], [], [], []
    upgraded = 0
    for name in targets:
        if name not in packages:
            raise ValueError(f"{name} is not installed")
        old_rec = packages[name]
        if isinstance(old_rec.get("hold"), dict):
            reason = old_rec["hold"].get("reason")
            msg = (f"{name}: held{f' ({reason})' if reason else ''}, skipping — "
                   f"release with: aircake hold {name} --release")
            messages.append(msg)
            held.append({"name": name, "reason": reason or None, "message": msg})
            continue
        entry = index.get(name)
        if not entry:
            msg = f"{name}: not in any enabled source, skipping"
            messages.append(msg)
            missing.append({"name": name, "message": msg})
            continue
        oldv = old_rec["version"]
        newer = compare_versions(entry["version"], oldv) > 0 or (
            entry["version"] == oldv
            and entry.get("release", 1) > old_rec.get("release", 1))
        if not newer:
            msg = f"{name} {oldv} is up to date"
            messages.append(msg)
            uptodate.append({"name": name, "version": oldv, "message": msg})
            continue
        plan_entries, res_issues = _plan_resolve([name], index, simulated,
                                                 top_explicit=True)
        issues += res_issues
        for pe in plan_entries:
            reason = "explicit" if pe["name"] == name else "dependency"
            old_version = (simulated[pe["name"]].get("version")
                           if pe["name"] in simulated else None)
            rows.append(_plan_row(client, pe, reason, old_version=old_version))
            _remember(simulated, pe, reason)
        upgrades.append({"name": name, "old_version": oldv,
                         "new_version": entry["version"]})
        upgraded += 1
    if targets and not upgraded:
        messages.append("Everything is up to date.")
    fit, free_space = _build_fit(rows, issues)
    total_download = _sum_known(rows, "download_bytes")
    total_unpacked = _sum_known(rows, "unpacked_bytes")
    plan = {
        "dry_run": True, "command": "upgrade", "packages": rows,
        "upgrades": upgrades, "held": held, "not_in_source": missing,
        "up_to_date": uptodate,
        "total_download_bytes": total_download,
        "total_unpacked_bytes": total_unpacked,
        "free_space": free_space, "fit": fit,
    }
    if args.json:
        print(json.dumps(plan, indent=2))
        return
    print("[AirCake] Dry run plan: upgrade")
    for msg in messages:
        print(msg)
    for row in rows:
        old = row.get("old_version")
        change = (f"{old} -> {row['version']}" if old
                  else f"{row['version']} (new)")
        print(f"  {row['name']} {change} ({row['reason']})"
              f"  download {_fmt_bytes(row['download_bytes'])},"
              f" unpacked {_fmt_bytes(row['unpacked_bytes'])}")
    print(f"[AirCake] Total download: {_fmt_bytes(total_download)}")
    print(f"[AirCake] Estimated unpacked: {_fmt_bytes(total_unpacked)}")
    for root, free in free_space.items():
        print(f"[AirCake] Free space at {root}: {free} bytes")
    if fit["ok"]:
        if fit["unknown_sizes"]:
            print("[AirCake] Fit: sizes unknown for "
                  f"{', '.join(fit['unknown_sizes'])}; space not fully checked")
        else:
            print("[AirCake] Fit: ok")
    else:
        print("[AirCake] Fit: would be refused — " + "; ".join(fit["issues"]))
    print("[AirCake] Dry run: nothing upgraded.")

def verify_problems(record: dict) -> list:
    """Structured problems with an installed package: check name and path."""
    problems = []
    for f in record.get("files", []):
        dest = Path(f["path"])
        if dest.is_symlink():
            problems.append({"check": "symlink", "path": f["path"]})
        elif not dest.exists():
            problems.append({"check": "missing", "path": f["path"]})
        else:
            st = dest.stat()
            if hashlib.sha256(dest.read_bytes()).hexdigest() != f["sha256"]:
                problems.append({"check": "hash", "path": f["path"]})
            if ("uid" in f and "gid" in f
                    and (st.st_uid, st.st_gid) != (f["uid"], f["gid"])):
                problems.append({"check": "uid/gid", "path": f["path"]})
            want_mode = f.get("mode")
            if isinstance(want_mode, str):
                try:
                    want_mode = int(want_mode, 8)
                except ValueError:
                    want_mode = int(want_mode)
            if want_mode is not None and stat.S_IMODE(st.st_mode) != (int(want_mode) & 0o7777):
                problems.append({"check": "mode", "path": f["path"]})
    for link in record.get("links", []):
        dest = Path(link["path"])
        if not dest.is_symlink():
            if os.path.lexists(dest):
                problems.append({"check": "symlink", "path": link["path"]})
            else:
                problems.append({"check": "missing", "path": link["path"]})
        elif os.readlink(dest) != link["target"]:
            problems.append({"check": "symlink", "path": link["path"]})
    return problems


def _verify_problem_text(problem: dict) -> str:
    """The plain-text line fragment for one structured verify problem."""
    check, path = problem["check"], problem["path"]
    if check == "missing":
        return f"missing {path}"
    if check == "mode":
        return f"changed {path} (mode)"
    if check == "uid/gid":
        return f"changed {path} (owner)"
    return f"changed {path}"


def verify_package_record(record: dict) -> list:
    """Problems with an installed package's files and links (verify's checks)."""
    return [_verify_problem_text(p) for p in verify_problems(record)]


def verify_report(packages: dict, names: list) -> dict:
    """Read-only verify report: checked/failed counts and per-package problems."""
    rows = []
    for name in names:
        problems = verify_problems(packages[name])
        rows.append({"name": name, "ok": not problems, "problems": problems})
    return {"checked": len(rows),
            "failed": sum(1 for row in rows if not row["ok"]),
            "packages": rows}


def _repair_targets(args, packages: dict) -> list:
    if getattr(args, "target_version", None) and not args.pkg:
        raise ValueError("--version needs a package name")
    names = [n.lower() for n in args.pkg] if args.pkg else sorted(packages)
    if getattr(args, "target_version", None) and len(names) > 1:
        raise ValueError("--version needs one package name")
    for name in names:
        if name not in packages:
            raise ValueError(f"{name} is not installed")
    return names


def _repair_entry_for(name: str, record: dict, index: dict,
                      target_version: str = None):
    """The index entry for the recorded version, or (None, refusal)."""
    wanted = target_version or record.get("version")
    entry = index.get(name)
    if not entry:
        return None, (f"{name}: cannot repair — recorded version {wanted} "
                      "is not in any enabled source")
    if entry.get("version") != wanted:
        return None, (f"{name}: cannot repair — recorded version {wanted} "
                      f"is not in any enabled source "
                      f"(index has {entry.get('version')})")
    if target_version is None:
        old_release = int(record.get("release") or 1)
        new_release = int(entry.get("release") or 1)
        if old_release != new_release:
            return None, (f"{name}: cannot repair — recorded version {wanted} "
                          f"release {old_release} is not in any enabled source "
                          f"(index has release {new_release})")
    return entry, None


def _repair_scan(args, packages: dict):
    targets = _repair_targets(args, packages)
    failed, ok = [], []
    for name in targets:
        problems = verify_package_record(packages[name])
        if problems:
            failed.append((name, problems))
        else:
            ok.append(name)
    return targets, failed, ok


def cmd_repair_plan(args, client: ForgeClient):
    """Read-only `aircake repair [pkg ...] --dry-run` plan (text or --json)."""
    packages = load_db(read_only=True)
    targets, failed, ok = _repair_scan(args, packages)
    target_version = getattr(args, "target_version", None)
    rows, issues, refused = [], [], []
    index, index_error = {}, None
    if failed:
        try:
            index = merged_index(client, refresh=args.refresh, write=False)
        except Exception as exc:
            index_error = exc
    for name, problems in failed:
        if index_error is not None:
            msg = (f"{name}: cannot repair — no source could be reached "
                   f"({index_error})")
            issues.append(msg)
            refused.append({"name": name, "version": packages[name].get("version"),
                            "message": msg, "problems": problems})
            continue
        entry, refusal = _repair_entry_for(
            name, packages[name], index,
            target_version if len(targets) == 1 else None)
        if refusal:
            issues.append(refusal)
            refused.append({"name": name, "version": packages[name].get("version"),
                            "message": refusal, "problems": problems})
            continue
        reason = packages[name].get("reason") or "unknown"
        row = _plan_row(client, entry, reason,
                        old_version=packages[name].get("version"))
        row["problems"] = problems
        rows.append(row)
    fit, free_space = _build_fit(rows, issues, nothing="repaired")
    total_download = _sum_known(rows, "download_bytes")
    total_unpacked = _sum_known(rows, "unpacked_bytes")
    plan = {
        "dry_run": True, "command": "repair", "packages": rows,
        "checked": targets, "ok": ok, "refused": refused,
        "total_download_bytes": total_download,
        "total_unpacked_bytes": total_unpacked,
        "free_space": free_space, "fit": fit,
    }
    if args.json:
        print(json.dumps(plan, indent=2))
        return
    print("[AirCake] Dry run plan: repair")
    if not rows and not refused:
        print("Nothing to repair: all checked packages verify.")
    for row in rows:
        print(f"  {row['name']} {row['version']} ({row['reason']})"
              f"  download {_fmt_bytes(row['download_bytes'])},"
              f" unpacked {_fmt_bytes(row['unpacked_bytes'])}")
        for problem in row.get("problems", []):
            print(f"    {problem}")
    for item in refused:
        print(f"  {item['message']}")
    print(f"[AirCake] Total download: {_fmt_bytes(total_download)}")
    print(f"[AirCake] Estimated unpacked: {_fmt_bytes(total_unpacked)}")
    for root, free in free_space.items():
        print(f"[AirCake] Free space at {root}: {free} bytes")
    if fit["ok"]:
        if fit["unknown_sizes"]:
            print("[AirCake] Fit: sizes unknown for "
                  f"{', '.join(fit['unknown_sizes'])}; space not fully checked")
        else:
            print("[AirCake] Fit: ok")
    else:
        print("[AirCake] Fit: would be refused — " + "; ".join(fit["issues"]))
    print("[AirCake] Dry run: nothing repaired.")


def repair_packages(client: ForgeClient, args) -> list:
    """Check with verify's rules, then put back only failed packages in place."""
    packages = load_db()
    targets, failed, _ok = _repair_scan(args, packages)
    target_version = getattr(args, "target_version", None)
    if not failed:
        print("Nothing to repair: all checked packages verify.")
        return []
    try:
        index = merged_index(client, refresh=args.refresh, write=False)
    except Exception as exc:
        refusals = [f"{name}: cannot repair — no source could be reached ({exc})"
                    for name, _ in failed]
        raise ValueError("; ".join(refusals) + ". System unchanged.")
    plans, refusals = [], []
    for name, problems in failed:
        entry, refusal = _repair_entry_for(
            name, packages[name], index,
            target_version if len(targets) == 1 else None)
        if refusal:
            refusals.append(refusal)
        else:
            plans.append((name, packages[name], entry))
    if refusals:
        raise ValueError("; ".join(refusals) + ". System unchanged.")
    repaired = []
    for name, record, entry in plans:
        reason = record.get("reason") or "dependency"
        install_entry(client, entry, reason, index, repair=True)
        repaired.append(name)
    return repaired


COMMANDS = ["init", "update", "install", "remove", "upgrade", "repair", "outdated",
            "autoremove", "info", "installed", "verify", "receipt", "why", "doctor", "snapshot", "hold", "tree", "files", "size", "rdepends", "twins", "history", "licenses", "owns", "find", "mark", "export", "import", "provides", "conflicts", "cycles", "leaves", "age", "stats", "origins", "arches", "rescue-card", "list", "search",
            "change", "source", "fetch", "index", "keys", "keygen", "completion"]

def _needs_writer_lock(args) -> bool:
    """Commands that change the package database or installed files."""
    if args.cmd in ("install", "remove", "upgrade", "repair") and getattr(args, "dry_run", False):
        return False
    if args.cmd in ("init", "install", "remove", "upgrade", "repair"):
        return True
    if args.cmd == "hold" and getattr(args, "pkg", None):
        return True
    if args.cmd == "mark":
        return True
    return args.cmd == "autoremove" and not getattr(args, "dry_run", False)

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
    inst = sub.add_parser("install", help="install packages (--dry-run shows the plan)")
    inst.add_argument("pkg", nargs="*")
    inst.add_argument("--version", dest="target_version", metavar="VERSION",
                      help="install exactly this version (from the verified index history if needed)")
    inst.add_argument("--no-hold", action="store_true",
                      help="do not automatically hold a package after a downgrade")
    inst.add_argument("--dry-run", action="store_true", help="show the plan; install nothing")
    inst.add_argument("--json", action="store_true", help="print the dry-run plan as JSON")
    rm = sub.add_parser("remove", help="remove a package (--dry-run shows the plan)")
    rm.add_argument("pkg")
    rm.add_argument("--dry-run", action="store_true", help="show the plan; remove nothing")
    rm.add_argument("--json", action="store_true", help="print the dry-run plan as JSON")
    up = sub.add_parser("upgrade", help="upgrade packages (--dry-run shows the plan)")
    up.add_argument("pkg", nargs="?")
    up.add_argument("--dry-run", action="store_true", help="show the plan; upgrade nothing")
    up.add_argument("--json", action="store_true", help="print the dry-run plan as JSON")
    sub.add_parser("info").add_argument("pkg")
    sub.add_parser("installed")
    vf = sub.add_parser("verify", help="re-hash installed files and check modes, owners, symlinks")
    vf.add_argument("pkg", nargs="?")
    vf.add_argument("--json", action="store_true", help="print the report as JSON")
    rp = sub.add_parser("repair", help="repair damaged installed packages (--dry-run shows the plan)")
    rp.add_argument("pkg", nargs="*")
    rp.add_argument("--dry-run", action="store_true", help="show the plan; repair nothing")
    rp.add_argument("--json", action="store_true", help="print the dry-run plan as JSON")
    rp.add_argument("--version", dest="target_version", metavar="VERSION",
                    help="repair to a different version from the source")
    rc = sub.add_parser("receipt", help="show Ember Receipts (hash-chained install history)")
    rc.add_argument("--verify", action="store_true", help="verify the whole receipt chain")
    rc.add_argument("--json", action="store_true", help="print receipts as JSON")
    rc.add_argument("-n", "--limit", type=int, default=10,
                    help="show the last N receipts (0 = all)")
    wy = sub.add_parser("why", help="why is this package installed?")
    wy.add_argument("pkg")
    wy.add_argument("--json", action="store_true", help="print the explanation as JSON")
    dr = sub.add_parser("doctor", help="read-only health check (reports, never fixes)")
    dr.add_argument("--json", action="store_true", help="print the report as JSON")
    sn = sub.add_parser("snapshot", help="picture of installed packages, or compare one")
    sn.add_argument("--json", action="store_true", help="print the snapshot/diff as JSON")
    sn.add_argument("--check", metavar="FILE",
                    help="compare a saved snapshot file against what is installed")
    hd = sub.add_parser("hold", help="pin a package against upgrades (no pkg = list holds)")
    hd.add_argument("pkg", nargs="?")
    hd.add_argument("--release", action="store_true", help="unpin the package")
    hd.add_argument("--reason", help="why it is held, shown when listing holds")
    hd.add_argument("--json", action="store_true", help="list holds as JSON")
    tr = sub.add_parser("tree", help="what a package pulls in (no pkg = explicit roots)")
    tr.add_argument("pkg", nargs="?")
    tr.add_argument("--depth", type=int, help="stop after N levels of dependencies")
    tr.add_argument("--json", action="store_true", help="print the tree as JSON")
    fl = sub.add_parser("files", help="every path a package owns")
    fl.add_argument("pkg")
    fl.add_argument("--json", action="store_true", help="print the file list as JSON")
    sz = sub.add_parser("size", help="disk usage of installed packages")
    sz.add_argument("pkg", nargs="?")
    sz.add_argument("--json", action="store_true", help="print the size report as JSON")
    rd = sub.add_parser("rdepends", help="who needs this package (removal preview)")
    rd.add_argument("pkg")
    rd.add_argument("--json", action="store_true", help="print the report as JSON")
    tw = sub.add_parser("twins", help="paths claimed by more than one package")
    tw.add_argument("--json", action="store_true", help="print the report as JSON")
    hi = sub.add_parser("history", help="one package's story from Ember Receipts")
    hi.add_argument("pkg")
    hi.add_argument("--json", action="store_true", help="print the report as JSON")
    li = sub.add_parser("licenses", help="license census of installed packages")
    li.add_argument("--json", action="store_true", help="print the report as JSON")
    ow = sub.add_parser("owns", help="which package owns this path?")
    ow.add_argument("path")
    ow.add_argument("--json", action="store_true", help="print the report as JSON")
    fd = sub.add_parser("find", help="search installed paths for a name")
    fd.add_argument("query", help="text or glob to match against installed paths")
    fd.add_argument("--json", action="store_true", help="print the report as JSON")
    fd.add_argument("--missing", action="store_true", help="only paths missing on disk")
    fd.add_argument("--limit", type=int, default=None, metavar="N",
                    help=f"limit plain output lines (default {FIND_DEFAULT_LIMIT})")
    mk = sub.add_parser("mark", help="mark a package explicit (keep) or dependency")
    mk.add_argument("pkg")
    grp = mk.add_mutually_exclusive_group(required=True)
    grp.add_argument("--explicit", action="store_true", help="you meant to keep it; autoremove leaves it alone")
    grp.add_argument("--dependency", action="store_true", help="hand it back to autoremove when nothing needs it")
    mk.add_argument("--json", action="store_true", help="print the report as JSON")
    ex = sub.add_parser("export", help="Travel Kit: explicit packages to rebuild this install")
    ex.add_argument("--json", action="store_true", help="print the Travel Kit as JSON")
    im = sub.add_parser("import", help="Travel Kit rebuild plan (read-only; installs nothing)")
    im.add_argument("file", help="travel-kit.json from aircake export, or a plain name list")
    im.add_argument("--json", action="store_true", help="print the plan as JSON")
    pv = sub.add_parser("provides", help="who answers to a virtual name (no name = census)")
    pv.add_argument("name", nargs="?", help="virtual (or real) name to look up")
    pv.add_argument("--json", action="store_true", help="print the report as JSON")
    cf = sub.add_parser("conflicts", help="installed packages that declare they cannot coexist")
    cf.add_argument("name", nargs="?", help="only conflicts involving this package")
    cf.add_argument("--json", action="store_true", help="print the report as JSON")
    cy = sub.add_parser("cycles", help="installed packages whose requirements loop back")
    cy.add_argument("name", nargs="?", help="only loops involving this package")
    cy.add_argument("--json", action="store_true", help="print the report as JSON")
    lv = sub.add_parser("leaves", help="packages nothing else needs (roots vs orphans)")
    lv.add_argument("--json", action="store_true", help="print the report as JSON")
    ag = sub.add_parser("age", help="how long since each package last changed")
    ag.add_argument("--days", type=int, default=None,
                    help="only packages at least this many days old (plus unknowns)")
    ag.add_argument("--json", action="store_true", help="print the report as JSON")
    st = sub.add_parser("stats", help="one-glance census of this install (counts only)")
    st.add_argument("--json", action="store_true", help="print the report as JSON")
    og = sub.add_parser("origins", help="where each installed package came from")
    og.add_argument("--json", action="store_true", help="print the report as JSON")
    ac = sub.add_parser("arches", help="architecture census of installed packages")
    ac.add_argument("--json", action="store_true", help="print the report as JSON")
    rc = sub.add_parser("rescue-card", help="plain-text recovery card (paste-safe)")
    rc.add_argument("--json", action="store_true", help="print the report as JSON")
    sub.add_parser("change").add_argument("spec", help="new main mirror URL or repository spec")
    src = sub.add_parser("source")
    src.add_argument("action", choices=["add", "list", "enable", "disable", "remove"])
    src.add_argument("spec", nargs="?", help="source spec for add, name for enable/disable/remove")
    src.add_argument("--name")
    src.add_argument("--enable", action="store_true", help="enable immediately (default: disabled)")
    src.add_argument("--trusted-key", help="minisign public key file pinned to this source")
    f = sub.add_parser("fetch")
    f.add_argument("pkg")
    f.add_argument("file")
    s = sub.add_parser("search")
    s.add_argument("query", nargs="*")
    sub.add_parser("list")
    sub.add_parser("update")
    od = sub.add_parser("outdated", help="installed packages with a newer version in the index")
    od.add_argument("--json", action="store_true", help="print the list as JSON")
    ar = sub.add_parser("autoremove")
    ar.add_argument("--dry-run", action="store_true")
    sub.add_parser("completion").add_argument("shell", choices=["bash", "zsh", "fish"])
    i = sub.add_parser("index")
    i.add_argument("--root", default=".", help="checkout of flairium-packages")
    i.add_argument("--sign", action="store_true", help="write index.json.minisig with a minisign Ed25519 key")
    i.add_argument("--key", help="minisign secret key file for --sign (or AIRCAKE_SIGNING_KEY)")
    i.add_argument("--trusted-comment", help="trusted comment for --sign")
    sub.add_parser("keys", help="show the trusted index signing keys")
    kg = sub.add_parser("keygen", help="make a throwaway minisign Ed25519 key pair")
    kg.add_argument("--secret", required=True, help="write the unencrypted minisign secret key here")
    kg.add_argument("--public", required=True, help="write the minisign public key here")
    kg.add_argument("--force", action="store_true", help="overwrite existing key files")

    args = p.parse_args(argv)
    client = client or ForgeClient()
    paths_ = paths()
    lock = None
    try:
        if _needs_writer_lock(args):
            lock = acquire_writer_lock()
            recover_pending_transaction()
        elif paths_["journal"].exists() and not (
                args.cmd in ("install", "remove", "upgrade", "repair")
                and getattr(args, "dry_run", False)):
            _recover_if_needed()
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
            if args.sign:
                if args.key:
                    key_path = _resolve_key_path(args.key, Path.cwd())
                elif os.getenv("AIRCAKE_SIGNING_KEY"):
                    key_path = _resolve_key_path(os.getenv("AIRCAKE_SIGNING_KEY"), Path.cwd())
                elif read_config().get("signing_key"):
                    key_path = _resolve_key_path(read_config().get("signing_key"),
                                                 paths()["config"].parent)
                elif (Path.home() / ".minisign/minisign.key").is_file():
                    key_path = Path.home() / ".minisign/minisign.key"
                else:
                    raise ValueError(
                        "index --sign needs --key <secret.key>, AIRCAKE_SIGNING_KEY "
                        "or signing_key= in /etc/aircake.conf")
                secret = load_minisign_secret_key(key_path)
                data = (root / "index.json").read_bytes()
                signature = sign_index_bytes(data, secret, file_name="index.json",
                                             trusted_comment=args.trusted_comment)
                sig_path = root / "index.json.minisig"
                sig_path.write_text(signature)
                print(f"[AirCake] Signed {root / 'index.json'} with key "
                      f"{secret['key_id_hex']} -> {sig_path}")
        elif args.cmd == "keys":
            cmd_keys()
        elif args.cmd == "keygen":
            cmd_keygen(args)
        elif args.cmd == "update":
            index = merged_index(client, refresh=True, history=True)
            print(f"[AirCake] Index updated: {len(index)} package(s) from "
                  f"{len(_index_specs(client))} source(s).")
        elif args.cmd == "outdated":
            index = merged_index(client, refresh=args.refresh)
            packages = load_db()
            stale = 0
            rows = []
            for name in sorted(packages):
                entry = index.get(name)
                if entry and (compare_versions(entry["version"], packages[name]["version"]) > 0
                              or (entry["version"] == packages[name]["version"]
                                  and entry["release"] > packages[name].get("release", 1))):
                    held = isinstance(packages[name].get("hold"), dict)
                    rows.append({"name": name,
                                 "from": packages[name]["version"],
                                 "to": entry["version"],
                                 "held": held})
                    if not args.json:
                        suffix = " (held)" if held else ""
                        print(f"{name:<18} {packages[name]['version']} -> {entry['version']}{suffix}")
                    stale += 1
            if args.json:
                print(json.dumps({"packages": rows}, indent=2))
            elif not stale:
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
            packages = load_db(read_only=True)
            names = [args.pkg.lower()] if args.pkg else sorted(packages)
            for name in names:
                if name not in packages:
                    raise ValueError(f"{name} is not installed")
            report = verify_report(packages, names)
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                for row in report["packages"]:
                    if row["ok"]:
                        print(f"{row['name']}: ok")
                    else:
                        text = "; ".join(_verify_problem_text(p) for p in row["problems"])
                        print(f"{row['name']}: {text}")
            if report["failed"]:
                raise ValueError(f"{report['failed']} package(s) failed verification")
        elif args.cmd == "repair":
            if args.json and not args.dry_run:
                raise ValueError("--json is only for --dry-run plans")
            if args.dry_run:
                cmd_repair_plan(args, client)
                return
            repair_packages(client, args)
        elif args.cmd == "receipt":
            cmd_receipt(args)
        elif args.cmd == "why":
            cmd_why(args)
        elif args.cmd == "doctor":
            cmd_doctor(args)
        elif args.cmd == "snapshot":
            cmd_snapshot(args)
        elif args.cmd == "hold":
            cmd_hold(args)
        elif args.cmd == "tree":
            cmd_tree(args)
        elif args.cmd == "files":
            cmd_files(args)
        elif args.cmd == "size":
            cmd_size(args)
        elif args.cmd == "rdepends":
            cmd_rdepends(args)
        elif args.cmd == "twins":
            cmd_twins(args)
        elif args.cmd == "history":
            cmd_history(args)
        elif args.cmd == "licenses":
            cmd_licenses(args)
        elif args.cmd == "owns":
            cmd_owns(args)
        elif args.cmd == "find":
            cmd_find(args)
        elif args.cmd == "mark":
            cmd_mark(args)
        elif args.cmd == "export":
            cmd_export(args)
        elif args.cmd == "import":
            cmd_import(args)
        elif args.cmd == "provides":
            cmd_provides(args)
        elif args.cmd == "conflicts":
            cmd_conflicts(args)
        elif args.cmd == "cycles":
            cmd_cycles(args)
        elif args.cmd == "leaves":
            cmd_leaves(args)
        elif args.cmd == "age":
            cmd_age(args)
        elif args.cmd == "stats":
            cmd_stats(args)
        elif args.cmd == "origins":
            cmd_origins(args)
        elif args.cmd == "arches":
            cmd_arches(args)
        elif args.cmd == "rescue-card":
            cmd_rescue_card(args)
        elif args.cmd == "install":
            if args.target_version is not None and not args.pkg:
                raise ValueError("--version needs a package name")
            if not args.pkg:  # reinstall everything the manifest names
                manifest = load_json(paths_["manifest"], {"dependencies": {}})
                args.pkg = [k.rsplit("/", 1)[-1] for k in manifest["dependencies"]]
                if not args.pkg:
                    print("Nothing to install.")
                    return
            if args.json and not args.dry_run:
                raise ValueError("--json is only for --dry-run plans")
            if args.target_version is not None:
                if args.dry_run:
                    cmd_install_version_plan(args, client)
                    return
                install_version(client, args)
                return
            if args.dry_run:
                cmd_install_plan(args, client)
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
            if args.json and not args.dry_run:
                raise ValueError("--json is only for --dry-run plans")
            if args.dry_run:
                cmd_upgrade_plan(args, client)
                return
            index = merged_index(client, refresh=args.refresh)
            packages = load_db()
            targets = [args.pkg.lower()] if args.pkg else sorted(packages)
            upgraded = 0
            for name in targets:
                if name not in packages:
                    raise ValueError(f"{name} is not installed")
                if isinstance(packages[name].get("hold"), dict):
                    reason = packages[name]["hold"].get("reason")
                    print(f"{name}: held{f' ({reason})' if reason else ''}, skipping — "
                          f"release with: aircake hold {name} --release")
                    continue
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
            if args.json and not args.dry_run:
                raise ValueError("--json is only for --dry-run plans")
            if args.dry_run:
                cmd_remove_plan(args, client)
                return
            remove_package(args.pkg)
    except PermissionError:
        sys.exit("Error: Run as root (or doas/sudo) to modify FlairiumOS system directories.")
    except Exception as e:
        sys.exit(f"Error: {e}")
    finally:
        if lock is not None:
            release_writer_lock(lock)

if __name__ == "__main__":
    main()
